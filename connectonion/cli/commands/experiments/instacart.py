"""Turn a shopping list into an Instacart page where the person picks a shop and pays (#4346).

Instacart Developer Platform: https://docs.instacart.com/developer_platform_api
"""

import re

import typer

from .api import ExperimentError, emit, group, key, mutation, request

LIVE, TEST = "https://connect.instacart.com", "https://connect.dev.instacart.tools"
DIETS = ["ORGANIC", "GLUTEN_FREE", "FAT_FREE", "VEGAN", "KOSHER", "SUGAR_FREE", "LOW_FAT"]
# Instacart's list. With any other unit it can't match the quantity.
UNITS = set("""cup,cups,c,fl oz can,fl oz container,fl oz jar,fl oz pouch,fl oz ounce,gallon,gallons,gal,gals,milliliter,
millilitre,milliliters,millilitres,ml,mls,liter,litre,liters,litres,l,pint,pints,pt,pts,pt container,quart,quarts,qt,qts,
tablespoon,tablespoons,tb,tbs,teaspoon,teaspoons,ts,tsp,tspn,gram,grams,g,gs,kilogram,kilograms,kg,kgs,lb bag,lb can,
lb container,per lb,ounce,ounces,oz,ounces bag,oz bag,ounces can,oz can,ounces container,oz container,pound,pounds,lb,lbs,
bunch,bunches,can,cans,each,ears,head,heads,large,lrg,lge,lg,medium,med,md,package,packages,packet,small,sm,small ears,
small head,small heads""".replace("\n", "").split(","))

instacart_app = group(
    "instacart",
    "Instacart (United States and Canada): turn a shopping list into a page where the person picks a shop, checks the "
    "cart and pays.",
    "make an API key in the Instacart Developer Dashboard, then co env set INSTACART_API_KEY <key> --secret. "
    "A development key works only with --test",
    'list "whole milk=1 gallon" "eggs=12" "bananas"',
)
Test = typer.Option(False, "--test", help="Use Instacart's development server, with a development key")


def _item(text: str) -> dict:
    """'whole milk=1 gallon' as Instacart's line item. No quantity means one; no unit means pieces."""
    name, given, amount = text.partition("=")
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(.*?)\s*", amount) if given else re.fullmatch(r"(1)()", "1")
    if not name.strip() or not found or float(found[1]) == 0:
        raise ExperimentError(f"{text!r} is not an item. Next: write it like \"whole milk=1 gallon\", \"eggs=12\" or \"bananas\"")
    unit = found[2].lower() or "each"
    if unit not in UNITS:
        raise ExperimentError(f"Instacart doesn't know the unit {unit!r}. Next: use each, package, can, bunch, lb, oz, kg, "
                              "g, gallon, liter or ml")
    return {"name": name.strip(), "line_item_measurements": [{"quantity": float(found[1]), "unit": unit}]}


@instacart_app.command("list", epilog='Example: co instacart list "whole milk=1 gallon" "eggs=12" "bananas" --yes')
def make_list(items: list[str] = typer.Argument(..., help='What to buy, one per argument: "eggs=12", "flour=2 lb"'),
              title: str = typer.Option("Shopping list", help="Title of the page"),
              diet: list[str] = typer.Option([], help="Match only these, for every item; repeat it. " + ", ".join(DIETS)),
              days: int = typer.Option(30, min=1, max=365, help="Days until the page expires"),
              test: bool = Test,
              yes: bool = typer.Option(False, "--yes", help="Create the page")):
    """Show a shopping list as Instacart would read it; Creates the page with --yes. Nothing is ordered or paid."""
    if set(diet) - set(DIETS):
        raise ExperimentError(f"--diet takes: {', '.join(DIETS)}.")
    lines = [{**_item(item), **({"filters": {"health_filters": diet}} if diet else {})} for item in items]
    body = {"title": title, "link_type": "shopping_list", "expires_in": days, "line_items": lines}
    if not mutation(yes, "create a shopping list page", body,
                    note="Anyone with the link can read the list. A diet filter comes from shop data, so for an allergy "
                         "the person must read each label."):
        return
    answer = request(f"{TEST if test else LIVE}/idp/v1/products/products_link", token=key("INSTACART_API_KEY"),
                     method="POST", body=body)
    link = answer.get("products_link_url") if isinstance(answer, dict) else None
    if not str(link).startswith("https://"):
        raise ExperimentError("Instacart gave no link. Next: run the same command again")
    emit({"open_this": link, "items": len(lines), "next": "Give the person the link. They pick a shop, check that every item "
          "was matched rightly, add what they want to the cart and pay there."})


@instacart_app.command("shops", epilog="Example: co instacart shops 94103")
def shops(postcode: str = typer.Argument(..., help="US ZIP or Canadian postal code"),
          country: str = typer.Option("US", help="US or CA"), test: bool = Test):
    """List the shops that deliver through Instacart near a postal code. Read-only."""
    if country not in ("US", "CA"):
        raise ExperimentError("--country is US or CA. Instacart's interface covers no other country.")
    emit(request(f"{TEST if test else LIVE}/idp/v1/retailers", token=key("INSTACART_API_KEY"),
                 params={"postal_code": postcode, "country_code": country}))
