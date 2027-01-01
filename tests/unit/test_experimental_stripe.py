"""`co stripe` payments and invoices (#4210), offline: an account that remembers, with invented people."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
CREATE = ["invoice", "create", "cus_1", "--item", "Design work", "--amount", "1200.00", "--currency", "AUD", "--due-days", "14"]


@pytest.fixture
def account(monkeypatch):
    """Stripe, reduced to one customer. account.posts holds each write, account.seen the answers kept by key."""
    account = SimpleNamespace(posts=[], seen={}, invoices={}, payments=[], broken=None,
                              customer={"id": "cus_1", "name": "Anna", "email": "anna@example.com", "livemode": True})

    def write(path, form):
        if path == "invoices":
            made = {"id": f"in_{len(account.invoices) + 1}", "status": "draft", "livemode": True, "customer_name": "Anna",
                    "customer_email": account.customer["email"], "collection_method": form["collection_method"],
                    "currency": form["currency"], "total": 0, "amount_due": 0, "due_date": 1798800000,
                    "lines": {"data": [], "has_more": False}}
            account.invoices[made["id"]] = made
        elif path == "invoiceitems":
            made = account.invoices[form["invoice"]]
            made["lines"]["data"].append({"description": form["description"], "amount": form["amount"]})
            made["total"] = made["amount_due"] = made["total"] + form["amount"]
        else:
            made = account.invoices[path.split("/")[1]]
            made["status"] = "open"
        return json.loads(json.dumps(made))

    def respond(method, url, headers=None, params=None, data=None, **kwargs):
        path = url.removeprefix("https://api.stripe.com/v1/")
        assert headers["Authorization"] == "Bearer rk_live_secret"
        if account.broken and path.endswith(account.broken):
            raise httpx.ConnectError("gone")
        if method == "POST":
            name = headers["Idempotency-Key"]
            if name in account.seen:
                return httpx.Response(200, json=account.seen[name], headers={"Idempotent-Replayed": "true"})
            account.posts.append((path, data))
            account.seen[name] = write(path, data)
            return httpx.Response(200, json=account.seen[name])
        if path == "payment_intents":
            return httpx.Response(200, json={"data": account.payments, "has_more": bool(account.payments)})
        found = account.customer if path == "customers/cus_1" else account.invoices.get(path.split("/")[-1])
        return httpx.Response(200, json=found) if found else httpx.Response(404, json={"error": {"message": "No such object"}})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "rk_live_secret")
    return account


def stripe(*args):
    result = runner.invoke(app, ["stripe", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["stripe", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_create_previews_who_and_how_much_and_writes_nothing(account):
    preview = stripe(*CREATE)
    assert preview["body"] == {"to": {"name": "Anna", "email": "anna@example.com"}, "item": "Design work",
                               "total": "1200.00 AUD", "due_days": 14}
    assert "(live)" in preview["preview"]
    assert account.posts == []


def test_create_makes_a_draft_that_asks_for_payment_and_never_advances_by_itself(account):
    made = stripe(*CREATE, "--yes")
    assert (made["status"], made["total"], made["next"]) == ("draft", "1200.00 AUD", "co stripe invoice send in_1")
    draft, item = account.posts
    assert draft[1]["collection_method"] == "send_invoice" and draft[1]["auto_advance"] == "false"
    assert item[1]["amount"] == 120000 and item[1]["invoice"] == "in_1"


def test_the_same_command_twice_gives_the_same_invoice_and_says_so(account):
    stripe(*CREATE, "--yes")
    again = stripe(*CREATE, "--yes")
    assert again["invoice"] == "in_1" and "Nothing new" in again["note"]
    assert len(account.invoices) == 1
    assert stripe(*CREATE, "--another", "2", "--yes")["invoice"] == "in_2"


def test_a_connection_lost_halfway_is_finished_by_running_it_again(account):
    account.broken = "invoiceitems"
    assert runner.invoke(app, ["stripe", *CREATE, "--yes"]).exit_code != 0
    account.broken = None
    made = stripe(*CREATE, "--yes")
    assert (made["invoice"], made["total"]) == ("in_1", "1200.00 AUD")
    assert "note" not in made


def test_a_draft_that_was_deleted_since_is_not_offered_again(account):
    stripe(*CREATE, "--yes")
    account.invoices.clear()
    assert "--another 2" in refused(*CREATE, "--yes")


@pytest.mark.parametrize("amount,currency,said", [
    ("0", "aud", "not an amount"), ("-5", "aud", "not an amount"), ("1,200", "aud", "not an amount"),
    ("nan", "aud", "not an amount"), ("12.5", "jpy", "0 decimals"), ("1.005", "aud", "2 decimals"),
    ("5", "dollars", "not a currency code")])
def test_what_is_not_an_amount_of_money_is_refused_before_anything_is_asked(monkeypatch, amount, currency, said):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: pytest.fail("asked Stripe"))
    assert said in refused("invoice", "create", "cus_1", "--item", "x", f"--amount={amount}", "--currency", currency)


@pytest.mark.parametrize("currency,units", [("jpy", 1200), ("aud", 120000), ("kwd", 1200000)])
def test_the_amount_is_counted_in_the_smallest_unit_of_its_currency(account, currency, units):
    stripe("invoice", "create", "cus_1", "--item", "x", "--amount", "1200", "--currency", currency, "--yes")
    assert account.posts[1][1]["amount"] == units


def test_a_customer_without_an_email_address_gets_no_draft(account):
    account.customer["email"] = None
    assert "no email address" in refused(*CREATE, "--yes")
    assert account.posts == []


def test_send_previews_first_then_sends_once(account):
    stripe(*CREATE, "--yes")
    preview = stripe("invoice", "send", "in_1")
    assert preview["target"] == {"email": "anna@example.com"} and "no longer be edited" in preview["note"]
    assert len(account.posts) == 2
    assert stripe("invoice", "send", "in_1", "--yes")["result"] == "Sent."
    assert "no second email" in stripe("invoice", "send", "in_1", "--yes")["result"]
    assert [path for path, _ in account.posts].count("invoices/in_1/send") == 1


@pytest.mark.parametrize("change,said", [
    ({"collection_method": "charge_automatically"}, "saved card"), ({"status": "paid"}, "it is paid"),
    ({"status": "void"}, "it is void"), ({"amount_due": 0}, "nothing to pay"), ({"customer_email": None}, "no email")])
def test_an_invoice_that_should_not_go_out_is_refused(account, change, said):
    stripe(*CREATE, "--yes")
    account.invoices["in_1"].update(change)
    assert said in refused("invoice", "send", "in_1", "--yes")
    assert len(account.posts) == 2


def test_payments_are_short_in_real_money_and_carry_no_client_secret(account):
    account.payments = [{"id": "pi_1", "created": 1798800000, "livemode": True, "status": "succeeded", "amount": 5000,
                         "currency": "jpy", "client_secret": "pi_1_secret_x", "customer": "cus_1", "description": "Logo", "receipt_email": "receipt@example.com",
                         "latest_charge": {"amount_refunded": 1000, "billing_details": {"name": "Anna", "email": "billing@example.com"}}},
                        {"id": "pi_2", "created": 1798800000, "livemode": True, "status": "requires_payment_method",
                         "amount": 999, "currency": "usd", "latest_charge": None}]
    page = stripe("payments", "--limit", "2")
    assert page["next"] == "co stripe payments --limit 2 --after pi_2"
    first, second = page["payments"]
    assert (first["amount"], first["refunded"], first["customer"]) == ("5000 JPY", "1000 JPY", "cus_1")
    assert all(value not in json.dumps(page) for value in ("Anna", "billing@example.com", "receipt@example.com"))
    assert (second["amount"], second["status"]) == ("9.99 USD", "requires_payment_method")
    assert "secret" not in json.dumps(page)
