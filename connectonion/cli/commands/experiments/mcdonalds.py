"""McDonald's China (#4240), through the MCP server McDonald's China runs at mcp.mcd.cn.

Each tool with its inputs and an example answer: https://open.mcd.cn/mcp/doc. Money comes in two units there: the menu
and an order count in yuan, calculate-price in fen (1/100 yuan). This file prints yuan only.
"""

import csv
import re
from enum import Enum
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation
from .hosted_mcp import HostedMcp, misfit

mcdonalds_app = group(
    "mcdonalds",
    "McDonald's in mainland China: stores, menu, coupons, price, nutrition, and an order to collect yourself.",
    "log in at https://open.mcd.cn/mcp, open 控制台, activate the token and accept the service rules, then run "
    "co env set MCDONALDS_TOKEN <token> --secret. McDonald's offers its examples for personal, non-commercial use",
    "stores --city 北京市 --near 望京",
    writes="Changes nothing without --yes: order and cancel show a preview first. co never pays; an order comes back "
           "with a link where a person pays.",
)

URL = "https://mcp.mcd.cn"
PICKUP = {"orderType": 1, "beType": 1}  # collected at the counter; delivery and drive-through have other numbers
STORE = typer.Argument(..., metavar="STORE", help="store_id from stores")
ITEMS = typer.Argument(..., metavar="ITEM...", help="Meal codes from menu, with :2 for two of it, such as 920215 9900008139:2")
COUPON = typer.Option(None, help="coupon_id from co mcdonalds coupons STORE")
YES = typer.Option(False, "--yes", help="Really do it; without it you see a preview")


class Reason(str, Enum):
    changed_mind = "changed_mind"
    duplicate = "duplicate"
    wrong_items = "wrong_items"
    other = "other"


REASON_CODE = {Reason.changed_mind: 1, Reason.duplicate: 2, Reason.wrong_items: 3, Reason.other: -1}


class McDonalds(HostedMcp):
    def __init__(self):
        try:
            super().__init__("McDonald's", "co mcdonalds", URL, f"Bearer {key('MCDONALDS_TOKEN')}")
        except ExperimentError as error:
            if error.status != 401:
                raise
            raise ExperimentError("McDonald's refused the token: it is wrong or has expired. Next: copy it again from "
                                  "https://open.mcd.cn/mcp, then co env set MCDONALDS_TOKEN <token> --secret") from None
        self.known = self.tools()

    def ask(self, name: str, shape: type, **inputs):
        """What the tool found, in the shape named: a list of objects, an object or a text. None leaves an input out."""
        tool = self.known.get(name)
        inputs = _typed({name: value for name, value in inputs.items() if value is not None}, (tool or {}).get("inputSchema") or {})
        if not tool or misfit(tool, inputs):
            raise ExperimentError(f"McDonald's has changed its tool {name}, and this command does not know the new one. "
                                  "Next: update co, or write to aaron@openonion.ai")
        try:
            answer = self.call(name, inputs)
        except httpx.TransportError:
            raise ExperimentError(f"The connection to McDonald's broke before it answered. Next: {self.next_step}") from None
        found = answer
        if isinstance(answer, dict):
            if answer.get("success") is False or str(answer.get("code", 200)) not in ("200", "SUCCESS"):
                raise ExperimentError(f"McDonald's said no: {str(answer.get('message'))[:300]} (code {answer.get('code')}). "
                                      f"Next: {self.next_step}")
            found = answer.get("data", answer.get("result"))  # a text may come wrapped as {"result": ...}
        found = shape() if found is None else found
        if not isinstance(found, shape) or shape is list and not all(isinstance(one, dict) for one in found):
            raise ExperimentError(f"McDonald's answered {name} in a form this command does not know. Next: {self.next_step}")
        return found


def _typed(value, schema: dict):
    """The documentation does not say which inputs are numbers and which are text; the server's own schema does."""
    if isinstance(value, dict):
        return {name: _typed(one, (schema.get("properties") or {}).get(name) or {}) for name, one in value.items()}
    if isinstance(value, list):
        return [_typed(one, schema.get("items") or {}) for one in value]
    if schema.get("type") == "string":
        return str(value)
    return int(value) if schema.get("type") in ("integer", "number") and re.fullmatch(r"-?\d+", str(value)) else value


def _yuan(amount):
    return float(amount) if re.fullmatch(r"\d+(\.\d+)?", str(amount)) else amount


def _store(store_id: str) -> dict:
    if not re.fullmatch(r"\w+(/\w+)?", store_id):
        raise ExperimentError(f"{store_id!r} is not a store_id. Next: co mcdonalds stores --city <city> --near <place>")
    code, _, entity = store_id.partition("/")
    return {"storeCode": code, "beCode": entity or None, **PICKUP}


