"""Sell what you no longer need on eBay (#4351): photos to a private draft, then the draft to a listing."""

import hashlib
import html
import io
import re
from pathlib import Path
from typing import List, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, with_cached_token

ebay_app = group(
    "ebay",
    "eBay: turn photos of something you don't need into a listing, by way of a private draft.",
    "join eBay's developer programme, save EBAY_CLIENT_ID, EBAY_CLIENT_SECRET, EBAY_RUNAME (the name of your redirect "
    "address there) and EBAY_SITE (such as EBAY_AU) with co env set, then co ebay connect. Keys of eBay's sandbox work "
    "too. eBay's user agreement limits automated access; docs/cli/ebay.md says what is known",
    'category "film camera"',
)

SITES = {"EBAY_US": ("USD", "en-US", "ebay.com"), "EBAY_AU": ("AUD", "en-AU", "ebay.com.au"), "EBAY_GB": ("GBP", "en-GB", "ebay.co.uk"),
         "EBAY_CA": ("CAD", "en-CA", "ebay.ca"), "EBAY_DE": ("EUR", "de-DE", "ebay.de"), "EBAY_FR": ("EUR", "fr-FR", "ebay.fr")}
SCOPE = "https://api.ebay.com/oauth/api_scope"
# eBay names a condition by number per category, and wants it back as this word. "Used" is 3000.
CONDITIONS = {"1000": "NEW", "1500": "NEW_OTHER", "1750": "NEW_WITH_DEFECTS", "2750": "LIKE_NEW", "2990": "PRE_OWNED_EXCELLENT",
              "3000": "USED_EXCELLENT", "3010": "PRE_OWNED_FAIR", "4000": "USED_VERY_GOOD", "5000": "USED_GOOD",
              "6000": "USED_ACCEPTABLE", "7000": "FOR_PARTS_OR_NOT_WORKING"}
INVENTORY = "sell/inventory/v1"
DraftId = typer.Argument(..., metavar="DRAFT", help="Draft ID, from co ebay draft or co ebay listings")
Yes = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _site() -> tuple:
    site = key("EBAY_SITE")
    if site not in SITES:
        raise ExperimentError(f"EBAY_SITE {site} is not one of {', '.join(SITES)}. Next: co env set EBAY_SITE EBAY_AU")
    return site, *SITES[site]


def _host(name: str) -> str:
    return f"https://{name}.{'sandbox.' if '-SBX-' in key('EBAY_CLIENT_ID') else ''}ebay.com/"  # eBay puts it in the ID


def _token(**form):
    return request(_host("api") + "identity/v1/oauth2/token", method="POST", form=form,
                   auth=httpx.BasicAuth(key("EBAY_CLIENT_ID"), key("EBAY_CLIENT_SECRET")))


def _ebay(path: str, host: str = "api", **kwargs):
    from ....environment import load_environment, setting

    load_environment()
    renew = setting("EBAY_REFRESH_TOKEN")
    if not renew:
        raise ExperimentError("eBay is not connected. Next: co ebay connect")
    headers = {"Content-Language": _site()[2]} if kwargs.get("method", "GET") != "GET" and "files" not in kwargs else {}
    return with_cached_token(cache_name("ebay", renew), lambda: _token(grant_type="refresh_token", refresh_token=renew),
                             lambda token: request(_host(host) + path, token=token, headers=headers, **kwargs), retry=True)


def _photo(path: str) -> bytes:
    """The picture without what the camera wrote into it: a phone adds the place, and a listing is public."""
    from PIL import Image, ImageOps

    try:
        with Image.open(Path(path).expanduser()) as opened:
            picture, colours = ImageOps.exif_transpose(opened).convert("RGB"), opened.info.get("icc_profile")
    except OSError:
        raise ExperimentError(f"{path} cannot be read as a photo. Next: check the path, or save it as JPEG or PNG") from None
    if max(picture.size) < 500:
        raise ExperimentError(f"{path} is {picture.width} x {picture.height}, and eBay wants 500 pixels on the longer side. Next: use a bigger one")
    clean = io.BytesIO()
    picture.save(clean, "JPEG", quality=92, icc_profile=colours)
    return clean.getvalue()


def _categories(ask: str, **params) -> dict:
    tree = _ebay("commerce/taxonomy/v1/get_default_category_tree_id", params={"marketplace_id": _site()[0]})["categoryTreeId"]
    return _ebay(f"commerce/taxonomy/v1/category_tree/{tree}/{ask}", params=params)


