"""Your own Amazon shop (#4294), read-only: its orders without the buyers, and what is running low."""

import platform
import shlex
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional

import typer

from .api import ExperimentError, cache_name, emit, group, key, request, segment, with_cached_token

amazon_seller_app = group(
    "amazon-seller",
    "Amazon Seller: orders and stock of your own Amazon shop.",
    "register as a private developer in Seller Central, give your app the role Product Listing, authorise it for your own shop, "
    "and save AMAZON_CLIENT_ID, "
    "AMAZON_CLIENT_SECRET, AMAZON_REFRESH_TOKEN and AMAZON_COUNTRY (such as AU) with co env set. Add AMAZON_SELLER_ID to "
    "see the stock you ship yourself",
    "stock --low 10",
    writes="Read-only.",
)

NA, EU, FE = ("sellingpartnerapi-na", "sellingpartnerapi-eu", "sellingpartnerapi-fe")
SHOPS = {"US": (NA, "ATVPDKIKX0DER"), "CA": (NA, "A2EUQ1WTGCTBG2"), "MX": (NA, "A1AM78C64UM0Y8"), "BR": (NA, "A2Q3Y263D00KWC"),
         "IE": (EU, "A28R8C7NBKEWEA"), "ES": (EU, "A1RKKUPIHCS9HS"), "UK": (EU, "A1F83G8C2ARO7P"), "FR": (EU, "A13V1IB3VIYZZH"),
         "BE": (EU, "AMEN7PMS3EDWL"), "NL": (EU, "A1805IZSGTT6HS"), "DE": (EU, "A1PA6795UKMFR9"), "IT": (EU, "APJ6JRA9NG5V4"),
         "SE": (EU, "A2NODRKZP88ZB9"), "ZA": (EU, "AE08WJ6YKNBMC"), "PL": (EU, "A1C3SOZRARQ6R3"), "EG": (EU, "ARBP9OOSHTCHU"),
         "TR": (EU, "A33AVAJ2PDY3EV"), "SA": (EU, "A17E79C6D8DWNP"), "AE": (EU, "A2VIGQ35RCS4UG"), "IN": (EU, "A21TJRUUN4KGV"),
         "SG": (FE, "A19VAU5U5O7RUS"), "AU": (FE, "A39IBJ37TRP1C6"), "JP": (FE, "A1VC38T7YXB528")}
STATUSES = ("pending", "unshipped", "partially_shipped", "shipped", "cancelled", "unfulfillable")
Status = Enum("Status", {name: name for name in STATUSES}, type=str)
PAGES = 50
NEXT = {403: "give your app the role Product Listing in Seller Central, authorise it again, and save the new AMAZON_REFRESH_TOKEN",
        429: "wait three minutes and run it again; once its reserve of 20 is used up, Amazon answers one request for orders in three minutes"}


def _shop() -> tuple:
    country = key("AMAZON_COUNTRY").upper()
    if country not in SHOPS:
        raise ExperimentError(f"AMAZON_COUNTRY {country} is not one of {', '.join(SHOPS)}. Next: co env set AMAZON_COUNTRY AU")
    return SHOPS[country]


def _amazon(path: str, params: dict) -> dict:
    from .... import __version__

    client, renew = key("AMAZON_CLIENT_ID"), key("AMAZON_REFRESH_TOKEN")
    fetch = lambda: request("https://api.amazon.com/auth/o2/token", method="POST", form={  # noqa: E731
        "grant_type": "refresh_token", "refresh_token": renew, "client_id": client, "client_secret": key("AMAZON_CLIENT_SECRET")})
    # Amazon asks every program to name itself here, and wants agents to say that they are automated.
    agent = f"ConnectOnion/{__version__} (Language=Python/{platform.python_version()}; Agent=automated)"
    headers = {"User-Agent": agent, "x-amz-date": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}
    try:
        return with_cached_token(cache_name("amazon-seller", client + renew), fetch, lambda token: request(
            f"https://{_shop()[0]}.amazon.com/{path}", params=params, headers={**headers, "x-amz-access-token": token}), retry=True)
    except ExperimentError as error:
        if error.status not in NEXT:
            raise
        raise ExperimentError(f"{str(error).splitlines()[0]}\nNext: {NEXT[error.status]}", status=error.status) from None


def _money(amount: Optional[dict]) -> Optional[str]:
    return None if not amount else f"{amount['amount']} {amount['currencyCode']}"


def _order(raw: dict) -> dict:
    """What was bought and when it must leave. The buyer is never asked for, and would not be printed."""
    sent = raw.get("fulfillment") or {}
    return {
        "order": raw["orderId"], "date": raw["createdTime"], "status": sent.get("fulfillmentStatus"), "shipped_by": sent.get("fulfilledBy"),
        "ship_until": (sent.get("shipByWindow") or {}).get("latestDateTime"),
        "you_receive": _money((raw.get("proceeds") or {}).get("grandTotal")),
        "items": [{"sku": one["product"].get("sellerSku"), "title": one["product"].get("title"), "quantity": one["quantityOrdered"]}
                  for one in raw.get("orderItems") or []],
    }


