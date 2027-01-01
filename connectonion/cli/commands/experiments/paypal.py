"""PayPal on your own account: read it, and send an invoice in two steps (#4254). No payout, refund or dispute answer."""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Optional
from urllib.parse import parse_qs, urlparse

import httpx
import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, cache_name, emit, forget_token, group, key, mutation, request, segment, with_cached_token

paypal_app = group(
    "paypal",
    "PayPal: read payments, invoices and disputes, and send an invoice in two steps.",
    "make an app at developer.paypal.com, tick Transaction search, Invoicing and Customer disputes in it, and save "
    "PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET with co env set --secret. --sandbox uses PAYPAL_SANDBOX_CLIENT_ID and "
    "PAYPAL_SANDBOX_CLIENT_SECRET instead, from an app on the dashboard's Sandbox side",
    "transactions --since 2026-12-01",
)
invoice_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, epilog="Example: co paypal invoice show <invoice-id>",
                          help="One invoice: create makes a draft, show reads it, send emails it. Changes nothing without --yes.")
paypal_app.add_typer(invoice_app, name="invoice")

INVOICES = "v2/invoicing/invoices"
SECONDS = "%Y-%m-%dT%H:%M:%SZ"
MOVED = {"S": "completed", "P": "pending", "D": "denied", "V": "reversed"}
STATUSES = {"unpaid": ["SENT", "UNPAID", "PARTIALLY_PAID", "PAYMENT_PENDING", "SHARED"], "draft": ["DRAFT", "SCHEDULED"],
            "paid": ["PAID", "MARKED_AS_PAID", "PAID_EXTERNAL"],
            "refunded": ["REFUNDED", "PARTIALLY_REFUNDED", "MARKED_AS_REFUNDED", "REFUNDED_EXTERNAL"],
            "cancelled": ["CANCELLED", "AUTO_CANCELLED"]}
STATES = {"to-answer": "REQUIRED_ACTION", "waiting": "REQUIRED_OTHER_PARTY_ACTION", "in-review": "UNDER_PAYPAL_REVIEW",
          "resolved": "RESOLVED"}
Status = Enum("Status", {name: name for name in STATUSES}, type=str)
State = Enum("State", {name: name for name in STATES}, type=str)

Sandbox = typer.Option(False, "--sandbox", help="Use PayPal's test server, with its own client ID and secret")
Page = typer.Option(1, "--page", min=1, help="Which page")
InvoiceId = typer.Argument(..., help="Invoice ID, INV2-..., from co paypal invoices")
Yes = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _paypal(path: str, sandbox: bool, **kwargs):
    host = "https://api-m.sandbox.paypal.com/" if sandbox else "https://api-m.paypal.com/"
    client, secret = (key(f"PAYPAL_{'SANDBOX_' if sandbox else ''}CLIENT_{part}") for part in ("ID", "SECRET"))
    fetch = lambda: request(host + "v1/oauth2/token", method="POST", form={"grant_type": "client_credentials"},  # noqa: E731
                            auth=httpx.BasicAuth(client, secret))
    try:
        # A 401 did nothing, so running it again with a new token is safe for a write too.
        return with_cached_token(cache_name("paypal", client), fetch, lambda token: request(host + path, token=token, **kwargs), retry=True)
    except ExperimentError as error:
        if error.status != 403:
            raise
        forget_token(cache_name("paypal", client))  # a token keeps the permissions it was made with until it expires
        raise ExperimentError(f"{str(error).splitlines()[0]}\nPayPal gives an app only the features ticked in it. Next: tick "
                              "Transaction search, Invoicing or Customer disputes in the app at developer.paypal.com and "
                              "run this again; the old token is dropped", status=403) from None


def _again(command: str, sandbox: bool) -> str:
    return f"co paypal {command}{' --sandbox' if sandbox else ''}"


def _money(amount: Optional[dict]) -> Optional[str]:
    return None if not amount else f"{amount['value']} {amount['currency_code']}"


def _name(person: dict) -> Optional[str]:
    name = person.get("name") or person.get("payer_name") or {}
    return person.get("business_name") or name.get("full_name") or name.get("alternate_full_name") \
        or " ".join(filter(None, [name.get("given_name"), name.get("surname")])) or None


