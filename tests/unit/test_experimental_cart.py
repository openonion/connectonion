"""`co instacart` and `co doordash` (#4346), offline: a full cart, with paying left to the person."""

import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, doordash, instacart
from connectonion.cli.main import app

runner = CliRunner()
LINK = "https://customers.dev.instacart.tools/store/shopping_lists/1"
ADD = ["doordash", "add", "12", "m-7", "5", "--name", "Oat milk", "--count", "2"]


def run(*args):
    return runner.invoke(app, list(args))


@pytest.fixture
def shop(monkeypatch):
    """Instacart: shop.answer is what it says, shop.sent what it was asked."""
    shop = SimpleNamespace(sent=[], answer={"products_link_url": LINK})

    def respond(method, url, **kwargs):
        shop.sent.append((method, url, kwargs))
        return httpx.Response(200, json=shop.answer)

    monkeypatch.setenv("INSTACART_API_KEY", "invented-key")
    monkeypatch.setattr(api.httpx, "request", respond)
    return shop


@pytest.fixture
def dd(monkeypatch):
    """dd-cli: dd.answers holds (exit code, output) or an exception for each call in turn."""
    dd = SimpleNamespace(calls=[], answers=[])

    def program(args, **options):
        dd.calls.append(args[1:])
        answer = dd.answers.pop(0) if dd.answers else (0, "{}")
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(returncode=answer[0], stdout=answer[1])

    monkeypatch.setattr(doordash.shutil, "which", lambda name: name)
    monkeypatch.setattr(doordash.subprocess, "run", program)
    return dd


@pytest.mark.parametrize("text,name,quantity,unit", [
    ("whole milk=1 gallon", "whole milk", 1.0, "gallon"),
    ("eggs=12", "eggs", 12.0, "each"),
    ("bananas", "bananas", 1.0, "each"),
    ("tomatoes=1.5 LB", "tomatoes", 1.5, "lb"),
    ("cola=2 fl oz can", "cola", 2.0, "fl oz can"),
])
def test_an_item_is_read_as_name_quantity_and_unit(text, name, quantity, unit):
    assert instacart._item(text) == {"name": name, "line_item_measurements": [{"quantity": quantity, "unit": unit}]}


@pytest.mark.parametrize("text", ["eggs=dozen", "eggs=0", "=2 lb", "", "milk=2 bottles", "eggs="])
def test_an_item_instacart_could_not_match_is_refused_before_anything_is_sent(shop, text):
    assert run("instacart", "list", "bread", text, "--yes").exit_code != 0
    assert shop.sent == []


def test_a_list_previews_and_then_gives_the_link(shop):
    assert json.loads(run("instacart", "list", "eggs=12").stdout)["preview"]
    assert shop.sent == []
    assert json.loads(run("instacart", "list", "eggs=12", "--yes").stdout)["open_this"] == LINK


def test_a_diet_applies_to_every_item(shop):
    run("instacart", "list", "bread", "beer", "--diet", "GLUTEN_FREE", "--yes")
    lines = shop.sent[0][2]["json"]["line_items"]
    assert [line["filters"] for line in lines] == [{"health_filters": ["GLUTEN_FREE"]}] * 2


def test_an_unknown_diet_is_refused(shop):
    assert "GLUTEN_FREE" in str(run("instacart", "list", "bread", "--diet", "gluten free", "--yes").exception)
    assert shop.sent == []


def test_a_development_key_goes_to_the_development_server(shop):
    run("instacart", "list", "bread", "--test", "--yes")
    run("instacart", "list", "bread", "--yes")
    assert [call[1].split("/idp")[0] for call in shop.sent] == [instacart.TEST, instacart.LIVE]


def test_an_answer_without_a_link_is_an_error(shop):
    shop.answer = {}
    assert "no link" in str(run("instacart", "list", "bread", "--yes").exception)


def test_shops_outside_the_us_and_canada_are_refused(shop):
    assert run("instacart", "shops", "2031", "--country", "AU").exit_code != 0
    assert shop.sent == []


def test_no_doordash_command_can_order(dd):
    for args in (["search", "x"], ["stores", "grocery"], ["menu", "1"], ["cart"], ["checkout", "c-1"], ["empty", "c-1", "--yes"]):
        assert run("doordash", *args).exit_code == 0
    assert run(*ADD, "--yes").exit_code == 0
    assert not [call for call in dd.calls if "submit" in call or "reorder" in call]


def test_the_reason_sent_to_doordash_is_always_the_same_sentence(dd):
    run("doordash", "search", "soup for my sick mother")
    assert dd.calls[0][-2:] == ["--intent", doordash.WHY]


def test_add_waits_for_yes(dd):
    assert json.loads(run(*ADD).stdout)["body"] == {"item_id": "5", "item_name": "Oat milk", "quantity": 2}
    assert dd.calls == []


def test_an_item_doordash_did_not_take_is_named(dd):
    dd.answers = [(0, json.dumps({"cart": {"item_errors": [{"reason": "ITEM_UNAVAILABLE"}]}}))]
    said = str(run(*ADD, "--yes").exception)
    assert "Oat milk did not go into the cart" in said and "ITEM_UNAVAILABLE" in said


def test_checkout_gives_the_price_and_the_link_to_pay(dd):
    dd.answers = [(0, '{"total": 12}'), (0, '{"url": "https://www.doordash.com/c"}')]
    shown = json.loads(run("doordash", "checkout", "c-1").stdout)
    assert (shown["price"], shown["pay_here"]) == ({"total": 12}, {"url": "https://www.doordash.com/c"})


def test_an_id_that_looks_like_an_option_is_refused(dd):
    assert run("doordash", "cart", "--", "--yes").exit_code != 0
    assert dd.calls == []


def test_without_dd_cli_the_error_names_doordashs_own_download(monkeypatch):
    monkeypatch.setattr(doordash.shutil, "which", lambda name: None)
    assert "github.com/doordash-oss/doordash-cli/releases" in str(run("doordash", "cart").exception)


@pytest.mark.parametrize("answer,said", [
    ((1, ""), "dd-cli login"), ((0, "hello"), "not JSON"), (subprocess.TimeoutExpired("dd-cli", 120), "co doordash cart"),
])
def test_a_failing_dd_cli_ends_in_one_next_step(dd, answer, said):
    dd.answers = [answer]
    assert said in str(run("doordash", "search", "ramen").exception)
