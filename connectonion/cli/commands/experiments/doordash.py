"""Fill a DoorDash cart through DoorDash's own CLI, dd-cli, and leave paying to the person (#4346).

Commands and options follow https://developer.doordash.com/en-US/docs/cli/reference/commands and the examples in
https://github.com/doordash-oss/doordash-cli. The order command is left out on purpose.
"""

import json
import re
import shutil
import subprocess
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

SECONDS = 120
KINDS = ["grocery", "convenience", "retail"]
# dd-cli requires a reason with every call and sends it to DoorDash, so it says nothing about the person.
WHY = "Fill a cart that the account holder will check and pay for."

doordash_app = group(
    "doordash",
    "DoorDash: find food or groceries, fill a cart, and get the link where the person checks and pays.",
    "join DoorDash's waitlist at developer.doordash.com, install dd-cli from "
    "github.com/doordash-oss/doordash-cli/releases (macOS on Apple silicon, Linux on x86_64), then dd-cli login",
    'search "pad thai"',
)
Store = typer.Argument(..., help="Store ID, from search or stores")
Cart = typer.Argument(..., help="Cart UUID, from add or cart")
Address = typer.Option(None, "--address", help="Address ID, from addresses; without it DoorDash uses the default one")
Yes = typer.Option(False, "--yes", help="Do it, instead of only showing what would happen")


def _dd(*args) -> dict:
    """dd-cli's JSON answer. What it writes to stderr, such as a sign-in problem, goes straight to ours."""
    program = shutil.which("dd-cli")
    if not program:
        raise ExperimentError("DoorDash's CLI, dd-cli, is not installed. Next: download it from "
                              "github.com/doordash-oss/doordash-cli/releases (the npm packages of that name aren't DoorDash's)")
    call = [program, "--json-output", *[str(arg) for arg in args if arg is not None], "--intent", WHY]
    try:
        done = subprocess.run(call, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=SECONDS, encoding="utf-8")
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from dd-cli in {SECONDS} seconds. Next: co doordash cart, to see what is in it")
    if done.returncode:
        raise ExperimentError(f"dd-cli stopped (exit {done.returncode}). {done.stdout.strip()[:300]}\n"
                              "Next: dd-cli login, if it asks you to sign in")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise ExperimentError("dd-cli's answer was not JSON. Next: update dd-cli") from None


def _id(value: str) -> str:
    """An ID can't start with a dash, or dd-cli would take it for an option."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
        raise ExperimentError(f"{value!r} is not an ID. Next: copy it from the last answer")
    return value


def _refused(answer) -> list:
    """item_errors, wherever the answer holds it: what DoorDash did not put in the cart."""
    if isinstance(answer, list):
        return [error for part in answer for error in _refused(part)]
    if not isinstance(answer, dict):
        return []
    return (answer.get("item_errors") or []) + [error for part in answer.values() for error in _refused(part)]


def _near(address: Optional[str]) -> list:
    return ["--address-id", _id(address)] if address else []


@doordash_app.command("addresses", epilog="Example: co doordash addresses")
def addresses():
    """List the delivery addresses saved in the account, with their IDs. Read-only."""
    emit(_dd("address", "list"))


@doordash_app.command("search", epilog='Example: co doordash search "pad thai"')
def search(query: str = typer.Argument(..., help="Dish or restaurant"), address: Optional[str] = Address,
           limit: int = typer.Option(5, "--limit", "-n", min=1, help="How many restaurants")):
    """Find restaurants that deliver a dish. For a supermarket use stores. Read-only."""
    emit(_dd("search", f"--query={query}", *_near(address), "--limit", limit))


@doordash_app.command("stores", epilog="Example: co doordash stores grocery")
def stores(kind: str = typer.Argument(..., help=", ".join(KINDS)), address: Optional[str] = Address):
    """List shops of one kind nearby that aren't restaurants. Read-only."""
    if kind not in KINDS:
        raise ExperimentError(f"KIND must be one of: {', '.join(KINDS)}.")
    emit(_dd("find-nearby-stores", "--vertical", kind, *_near(address)))


@doordash_app.command("menu", epilog="Example: co doordash menu STORE_ID  |  co doordash menu STORE_ID --find milk")
def menu(store: str = Store, find: Optional[str] = typer.Option(None, help="In a shop: look for this product instead"),
         item: Optional[str] = typer.Option(None, help="In a shop: one item's details, with its menu_id")):
    """Read a restaurant's menu, or with --find or --item the products of a shop. Read-only."""
    if item:
        return emit(_dd("item-details", "--store-id", _id(store), "--item-id", _id(item)))
    emit(_dd("find-items", "--store-id", _id(store), f"--query={find}") if find else _dd("menu", "--store-id", _id(store)))


@doordash_app.command("add", epilog='Example: co doordash add STORE_ID MENU_ID ITEM_ID --name "Whole milk" --count 2 --yes')
def add(store: str = Store, menu_id: str = typer.Argument(..., help="menu_id, from menu (in a shop, menu --item)"),
        item: str = typer.Argument(..., help="item_id, from menu"),
        name: str = typer.Option(..., help="The item's name, as menu shows it"),
        count: int = typer.Option(1, min=1, help="How many"),
        choices: Optional[str] = typer.Option(None, help='JSON list of options: [{"id":"9","name":"Mild","quantity":1}]'),
        cart: Optional[str] = typer.Option(None, help="Cart UUID to add to"), yes: bool = Yes):
    """Show one item as it would go into the cart; Changes the cart with --yes. Nothing is ordered."""
    line = {"item_id": item, "item_name": name, "quantity": count}
    if choices:
        try:
            line["nested_options"] = json.loads(choices)
        except ValueError:
            raise ExperimentError("--choices is not JSON. Next: co doordash add --help") from None
    call = ["cart", "add-items", "--store-id", _id(store), "--menu-id", _id(menu_id), "--items-json", json.dumps([line]),
            *(["--cart-uuid", _id(cart)] if cart else [])]
    if not mutation(yes, "add to the cart", line, note="It stays in the cart until someone orders or deletes it."):
        return
    answer = _dd(*call)
    if _refused(answer):
        raise ExperimentError(f"{name} did not go into the cart: {json.dumps(_refused(answer), ensure_ascii=False)[:400]}\n"
                              f"Next: co doordash menu {store}")
    emit(answer)


@doordash_app.command("cart", epilog="Example: co doordash cart  |  co doordash cart CART_UUID")
def cart(cart: Optional[str] = typer.Argument(None, help="Cart UUID; leave out to list every open cart")):
    """List the open carts, or read what is in one. Read-only."""
    emit(_dd("cart", "show", "--cart-uuid", _id(cart)) if cart else _dd("cart", "list"))


@doordash_app.command("empty", epilog="Example: co doordash empty CART_UUID --yes")
def empty(cart: str = Cart, yes: bool = Yes):
    """Show a cart; Deletes it with all its items with --yes."""
    if yes:
        return emit(_dd("cart", "delete", "--cart-uuid", _id(cart)))
    mutation(False, "delete this cart", _dd("cart", "show", "--cart-uuid", _id(cart)))


@doordash_app.command("checkout", epilog="Example: co doordash checkout CART_UUID")
def checkout(cart: str = Cart):
    """Read the full price of a cart and get the link where the person pays. Read-only: co can't order."""
    emit({"price": _dd("order", "preview", "--cart-uuid", _id(cart)),
          "pay_here": _dd("order", "checkout-url", "--cart-uuid", cart),
          "next": "Tell the person the shop, items, fees, address and total, and what was missing or swapped. They open the "
                  "link, check the cart and pay."})
