"""Send a UU Paotui (UU跑腿) courier in mainland China from one address to another (#4323).

The open platform calls and signature of UU's own client, uupt-mcp-server 0.2.7 on PyPI.
"""

import hashlib
import json
import re
import time
from typing import Optional

import typer

from .api import emit, group, key, mutation
from .rentahuman import Yes, _call, _id, _need

UUPT = "https://api-open.uupt.com/openapi/v3/order/"

uupt_app = group(
    "uupt",
    "UU Paotui (UU跑腿, mainland China): price an errand, send a courier from one address to another, and follow it.",
    "create an app at open.uupt.com, then co env set UUPT_APP_ID, UUPT_APP_SECRET and UUPT_OPEN_ID, each with "
    "--secret. An order is paid from the account's balance",
    'quote --from "金水区农业路1号" --to "二七区德化街100号" --city 郑州市',
)


def _uupt(call: str, body: dict, check: str = None) -> dict:
    text = json.dumps(body, ensure_ascii=False, indent=4)  # Signed as text, laid out as UU's own client does.
    now = int(time.time())
    sign = hashlib.md5(f"{text}{key('UUPT_APP_SECRET')}{now}".encode(), usedforsecurity=False).hexdigest().upper()
    return _call(UUPT + call, check, method="POST", headers={"X-App-Id": key("UUPT_APP_ID")},
                 body={"openId": key("UUPT_OPEN_ID"), "timestamp": now, "biz": text, "sign": sign})


def _inside(answer: dict, name: str, problem: str):
    """One field, at the top of UU's answer or inside its body."""
    inner = answer.get("body")
    value = answer.get(name) or (inner.get(name) if isinstance(inner, dict) else None)
    _need(value, f"{problem} UU said: {str(answer.get('msg') or answer.get('message') or 'nothing')[:200]}. "
                 "Next: co uupt --help")
    return value


def _quote(start: str, to: str, city: str) -> tuple:
    _need(start.strip() and to.strip(), "--from and --to need a full address each.")
    _need(city.endswith("市"), "--city needs its full Chinese name ending in 市, e.g. 郑州市.")
    answer = _uupt("orderPrice", {"fromAddress": start, "toAddress": to, "sendType": "SEND", "cityName": city,
                                  "specialChannel": 1})
    cents = str(_inside(answer, "needPayMoney", "No price came back."))
    _need(cents.isdigit(), "The price was not a whole number of 分. Next: price it in the UU跑腿 app")
    return int(cents) / 100, _inside(answer, "priceToken", "No price came back.")


From = typer.Option(..., "--from", help="Full address where the courier picks it up")
To = typer.Option(..., "--to", help="Full address where it goes")
City = typer.Option(..., "--city", help="City in Chinese, ending in 市")
Order = typer.Argument(..., help="orderCode, from order")


@uupt_app.command("quote", epilog='Example: co uupt quote --from "金水区农业路1号" --to "二七区德化街100号" --city 郑州市')
def quote(start: str = From, to: str = To, city: str = City):
    """Ask UU Paotui what a delivery between two addresses costs, in yuan. Read-only."""
    emit({"yuan": _quote(start, to, city)[0], "from": start, "to": to, "city": city})


@uupt_app.command("order", epilog='Example: co uupt order --from "金水区农业路1号" --to "二七区德化街100号" --city 郑州市 '
                  '--phone 13800138000')
def order(start: str = From, to: str = To, city: str = City,
          phone: str = typer.Option(..., help="Mobile number of the person who receives it"),
          most: Optional[float] = typer.Option(None, help="With --yes: order only if it costs no more yuan than this"),
          yes: bool = Yes):
    """Show price and addresses of a delivery; Charges the balance and Sends a courier with --yes and --most."""
    _need(re.fullmatch(r"1\d{10}", phone), "--phone must be a mainland mobile number, 11 digits.")
    _need(most or not yes, "--yes needs --most, the highest price in yuan. Next: run it without --yes to see the price")
    yuan, token = _quote(start, to, city)
    if not yes:
        return emit({"preview": "send a courier", "target": {"yuan": yuan, "from": start, "to": to, "phone": phone},
                     "note": "A real courier sets out at once and the balance is charged. UU's interface takes no note, "
                             "so whoever hands it over must know what goes. Cancelling later can cost a fee.",
                     "next": f"Repeat the same command with --most {yuan:.2f} --yes"})
    _need(yuan <= most, f"It costs {yuan:.2f} yuan now, over --most {most:.2f}. Nothing was ordered. Next: raise --most")
    answer = _uupt("addOrder", {"priceToken": token, "receiver_phone": phone, "pushType": "OPEN_ORDER",
                                "payType": "BALANCE_PAY", "specialChannel": 1, "specialType": "NOT_NEED_WARM"},
                   check="look in the UU跑腿 app")
    _inside(answer, "orderCode", "No order number came back. Look in the UU跑腿 app before ordering again.")
    emit(answer)


@uupt_app.command("track", epilog="Example: co uupt track ORDER_CODE")
def track(code: str = Order):
    """Read an order and where its courier is. Read-only."""
    emit({"order": _uupt("orderDetail", {"order_code": _id(code)}), "courier": _uupt("driverTrack", {"order_code": code})})


@uupt_app.command("cancel", epilog='Example: co uupt cancel ORDER_CODE --reason "Plans changed"')
def cancel_order(code: str = Order, reason: str = typer.Option(..., help="Why, for UU and the courier"), yes: bool = Yes):
    """Show an order; Stops it with --yes. deductFee in the answer is the fee kept, in 分 (100 分 are 1 yuan)."""
    if yes:
        return emit(_uupt("cancelOrder", {"order_code": _id(code), "reason": reason}, f"run co uupt track {code}"))
    mutation(False, "cancel this order", _uupt("orderDetail", {"order_code": _id(code)}),
             note="UU says only afterwards what fee it keeps. A courier may already be on the way.")