def _items(words: list) -> list:
    items = []
    for word in words:
        found = re.fullmatch(r"(\w+)(?::([1-9]\d?))?", word)
        if not found:
            raise ExperimentError(f"{word!r} is not a meal. Next: give codes from co mcdonalds menu, like 920215 or 920215:2")
        items.append({"productCode": found[1], "quantity": int(found[2] or 1)})
    return items


def _with_coupon(server: McDonalds, store: dict, items: list, coupon_id: Optional[str]) -> list:
    """The items, with the coupon on the first one that it is for."""
    if not coupon_id:
        return items
    coupon = next((one for one in server.ask("query-store-coupons", list, **store) if one.get("couponId") == coupon_id), None)
    if not coupon:
        raise ExperimentError("You have no such coupon for this store. Next: co mcdonalds coupons <STORE>")
    codes = [product.get("productCode") for product in coupon.get("products") or []]
    fits = next((item for item in items if item["productCode"] in codes), None)
    if not fits:
        raise ExperimentError(f"{coupon.get('title')} is not for these meals. Next: add one of {', '.join(map(str, codes))}")
    fits.update(couponId=coupon_id, couponCode=coupon.get("couponCode"))
    return items


def _priced(server: McDonalds, store: dict, items: list) -> dict:
    found = server.ask("calculate-price", dict, **store, items=items)
    if not isinstance(found.get("price"), (int, float)):
        raise ExperimentError("McDonald's gave no price for this. Next: check the codes with co mcdonalds menu <STORE>")
    return {"to_pay_yuan": found["price"] / 100, "discount_yuan": (found.get("discount") or 0) / 100,
            "items": [{"code": one.get("productCode"), "name": one.get("productName"), "quantity": one.get("quantity"),
                       "yuan": (one.get("subtotal") or 0) / 100} for one in found.get("productList") or []],
            "ways_to_collect": found.get("takeWayList") or []}


@mcdonalds_app.command("stores", epilog="Example: co mcdonalds stores --city 北京市 --near 望京")
def stores(city: str = typer.Option(..., help="City in Chinese, such as 北京市"),
           near: str = typer.Option(..., help="A place in that city, such as 望京")):
    """Find stores near a place where you can collect an order, with their store_id. Read-only."""
    found = McDonalds().ask("query-nearby-stores", list, searchType=2, beType=1, city=city, keyword=near)
    emit([{"store_id": "/".join(filter(None, [one.get("storeCode"), one.get("beCode")])), "name": one.get("storeName"),
           "address": one.get("address"), "distance": one.get("distance"), "open_now": one.get("businessStatus"),
           "hours": f"{one.get('businessStartTime')} to {one.get('businessEndTime')}"} for one in found])


@mcdonalds_app.command("menu", epilog="Example: co mcdonalds menu 1450123/145012301 --find 巨无霸")
def menu(store: str = STORE, find: str = typer.Option("", help="Only meals with this word in the name")):
    """List what a store sells now, with the code and price of each meal. Read-only."""
    found = McDonalds().ask("query-meals", dict, **_store(store))
    meals = found.get("meals") or {}
    emit([{"category": group.get("name"), "meals": chosen} for group in found.get("categories") or [] if (chosen := [
        {"code": one["code"], "name": meals[one["code"]].get("name"), "yuan": _yuan(meals[one["code"]].get("currentPrice")),
         "usually_yuan": _yuan(meals[one["code"]].get("originalPrice")), "tags": one.get("tags") or []}
        for one in group.get("meals") or [] if one.get("code") in meals and find in str(meals[one["code"]].get("name"))])])


@mcdonalds_app.command("coupons", epilog="Example: co mcdonalds coupons 1450123/145012301")
def coupons(store: Optional[str] = typer.Argument(None, metavar="[STORE]", help="store_id from stores; needed to use a coupon in an order")):
    """List your coupons, or with a store those you can use there, with coupon_id and the meals they are for. Read-only."""
    if store is None:
        print(re.sub(r"<img[^>]*>", "", McDonalds().ask("query-my-coupons", str)))
        return
    emit([{"coupon_id": one.get("couponId"), "title": one.get("title"), "valid": one.get("tradeDateTime"),
           "for": [{"code": meal.get("productCode"), "name": meal.get("productName")} for meal in one.get("products") or []]}
          for one in McDonalds().ask("query-store-coupons", list, **_store(store))])


@mcdonalds_app.command("price", epilog="Example: co mcdonalds price 1450123/145012301 920215 9900008139:2")
def price(store: str = STORE, items: list[str] = ITEMS, coupon: Optional[str] = COUPON):
    """Work out what these meals cost there, and the ways to collect them that order asks for. Orders nothing. Read-only."""
    where, wanted = _store(store), _items(items)
    server = McDonalds()
    emit(_priced(server, where, _with_coupon(server, where, wanted, coupon)))