def _amount(amount: str, currency: str) -> str:
    if not re.fullmatch(r"\d+(\.\d+)?", amount) or not float(amount):
        raise ExperimentError(f"--amount {amount} is not an amount. Next: write it plainly, such as --amount 1200.50")
    places = 0 if currency in ("HUF", "JPY", "TWD") else 2
    whole, _, part = amount.partition(".")
    if len(part) > places:
        raise ExperimentError(f"PayPal takes {places} decimals for {currency}, so {amount} is too fine. Next: round it")
    return f"{whole}.{part.ljust(2, '0')}" if places else whole


def _masked_email(address: Optional[str]) -> Optional[str]:
    """Give a hint for checking the recipient without printing the billing record."""
    if not address:
        return None
    local, _, domain = address.rpartition("@")
    if not local or not domain or "@" in local:
        return None
    initial = local[0] if len(local) > 1 else ""
    return f"{initial}***@{domain}"


def _invoice(raw: dict) -> dict:
    detail = raw["detail"]
    recipients = raw.get("primary_recipients") or []
    copies = [_masked_email(address) for address in raw.get("additional_recipients") or []]
    more = {"items": [{"item": one["name"], "quantity": one["quantity"], "price": _money(one["unit_amount"])}
                      for one in raw["items"]]} if raw.get("items") else {}
    return {
        "invoice": raw["id"], "number": detail.get("invoice_number"), "status": raw["status"],
        "to": [_masked_email((one.get("billing_info") or {}).get("email_address")) for one in recipients],
        **({"copy_to": copies} if copies else {}), **more,
        "total": _money(raw.get("amount")), "to_pay": _money(raw.get("due_amount")),
        "date": detail.get("invoice_date"), "due": (detail.get("payment_term") or {}).get("due_date"),
        "link": (detail.get("metadata") or {}).get("recipient_view_url"),
    }


def _moved(raw: dict) -> dict:
    info, payer = raw["transaction_info"], raw.get("payer_info") or {}
    status = info.get("transaction_status")
    return {
        "transaction": info["transaction_id"], "date": info.get("transaction_initiation_date"),
        "amount": _money(info.get("transaction_amount")), "fee": _money(info.get("fee_amount")),
        "status": MOVED.get(status, status), "type": info.get("transaction_event_code"),
        "with": {"name": _name(payer), "email": payer.get("email_address")},
        "about": info.get("transaction_subject") or info.get("transaction_note"), "invoice": info.get("invoice_id"),
    }


@paypal_app.command("transactions", epilog="Example: co paypal transactions --since 2026-12-01")
def transactions(
    since: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], help="First day, such as 2026-12-01; 30 days ago if left out"),
    limit: int = typer.Option(100, "--limit", "-n", min=1, max=500, help="Page size"),
    page: int = Page, sandbox: bool = Sandbox,
):
    """List what moved in your balance: who, how much, the fee. Money in is positive, money out negative. PayPal reads 31 days at a time and can be three hours behind. Read-only."""
    now = datetime.now(timezone.utc)
    start = (since or now - timedelta(days=30)).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
    if start > now:
        raise ExperimentError("--since is in the future. Next: co paypal transactions")
    end = min(start + timedelta(days=31), now)
    last = end if end == now else end - timedelta(seconds=1)
    answer = _paypal("v1/reporting/transactions", sandbox, params={
        "start_date": start.strftime(SECONDS), "end_date": last.strftime(SECONDS), "page_size": limit, "page": page,
        "fields": "transaction_info,payer_info"})
    pages = answer.get("total_pages") or 1
    rest = f"{start:%Y-%m-%d} --page {page + 1}" if page < pages else f"{end:%Y-%m-%d}" if end < now else None
    emit({"from": f"{start:%Y-%m-%d}", "to": f"{last:%Y-%m-%d}", "page": page, "pages": pages,
          "complete_until": answer.get("last_refreshed_datetime"),
          "transactions": [_moved(one) for one in answer.get("transaction_details") or []],
          **({"next": _again(f"transactions --limit {limit} --since {rest}", sandbox),
              "note": "These are not all of them: next has more."} if rest else {})})