def _needs(category: str) -> tuple:
    """What eBay insists on in a category: {detail: some allowed values}, and {its word for a condition: ours}."""
    found = _categories("get_item_aspects_for_category", category_id=category)["aspects"]
    details = {one["localizedAspectName"]: [value["localizedValue"] for value in (one.get("aspectValues") or [])[:8]]
               for one in found if one["aspectConstraint"].get("aspectRequired")}
    answer = _ebay(f"sell/metadata/v1/marketplace/{_site()[0]}/get_item_condition_policies", params={"filter": f"categoryIds:{{{category}}}"})
    allowed = [one for policy in answer.get("itemConditionPolicies") or [] for one in policy.get("itemConditions") or []]
    return details, {one["conditionDescription"]: CONDITIONS[one["conditionId"]] for one in allowed if one["conditionId"] in CONDITIONS}


def _policies(chosen: List[str]) -> tuple:
    """The seller's postage, payment and return rules: the only one, or the one that was named."""
    ids, names = {}, {}
    for kind, word in (("fulfillment", "postage"), ("payment", "payment"), ("return", "return")):
        every = _ebay(f"sell/account/v1/{kind}_policy", params={"marketplace_id": _site()[0]}).get(f"{kind}Policies") or []
        usable = [one for one in every if one[f"{kind}PolicyId"] in chosen] or every
        if len(usable) != 1:
            listed = ", ".join(f"{one[f'{kind}PolicyId']} ({one['name']})" for one in every)
            raise ExperimentError(f"eBay has {len(every)} {word} policies of yours: {listed or 'none'}. Next: add --policy <id> with one of "
                                  "them, or make one in eBay's account settings, under Business policies")
        ids[f"{kind}PolicyId"], names[word] = usable[0][f"{kind}PolicyId"], usable[0]["name"]
    return ids, names


def _place(postcode: Optional[str], yes: bool) -> str:
    """Where the seller posts from, which eBay needs before it lists anything."""
    places = _ebay(f"{INVENTORY}/location", params={"limit": 1}).get("locations")
    if not places and not postcode:
        raise ExperimentError("eBay does not know where you post from. Next: add --postcode 2000, once")
    name = places[0]["merchantLocationKey"] if places else "co-" + re.sub("[^A-Za-z0-9]", "", postcode)
    if yes and not places:
        where = {"address": {"postalCode": postcode, "country": _site()[0][5:]}}
        _ebay(f"{INVENTORY}/location/{name}", method="POST", body={"name": name, "location": where})
    return name


def _offer_of(sku: str) -> Optional[dict]:
    try:
        return next(iter(_ebay(f"{INVENTORY}/offer", params={"sku": sku, "marketplace_id": _site()[0]}).get("offers") or []), None)
    except ExperimentError as error:
        if error.status == 404:  # eBay's way to say that this item has no offer yet
            return None
        raise


def _shown(offer: dict) -> dict:
    """What a buyer sees or would see, and where."""
    item = _ebay(f"{INVENTORY}/inventory_item/{segment(offer['sku'])}")
    product = item.get("product") or {}
    price, listing = offer["pricingSummary"]["price"], offer.get("listing") or {}
    return {"draft": offer["offerId"], "online": offer["status"] == "PUBLISHED", "title": product.get("title"),
            "price": f"{price['value']} {price['currency']}", "text": offer.get("listingDescription"), "photos": product.get("imageUrls"),
            "condition": item.get("condition", "").replace("USED_EXCELLENT", "USED"), "details": product.get("aspects"), "sold": listing.get("soldQuantity", 0),
            "link": f"https://www.{_site()[3]}/itm/{listing['listingId']}" if listing.get("listingId") else None}


def _save(sku: str, before: Optional[dict], offer: dict, title: str, condition: str, details: dict, pictures: List[bytes]) -> str:
    """Upload the photos, then write the item and its offer: together they are the draft. The answer is its ID."""
    urls = [_ebay("commerce/media/v1_beta/image/create_image_from_file", host="apim", method="POST",
                  files={"image": (f"{number}.jpg", picture, "image/jpeg")})["imageUrl"] for number, picture in enumerate(pictures, 1)]
    _ebay(f"{INVENTORY}/inventory_item/{sku}", method="PUT", body={
        "availability": {"shipToLocationAvailability": {"quantity": 1}}, "condition": condition,
        "product": {"title": title, "description": offer["listingDescription"], "imageUrls": urls,
                    "aspects": {name: [value] for name, value in details.items()}}})
    if before:
        _ebay(f"{INVENTORY}/offer/{before['offerId']}", method="PUT", body=offer)
        return before["offerId"]
    return _ebay(f"{INVENTORY}/offer", method="POST", body={
        "sku": sku, "marketplaceId": _site()[0], "format": "FIXED_PRICE", **offer})["offerId"]