@mcdonalds_app.command("order", epilog="Example: co mcdonalds order 1450123/145012301 920215 --collect eat-in --yes")
def order(store: str = STORE, items: list[str] = ITEMS, coupon: Optional[str] = COUPON,
          collect: str = typer.Option(..., help="How you collect it: a code from ways_to_collect, which price prints"),
          yes: bool = YES):
    """Order meals to collect at a store. Shows the price first; with --yes it Creates the order and prints the link where a person pays."""
    where, wanted = _store(store), _items(items)
    server = McDonalds()
    body = {**where, "takeWayCode": collect, "items": _with_coupon(server, where, wanted, coupon)}
    del body["orderType"]  # create-order is the one tool that takes only beType
    priced = _priced(server, where, body["items"])
    ways = priced["ways_to_collect"]
    if collect not in [value for way in ways for value in (way.values() if isinstance(way, dict) else [way])]:
        raise ExperimentError(f"--collect {collect} is not offered now. Next: use the code of one of these: {ways}")
    if not mutation(yes, "Order at McDonald's", body, priced,
                    "Places a real order for now, not for later, as set meals with their standard choices. It costs to_pay_yuan "
                    "once a person pays on the link that comes back. co mcdonalds cancel <order_id> --yes takes it back."):
        return
    server.next_step = "co mcdonalds orders, which shows whether the order was placed"
    placed = server.ask("create-order", dict, **body)
    if not placed.get("orderId"):
        raise ExperimentError(f"McDonald's sent no order number. Next: {server.next_step}")
    detail = placed.get("orderDetail") or {}
    now, before = _yuan(detail.get("realTotalAmount")), priced["to_pay_yuan"]
    emit({"order_id": placed.get("orderId"), "pay_at": placed.get("payH5Url"), "to_pay_yuan": now,
          "status": detail.get("orderStatus"), "store": detail.get("storeName"), "address": detail.get("storeAddress"),
          "next": "Nothing is paid yet. Give the person pay_at, with the store and the amount."
                  + (f" The amount is not the {before} worked out just before: say so." if now != before else "")})


@mcdonalds_app.command("orders", epilog="Example: co mcdonalds orders")
def orders():
    """List your last ten orders with status, store and price. Read-only."""
    found = McDonalds().ask("order-list", dict)
    emit([{"order_id": one.get("orderId"), "status": one.get("orderStatus"), "ordered": one.get("createTime"),
           "store": one.get("storeName"), "yuan": _yuan(one.get("realTotalAmount")),
           "items": [f"{meal.get('quantity')} x {meal.get('productName')}" for meal in one.get("orderProductList") or []]}
          for one in found.get("list") or []])


@mcdonalds_app.command("cancel", epilog="Example: co mcdonalds cancel 1030938730000733964700499858 --reason duplicate --yes")
def cancel(order_id: str = typer.Argument(..., help="order_id from order or orders"),
           reason: Reason = typer.Option(Reason.other, help="What McDonald's is told"), yes: bool = YES):
    """Cancel an order. Shows a preview; Changes the order only with --yes."""
    if not re.fullmatch(r"\d{6,40}", order_id):
        raise ExperimentError(f"{order_id!r} is not an order_id. Next: co mcdonalds orders")
    body = {"orderId": order_id, "cancelReasonCode": REASON_CODE[reason]}
    if not mutation(yes, "Cancel this McDonald's order", body, note="A cancelled order cannot be brought back; you would order again."):
        return
    server = McDonalds()
    server.next_step = "co mcdonalds orders, which shows its status"
    if not server.ask("cancel-order", dict, **body).get("cancelResult"):
        raise ExperimentError("McDonald's did not cancel it. Next: co mcdonalds orders to see its status, then call the store")
    emit({"cancelled": order_id})


@mcdonalds_app.command("nutrition", epilog="Example: co mcdonalds nutrition 巨无霸")
def nutrition(word: str = typer.Argument(..., help="Part of the name in Chinese: a Big Mac is 巨无霸")):
    """Show energy, protein, fat, carbohydrate, sodium and calcium of meals with this word in the name. Read-only."""
    head, _, body = McDonalds().ask("list-nutrition-foods", str).partition(":")  # TOON: [2]{name,energyKj}: then one line each
    names = re.search(r"\{(.+)\}", head)
    if not names:
        raise ExperimentError("McDonald's changed the form of its nutrition list. Next: update co, or write to aaron@openonion.ai")
    lines = csv.reader([line.strip() for line in body.splitlines() if line.strip()])
    found = [dict(zip(names[1].split(","), [None if one == "null" else one for one in line])) for line in lines if word in line[0]]
    if not found:
        raise ExperimentError(f"No meal has {word} in its name. Next: use the Chinese name, such as 巨无霸 for a Big Mac")
    emit(found)
