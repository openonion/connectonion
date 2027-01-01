"""Stocks and crypto in one place, read only (#4350): Tiger Brokers, Binance and OKX.

There is no code here for an order, a transfer or a withdrawal. The exchanges are asked with GET alone (_get). Tiger takes
every call as a POST to one address and tells them apart by name, so _tiger sends only the names in TIGER_READS.
"""

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional
from urllib.parse import urlencode

import typer

from .api import ExperimentError, emit, group, key, request

portfolio_app = group(
    "portfolio",
    "Portfolio: your stocks and crypto at Tiger Brokers, Binance and OKX in one list.",
    "make a READ-ONLY key at each one (Binance: leave only Enable Reading on; OKX: choose only Read) and save it "
    "with co env set --secret. co portfolio accounts names the settings, then says whether a key can do more than read",
    "positions",
    writes="Read-only: it has no command that trades, transfers or withdraws.",
)

TIGER, BINANCE = "https://openapi.tigerfintech.com/gateway", "https://api.binance.com"
SPOT = "https://api.coinbase.com/v2/prices"  # one coin's price in dollars, public, no key
OKX_SITES = {"global": "https://openapi.okx.com", "us": "https://us.okx.com", "eea": "https://eea.okx.com"}
TIGER_READS = ("accounts", "positions", "prime_assets")
SETTINGS = {
    "tiger": ("TIGER_ID", "TIGER_PRIVATE_KEY"),
    "binance": ("BINANCE_API_KEY", "BINANCE_API_SECRET"),
    "okx": ("OKX_API_KEY", "OKX_API_SECRET", "OKX_PASSPHRASE"),
}
ONLY = typer.Option(None, "--account", "-a", help="Only this account: tiger, binance or okx. Repeatable")


def _tiger_key():
    """The private key as Tiger hands it out: bare base64 on one line, or the same key as a PEM file."""
    from cryptography.hazmat.primitives import serialization

    text = key("TIGER_PRIVATE_KEY").replace("\\n", "\n")
    lines = [line.strip() for line in text.splitlines() if not line.startswith("-----")]
    try:
        return serialization.load_der_private_key(base64.b64decode("".join(lines), validate=True), password=None)
    except (ValueError, TypeError):
        raise ExperimentError("TIGER_PRIVATE_KEY is not a private key. Next: copy private_key_pk1 from Tiger's "
                              "tiger_openapi_config.properties, then co env set TIGER_PRIVATE_KEY <key> --secret") from None


def _get(url: str, headers: dict = None, params: dict = None):
    return request(url, headers=headers, params=params)


def _tiger(name: str, **content):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    if name not in TIGER_READS:
        raise ExperimentError(f"This command does not send {name} to Tiger. It only reads: {', '.join(TIGER_READS)}.")
    body = {"tiger_id": key("TIGER_ID"), "method": name, "charset": "UTF-8", "sign_type": "RSA", "version": "2.0",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "biz_content": json.dumps(content, sort_keys=True, separators=(",", ":"))}
    text = "&".join(f"{field}={body[field]}" for field in sorted(body))
    sign = _tiger_key().sign(text.encode(), padding.PKCS1v15(), hashes.SHA1())
    answer = request(TIGER, method="POST", body={**body, "sign": base64.b64encode(sign).decode()})
    if answer.get("code") != 0:
        raise ExperimentError(f"Tiger refused {name}: {answer.get('message')} (code {answer.get('code')}).")
    data = answer.get("data") or {}
    return json.loads(data) if isinstance(data, str) else data


def _binance(path: str, **params):
    params = {**params, "recvWindow": 10000, "timestamp": int(time.time() * 1000)}
    sign = hmac.new(key("BINANCE_API_SECRET").encode(), urlencode(params).encode(), hashlib.sha256).hexdigest()
    return _get(BINANCE + path, {"X-MBX-APIKEY": key("BINANCE_API_KEY")}, {**params, "signature": sign})


