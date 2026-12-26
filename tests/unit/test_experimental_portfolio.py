"""`co portfolio` (#4350), offline: holdings from three providers, whose stand-in here checks every signature.

All holdings are invented. Field names and signature rules are the ones in Tiger's, Binance's and OKX's documents.
"""

import base64
import hashlib
import hmac
import json
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import portfolio as module
from connectonion.cli.main import app

runner = CliRunner()
TIGER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
DER = TIGER_KEY.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.TraditionalOpenSSL,
                              serialization.NoEncryption())
SAVED = {
    "TIGER_ID": "777", "TIGER_PRIVATE_KEY": base64.b64encode(DER).decode(),
    "BINANCE_API_KEY": "bin-key", "BINANCE_API_SECRET": "bin-secret",
    "OKX_API_KEY": "okx-key", "OKX_API_SECRET": "okx-secret", "OKX_PASSPHRASE": "okx-pass",
}
READS = {  # everything co portfolio may ever ask for
    "tiger accounts", "tiger positions", "tiger prime_assets", "GET /sapi/v1/account/apiRestrictions",
    "GET /api/v3/account", "GET /api/v3/ticker/price", "GET /api/v5/account/config", "GET /api/v5/account/balance",
    "GET /v2/prices/BTC-USD/spot",
}


def _shares(symbol, held, value, currency, **more):
    return {"symbol": symbol, "positionQty": held, "marketValue": value, "currency": currency, "unrealizedPnl": 0.42, **more}


def _answers() -> dict:
    return {
        "tiger accounts": {"items": [{"account": "1", "accountType": "STANDARD"}, {"account": "2", "accountType": "PAPER"}]},
        "tiger positions": {"STK": [_shares("NVDA", 0.00773, 1.4186, "USD", position=773, positionScale=5)],
                            "OPT": [_shares("AAPL", 1, 1290.0, "USD", identifier="AAPL  270115C00250000")]},
        "tiger prime_assets": {"segments": [{"currencyAssets": [{"currency": "HKD", "cashBalance": 5800.29},
                                                                {"currency": "USD", "cashBalance": 0.0}]}]},
        "/sapi/v1/account/apiRestrictions": {"enableReading": True, "enableFixReadOnly": True, "enableWithdrawals": False,
                                             "ipRestrict": True},
        "/api/v3/account": {"balances": [{"asset": "BTC", "free": "0.10000000", "locked": "0.02000000"},
                                         {"asset": "TRY", "free": "400.0", "locked": "0"},
                                         {"asset": "LDUSDC", "free": "55.5", "locked": "0"}]},
        "/api/v3/ticker/price": [{"symbol": "BTCUSDT", "price": "50000.0"}, {"symbol": "USDTTRY", "price": "40.0"}],
        "/api/v5/account/config": {"code": "0", "data": [{"perm": "read_only"}]},
        "/api/v5/account/balance": {"code": "0", "data": [{"details": [
            {"ccy": "BTC", "eq": "0.25", "eqUsd": "12000.5", "spotUpl": "340.5"},
            {"ccy": "USDT", "eq": "1000", "eqUsd": "999.5", "spotUpl": ""}]}]},
        "/v2/prices/BTC-USD/spot": {"data": {"amount": "48909.34", "base": "BTC", "currency": "USD"}},
    }


def _hmac(secret: str, text: str):
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256)


def _tiger(body: dict, answers: dict):
    sign = base64.b64decode(body.pop("sign"))
    text = "&".join(f"{name}={body[name]}" for name in sorted(body))
    TIGER_KEY.public_key().verify(sign, text.encode(), padding.PKCS1v15(), hashes.SHA1())
    data = answers[f"tiger {body['method']}"]
    if body["method"] == "positions":
        data = {"items": data.get(json.loads(body["biz_content"])["sec_type"], [])}
    return {"code": 0, "data": data}


def _signed(request: httpx.Request) -> bool:
    """The check each exchange makes on what really arrives, so a parameter lost on the way is noticed."""
    path, headers = request.url.raw_path.decode(), request.headers
    if path.startswith("/api/v5/"):
        want = base64.b64encode(_hmac("okx-secret", f"{headers['OK-ACCESS-TIMESTAMP']}GET{path}").digest()).decode()
        return headers["OK-ACCESS-SIGN"] == want and headers["OK-ACCESS-PASSPHRASE"] == "okx-pass"
    if path.startswith(("/v2/", "/api/v3/ticker")):
        return True
    query, _, sign = path.partition("?")[2].rpartition("&signature=")
    return sign == _hmac("bin-secret", query).hexdigest() and headers["X-MBX-APIKEY"] == "bin-key"


@pytest.fixture
def world(monkeypatch):
    world = SimpleNamespace(saved=dict(SAVED), answers=_answers(), asked=[])

    def respond(method, url, headers=None, params=None, json=None, **_):
        request = httpx.Request(method, url, headers=headers, params=params)
        if request.url.host == "openapi.tigerfintech.com":
            world.asked.append(f"tiger {json['method']}")
            answer = _tiger(dict(json), world.answers)
        else:
            world.asked.append(f"{method} {request.url.path}")
            answer = world.answers[request.url.path] if _signed(request) else httpx.Response(
                400, json={"code": -1022, "msg": "Signature for this request is not valid."})
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: world.saved.get(name))
    return world