@ebay_app.command("connect", epilog="Example: co ebay connect  |  co ebay connect '<the whole address>'")
def connect(address: Optional[str] = typer.Argument(None, help="The address of the page after you agreed, in single quotes; omit to get the link")):
    """Writes a sign-in that renews itself to the encrypted store. Without an address, only prints the approval link."""
    from ....environment import global_config_dir
    from ....secret_store import put

    if not address:
        query = urlencode({"client_id": key("EBAY_CLIENT_ID"), "redirect_uri": key("EBAY_RUNAME"), "response_type": "code",
                           "scope": f"{SCOPE} {SCOPE}/sell.inventory {SCOPE}/sell.account.readonly"})
        return print(f"Open this, sign in, agree, and copy the whole address of the page you land on:\n{_host('auth')}oauth2/authorize?{query}\n"
                     "Next: co ebay connect '<the whole address>', within five minutes")
    code = parse_qs(urlparse(address).query).get("code")
    if not code:
        raise ExperimentError("That address holds no code. Next: co ebay connect, and copy the address after you agreed")
    put(global_config_dir(), "EBAY_REFRESH_TOKEN",
        _token(grant_type="authorization_code", code=code[0], redirect_uri=key("EBAY_RUNAME"))["refresh_token"])
    print("eBay connected; it renews itself from now on. Next: co ebay category \"film camera\"")


@ebay_app.command("category", epilog='Example: co ebay category "film camera"  |  co ebay category 15230')
def category(what: str = typer.Argument(..., help="Words, to find categories; or a category's number, to see what it asks for")):
    """Find the category for a thing, or print the details and conditions that a category asks for. Read-only."""
    if what.isdigit():
        details, conditions = _needs(what)
        return emit({"category": what, "required_details": details, "conditions": list(conditions)})
    found = _categories("get_category_suggestions", q=what).get("categorySuggestions") or []
    above = [sorted(one.get("categoryTreeNodeAncestors") or [], key=lambda two: two["categoryTreeNodeLevel"]) for one in found]
    emit([{"category": one["category"]["categoryId"], "name": " > ".join(two["categoryName"] for two in [*over, one["category"]])}
          for one, over in zip(found, above)])


@ebay_app.command("draft", epilog='Example: co ebay draft ./front.jpg ./back.jpg --title "Canon AE-1 film camera" --description "Works. Small dent." '
                                  "--price 180 --category 15230 --condition Used --detail Brand=Canon --yes")
def draft(
    photos: List[str] = typer.Argument(..., help="1 to 24 photos, the main one first"),
    title: str = typer.Option(..., help="At most 80 characters"),
    description: str = typer.Option(..., help="Plain text, at most 4000 characters"),
    price: str = typer.Option(..., help="In your site's currency, such as 180 or 179.50"),
    category: str = typer.Option(..., help="Its number, from co ebay category"),
    condition: str = typer.Option(..., help="One of the words from co ebay category <number>, such as Used"),
    detail: List[str] = typer.Option([], help="Name=Value, repeated; co ebay category <number> says which are required"),
    policy: List[str] = typer.Option([], help="ID of a postage, payment or return policy, when you have several"),
    postcode: Optional[str] = typer.Option(None, help="Where you post from; only the first time"),
    yes: bool = Yes,
):
    """Creates a private draft from your photos, or changes the one made from the same photos, only with --yes. Uploads the photos without the place and time your phone wrote into them."""
    currency = _site()[1]
    if not re.fullmatch(r"\d+(\.\d{1,2})?", price) or not float(price):
        raise ExperimentError(f"--price {price} is not a price. Next: write it plainly, such as --price 179.50")
    if len(title) > 80 or len(description) > 4000 or len(photos) > 24:
        raise ExperimentError("eBay takes 80 characters of title, 4000 of description and 24 photos. Next: shorten it")
    pictures, details = [_photo(path) for path in photos], dict(one.partition("=")[::2] for one in detail)
    sku = "co-" + hashlib.sha256(b"".join(pictures)).hexdigest()[:24]
    required, conditions = _needs(category)
    if missing := [name for name in required if not details.get(name)]:
        raise ExperimentError(f"This category also needs {', '.join(missing)}. Next: add --detail \"{missing[0]}=...\"; see co ebay category {category}")
    word = next((theirs for theirs in conditions if theirs.lower() == condition.lower()), None)
    if not word:
        raise ExperimentError(f"This category has no condition {condition}. Next: use one of {', '.join(conditions)}")
    before = _offer_of(sku)
    if before and before["status"] == "PUBLISHED":
        raise ExperimentError(f"A listing with these photos is already online. Next: co ebay end {before['offerId']}")
    ids, names = _policies(policy)
    offer = {"availableQuantity": 1, "categoryId": category, "listingDescription": html.escape(description).replace("\n", "<br>"),
             "listingDuration": "GTC", "listingPolicies": ids, "merchantLocationKey": _place(postcode, yes),
             "pricingSummary": {"price": {"currency": currency, "value": price}}}
    body = {"title": title, "description": description, "price": f"{price} {currency}", "category": category, "condition": word,
            "details": details, "photos": photos, **names}
    if not mutation(yes, f"{'Change the' if before else 'Make a'} private draft on eBay", body, note="Nobody sees a draft. Before it goes "
                    "online, ask the seller what photos cannot show: faults, age, what is in the box."):
        return
    made = _save(sku, before, offer, title, conditions[word], details, pictures)
    emit({"draft": made, "title": title, "price": f"{price} {currency}", "next": f"co ebay publish {made}"})


