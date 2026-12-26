"""Didi (滴滴出行, #4238): price a ride in mainland China, call it, follow the driver, cancel, over Didi's own MCP server.

The server is https://mcp.didichuxing.com/mcp-servers (streamable HTTP, tools at https://mcp.didichuxing.com/api).
Didi takes the key in the address, so no address, and no exception that could hold one, is ever printed.
"""

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import typer

from ..command_tips import selected_tip
from .api import ExperimentError, _save_token_cache, emit, group, key, mutation
from .china_maps import coordinates

SERVER = "https://mcp.didichuxing.com/mcp-servers"
CHINA = timezone(timedelta(hours=8))
KEPT = 20                   # estimates remembered on this computer, so order can show what it is about to call
ON_THE_WAY = ("1", "2", "4")  # accepted, arrived, on the trip: the states that have a driver to locate
NEW_KEY = ("Get one at https://mcp.didichuxing.com/claw by scanning the code with the Didi app. "
           "Next: co env set DIDI_MCP_KEY <key> --secret")
PAYMENT = ("Didi only takes orders from an account with password-free payment (免密支付) switched on for its MCP "
           "service. Switch it on at https://mcp.didichuxing.com and wait for Didi's review")

# https://mcp.didichuxing.com/api: what each code means, and what to run next.
REFUSED = {
    "-32001": "too many requests. Wait a minute, then run it again. Next: co didi --help",
    "-32002": f"the key is wrong or expired. {NEW_KEY}",
    "-32011": "it knows no such order. Next: co didi status   (lists the unfinished ones)",
    "-32021": "the estimate has expired. Next: co didi price <from> <to> --city <city>",
    "-32030": "it cannot call this kind of car here. Next: co didi price <from> <to> --city <city>",
    "-32031": "an order is still unpaid. Pay it in the Didi app first. Next: co didi status",
    "-32040": "the order was already cancelled. Next: co didi status",
    "-32041": "the order can no longer be cancelled. Next: co didi status",
    "-32050": "it had an error of its own, so look before you repeat a write. Next: co didi status",
    "-32060": "the payment failed. Change the payment method in the Didi app. Next: co didi status",
}

didi_app = group(
    "didi",
    "Didi (滴滴出行): price a ride in mainland China, call it, follow the driver, cancel.",
    "get a key at https://mcp.didichuxing.com/claw by scanning the code with the Didi app, and save it as DIDI_MCP_KEY "
    "with co env set --secret. Work in this order: price, order, status. order --yes sends a real driver, and Didi "
    "charges the key's own account through password-free payment (免密支付), which that account has to switch on first",
    'price 北京南站 首都机场T3航站楼 --city 北京',
)


class NoAnswer(ExperimentError):
    """The request left, and no usable answer came back: Didi may or may not have acted on it."""


class PlainText(ExperimentError):
    """Didi answered in plain text, which its guide explains for one case only: an order without PAYMENT."""


# -- Didi's MCP server ------------------------------------------------------------

