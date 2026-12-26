"""Stripe on your own account: read it, and send an invoice in two steps (#4210). No refund, payout or charge."""

import hashlib
import re
from datetime import datetime, timezone
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group, key, mutation, request, segment

stripe_app = group(
    "stripe",
    "Stripe: read payments, customers, invoices and subscriptions, and send an invoice in two steps.",
    "save STRIPE_API_KEY with co env set --secret. A restricted key is enough: Read on Customers, Invoices, "
    "Subscriptions, PaymentIntents and Charges to read, and Write on Invoices to create and send",
    "payments --limit 10",
)
invoice_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, epilog="Example: co stripe invoice show <invoice-id>",
                          help="One invoice: create makes a draft, show reads it, send emails it. Changes nothing without --yes.")
stripe_app.add_typer(invoice_app, name="invoice")

API = "https://api.stripe.com/v1/"
# Stripe counts in the smallest unit of a currency, which is not always a hundredth.
NO_DECIMALS = "bif clp djf gnf jpy kmf krw mga pyg rwf vnd vuv xaf xof xpf".split()
THREE_DECIMALS = "bhd jod kwd omr tnd".split()

REPEATED = "Nothing new was made: this is the invoice from the same command in the last day."

Limit = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size")
After = typer.Option(None, help="Last object ID from the previous page; starting_after")
InvoiceId = typer.Argument(..., help="Invoice ID, in_..., from co stripe invoices")
Yes = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _stripe(path: str, **kwargs):
    return request(API + path, token=key("STRIPE_API_KEY"), **kwargs)


def _post(path: str, form: dict, once: str) -> tuple:
    """The answer, and whether it is an old one: for a day Stripe answers a repeated key with the first result."""
    name = "co-" + hashlib.sha256(once.encode()).hexdigest()
    headers = {"Idempotency-Key": name, "Content-Type": "application/x-www-form-urlencoded"}  # also when form is empty
    response = _stripe(path, method="POST", form=form, headers=headers, whole=True)
    return response.json(), response.headers.get("idempotent-replayed") == "true"


def _decimals(currency: str) -> int:
    return 0 if currency in NO_DECIMALS else 3 if currency in THREE_DECIMALS else 2


def _money(units: Optional[int], currency: str) -> Optional[str]:
    places = _decimals(currency)
    return None if units is None else f"{units / 10 ** places:.{places}f} {currency.upper()}"


def _units(amount: str, currency: str) -> int:
    places = _decimals(currency)
    if not re.fullmatch(r"\d+(\.\d+)?", amount) or not float(amount):
        raise ExperimentError(f"--amount {amount} is not an amount. Next: write it plainly, such as --amount 1200.50")
    whole, _, part = amount.partition(".")
    if len(part) > places:
        raise ExperimentError(f"{currency.upper()} has {places} decimals, so --amount {amount} is too fine. "
                              "Next: round it")
    return int(whole + part.ljust(places, "0"))


def _day(seconds: Optional[int]) -> Optional[str]:
    return None if seconds is None else datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%d")


def _mode(thing: dict) -> str:
    return "live" if thing["livemode"] else "sandbox"


def _invoice(raw: dict) -> dict:
    lines, currency = raw["lines"], raw["currency"]
    return {
        "invoice": raw["id"], "number": raw.get("number"), "status": raw["status"], "mode": _mode(raw),
        "to": {"name": raw.get("customer_name"), "email": raw.get("customer_email")},
        "items": [{"item": line.get("description"), "amount": _money(line["amount"], currency)} for line in lines["data"]],
        **({"more_items": True} if lines.get("has_more") else {}),
        "total": _money(raw["total"], currency), "to_pay": _money(raw["amount_due"], currency),
        "due": _day(raw.get("due_date")), "link": raw.get("hosted_invoice_url"),
    }


def _customer(identifier: str) -> dict:
    found = _stripe(f"customers/{segment(identifier)}")
    if found.get("deleted"):
        raise ExperimentError(f"Customer {identifier} was deleted in Stripe. Next: co stripe customers")
    if not found.get("email"):
        raise ExperimentError(f"Customer {identifier} has no email address, and Stripe sends invoices by email. "
                              "Next: add it in the Stripe Dashboard, then run this again")
    return found


def _why_not(raw: dict) -> Optional[str]:
    """What is in the way of sending this invoice. One that charges automatically would take money, not ask for it."""
    if raw["status"] not in ("draft", "open"):
        return f"it is {raw['status']}"
    if raw["collection_method"] != "send_invoice":
        return "it charges the customer's saved card instead of asking them to pay"
    if not raw.get("customer_email"):
        return "its customer has no email address"
    if raw["amount_due"] <= 0:
        return "there is nothing to pay on it"
    return None


def register_list(kind: str):
    @stripe_app.command(kind, epilog=f"Example: co stripe {kind} --limit 10")
    def listing(limit: int = Limit, after: Optional[str] = After):
        """Read a Stripe object page; use has_more and after to continue. Amounts are in the smallest unit, such as cents. Read-only."""
        emit(_stripe(kind, params={"limit": limit, "starting_after": after}))


for _kind in ("customers", "invoices", "subscriptions"):
    register_list(_kind)