def run(*args):
    result = runner.invoke(app, ["portfolio", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = runner.invoke(app, ["portfolio", *args])
    assert result.exit_code != 0
    return str(result.exception) + result.output


def held(answer, asset, account=None):
    return next(row for row in answer["positions"] if row["asset"] == asset and account in (None, row["account"]))


def test_every_account_is_read_into_one_list_with_a_total_per_currency(world):
    answer = run("positions")
    assert {row["account"] for row in answer["positions"]} == {"tiger", "binance", "okx"}
    assert answer["totals"] == {"USD": 14291.42, "HKD": 5800.29, "USDT": 6010.0}


def test_nothing_but_the_listed_reads_is_ever_sent(world):
    for args in (["accounts"], ["positions"], ["positions", "--no-amounts"], ["watch", "BTC", "--below", "1"]):
        assert runner.invoke(app, ["portfolio", *args]).exit_code == 0
    assert set(world.asked) == READS


@pytest.mark.parametrize("name", ["place_order", "cancel_order", "transfer_fund", "preview_order"])
def test_a_tiger_call_that_is_not_a_read_is_refused_before_it_is_signed(world, name):
    with pytest.raises(module.ExperimentError, match="only reads"):
        module._tiger(name, account="1")
    assert world.asked == []


def test_a_fraction_of_a_share_is_not_reported_as_hundreds_of_shares(world):
    assert held(run("positions", "-a", "tiger"), "NVDA")["amount"] == "0.00773"


def test_options_are_listed_beside_stocks_under_their_full_name(world):
    assert held(run("positions", "-a", "tiger"), "AAPL  270115C00250000")["value"] == 1290.0


def test_play_money_in_a_paper_account_is_left_out(world):
    world.answers["tiger accounts"]["items"][0]["accountType"] = "PAPER"
    assert run("positions", "-a", "tiger")["positions"] == []


def test_coins_locked_in_an_order_still_count_as_held(world):
    bitcoin = held(run("positions"), "BTC", "binance")
    assert (bitcoin["amount"], bitcoin["value"]) == ("0.12", 6000.0)


def test_a_holding_without_a_price_is_shown_and_not_counted(world):
    answer = run("positions", "-a", "binance")
    assert held(answer, "LDUSDC")["value"] is None
    assert answer["totals"] == {"USDT": 6010.0}


def test_no_amounts_gives_shares_and_no_sum_of_money(world):
    answer = run("positions", "-a", "okx", "--no-amounts")
    assert [row["share_percent"] for row in answer["positions"]] == [92.31, 7.69]
    assert not {"amount", "value", "unrealized_gain"} & set(answer["positions"][0]) and "totals" not in answer


def test_a_key_that_can_trade_is_named_with_the_way_to_make_it_smaller(world):
    world.answers["/api/v5/account/config"]["data"][0]["perm"] = "read_only,withdraw,trade"
    world.answers["/sapi/v1/account/apiRestrictions"]["enableSpotAndMarginTrading"] = True
    tiger, binance, okx = run("accounts")["accounts"]
    assert okx["read_only_key"] is False and okx["key_can_also"] == ["withdraw", "trade"] and "only Read" in okx["warning"]
    assert binance["key_can_also"] == ["enableSpotAndMarginTrading"]
    assert tiger["read_only_key"] is None and "treat it as one that can trade" in tiger["warning"]


def test_a_read_only_key_gets_no_warning(world):
    _, binance, okx = run("accounts")["accounts"]
    assert binance == {"account": "binance", "connected": True, "read_only_key": True}
    assert "warning" not in okx


def test_an_account_that_is_not_connected_names_the_settings_to_save(world):
    world.saved.clear()
    assert "co env set OKX_PASSPHRASE" in run("accounts")["accounts"][2]["next"]
    assert "co portfolio accounts" in refused("positions")


def test_one_wrong_key_does_not_hide_the_state_of_the_other_accounts(world):
    world.saved["BINANCE_API_SECRET"] = "another-secret"
    tiger, binance, okx = run("accounts")["accounts"]
    assert (tiger["connected"], binance["connected"], okx["connected"]) == (True, False, True)
    assert "Signature for this request is not valid" in binance["error"]


def test_one_refused_account_stops_the_total_and_is_named(world):
    world.saved["BINANCE_API_SECRET"] = "another-secret"
    said = refused("positions")
    assert said.startswith("binance:") and "Signature for this request is not valid" in said and "--account" in said
    assert "another-secret" not in said


def test_a_refusal_inside_a_successful_answer_is_still_a_refusal(world):
    world.answers["/api/v5/account/balance"] = {"code": "50011", "msg": "Too Many Requests", "data": []}
    assert "Too Many Requests" in refused("positions", "-a", "okx")


def test_text_that_is_no_key_is_refused_before_tiger_is_asked(world):
    world.saved["TIGER_PRIVATE_KEY"] = "not a key"
    assert "private_key_pk1" in refused("positions", "-a", "tiger") and world.asked == []


def test_watch_speaks_on_stdout_only_when_the_price_has_crossed(world):
    met = runner.invoke(app, ["portfolio", "watch", "btc", "--below", "80000"])
    quiet = runner.invoke(app, ["portfolio", "watch", "btc", "--above", "80000"])
    assert met.stdout.startswith("BTC is 48,909.34 USD, below 80,000.00")
    assert quiet.exit_code == 0 and quiet.stdout == "" and "not above" in quiet.stderr


@pytest.mark.parametrize("limits", [[], ["--below", "1", "--above", "2"]])
def test_watch_needs_exactly_one_limit(world, limits):
    assert "--below 80000" in refused("watch", "BTC", *limits) and world.asked == []