@paypal_app.command("invoices", epilog="Example: co paypal invoices --status unpaid")
def invoices(status: Optional[Status] = typer.Option(None, help="Only these; all if left out"),
             limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size"), page: int = Page, sandbox: bool = Sandbox):
    """List invoices: number, who it is for, total, what is left to pay, due date. Read-only."""
    found = _paypal("v2/invoicing/search-invoices", sandbox, method="POST", body={"status": STATUSES[status.value]} if status else {},
                    params={"page": page, "page_size": limit, "total_required": "true"})
    command = f"invoices{f' --status {status.value}' if status else ''} --limit {limit} --page {page + 1}"
    emit({"total": found.get("total_items"), "invoices": [_invoice(one) for one in found.get("items") or []],
          **({"next": _again(command, sandbox)} if page < (found.get("total_pages") or 1) else {})})


@paypal_app.command("disputes", epilog="Example: co paypal disputes --state to-answer")
def disputes(
    state: Optional[State] = typer.Option(None, help="to-answer: it is your turn; waiting: the buyer's; in-review: PayPal's"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=50, help="Page size"),
    after: Optional[str] = typer.Option(None, help="The token from the last page's next"), sandbox: bool = Sandbox,
):
    """List disputes from the last 180 days: why, how much, whose turn it is, and the last day to answer. Read-only."""
    found = _paypal("v1/customer/disputes", sandbox, params={
        "page_size": limit, "next_page_token": after, "dispute_state": STATES[state.value] if state else None})
    rows = [{"dispute": one["dispute_id"], "reason": one.get("reason"), "amount": _money(one.get("dispute_amount")),
             "status": one.get("status"), "stage": one.get("dispute_life_cycle_stage"),
             "answer_by": one.get("seller_response_due_date"), "opened": one.get("create_time")}
            for one in found.get("items") or []]
    link = next((one["href"] for one in found.get("links") or [] if one["rel"] == "next"), "")
    token = parse_qs(urlparse(link).query).get("next_page_token")
    command = f"disputes{f' --state {state.value}' if state else ''} --limit {limit} --after "
    emit({"disputes": rows, **({"next": _again(command + token[0], sandbox)} if token else {})})


@paypal_app.command("dispute", epilog="Example: co paypal dispute <dispute-id>")
def dispute(identifier: str = typer.Argument(..., metavar="DISPUTE", help="Dispute ID, PP-..., from co paypal disputes"),
            sandbox: bool = Sandbox):
    """Print one dispute as PayPal gives it: the payment, the messages, the evidence so far and the ways to answer. Answer it on paypal.com. Read-only."""
    emit(_paypal(f"v1/customer/disputes/{segment(identifier)}", sandbox))


@invoice_app.command("show", epilog="Example: co paypal invoice show <invoice-id>")
def show(invoice: str = InvoiceId, sandbox: bool = Sandbox):
    """Print one invoice: its status, customer, items, total, due date and payment link. Read-only."""
    emit(_invoice(_paypal(f"{INVOICES}/{segment(invoice)}", sandbox)))


def _made_before(memo: str, sandbox: bool) -> Optional[dict]:
    """The invoice the same command made in the last day, if any: PayPal does not promise to refuse a repeat itself."""
    now = datetime.now(timezone.utc)
    span = {"start": (now - timedelta(days=1)).strftime(SECONDS), "end": now.strftime(SECONDS)}
    found = _paypal("v2/invoicing/search-invoices", sandbox, method="POST", body={"memo": memo, "creation_date_range": span})
    for one in found.get("items") or []:
        whole = _paypal(f"{INVOICES}/{segment(one['id'])}", sandbox)
        if whole["detail"].get("memo") == memo and whole["status"] not in STATUSES["cancelled"]:
            return whole
    return None


@invoice_app.command("create", epilog='Example: co paypal invoice create --to sam@example.com --item "Design work" --amount 1200 --currency AUD --yes')
def create(
    to: str = typer.Option(..., help="The customer's email address"),
    item: str = typer.Option(..., help="What it is for, as the customer reads it; at most 200 characters"),
    amount: str = typer.Option(..., help="The price in whole units, such as 1200.00"),
    currency: str = typer.Option(..., help="Three letters, such as AUD"),
    due_days: int = typer.Option(30, min=0, max=365, help="Days until it is due, from today"),
    another: str = typer.Option("", help="Any word, to make a second invoice exactly like one made in the last day"),
    yes: bool = Yes, sandbox: bool = Sandbox,
):
    """Creates a draft invoice with one item, only with --yes. The customer gets nothing until co paypal invoice send."""
    currency = currency.upper()
    if not re.fullmatch("[A-Z]{3}", currency):
        raise ExperimentError(f"--currency {currency} is not a currency code. Next: use three letters, such as AUD")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", to):
        raise ExperimentError(f"--to {to} is not an email address. Next: use one such as sam@example.com")
    price, due = _amount(amount, currency), (date.today() + timedelta(days=due_days)).isoformat()
    if not mutation(yes, f"Create a draft invoice in PayPal ({'sandbox' if sandbox else 'live'})",
                    {"item": item, "total": f"{price} {currency}", "due": due}, target={"email": to},
                    note="Only a draft: nothing reaches the customer, and it can be edited or deleted on paypal.com."):
        return
    once = "\n".join([to.lower(), item, price, currency, str(due_days), another])
    memo = "co " + hashlib.sha256(once.encode()).hexdigest()[:24]
    made, note = _made_before(memo, sandbox), {}
    if made:
        note = {"note": "Nothing new was made: the same command made this in the last day. For a second one, add --another 2."}
    else:
        answer = _paypal(INVOICES, sandbox, method="POST", body={
            "detail": {"currency_code": currency, "memo": memo, "payment_term": {"due_date": due}},
            "primary_recipients": [{"billing_info": {"email_address": to}}],
            "items": [{"name": item, "quantity": "1", "unit_of_measure": "AMOUNT",
                       "unit_amount": {"currency_code": currency, "value": price}}]})
        identifier = answer.get("id") or answer["href"].rsplit("/", 1)[-1]  # PayPal may answer with only a link
        made = _paypal(f"{INVOICES}/{segment(identifier)}", sandbox)
    step = "send" if made["status"] == "DRAFT" else "show"
    emit({**_invoice(made), **note, "next": _again(f"invoice {step} {made['id']}", sandbox)})


@invoice_app.command("send", epilog="Example: co paypal invoice send <invoice-id> --yes")
def send(invoice: str = InvoiceId, yes: bool = Yes, sandbox: bool = Sandbox):
    """Sends a draft invoice to its customer by email, only with --yes. The preview shows masked addresses, the total and the due date."""
    path = f"{INVOICES}/{segment(invoice)}"
    raw = _paypal(path, sandbox)
    summary = _invoice(raw)
    who = summary["to"] + summary.get("copy_to", [])
    if raw["status"] in STATUSES["unpaid"]:
        return emit({"result": "Already sent, so no second email went out.", **_invoice(raw)})
    if raw["status"] != "DRAFT" or not any(summary["to"]):
        problem = "it has no email address on it" if raw["status"] == "DRAFT" else f"it is {raw['status'].lower()}, not a draft"
        raise ExperimentError(f"Invoice {invoice} cannot be sent: {problem}. Next: " + _again(f"invoice show {invoice}", sandbox))
    note = ("This asks a person for money. The email goes out at once, or on the invoice's date if that is still to come. "
            "It cannot be taken back; an unpaid invoice can be cancelled on paypal.com.")
    if not mutation(yes, f"Send this invoice by email ({'sandbox' if sandbox else 'live'})", summary,
                    target={"email": who}, note=note):
        return
    _paypal(f"{path}/send", sandbox, method="POST", body={"send_to_recipient": True, "send_to_invoicer": False})
    sent = _paypal(path, sandbox)
    emit({"result": "Scheduled for its date." if sent["status"] == "SCHEDULED" else "Sent.", **_invoice(sent)})
