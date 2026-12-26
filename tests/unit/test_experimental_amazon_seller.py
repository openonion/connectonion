"""`co amazon-seller` (#4294), offline: an invented shop that sells lamps and cups."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import amazon_seller
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()


def stored(sku, sellable, on_the_way=0, broken=0):
    return {"sellerSku": sku, "productName": sku.title(), "totalQuantity": sellable + on_the_way + broken, "inventoryDetails": {
        "fulfillableQuantity": sellable, "inboundShippedQuantity": on_the_way, "unfulfillableQuantity": {"totalUnfulfillableQuantity": broken}}}


@pytest.fixture
def shop(monkeypatch):
    """Amazon, reduced to one shop. shop.asked holds (host, path, params, headers) of every read."""
    shop = SimpleNamespace(asked=[], orders=[], more=None, stock=[[]], listings=[], status=200, settings={
        "AMAZON_CLIENT_ID": "amzn1.client", "AMAZON_CLIENT_SECRET": "secret", "AMAZON_REFRESH_TOKEN": "Atzr|renew", "AMAZON_COUNTRY": "AU"})

    def respond(method, url, params=None, headers=None, data=None, **kwargs):
        host, path = url.removeprefix("https://").split("/", 1)
        if host == "api.amazon.com":
            assert data["refresh_token"] == "Atzr|renew"
            return httpx.Response(200, json={"access_token": "Atza|token", "expires_in": 3600})
        assert method == "GET" and headers["x-amz-access-token"] == "Atza|token"
        shop.asked.append((host, path, params, headers))
        if shop.status != 200:
            return httpx.Response(shop.status, json={"errors": [{"code": "x", "message": "Access to requested resource is denied."}]})
        if path.startswith("orders/"):
            return httpx.Response(200, json={"orders": shop.orders, "pagination": {"nextToken": shop.more}})
        if path.startswith("listings/"):
            return httpx.Response(200, json={"numberOfResults": len(shop.listings), "items": shop.listings})
        number = int(params.get("nextToken") or 0)
        more = {"pagination": {"nextToken": str(number + 1)}} if number + 1 < len(shop.stock) else {}
        return httpx.Response(200, json={"payload": {"inventorySummaries": shop.stock[number]}, **more})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: shop.settings.get(name))
    monkeypatch.setattr(amazon_seller.time, "sleep", lambda seconds: None)
    return shop


def amazon(*args):
    result = runner.invoke(app, ["amazon-seller", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["amazon-seller", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


ORDER = {"orderId": "250-1", "createdTime": "2026-12-02T01:00:00Z", "proceeds": {"grandTotal": {"amount": "39.90", "currencyCode": "AUD"}},
         "fulfillment": {"fulfillmentStatus": "UNSHIPPED", "fulfilledBy": "MERCHANT", "shipByWindow": {"latestDateTime": "2026-12-04T12:59:59Z"}},
         "orderItems": [{"quantityOrdered": 2, "product": {"sellerSku": "CUP-1", "title": "Red cup"}}],
         "buyer": {"buyerName": "Sam Doe", "buyerEmail": "abc@marketplace.amazon.com.au"}, "recipient": {"deliveryAddress": {"addressLine1": "1 Test St"}}}


def test_an_order_shows_what_to_ship_and_until_when(shop):
    shop.orders = [ORDER]
    assert amazon("orders", "--since", "2026-12-01")["orders"] == [{
        "order": "250-1", "date": "2026-12-02T01:00:00Z", "status": "UNSHIPPED", "shipped_by": "MERCHANT", "ship_until": "2026-12-04T12:59:59Z",
        "you_receive": "39.90 AUD", "items": [{"sku": "CUP-1", "title": "Red cup", "quantity": 2}]}]


def test_the_buyer_is_never_asked_for_and_never_printed(shop):
    shop.orders = [ORDER]
    printed = json.dumps(amazon("orders"))
    assert "Sam" not in printed and "marketplace.amazon" not in printed and "Test St" not in printed
    assert shop.asked[0][2]["includedData"] == "PROCEEDS,FULFILLMENT"


def test_the_next_page_repeats_the_filters_and_survives_a_shell(shop):
    shop.more = "abc/$x="
    page = amazon("orders", "--since", "2026-12-01", "--status", "unshipped", "-n", "5")
    assert page["next"] == "co amazon-seller orders --since 2026-12-01 --status unshipped --limit 5 --after 'abc/$x='"
    amazon("orders", "--since", "2026-12-01", "--after", "abc/$x=")
    assert shop.asked[-1][2]["paginationToken"] == "abc/$x="


def test_an_order_that_is_still_pending_has_no_price_yet(shop):
    shop.orders = [{"orderId": "250-2", "createdTime": "2026-12-02T01:00:00Z", "orderItems": []}]
    assert amazon("orders")["orders"][0]["you_receive"] is None


def test_units_on_their_way_or_broken_do_not_count_as_stock(shop):
    shop.stock = [[stored("LAMP", 0, on_the_way=40), stored("CUP", 3, broken=9), stored("PLATE", 120)]]
    low = amazon("stock", "--low", "10")
    assert [(one["sku"], one["can_sell"], one["on_the_way"], one["broken"]) for one in low["stock"]] == [("LAMP", 0, 40, 0), ("CUP", 3, 0, 9)]
    assert low["products_read"] == 3


def test_stock_reads_every_page_because_the_token_would_expire_on_the_way(shop):
    shop.stock = [[stored("A", 50)], [stored("B", 1)], [stored("C", 20)]]
    answer = amazon("stock")
    assert [one["sku"] for one in answer["stock"]] == ["B", "C", "A"]
    assert "large" not in answer["note"]


def test_a_shop_too_large_to_read_whole_is_said_to_be(shop, monkeypatch):
    monkeypatch.setattr(amazon_seller, "PAGES", 2)
    shop.stock = [[stored("A", 50)], [stored("B", 1)], [stored("C", 0)]]
    answer = amazon("stock", "--low", "5")
    assert [one["sku"] for one in answer["stock"]] == ["B"] and "stopped after 2 pages" in answer["note"]


def test_what_the_seller_ships_needs_the_seller_id_and_counts_every_place_but_amazon(shop):
    shop.listings = [
        {"sku": "MUG", "summaries": [{"itemName": "Mug"}], "fulfillmentAvailability": [
            {"fulfillmentChannelCode": "DEFAULT", "quantity": 2}, {"fulfillmentChannelCode": "shed-7", "quantity": 3}]},
        {"sku": "LAMP", "summaries": [], "fulfillmentAvailability": [{"fulfillmentChannelCode": "AMAZON_AU"}]}]
    assert "AMAZON_SELLER_ID" in amazon("stock")["note"]
    shop.settings["AMAZON_SELLER_ID"] = "A1SELLER"
    answer = amazon("stock")
    assert answer["stock"] == [{"sku": "MUG", "title": "Mug", "shipped_by": "you", "can_sell": 5}] and "note" not in answer


@pytest.mark.parametrize("country,host,marketplace", [("au", "sellingpartnerapi-fe.amazon.com", "A39IBJ37TRP1C6"),
                                                      ("DE", "sellingpartnerapi-eu.amazon.com", "A1PA6795UKMFR9"),
                                                      ("US", "sellingpartnerapi-na.amazon.com", "ATVPDKIKX0DER")])
def test_each_country_has_its_own_server_and_number(shop, country, host, marketplace):
    shop.settings["AMAZON_COUNTRY"] = country
    amazon("orders")
    assert shop.asked[0][0] == host and shop.asked[0][2]["marketplaceIds"] == marketplace


def test_every_request_says_that_it_comes_from_an_automated_program(shop):
    amazon("stock")
    assert shop.asked[0][3]["User-Agent"].startswith("ConnectOnion/") and "Agent=automated" in shop.asked[0][3]["User-Agent"]


@pytest.mark.parametrize("status,said", [(403, "role Product Listing"), (429, "wait three minutes")])
def test_what_amazon_refuses_comes_with_the_step_that_helps(shop, status, said):
    shop.status = status
    message = refused("orders")
    assert said in message and message.count("Next:") == 1


def test_an_unknown_country_and_a_missing_setting_are_refused_before_anything_is_asked(shop):
    shop.settings["AMAZON_COUNTRY"] = "MOON"
    assert "co env set AMAZON_COUNTRY" in refused("stock")
    shop.settings.update(AMAZON_COUNTRY="AU", AMAZON_REFRESH_TOKEN=None)
    assert "AMAZON_REFRESH_TOKEN" in refused("orders")
    assert shop.asked == []