@ebay_app.command("publish", epilog="Example: co ebay publish <draft-id> --yes")
def publish(draft: str = DraftId, yes: bool = Yes):
    """Publishes a draft as a listing that anybody can buy, only with --yes. The preview shows the title, text, photos, price and what eBay asks for listing it."""
    offer = _ebay(f"{INVENTORY}/offer/{segment(draft)}")
    if offer["status"] == "PUBLISHED":
        return emit({"result": "Already online, so nothing was done.", **_shown(offer)})
    summaries = _ebay(f"{INVENTORY}/offer/get_listing_fees", method="POST", body={"offers": [{"offerId": draft}]}).get("feeSummaries") or []
    fees = {fee["feeType"]: f"{fee['amount']['value']} {fee['amount']['currency']}" for one in summaries for fee in one.get("fees") or []}
    postage = _ebay(f"sell/account/v1/fulfillment_policy/{segment(offer['listingPolicies']['fulfillmentPolicyId'])}")["name"]
    if not mutation(yes, "Put this up for sale on eBay", {**_shown(offer), "postage": postage, "listing_fees": fees}, target={"draft": draft},
                    note="Everybody can see it, and the first person who presses Buy has bought it. Until then co ebay end takes it "
                         "down. What eBay takes from a sale is not in listing_fees."):
        return
    number = _ebay(f"{INVENTORY}/offer/{segment(draft)}/publish", method="POST")["listingId"]
    emit({"result": "Online.", "link": f"https://www.{_site()[3]}/itm/{number}", "next": f"co ebay end {draft}"})


@ebay_app.command("end", epilog="Example: co ebay end <draft-id> --yes")
def end(draft: str = DraftId, yes: bool = Yes):
    """Removes a listing from eBay, only with --yes. It becomes a private draft again. What was sold stays sold."""
    offer = _ebay(f"{INVENTORY}/offer/{segment(draft)}")
    if offer["status"] != "PUBLISHED":
        return emit({"result": "It is not online, so nothing was done.", **_shown(offer)})
    if mutation(yes, "Take this listing off eBay", _shown(offer), target={"draft": draft},
                note="co ebay publish puts it up again, as a new listing without its watchers."):
        _ebay(f"{INVENTORY}/offer/{segment(draft)}/withdraw", method="POST")
        emit({"result": "Ended. It is a private draft again.", "draft": draft})


@ebay_app.command("listings", epilog="Example: co ebay listings")
def listings(limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size"),
             offset: int = typer.Option(0, min=0, help="How many to skip, for the next page")):
    """List drafts and listings made with co: price, whether each is online, how many sold. eBay does not show here what you listed on its site. Read-only."""
    page = _ebay(f"{INVENTORY}/inventory_item", params={"limit": limit, "offset": offset})
    emit({"listings": [_shown(offer) for item in page.get("inventoryItems") or [] if (offer := _offer_of(item["sku"]))],
          **({"next": f"co ebay listings --limit {limit} --offset {offset + limit}"} if offset + limit < page.get("total", 0) else {})})
