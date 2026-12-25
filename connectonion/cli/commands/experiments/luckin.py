"""Luckin Coffee (#4239): find a store, choose a drink, order it for pickup, over Luckin's own MCP server.

The server is https://open.lkcoffee.com/mcp (streamable HTTP). A person signs in
there and copies a token; the person also pays, in WeChat, outside this command.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import httpx
import typer

from ..command_tips import selected_tip
from .api import ExperimentError, emit, group, key, mutation

SERVER = "https://gwmcp.lkcoffee.com/order/user/mcp"
CHINA = timezone(timedelta(hours=8))
SELECT = 3  # switchProduct's operation for "choose this option", from Luckin's tool docs
NEW_TOKEN = ("Sign in at https://open.lkcoffee.com/mcp and copy a new token; one lasts about a month. "
             "Next: co env set LUCKIN_TOKEN <token> --secret")

luckin_app = group(
    "luckin",
    "Luckin Coffee (瑞幸): find a store, choose a drink and order it for pickup.",
    "sign in at https://open.lkcoffee.com/mcp with your phone number, copy the token, and save it as LUCKIN_TOKEN "
    "with co env set --secret. Work in this order: stores, search, order, status. Luckin takes payment in WeChat, "
    "so a person scans the code that order prints",
    "stores 116.392435,39.982376",
)


class NoAnswer(ExperimentError):
    """The request left, and no usable answer came back: Luckin may or may not have acted on it."""


# -- Luckin's MCP server ----------------------------------------------------------

class Luckin:
    """One MCP session. Every call is sent once: a repeated createOrder would be a second order."""

    def __init__(self):
        self.token = key("LUCKIN_TOKEN")
        self.http = httpx.Client(timeout=30, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/json, text/event-stream"})
        self.sent = 0

    def __enter__(self):
        from .... import __version__

        try:
            # No optional capabilities: Luckin's server refuses a handshake with fields it does not know.
            self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                     "clientInfo": {"name": "co", "version": __version__}})
            self._rpc("notifications/initialized", notify=True)
        except BaseException:
            self.http.close()
            raise
        return self

    def __exit__(self, *_):
        self.http.close()

    def _clean(self, text) -> str:
        """Luckin's own words on one line, without the token."""
        return " ".join(str(text).split())[:300].replace(self.token, "[redacted]")

    def _rpc(self, method: str, params: dict = None, notify: bool = False):
        message = {"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}
        if not notify:
            self.sent += 1
            message["id"] = self.sent
        with self.http.stream("POST", SERVER, json=message) as response:
            if response.status_code in (401, 403):
                raise ExperimentError(f"Luckin refused the token. {NEW_TOKEN}", status=response.status_code)
            if not response.is_success:
                kind = NoAnswer if response.status_code >= 500 else ExperimentError
                raise kind(f"Luckin's server answered HTTP {response.status_code}. Wait a minute, then run it again. "
                           "Next: co luckin --help", status=response.status_code)
            if session := response.headers.get("mcp-session-id"):
                self.http.headers["Mcp-Session-Id"] = session
            if notify:
                return None
            for answer in _answers(response):
                if answer.get("id") != message["id"]:
                    continue
                if "error" in answer:
                    raise ExperimentError(f"Luckin refused the request: {self._clean(answer['error'].get('message'))}. "
                                          "Next: co luckin --help")
                return answer["result"]
        raise NoAnswer("Luckin's server closed the connection without an answer. Next: co luckin --help")

    def call(self, tool: str, **arguments):
        """One tool's data. Luckin wraps it twice: MCP text, then {code, msg, data, success}."""
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        text = next((part["text"] for part in result.get("content") or [] if part.get("type") == "text"), "")
        try:
            answer = json.loads(text)
        except ValueError:
            answer = {"msg": text}
        if result.get("isError") or not isinstance(answer, dict) or not answer.get("success"):
            said = answer.get("msg") if isinstance(answer, dict) else answer
            expired = isinstance(answer, dict) and str(answer.get("code")) in ("401", "403")
            raise ExperimentError(f"Luckin said: {self._clean(said or 'no reason given')}. "
                                  + (NEW_TOKEN if expired else "Next: co luckin --help"))
        return answer.get("data")


def _answers(response):
    """The JSON-RPC messages in a reply, which is plain JSON or a stream of server-sent events."""
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        event = []
        for line in response.iter_lines():
            if line.startswith("data:"):
                event.append(line[5:])
            elif not line and event:
                yield _json("\n".join(event))
                event = []
        if event:
            yield _json("\n".join(event))
    else:
        yield _json(response.read())


def _json(text):
    try:
        return json.loads(text)
    except ValueError:
        raise NoAnswer("Luckin's server answered with something other than JSON. Next: co luckin --help") from None


# -- Stores and drinks ------------------------------------------------------------

def _place(value: str) -> dict:
    """Longitude and latitude in either order: in China one is above 73 and the other below 54."""
    try:
        low, high = sorted(float(part) for part in value.replace("，", ",").split(","))
    except ValueError:
        low, high = 0, 0
    if not (3 <= low <= 54 and 73 <= high <= 136):
        raise ExperimentError(f"{value} is not a place in China. Give longitude,latitude, such as "
                              "116.392435,39.982376. Next: co luckin stores --help")
    return {"longitude": high, "latitude": low}


@luckin_app.command("stores", epilog="Example: co luckin stores 116.392435,39.982376  |  "
                                     "co luckin stores 116.392435,39.982376 --name 环宇荟")
def luckin_stores(
    near: str = typer.Argument(..., help="longitude,latitude to search around, as Amap (高德) shows them"),
    name: Optional[str] = typer.Option(None, help="Only stores whose name matches"),
):
    """List stores near a place: ID (deptId), address, opening hours, distance in km. Read-only."""
    place = _place(near)
    with Luckin() as luckin:
        emit(luckin.call("queryShopList", **place, **({"deptName": name} if name else {})))


@luckin_app.command("search", epilog="Example: co luckin search 245062453 生椰拿铁")
def luckin_search(
    store: int = typer.Argument(..., help="Store ID: deptId from stores, not the No. on its door"),
    words: str = typer.Argument(..., help="What to drink, in Chinese; one drink at a time works best"),
):
    """Search the drinks one store sells: ID (productId), price, your price after coupons, options. Read-only."""
    with Luckin() as luckin:
        emit(luckin.call("searchProductForMcp", deptId=store, query=words))


@luckin_app.command("product", epilog="Example: co luckin product 245062453 17443")
def luckin_product(
    store: int = typer.Argument(..., help="Store ID: deptId from stores"),
    product: int = typer.Argument(..., help="Drink ID: productId from search"),
):
    """Read one drink's price and the sizes, temperatures and sugar levels to choose from. Read-only."""
    with Luckin() as luckin:
        emit(luckin.call("queryProductDetailInfo", deptId=store, productId=product))


# -- Ordering ---------------------------------------------------------------------

def _find_option(drink: dict, wanted: str) -> tuple:
    """(group, value) for 超大杯, or for 杯型=超大杯 where two groups use the same word."""
    groups = drink.get("productAttrs") or []
    in_group, _, name = wanted.rpartition("=")
    found = [(one, value) for one in groups for value in one.get("productSubAttrs") or []
             if value["attributeName"] == name and in_group in ("", one["attributeName"])]
    if len(found) == 1:
        return found[0]
    choices = "; ".join(f"{one['attributeName']}: " + ", ".join(
        value["attributeName"] for value in one.get("productSubAttrs") or []) for one in groups)
    problem = f"{wanted} is in more than one group; write it as group={name}" if found else \
        f"{drink.get('productName')} has no option {wanted}"
    raise ExperimentError(f"{problem}. Options are {choices or 'none'}. Next: co luckin order --help")


def _choose(luckin: Luckin, store: int, product: int, options: list, amount: int) -> dict:
    """The drink with the options applied. Each switch answers with a new SKU, which the next one starts from."""
    drink = luckin.call("queryProductDetailInfo", deptId=store, productId=product)
    for wanted in options:
        option_group, value = _find_option(drink, wanted)
        if value.get("selected"):
            continue
        drink = luckin.call(
            "switchProduct", deptId=store, productId=product, skuCode=drink["skuCode"], amount=amount,
            attrOperationParam={"attributeId": option_group["attributeId"],
                                "subAttr": {"attributeId": value["attributeId"], "operation": SELECT}})
    for wanted in options:  # in case a later choice undid an earlier one
        if _find_option(drink, wanted)[1].get("selected") is False:
            raise ExperimentError(f"Luckin does not make this drink with {' + '.join(options)}: {wanted} was not kept. "
                                  f"Next: co luckin product {store} {product}")
    return drink


def _summary(order: dict) -> dict:
    """What a person checks before ordering, from Luckin's previewOrder. Money is in yuan."""
    store = order["shopInfo"]
    return {
        "store": {"id": store["deptId"], "name": store["deptName"], "address": store["address"],
                  "hours": f"{store.get('workTimeStart')}-{store.get('workTimeEnd')}"},
        "drinks": [{"name": one["name"], "options": one.get("additionDesc"), "amount": one["amount"]}
                   for one in order.get("productInfoList") or []],
        "list_price": order.get("totalInitialPrice"),
        "discount": order.get("privilegeMoney"),
        "coupons_used": len(order.get("couponCodeList") or []),
        "price": order["discountPrice"],
        "ready_at": datetime.fromtimestamp(order["aboutTime"] / 1000, CHINA).isoformat()
        if order.get("aboutTime") else None,
    }


@luckin_app.command("order", epilog="Example: co luckin order 245062453 17443 --option 热  |  "
                                    "co luckin order 245062453 17443 --option 热 --option 超大杯 --yes")
def luckin_order(
    store: int = typer.Argument(..., help="Store ID: deptId from stores"),
    product: int = typer.Argument(..., help="Drink ID: productId from search"),
    option: Optional[list[str]] = typer.Option(None, help="An option from product, such as 热 or 超大杯; repeat for more"),
    amount: int = typer.Option(1, "--amount", "-n", min=1, max=20, help="How many of this drink"),
    remark: Optional[str] = typer.Option(None, help="A note for the store"),
    qr: Optional[Path] = typer.Option(None, dir_okay=False, help="Also save the payment code as this PNG file"),
    yes: bool = typer.Option(False, help="Place the order; otherwise preview"),
):
    """Creates a pickup order only with --yes, then prints the WeChat payment code; otherwise previews the store, drink and final price."""
    if qr and not qr.expanduser().parent.is_dir():
        raise ExperimentError(f"--qr: there is no folder {qr.expanduser().parent}. Next: co luckin order --help")
    with Luckin() as luckin:
        drink = _choose(luckin, store, product, option or [], amount)
        items = [{"amount": amount, "productId": product, "skuCode": drink["skuCode"]}]
        order = luckin.call("previewOrder", deptId=store, productList=items)
        if not mutation(
                yes, "Order from Luckin Coffee for pickup", {**_summary(order), **({"remark": remark} if remark else {})},
                note="Nothing is ordered yet. After --yes a person pays by scanning a code in WeChat. If coupons bring "
                     "the price to 0, Luckin may start making the drink without that step. Undo with co luckin cancel."):
            return
        shop = order["shopInfo"]
        body = {"deptId": store, "productList": items, "longitude": shop["longitude"], "latitude": shop["latitude"],
                "couponCodeList": order.get("couponCodeList") or [], **({"remark": remark} if remark else {})}
        try:
            placed = luckin.call("createOrder", **body)
        except (httpx.TransportError, NoAnswer):
            raise ExperimentError("Luckin did not answer the order, so it may exist or not. Look at the orders in "
                                  "the Luckin app before ordering again. Next: co luckin order --help") from None
    order_id = placed.get("orderIdStr") or str(placed["orderId"])
    emit({"order_id": order_id, "price": placed.get("discountPrice"), "needs_payment": placed.get("needPay"),
          "wechat_pay_code": placed.get("payOrderUrl"), "pay_page": placed.get("payOrderQrCodeUrl")})
    if placed.get("needPay") and placed.get("payOrderUrl"):
        _show_code(placed["payOrderUrl"], qr)
    typer.echo(selected_tip(f"Next: co luckin status {order_id}"), err=True)


def _show_code(link: str, qr: Optional[Path]) -> None:
    """The payment code for a phone's camera. The link only works as a QR code, so printing it is not enough."""
    from ....terminal_qr import terminal_qr

    typer.echo(terminal_qr(link, border=2) + "Scan this with WeChat to pay.", err=True)
    if qr:
        import qrcode

        qrcode.make(link).save(qr.expanduser())
        typer.echo(f"Saved the payment code to {qr}", err=True)


@luckin_app.command("status", epilog="Example: co luckin status 7639308439653908490")
def luckin_status(order: str = typer.Argument(..., help="Order ID that order printed")):
    """Read one order: orderStatusName, and the pickup code in takeMealCodeInfo.code once it is paid. Read-only."""
    with Luckin() as luckin:
        emit(luckin.call("queryOrderDetailInfo", orderId=order))


@luckin_app.command("cancel", epilog="Example: co luckin cancel 7639308439653908490 --yes")
def luckin_cancel(
    order: str = typer.Argument(..., help="Order ID that order printed"),
    yes: bool = typer.Option(False, help="Cancel the order; otherwise preview"),
):
    """Changes one order to cancelled only with --yes. Luckin decides whether a paid order can still be cancelled."""
    if not mutation(yes, "Cancel Luckin order", {}, {"order": order}):
        return
    with Luckin() as luckin:
        if not luckin.call("cancelOrder", orderId=order):
            raise ExperimentError(f"Luckin did not cancel order {order}. Next: co luckin status {order}")
    emit({"cancelled": order})