class Didi:
    """One MCP session. Every call is sent once: a repeated taxi_create_order would be a second car."""

    def __init__(self):
        self.key = key("DIDI_MCP_KEY").strip()
        self.http = httpx.Client(timeout=30, params={"key": self.key},
                                 headers={"Accept": "application/json, text/event-stream"})
        self.sent = 0

    def __enter__(self):
        from .... import __version__

        try:
            self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "co", "version": __version__}})
            self._rpc("notifications/initialized", notify=True)
        except BaseException:
            self.http.close()
            raise
        return self

    def __exit__(self, *_):
        self.http.close()

    def _clean(self, text) -> str:
        """Didi's own words on one line, without the key."""
        return " ".join(str(text).replace(self.key, "[redacted]").split())[:300]

    def _refuse(self, code, said):
        code = str(code or "")
        if code in REFUSED:
            raise ExperimentError(f"Didi refused ({code}): {REFUSED[code]}")
        raise ExperimentError(f"Didi said: {self._clean(said or 'no reason given')}. Next: co didi --help")

    def _rpc(self, method: str, params: dict = None, notify: bool = False):
        message = {"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}
        if not notify:
            self.sent += 1
            message["id"] = self.sent
        with self.http.stream("POST", SERVER, json=message) as response:
            if response.status_code in (401, 403):
                raise ExperimentError(f"Didi refused the key. {NEW_KEY}", status=response.status_code)
            if not response.is_success:
                kind = NoAnswer if response.status_code >= 500 else ExperimentError
                raise kind(f"Didi's server answered HTTP {response.status_code}. Wait a minute, then run it again. "
                           "Next: co didi --help", status=response.status_code)
            if session := response.headers.get("mcp-session-id"):
                self.http.headers["Mcp-Session-Id"] = session
            if notify:
                return None
            if response.headers.get("content-type", "").startswith("text/plain"):
                raise PlainText(f"Didi said: {self._clean(response.read().decode('utf-8', 'replace') or 'nothing')}. "
                                "Next: co didi --help")
            for answer in _answers(response):
                if answer.get("id") != message["id"]:
                    continue
                if error := answer.get("error"):
                    self._refuse(error.get("code"), error.get("message"))
                return answer["result"]
        raise NoAnswer("Didi's server closed the connection without an answer. Next: co didi --help")

    def call(self, tool: str, arguments: dict, unsure: str = None):
        """One tool's data. unsure is what to say when a write got no answer, so nobody sends it twice."""
        try:
            result = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        except (httpx.TransportError, NoAnswer):
            if not unsure:
                raise
            raise ExperimentError(unsure) from None
        text = "\n".join(part["text"] for part in result.get("content") or [] if part.get("type") == "text")
        if result.get("isError"):
            code = re.search(r"-32\d{3}", text)
            self._refuse(code and code.group(), text)
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        try:
            return json.loads(text)
        except ValueError:
            return {"text": self._clean(text)}


def _answers(response):
    """The JSON-RPC messages in a reply, which is plain JSON or a stream of server-sent events."""
    if not response.headers.get("content-type", "").startswith("text/event-stream"):
        yield _json(response.read())
        return
    event = []
    for line in response.iter_lines():
        if line.startswith("data:"):
            event.append(line[5:])
        elif not line and event:
            yield _json("\n".join(event))
            event = []
    if event:
        yield _json("\n".join(event))


def _json(text):
    try:
        return json.loads(text)
    except ValueError:
        raise NoAnswer("Didi's server answered with something other than JSON. Next: co didi --help") from None


# -- Places and prices ------------------------------------------------------------

def _city(name: Optional[str], place: str) -> str:
    """Didi wants 北京市 and refuses 北京."""
    if not name or not re.search(r"[\u4e00-\u9fff]", name):
        raise ExperimentError(f"To find {place}, name its city in Chinese. Next: repeat with --city 北京")
    return name if name.endswith(("市", "自治州", "盟", "地区", "县", "林区", "行政区")) else name + "市"


def _find(didi: Didi, place: str, city: Optional[str]) -> tuple:
    """(the place, other places it could have meant). 望京SOHO@39.99,116.48 is used as it stands."""
    name, _, point = place.rpartition("@")
    if spot := coordinates(point):
        return {"name": name.strip() or point.strip(), **spot}, []
    found = didi.call("maps_textsearch", {"keywords": place, "city": _city(city, place)})
    if not isinstance(found, list):
        raise ExperimentError(f"Didi's place search said: {didi._clean(found)}. Next: give the place as "
                              "name@latitude,longitude (co amap place finds those)")
    places = [{"name": one.get("display_name"), "address": one.get("address_all") or one.get("address"),
               "lat": one["location"]["lat"], "lng": one["location"]["lng"]} for one in found if one.get("location")]
    if not places:
        raise ExperimentError(f"Didi found no place called {place} in {city}. Next: use its Chinese name, or give it as "
                              "name@latitude,longitude (co amap place finds those)")
    return places[0], places[1:5]


def _estimates() -> tuple:
    from ....environment import global_config_dir

    path = global_config_dir() / "didi-estimates.json"
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return path, {}


def _estimate(number: str) -> dict:
    saved = _estimates()[1].get(number)
    if not saved:
        raise ExperimentError(f"No estimate {number} was made on this computer. "
                              "Next: co didi price <from> <to> --city <city>")
    return saved


@didi_app.command("price", epilog="Example: co didi price 北京南站 首都机场T3航站楼 --city 北京  |  "
                                  "co didi price 望京SOHO@39.9959,116.4811 上海虹桥站 --to-city 上海")
def didi_price(
    origin: str = typer.Argument(..., help="Pickup: a place name in Chinese, or name@latitude,longitude"),
    destination: str = typer.Argument(..., help="Where to: a place name in Chinese, or name@latitude,longitude"),
    city: Optional[str] = typer.Option(None, help="City of the pickup, in Chinese; needed to look up a name"),
    to_city: Optional[str] = typer.Option(None, help="City of the destination, when it is another one"),
):
    """Price a ride now: every kind of car with its estimated price in yuan. Calls nobody. Read-only.

    "from" and "to" show which places the names were taken to mean. "other_places" are the runners-up:
    to use one, give it as name@latitude,longitude.
    """
    with Didi() as didi:
        start, other_starts = _find(didi, origin, city)
        end, other_ends = _find(didi, destination, to_city or city)
        answer = didi.call("taxi_estimate", {
            f"{side}_{part}": str(spot[part]) for side, spot in (("from", start), ("to", end)) for part in ("lat", "lng", "name")})
        number, cars = answer.get("traceId"), answer.get("items")
        if not number or not cars:
            raise ExperimentError(f"Didi gave no price for this trip: {didi._clean(answer.get('text') or 'no cars')}. "
                                  "Next: co didi price --help")
    ride = {"from": start, "to": end, "cars": cars}
    path, saved = _estimates()
    saved[number] = {**ride, "priced_at": datetime.now(CHINA).isoformat(timespec="seconds")}
    _save_token_cache(path, dict(list(saved.items())[-KEPT:]))  # 0600: it says where the user goes
    emit({"estimate_id": number, **ride, "other_places": {"from": other_starts, "to": other_ends}})


# -- Calling a car ----------------------------------------------------------------

def _pick(cars: list, wanted: list) -> list:
    """The cars named by productCategory or productName. With one car on offer, no name is needed."""
    if not wanted and len(cars) == 1:
        return cars
    picked = [car for car in cars if {str(car["productCategory"]), car.get("productName")} & set(wanted)]
    unknown = [name for name in wanted if not any(name in (str(car["productCategory"]), car.get("productName")) for car in cars)]
    if picked and not unknown:
        return picked
    offered = ", ".join(f"{car.get('productName')} ({car['productCategory']}) {car.get('priceText')}" for car in cars)
    raise ExperimentError((f"{unknown[0]} is not in this estimate" if unknown else "Say which car with --car")
                          + f". It offers {offered}. Next: co didi order --help")


@didi_app.command("order", epilog="Example: co didi order <estimate-id> --car 快车  |  "
                                  "co didi order <estimate-id> --car 快车 --car 特惠快车 --yes")
def didi_order(
    estimate: str = typer.Argument(..., help="estimate_id from price"),
    car: Optional[list[str]] = typer.Option(None, help="productName or productCategory from price, such as 快车 or 1; "
                                                       "repeat to take whichever comes first"),
    phone: Optional[str] = typer.Option(None, help="Phone number of the person calling, if not the account's own"),
    yes: bool = typer.Option(False, help="Call the car, once the user has said yes to this car and price, as Didi's rules "
                             "ask; otherwise preview"),
):
    """Sends a real driver to the pickup only with --yes; otherwise previews the trip, the car and its estimated price."""
    ride = _estimate(estimate)
    cars = _pick(ride["cars"], car or [])
    body = {"from": ride["from"], "to": ride["to"], "cars": cars, "priced_at": ride["priced_at"],
            **({"phone": phone} if phone else {})}
    if not mutation(yes, "Call a Didi", body, {"estimate": estimate},
                    note="Nobody is called yet. --yes sends a real driver right away, and Didi charges the key's account "
                         "without asking again (免密支付). Didi's rules want its user to have seen the car and the price "
                         "and said yes to this ride first. The price is an estimate. co didi cancel stops it; after a "
                         "driver accepts, that may cost a fee."):
        return
    if ride.get("ordered_at"):
        raise ExperimentError(f"This estimate was already sent as an order at {ride['ordered_at']}, so a second one could "
                              "be a second car. Look first: co didi status. If no car is coming, price the trip again. "
                              "Next: co didi status")
    sent = {"estimate_trace_id": estimate, "product_category": ",".join(str(one["productCategory"]) for one in cars),
            **({"caller_car_phone": phone} if phone else {})}
    with Didi() as didi:
        path, saved = _estimates()  # noted before it is sent: a run that is cut off here may have called a car
        saved[estimate] = {**ride, "ordered_at": datetime.now(CHINA).isoformat(timespec="seconds")}
        _save_token_cache(path, saved)
        try:
            placed = didi.call("taxi_create_order", sent, unsure="Didi did not answer the order, so a car may be coming "
                               "or not. Look before ordering again. Next: co didi status")
        except PlainText as error:
            raise ExperimentError(f"No car was called. {PAYMENT}. {str(error).split(' Next:')[0]} To call this ride by "
                                  f"hand in the Didi app instead, Next: co didi link {estimate}") from None
        if not placed.get("orderId"):
            raise ExperimentError(f"Didi gave no order number: {didi._clean(placed.get('text') or 'no reason given')}. "
                                  "Look before ordering again. Next: co didi status")
    emit(placed)
    typer.echo(selected_tip(f"Next: co didi status {placed['orderId']}   (every 30 seconds until a driver accepts)"), err=True)


@didi_app.command("link", epilog="Example: co didi link <estimate-id> --car 快车")
def didi_link(
    estimate: str = typer.Argument(..., help="estimate_id from price"),
    car: Optional[list[str]] = typer.Option(None, help="productName or productCategory from price; repeat for more"),
):
    """Make a link that opens this trip in the Didi app, where a person calls the car. Calls nobody. Read-only."""
    ride = _estimate(estimate)
    sent = {f"{side}_{part}": str(ride[side][part]) for side in ("from", "to") for part in ("lat", "lng")}
    if car:
        sent["product_category"] = ",".join(str(one["productCategory"]) for one in _pick(ride["cars"], car))
    with Didi() as didi:
        emit(didi.call("taxi_generate_ride_app_link", sent))


@didi_app.command("status", epilog="Example: co didi status  |  co didi status <order-id>")
def didi_status(order: Optional[str] = typer.Argument(None, help="orderId from order; omitted reads unfinished orders")):
    """Read an order: state, driver, phone, plate, distance, minutes away, and where the car is. Read-only.

    statusCode: 0 looking for a driver, 1 accepted, 2 waiting at the pickup, 4 on the trip, 5 finished, 6 cancelled by
    Didi, 7 cancelled. Any other code also means it is over. Didi asks for 30 seconds between reads.
    """
    with Didi() as didi:
        found = didi.call("taxi_query_order", {"order_id": order} if order else {})
        order = order or (found.get("orderId") if isinstance(found, dict) else None)
        if order and str(found.get("statusCode")) in ON_THE_WAY:
            try:
                found["driver_location"] = didi.call("taxi_get_driver_location", {"order_id": order})
            except ExperimentError as error:  # the state is the answer; say why the place is missing
                found["driver_location"] = {"error": str(error)}
    emit(found)


@didi_app.command("cancel", epilog="Example: co didi cancel <order-id> --yes  |  co didi cancel <order-id> --yes --accept-fee")
def didi_cancel(
    order: str = typer.Argument(..., help="orderId from order or status"),
    reason: Optional[str] = typer.Option(None, help="Why, for Didi, such as 行程有变"),
    accept_fee: bool = typer.Option(False, "--accept-fee", help="Cancel even if Didi charges for it"),
    yes: bool = typer.Option(False, help="Cancel the ride; otherwise preview"),
):
    """Changes one ride to cancelled only with --yes. If Didi wants a fee, it stops and says how much; --accept-fee then pays it."""
    if not mutation(yes, "Cancel Didi ride", {"reason": reason, "accept_fee": accept_fee}, {"order": order},
                    note="With --yes a ride that is free to cancel is cancelled at once. If a fee applies, nothing is "
                         "cancelled until --accept-fee is there too."):
        return
    sent = {"order_id": order, "check_cancel_fee": True, **({"confirm_cancel": True} if accept_fee else {}),
            **({"reason": reason} if reason else {})}
    with Didi() as didi:
        answer = didi.call("taxi_cancel_order", sent, unsure="Didi did not answer, so the ride may be cancelled or not. "
                           f"Next: co didi status {order}")
        if answer.get("requiresConfirmation"):
            raise ExperimentError(
                f"Not cancelled: Didi charges a fee, preCancelFee {didi._clean(answer.get('preCancelFee'))}. "
                f"Next: co didi cancel {order} --yes --accept-fee   (this fee holds for 5 minutes)")
        if answer.get("success") is not True:
            raise ExperimentError(f"Didi did not cancel order {order}: {didi._clean(answer.get('text') or 'no reason given')}. "
                                  f"Next: co didi status {order}")
    emit({"cancelled": order, **answer})
