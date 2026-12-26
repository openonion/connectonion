"""`co ebay` (#4351), offline: one invented seller, one film camera."""

import io
import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SELL = "sell/inventory/v1"


@pytest.fixture
def shop(monkeypatch):
    """eBay, reduced to one seller. shop.writes holds each change as (path, body); shop.photos the uploaded bytes."""
    shop = SimpleNamespace(writes=[], photos=[], items={}, offers={}, places=[], hosts=set(), postage=["AusPost"], cut=False, saved={},
                           settings={"EBAY_CLIENT_ID": "Me-co-PRD-1", "EBAY_CLIENT_SECRET": "secret", "EBAY_RUNAME": "Me-co-abc",
                                     "EBAY_SITE": "EBAY_AU", "EBAY_REFRESH_TOKEN": "v^1.1#refresh"})

    def reads(path, params):
        if path.endswith("get_default_category_tree_id"):
            return {"categoryTreeId": "15"}
        if path.endswith("get_category_suggestions"):
            return {"categorySuggestions": [{"category": {"categoryId": "15230", "categoryName": "Film Cameras"}, "categoryTreeNodeAncestors": [
                {"categoryName": "Vintage", "categoryTreeNodeLevel": 2}, {"categoryName": "Cameras", "categoryTreeNodeLevel": 1}]}]}
        if path.endswith("get_item_aspects_for_category"):
            return {"aspects": [{"localizedAspectName": "Brand", "aspectConstraint": {"aspectRequired": True}},
                                {"localizedAspectName": "Colour", "aspectConstraint": {}}]}
        if path.endswith("get_item_condition_policies"):
            return {"itemConditionPolicies": [{"itemConditions": [{"conditionId": "3000", "conditionDescription": "Used"},
                                                                  {"conditionId": "7000", "conditionDescription": "For parts or not working"}]}]}
        if path.endswith("_policy"):
            kind = path.rsplit("/", 1)[-1].removesuffix("_policy")
            names = shop.postage if kind == "fulfillment" else [kind]
            return {f"{kind}Policies": [{f"{kind}PolicyId": f"{kind}-{number}", "name": name} for number, name in enumerate(names, 1)]}
        if "fulfillment_policy/" in path:
            return {"name": "AusPost"}
        if path == f"{SELL}/location":
            return {"locations": shop.places}
        if path == f"{SELL}/inventory_item":
            return {"total": 5, "inventoryItems": [{"sku": sku} for sku in shop.items]}
        if path.startswith(f"{SELL}/inventory_item/"):
            return shop.items[path.rsplit("/", 1)[-1]]
        if path == f"{SELL}/offer":
            found = [one for one in shop.offers.values() if one["sku"] == params["sku"]]
            return {"offers": found} if found else None
        return shop.offers.get(path.rsplit("/", 1)[-1])

    def writes(path, body):
        name = path.rsplit("/", 1)[-1]
        if "/inventory_item/" in path:
            shop.items[name] = body
        elif path == f"{SELL}/offer":
            shop.offers["900"] = {**body, "offerId": "900", "status": "UNPUBLISHED"}
            if shop.cut:
                raise httpx.ReadError("gone")
            return {"offerId": "900"}
        elif name == "publish":
            shop.offers["900"].update(status="PUBLISHED", listing={"listingId": "110", "soldQuantity": 0})
            return {"listingId": "110"}
        elif name == "withdraw":
            shop.offers["900"].update(status="UNPUBLISHED", listing={})
        elif "/location/" in path:
            shop.places.append({"merchantLocationKey": name})
        else:
            shop.offers[name].update(body)
        return {}

    def respond(method, url, params=None, json=None, headers=None, files=None, data=None, **kwargs):
        host, path = url.removeprefix("https://").split("/", 1)
        shop.hosts.add(host)
        if path == "identity/v1/oauth2/token":
            shop.asked = data
            return httpx.Response(200, json={"access_token": "token", "expires_in": 7200, "refresh_token": "v^1.1#new"})
        if files:
            shop.photos.append(files["image"][1])
            return httpx.Response(201, json={"imageUrl": f"https://i.ebayimg.com/{len(shop.photos)}.jpg"})
        if path.endswith("get_listing_fees"):
            return httpx.Response(200, json={"feeSummaries": [{"fees": [{"feeType": "InsertionFee", "amount": {"value": "1.65", "currency": "AUD"}}]}]})
        if method != "GET":
            assert headers["Content-Language"] == "en-AU"
            shop.writes.append((path, json))
        answer = reads(path, params) if method == "GET" else writes(path, json)
        return httpx.Response(200, json=answer) if answer is not None else httpx.Response(404, json={"errors": [{"message": "Not available."}]})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: shop.settings.get(name))
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: shop.saved.update({name: value}))
    return shop