@amazon_seller_app.command("orders", epilog="Example: co amazon-seller orders --since 2026-12-01 --status unshipped")
def orders(
    since: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], help="First day, such as 2026-12-01; 7 days ago if left out"),
    status: Optional[Status] = typer.Option(None, help="Only these; all if left out"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=100, help="Page size"),
    after: Optional[str] = typer.Option(None, help="The token from the last page's next, with the same other options"),
):
    """List orders: what was bought, the status, when it must ship, what you receive. No names, addresses or emails of buyers. Read-only."""
    since = (since or datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    page = _amazon("orders/2026-01-01/orders", {
        "createdAfter": f"{since}T00:00:00Z", "marketplaceIds": _shop()[1], "maxResultsPerPage": limit, "paginationToken": after,
        "fulfillmentStatuses": status.value.upper() if status else None, "includedData": "PROCEEDS,FULFILLMENT"})
    token = (page.get("pagination") or {}).get("nextToken")
    chosen = f" --status {status.value}" if status else ""
    emit({"since": since, "orders": [_order(one) for one in page["orders"]],
          **({"next": f"co amazon-seller orders --since {since}{chosen} --limit {limit} --after {shlex.quote(token)}"} if token else {})})


def _pages(path: str, params: dict, token_name: str) -> tuple:
    """Every page, and whether that was all. Amazon's token for the next page of stock lives 30 seconds, too short to hand to an agent."""
    pages, token = [], None
    while len(pages) < PAGES:
        if pages:
            time.sleep(0.5)  # Amazon allows two of these a second
        pages.append(_amazon(path, {**params, token_name: token}))
        token = (pages[-1].get("pagination") or {}).get("nextToken")
        if not token:
            return pages, True
    return pages, False


def _at_amazon() -> tuple:
    """What Amazon stores. totalQuantity also counts units still on their way and broken ones, so it is not what can be sold."""
    pages, whole = _pages("fba/inventory/v1/summaries", {
        "details": "true", "granularityType": "Marketplace", "granularityId": _shop()[1], "marketplaceIds": _shop()[1]}, "nextToken")
    rows = []
    for one in [one for page in pages for one in page["payload"]["inventorySummaries"]]:
        detail = one.get("inventoryDetails") or {}
        coming = sum(detail.get(f"inbound{step}Quantity") or 0 for step in ("Working", "Shipped", "Receiving"))
        rows.append({"sku": one["sellerSku"], "title": one.get("productName"), "shipped_by": "amazon",
                     "can_sell": detail.get("fulfillableQuantity") or 0, "on_the_way": coming,
                     "broken": (detail.get("unfulfillableQuantity") or {}).get("totalUnfulfillableQuantity") or 0})
    return rows, whole


def _at_home(seller: str) -> tuple:
    """What the seller ships. Amazon only knows the number that the seller gave it."""
    pages, whole = _pages(f"listings/2021-08-01/items/{segment(seller)}", {
        "marketplaceIds": _shop()[1], "includedData": "summaries,fulfillmentAvailability", "pageSize": 20}, "pageToken")
    rows = []
    for one in [one for page in pages for one in page["items"]]:
        mine = [part for part in one.get("fulfillmentAvailability") or [] if not part["fulfillmentChannelCode"].startswith("AMAZON")]
        if mine:
            title = next((text.get("itemName") for text in one.get("summaries") or []), None)
            rows.append({"sku": one["sku"], "title": title, "shipped_by": "you", "can_sell": sum(part.get("quantity") or 0 for part in mine)})
    return rows, whole


@amazon_seller_app.command("stock", epilog="Example: co amazon-seller stock --low 10")
def stock(low: Optional[int] = typer.Option(None, min=0, help="Only what has this many or fewer left to sell")):
    """List stock, the lowest first: how many can be sold now, are on their way to Amazon, or are broken. Read-only."""
    from ....environment import setting

    rows, whole = _at_amazon()
    seller, notes = setting("AMAZON_SELLER_ID"), []
    if seller:
        own, all_own = _at_home(seller)
        rows, whole = rows + own, whole and all_own
    else:
        notes.append("Only what Amazon ships for you. For what you ship yourself: co env set AMAZON_SELLER_ID <id>")
    if not whole:
        notes.append(f"Your shop is large: this read stopped after {PAGES} pages, so more may be running low.")
    chosen = sorted((one for one in rows if low is None or one["can_sell"] <= low), key=lambda one: one["can_sell"])
    emit({"products_read": len(rows), "stock": chosen, **({"note": " ".join(notes)} if notes else {})})