def _okx(path: str):
    from ....environment import setting

    site = setting("OKX_SITE") or "global"
    if site not in OKX_SITES:
        raise ExperimentError(f"OKX_SITE is {site}. Next: co env set OKX_SITE global, us or eea, where the account was opened")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    sign = hmac.new(key("OKX_API_SECRET").encode(), f"{now}GET{path}".encode(), hashlib.sha256).digest()
    answer = _get(OKX_SITES[site] + path, {
        "OK-ACCESS-KEY": key("OKX_API_KEY"), "OK-ACCESS-SIGN": base64.b64encode(sign).decode(),
        "OK-ACCESS-TIMESTAMP": now, "OK-ACCESS-PASSPHRASE": key("OKX_PASSPHRASE")})
    if answer.get("code") != "0" or not answer.get("data"):
        raise ExperimentError(f"OKX refused: {answer.get('msg') or 'an empty answer'} (code {answer.get('code')}).")
    return answer["data"][0]


def _rights(account: str) -> Optional[list]:
    """What this key may do besides reading, in the provider's own words; None when the provider does not say."""
    if account == "binance":
        rights = _binance("/sapi/v1/account/apiRestrictions")
        return [name for name, on in rights.items() if on is True and name.startswith(("enable", "permits"))
                and name not in ("enableReading", "enableFixReadOnly")]
    if account == "okx":
        return [right for right in _okx("/api/v5/account/config")["perm"].split(",") if right != "read_only"]
    _tiger("accounts")
    return None


def _row(asset: str, amount, value, currency: str, gain=None) -> dict:
    number = lambda given: None if given in (None, "") else round(float(given), 2)  # noqa: E731
    return {"asset": asset, "amount": format(Decimal(str(amount)).normalize(), "f"), "value": number(value),
            "currency": currency, "unrealized_gain": number(gain)}


def _tiger_rows() -> list:
    rows = []
    for one in _tiger("accounts").get("items", []):
        if one.get("accountType") == "PAPER":  # play money
            continue
        for kind in ("STK", "OPT", "FUND", "WAR", "IOPT"):  # asked without a kind, Tiger lists stocks only
            held = _tiger("positions", account=one["account"], sec_type=kind).get("items", [])
            # positionQty, because "position" is 773 for 0.00773 shares and needs a scale from another field
            rows += [_row(item.get("identifier") or item["symbol"], item["positionQty"], item.get("marketValue"),
                          item["currency"], item.get("unrealizedPnl")) for item in held]
        if one.get("accountType") != "GLOBAL":  # Tiger has no cash call for its older Global accounts
            for part in _tiger("prime_assets", account=one["account"]).get("segments", []):
                rows += [_row(f"{cash['currency']} cash", cash["cashBalance"], cash["cashBalance"], cash["currency"])
                         for cash in part.get("currencyAssets", []) if cash.get("cashBalance")]
    return rows


def _binance_rows() -> list:
    held = _binance("/api/v3/account", omitZeroBalances="true")["balances"]
    price = {one["symbol"]: float(one["price"]) for one in _get(f"{BINANCE}/api/v3/ticker/price")} if held else {}
    rows = []
    for one in held:
        asset, amount = one["asset"], Decimal(one["free"]) + Decimal(one["locked"])
        back = price.get(f"USDT{asset}")
        worth = 1 if asset == "USDT" else price.get(f"{asset}USDT") or (1 / back if back else None)
        rows.append(_row(asset, amount, None if worth is None else float(amount) * worth, "USDT"))
    return rows


def _okx_rows() -> list:
    return [_row(one["ccy"], one["eq"], one.get("eqUsd"), "USD", one.get("spotUpl"))
            for one in _okx("/api/v5/account/balance")["details"]]


ROWS = {"tiger": _tiger_rows, "binance": _binance_rows, "okx": _okx_rows}
SMALLER = {
    "tiger": "Tiger does not say what a key may do, so treat it as one that can trade. This command cannot, but a program "
             "that reads the key could.",
    "binance": "Next: in Binance's API Management, leave only Enable Reading on for this key.",
    "okx": "Next: make a new OKX key with only Read, save it, and delete this one.",
}


def _saved(name: str) -> bool:
    from ....environment import setting

    return all(setting(one) for one in SETTINGS[name])