@pytest.fixture
def photo(tmp_path):
    """A photo as a phone writes it: lying on its side, with the place it was taken."""
    exif = Image.Exif()
    exif[0x0112] = 6  # turn it a quarter to see it upright
    exif.get_ifd(0x8825).update({1: "S", 2: (33.0, 52.0, 10.0), 3: "E", 4: (151.0, 12.0, 30.0)})
    path = tmp_path / "camera.jpg"
    Image.new("RGB", (800, 600), "red").save(path, exif=exif)
    return str(path)


def command(photo, *more, price="180", condition="used"):
    return ["draft", photo, "--title", "Canon AE-1", "--description", "Works.\nDent & no strap.", "--price", price, "--category", "15230",
            "--condition", condition, "--detail", "Brand=Canon", "--postcode", "2000", *more]


def ebay(*args):
    result = runner.invoke(app, ["ebay", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["ebay", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_a_draft_previews_everything_and_uploads_nothing(shop, photo):
    preview = ebay(*command(photo))
    assert (preview["body"]["price"], preview["body"]["condition"], preview["body"]["postage"]) == ("180 AUD", "Used", "AusPost")
    assert "faults" in preview["note"]
    assert shop.writes == [] and shop.photos == []


def test_the_uploaded_photo_is_upright_and_no_longer_says_where_it_was_taken(shop, photo):
    ebay(*command(photo, "--yes"))
    with Image.open(io.BytesIO(shop.photos[0])) as sent, Image.open(photo) as original:
        assert dict(original.getexif().get_ifd(0x8825)) and not dict(sent.getexif())
        assert sent.size == (600, 800)


def test_used_reaches_ebay_as_the_word_it_wants_for_condition_3000(shop, photo):
    assert ebay(*command(photo, "--yes"))["next"] == "co ebay publish 900"
    item = next(iter(shop.items.values()))
    assert item["condition"] == "USED_EXCELLENT"
    assert item["product"]["aspects"] == {"Brand": ["Canon"]}
    assert shop.offers["900"]["listingDescription"] == "Works.<br>Dent &amp; no strap."
    assert shop.offers["900"]["status"] == "UNPUBLISHED"


def test_the_same_photos_again_change_the_draft_and_make_no_second_one(shop, photo):
    shop.cut = True
    assert runner.invoke(app, ["ebay", *command(photo, "--yes")]).exit_code != 0
    shop.cut = False
    assert ebay(*command(photo, "--yes", price="150"))["draft"] == "900"
    assert shop.offers["900"]["pricingSummary"]["price"] == {"currency": "AUD", "value": "150"}
    assert [path for path, _ in shop.writes].count(f"{SELL}/offer") == 1


def test_photos_that_are_online_already_are_left_alone(shop, photo):
    ebay(*command(photo, "--yes"))
    ebay("publish", "900", "--yes")
    before = len(shop.writes)
    assert "co ebay end 900" in refused(*command(photo, "--yes", price="1"))
    assert len(shop.writes) == before


@pytest.mark.parametrize("change,said", [
    (("--price", "0"), "not a price"), (("--price", "1,200"), "not a price"), (("--price", "1.999"), "not a price"),
    (("--title", "x" * 81), "80 characters"), (("--condition", "Good"), "Used, For parts or not working"),
    (("--detail", "Brand="), "also needs Brand")])
def test_what_ebay_would_not_list_is_refused_before_anything_is_uploaded(shop, photo, change, said):
    assert said in refused(*command(photo, *change, "--yes"))
    assert shop.photos == [] and shop.writes == []


def test_a_small_picture_and_a_file_that_is_no_picture_are_refused(shop, tmp_path):
    small, text = tmp_path / "small.png", tmp_path / "notes.jpg"
    Image.new("RGB", (300, 200)).save(small)
    text.write_text("no picture", encoding="utf-8")
    assert "300 x 200" in refused(*command(str(small)))
    assert "cannot be read as a photo" in refused(*command(str(text)))
    assert "cannot be read as a photo" in refused(*command(str(tmp_path / "gone.jpg")))


def test_several_postage_policies_are_named_and_never_chosen_for_you(shop, photo):
    shop.postage = ["AusPost", "Pick up only"]
    assert "fulfillment-2 (Pick up only)" in refused(*command(photo))
    assert ebay(*command(photo, "--policy", "fulfillment-2"))["body"]["postage"] == "Pick up only"
    shop.postage = []
    assert "0 postage policies" in refused(*command(photo))


def test_a_missing_place_to_post_from_is_asked_for_once(shop, photo):
    without = [word for word in command(photo) if word not in ("--postcode", "2000")]
    assert "--postcode" in refused(*without)
    ebay(*command(photo, "--yes"))
    assert shop.writes[0] == (f"{SELL}/location/co-2000", {"name": "co-2000", "location": {"address": {"postalCode": "2000", "country": "AU"}}})
    assert ebay(*without)["preview"].startswith("Change")


def test_publish_shows_what_buyers_will_see_and_the_fee_then_goes_online_once(shop, photo):
    ebay(*command(photo, "--yes"))
    preview = ebay("publish", "900")
    assert (preview["body"]["title"], preview["body"]["postage"], preview["body"]["listing_fees"]) == ("Canon AE-1", "AusPost", {"InsertionFee": "1.65 AUD"})
    assert shop.offers["900"]["status"] == "UNPUBLISHED"
    assert ebay("publish", "900", "--yes")["link"] == "https://www.ebay.com.au/itm/110"
    assert "Already online" in ebay("publish", "900", "--yes")["result"]
    assert [path for path, _ in shop.writes].count(f"{SELL}/offer/900/publish") == 1


def test_end_takes_it_down_and_says_so_when_there_is_nothing_to_take_down(shop, photo):
    ebay(*command(photo, "--yes"))
    assert "not online" in ebay("end", "900", "--yes")["result"]
    ebay("publish", "900", "--yes")
    assert ebay("end", "900")["preview"] and shop.offers["900"]["status"] == "PUBLISHED"
    assert ebay("end", "900", "--yes")["result"].startswith("Ended")


def test_listings_say_what_is_online_and_that_there_is_more(shop, photo):
    ebay(*command(photo, "--yes"))
    page = ebay("listings", "-n", "1")
    assert (page["listings"][0]["draft"], page["listings"][0]["online"]) == ("900", False)
    assert page["next"] == "co ebay listings --limit 1 --offset 1"


def test_a_category_is_found_by_words_and_described_by_its_number(shop):
    assert ebay("category", "film camera") == [{"category": "15230", "name": "Cameras > Vintage > Film Cameras"}]
    assert ebay("category", "15230")["conditions"] == ["Used", "For parts or not working"]


def test_connect_takes_the_whole_address_and_saves_what_renews_itself(shop):
    link = runner.invoke(app, ["ebay", "connect"])
    assert "https://auth.ebay.com/oauth2/authorize?" in link.output and "secret" not in link.output
    done = runner.invoke(app, ["ebay", "connect", "https://example.com/ok?code=v%5E1.1%23i&expires_in=299"])
    assert done.exit_code == 0 and shop.asked["code"] == "v^1.1#i"
    assert shop.saved == {"EBAY_REFRESH_TOKEN": "v^1.1#new"} and "v^1.1" not in done.output
    assert "holds no code" in refused("connect", "https://example.com/ok?error=denied")


def test_keys_of_the_sandbox_never_reach_the_real_ebay(shop, photo):
    shop.settings["EBAY_CLIENT_ID"] = "Me-co-SBX-1"
    ebay(*command(photo, "--yes"))
    assert shop.hosts == {"api.sandbox.ebay.com", "apim.sandbox.ebay.com"}


def test_an_unknown_site_and_a_missing_sign_in_name_the_next_step(shop):
    shop.settings["EBAY_SITE"] = "EBAY_MOON"
    assert "co env set EBAY_SITE" in refused("category", "camera")
    shop.settings["EBAY_REFRESH_TOKEN"] = None
    assert "co ebay connect" in refused("listings")