@stripe_app.command("payments", epilog="Example: co stripe payments --limit 10")
def payments(limit: int = Limit, after: Optional[str] = After):
    """List payments, newest first: who, how much, whether it succeeded, what was refunded. Needs a key that reads PaymentIntents and Charges. Read-only."""
    page = _stripe("payment_intents", params={"limit": limit, "starting_after": after, "expand[]": "data.latest_charge"})
    rows = []
    for one in page["data"]:
        charge, currency = one.get("latest_charge") or {}, one["currency"]
        payer = charge.get("billing_details") or {}
        rows.append({
            "payment": one["id"], "date": _day(one["created"]), "mode": _mode(one), "status": one["status"],
            "amount": _money(one["amount"], currency), "refunded": _money(charge.get("amount_refunded", 0), currency),
            "disputed": charge.get("disputed", False), "failure": charge.get("failure_message"),
            "from": {"name": payer.get("name"), "email": payer.get("email") or one.get("receipt_email")},
            "customer": one.get("customer"), "description": one.get("description"),
        })
    more = page["has_more"] and rows
    emit({"payments": rows, **({"next": f"co stripe payments --limit {limit} --after {rows[-1]['payment']}"} if more else {})})


@invoice_app.command("show", epilog="Example: co stripe invoice show <invoice-id>")
def show(invoice: str = InvoiceId):
    """Print one invoice: its status, customer, items, total, due date and payment link. Read-only."""
    emit(_invoice(_stripe(f"invoices/{segment(invoice)}")))


@invoice_app.command("create", epilog='Example: co stripe invoice create <customer-id> --item "Design work" --amount 1200.00 '
                                      "--currency aud --due-days 14 --yes")
def create(
    customer: str = typer.Argument(..., help="Customer ID, cus_..., from co stripe customers"),
    item: str = typer.Option(..., help="What it is for, as the customer reads it"),
    amount: str = typer.Option(..., help="The price in whole units, such as 1200.00"),
    currency: str = typer.Option(..., help="Three letters, such as aud"),
    due_days: int = typer.Option(30, min=0, max=365, help="Days until it is due"),
    another: str = typer.Option("", help="Any word, to make a second invoice exactly like one made in the last day"),
    yes: bool = Yes,
):
    """Creates a draft invoice with one item, only with --yes. The customer gets nothing until co stripe invoice send. Needs a key that writes Invoices."""
    currency = currency.lower()
    if not re.fullmatch("[a-z]{3}", currency):
        raise ExperimentError(f"--currency {currency} is not a currency code. Next: use three letters, such as aud")
    units = _units(amount, currency)
    found = _customer(customer)
    body = {"to": {"name": found.get("name"), "email": found["email"]}, "item": item, "total": _money(units, currency),
            "due_days": due_days}
    if not mutation(yes, f"Create a draft invoice in Stripe ({_mode(found)})", body, target={"customer": found["id"]},
                    note="Only a draft: nothing reaches the customer, and it can be edited or deleted in the Dashboard."):
        return
    once = "\n".join(["invoice", customer, item, str(units), currency, str(due_days), another])
    draft, _ = _post("invoices", {"customer": customer, "collection_method": "send_invoice", "days_until_due": due_days,
                                  "auto_advance": "false", "currency": currency}, once)
    _, repeated = _post("invoiceitems", {"customer": customer, "invoice": draft["id"], "amount": units,
                                         "currency": currency, "description": item}, once + "\nitem")
    try:
        answer = _invoice(_stripe(f"invoices/{segment(draft['id'])}"))
    except ExperimentError as error:
        if repeated and error.status == 404:
            raise ExperimentError(f"The same command made {draft['id']} in the last day, and it is deleted now. "
                                  "Next: add --another 2 to make a new one") from None
        raise
    if repeated:
        answer["note"] = f"{REPEATED} For a second one, add --another 2."
    emit({**answer, "next": f"co stripe invoice {'send' if answer['status'] == 'draft' else 'show'} {draft['id']}"})


@invoice_app.command("send", epilog="Example: co stripe invoice send <invoice-id> --yes")
def send(invoice: str = InvoiceId, yes: bool = Yes):
    """Sends an invoice to its customer by email, only with --yes. The first time it also makes the amount final. Needs a key that writes Invoices."""
    raw = _stripe(f"invoices/{segment(invoice)}")
    if problem := _why_not(raw):
        raise ExperimentError(f"Invoice {invoice} cannot be sent: {problem}. Next: co stripe invoice show {invoice}")
    note = ("This asks a person for money. The email cannot be taken back; an invoice sent by mistake can be voided "
            "in the Dashboard.")
    note += " Stripe makes the invoice final, and its amounts can no longer be edited." if raw["status"] == "draft" else \
        " It is already final and open, so this is a reminder."
    if raw["livemode"] is False:
        note += " This is a sandbox, where Stripe sends no email."
    if not mutation(yes, "Send this invoice by email", _invoice(raw), target={"email": raw["customer_email"]}, note=note):
        return
    once = "\n".join(["send", raw["id"], raw["customer_email"], str(raw["amount_due"])])
    sent, repeated = _post(f"invoices/{segment(invoice)}/send", {}, once)
    result = "Already sent in the last day, so no second email went out." if repeated else \
        "Sandbox: marked as sent, no email went out." if not sent["livemode"] else "Sent."
    emit({"result": result, **_invoice(sent)})