def _chosen(only: Optional[List[str]]) -> list:
    """The accounts to ask: the ones named, or every one whose key is saved."""
    from ....environment import load_environment

    load_environment()
    wrong = [name for name in only or [] if name not in SETTINGS]
    if wrong:
        raise ExperimentError(f"{wrong[0]} is not one of {', '.join(SETTINGS)}. Next: co portfolio accounts")
    chosen = list(dict.fromkeys(only or [name for name in SETTINGS if _saved(name)]))
    if not chosen:
        raise ExperimentError("No account is connected. Next: co portfolio accounts, which names the settings to save")
    return chosen


def _holdings(name: str) -> list:
    """One account's rows. A refusal names the account and stops, because a total without it would be wrong."""
    try:
        return [{"account": name, **row} for row in ROWS[name]()]
    except ExperimentError as error:
        raise ExperimentError(f"{name}: {error}\nTo go on without it, name the others with --account.",
                              status=error.status) from None


@portfolio_app.command("accounts", epilog="Example: co portfolio accounts")
def accounts():
    """Show each account, whether its key works, and a warning when that key can do more than read. Read-only."""
    from ....environment import load_environment

    load_environment()
    answer = []
    for name, settings in SETTINGS.items():
        if not _saved(name):
            answer.append({"account": name, "connected": False,
                           "next": "; ".join(f"co env set {one} <value> --secret" for one in settings)})
            continue
        try:
            more = _rights(name)
        except ExperimentError as error:  # one wrong key must not hide the state of the others
            answer.append({"account": name, "connected": False, "error": str(error).splitlines()[0]})
            continue
        answer.append({"account": name, "connected": True, "read_only_key": None if more is None else not more,
                       **({"key_can_also": more} if more else {}), **({} if more == [] else {"warning": SMALLER[name]})})
    emit({"accounts": answer})


@portfolio_app.command("positions", epilog="Example: co portfolio positions  |  co portfolio positions --account okx --no-amounts")
def positions(
    only: Optional[List[str]] = ONLY,
    no_amounts: bool = typer.Option(False, "--no-amounts", help="Give each holding's share in percent, and no amount of money"),
):
    """List what you hold in every connected account, its value and unrealized gain, with one total per currency. Read-only."""
    held = [row for name in _chosen(only) for row in _holdings(name)]
    held.sort(key=lambda row: -abs(row["value"] or 0))
    totals = {}
    for row in held:
        totals[row["currency"]] = round(totals.get(row["currency"], 0) + (row["value"] or 0), 2)
    if no_amounts:
        whole = {money: sum(abs(row["value"] or 0) for row in held if row["currency"] == money) for money in totals}
        held = [{"account": row["account"], "asset": row["asset"], "currency": row["currency"], "share_percent":
                 None if row["value"] is None else round(100 * row["value"] / (whole[row["currency"]] or 1), 2)} for row in held]
    emit({"positions": held, **({} if no_amounts else {"totals": totals}),
          "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "note": "Totals are per currency and nothing is converted. value null: no price, so it is in no total. "
                  "Not read: Binance outside the spot wallet, the OKX funding account, Tiger futures."})


@portfolio_app.command("watch", epilog="Example: co portfolio watch BTC --below 80000")
def watch(
    coin: str = typer.Argument(..., help="A coin's symbol, such as BTC or ETH"),
    below: Optional[float] = typer.Option(None, min=0, help="Print a line when the price is under this many US dollars"),
    above: Optional[float] = typer.Option(None, min=0, help="Print a line when the price is over this many US dollars"),
):
    """Check a coin's price once, and print one line on stdout only when it has crossed the limit. Repeat it with co schedule. Read-only."""
    if (below is None) == (above is None) or not coin.isalnum():
        raise ExperimentError("Give a coin and one of --below or --above. Next: co portfolio watch BTC --below 80000")
    price = float(_get(f"{SPOT}/{coin.upper()}-USD/spot")["data"]["amount"])
    limit, word = (below, "below") if above is None else (above, "above")
    met = price < limit if above is None else price > limit
    typer.echo(f"{coin.upper()} is {price:,.2f} USD, {'' if met else 'not '}{word} {limit:,.2f} (Coinbase spot price)", err=not met)
