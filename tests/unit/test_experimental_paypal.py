"""`co paypal` (#4254), offline: an account that remembers, with invented people."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
CREATE = ["invoice", "create", "--to", "sam@example.com", "--item", "Design work", "--amount", "1200", "--currency", "aud"]


@pytest.fixture
def account(monkeypatch):
    """PayPal, reduced to one seller. account.asked holds (method, path, body or params), without the token requests."""
    account = SimpleNamespace(asked=[], tokens=[], invoices={}, answers={}, hosts=set(), cut=False, refuse=None, broken=False)

    def make(body):
        name = f"INV2-{len(account.invoices) + 1}"
        price = body["items"][0]["unit_amount"]
        account.invoices[name] = {**body, "id": name, "status": "DRAFT", "amount": price, "due_amount": price}
        return name

    def respond(method, url, headers=None, params=None, json=None, data=None, auth=None, **kwargs):
        host, path = url.removeprefix("https://").split("/", 1)
        account.hosts.add(host)
        if account.broken:
            raise httpx.ConnectError("gone")
        if path == "v1/oauth2/token":
            account.tokens.append(f"token-{len(account.tokens) + 1}")
            return httpx.Response(200, json={"access_token": account.tokens[-1], "expires_in": 32400})
        assert headers["Authorization"] == f"Bearer {account.tokens[-1]}"
        account.asked.append((method, path, json if method == "POST" else params))
        if account.refuse:
            return httpx.Response(account.refuse, json={"message": "Authorization failed due to insufficient permissions."})
        if path in account.answers:
            return httpx.Response(200, json=account.answers[path])
        if path == "v2/invoicing/search-invoices":
            found = [one for one in account.invoices.values() if json.get("memo", one["detail"]["memo"]) == one["detail"]["memo"]
                     and one["status"] in json.get("status", [one["status"]])]
            return httpx.Response(200, json={"items": found, "total_items": len(found), "total_pages": 1})
        name, _, act = path.removeprefix("v2/invoicing/invoices").strip("/").partition("/")
        if not name:
            name = make(json)
            if account.cut:
                raise httpx.ReadError("gone")
            return httpx.Response(201, json={"rel": "self", "href": f"{url}/{name}", "method": "GET"})
        if name not in account.invoices:
            return httpx.Response(404, json={"message": "It does not exist.", "details": [{"description": "Requested ID was not found."}]})
        if act == "send":
            account.invoices[name]["status"] = "SENT"
        return httpx.Response(200, json=account.invoices[name])

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: f"value-of-{name}")
    return account


def paypal(*args):
    result = runner.invoke(app, ["paypal", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["paypal", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_create_previews_who_and_how_much_and_asks_paypal_nothing(account):
    preview = paypal(*CREATE)
    assert preview["target"] == {"email": "sam@example.com"} and "(live)" in preview["preview"]
    assert (preview["body"]["item"], preview["body"]["total"]) == ("Design work", "1200.00 AUD")
    assert account.hosts == set()


def test_create_makes_a_draft_and_names_the_command_that_sends_it(account):
    made = paypal(*CREATE, "--yes")
    assert (made["status"], made["total"], made["next"]) == ("DRAFT", "1200.00 AUD", "co paypal invoice send INV2-1")
    assert not any(path.endswith("/send") for _, path, _ in account.asked)


def test_the_same_command_twice_gives_the_same_invoice_and_says_so(account):
    paypal(*CREATE, "--yes")
    again = paypal(*CREATE, "--yes")
    assert again["invoice"] == "INV2-1" and "Nothing new" in again["note"]
    assert paypal(*CREATE, "--another", "2", "--yes")["invoice"] == "INV2-2"


def test_an_answer_lost_after_the_draft_was_made_does_not_lead_to_a_second_one(account):
    account.cut = True
    assert runner.invoke(app, ["paypal", *CREATE, "--yes"]).exit_code != 0
    account.cut = False
    assert paypal(*CREATE, "--yes")["invoice"] == "INV2-1"
    assert len(account.invoices) == 1


def test_a_cancelled_invoice_or_one_with_another_memo_is_not_taken_for_the_same_one(account):
    paypal(*CREATE, "--yes")
    account.invoices["INV2-1"]["status"] = "CANCELLED"
    assert paypal(*CREATE, "--yes")["invoice"] == "INV2-2"
    account.answers["v2/invoicing/search-invoices"] = {"items": [account.invoices["INV2-2"]]}  # a filter that did nothing
    assert paypal(*CREATE, "--item", "Logo", "--yes")["invoice"] == "INV2-3"


@pytest.mark.parametrize("change,said", [
    (("--amount", "0"), "not an amount"), (("--amount=-5",), "not an amount"), (("--amount", "1,200"), "not an amount"),
    (("--amount", "12.5", "--currency", "jpy"), "0 decimals"), (("--amount", "1.005"), "2 decimals"),
    (("--currency", "dollars"), "not a currency code"), (("--to", "Sam"), "not an email address")])
def test_what_is_wrong_in_an_invoice_is_refused_before_anything_is_asked(account, change, said):
    assert said in refused(*CREATE, *change, "--yes")
    assert account.hosts == set()


def test_invoice_output_protects_billing_details(account):
    made = paypal(*CREATE, "--yes")
    assert made["recipients"] == {"primary": 1, "copies": 0}
    invoice = account.invoices["INV2-1"]
    invoice["primary_recipients"][0]["billing_info"]["business_name"] = "Personal billing name"
    invoice["additional_recipients"] = ["x@example.com"]
    for result in (paypal("invoice", "show", "INV2-1"), paypal("invoice", "send", "INV2-1")):
        assert result.get("body", result)["recipients"] == {"primary": 1, "copies": 1}
        assert not any(value in str(result) for value in ("example.com", "Personal billing name"))


def test_send_counts_all_recipients_then_sends_once(account):
    paypal(*CREATE, "--yes")
    account.invoices["INV2-1"]["additional_recipients"] = ["books@example.com"]
    preview = paypal("invoice", "send", "INV2-1")
    assert preview["target"] == {"invoice": "INV2-1"}
    assert account.invoices["INV2-1"]["status"] == "DRAFT"
    assert paypal("invoice", "send", "INV2-1", "--yes")["result"] == "Sent."
    assert "no second email" in paypal("invoice", "send", "INV2-1", "--yes")["result"]
    assert [path for _, path, _ in account.asked].count("v2/invoicing/invoices/INV2-1/send") == 1


@pytest.mark.parametrize("change,said", [({"status": "PAID"}, "it is paid"), ({"status": "CANCELLED"}, "it is cancelled"),
                                         ({"primary_recipients": [], "additional_recipients": ["cc@example.com"]}, "no email address")])
def test_an_invoice_that_should_not_go_out_is_refused(account, change, said):
    paypal(*CREATE, "--yes")
    account.invoices["INV2-1"].update(change)
    assert said in refused("invoice", "send", "INV2-1", "--yes")
    assert not any(path.endswith("/send") for _, path, _ in account.asked)


def test_more_than_31_days_are_read_in_pieces_and_the_answer_says_there_is_more(account):
    account.answers["v1/reporting/transactions"] = {"transaction_details": [], "total_pages": 1}
    start = datetime.now(timezone.utc) - timedelta(days=90)
    page = paypal("transactions", "--since", f"{start:%Y-%m-%d}")
    following = start + timedelta(days=31)
    assert page["next"] == f"co paypal transactions --limit 100 --since {following:%Y-%m-%d}"
    asked = account.asked[0][2]
    assert asked["start_date"] == f"{start:%Y-%m-%d}T00:00:00Z"
    assert asked["end_date"] == f"{following - timedelta(days=1):%Y-%m-%d}T23:59:59Z"


def test_a_long_page_of_transactions_names_the_next_page_before_the_next_days(account):
    account.answers["v1/reporting/transactions"] = {"transaction_details": [], "total_pages": 3}
    start = datetime.now(timezone.utc) - timedelta(days=90)
    assert paypal("transactions", "--since", f"{start:%Y-%m-%d}", "-n", "5")["next"].endswith(f"--limit 5 --since {start:%Y-%m-%d} --page 2")


def test_a_transaction_shows_who_and_how_much_without_phone_or_address(account):
    account.answers["v1/reporting/transactions"] = {"total_pages": 1, "transaction_details": [{
        "transaction_info": {"transaction_id": "T1", "transaction_event_code": "T1107", "transaction_status": "S",
                             "transaction_amount": {"currency_code": "AUD", "value": "-200.00"}},
        "payer_info": {"email_address": "sam@example.com", "phone_number": {"national_number": "5550100"},
                       "payer_name": {"given_name": "Sam", "surname": "Doe"}}}]}
    page = paypal("transactions")
    only = page["transactions"][0]
    assert (only["amount"], only["status"], only["with"]) == ("-200.00 AUD", "completed", {"name": "Sam Doe", "email": "sam@example.com"})
    assert "next" not in page and "5550100" not in json.dumps(page)


def test_unpaid_invoices_are_the_five_states_in_which_money_is_still_to_come(account):
    paypal(*CREATE, "--yes")
    assert paypal("invoices", "--status", "unpaid")["invoices"] == []
    paypal("invoice", "send", "INV2-1", "--yes")
    assert paypal("invoices", "--status", "unpaid")["invoices"][0]["to_pay"] == "1200.00 AUD"


def test_disputes_say_when_to_answer_and_how_to_read_on(account):
    account.answers["v1/customer/disputes"] = {
        "items": [{"dispute_id": "PP-D-1", "reason": "UNAUTHORISED", "seller_response_due_date": "2026-12-30T00:00:00Z",
                   "dispute_amount": {"currency_code": "AUD", "value": "60.00"}}],
        "links": [{"rel": "next", "href": "https://api-m.paypal.com/v1/customer/disputes?page_size=20&next_page_token=QUJD"}]}
    page = paypal("disputes", "--state", "to-answer")
    assert (page["disputes"][0]["amount"], page["disputes"][0]["answer_by"]) == ("60.00 AUD", "2026-12-30T00:00:00Z")
    assert page["next"] == "co paypal disputes --state to-answer --limit 20 --after QUJD"
    assert account.asked[0][2]["dispute_state"] == "REQUIRED_ACTION"


def test_sandbox_goes_to_the_test_server_and_stays_there_in_every_next_step(account):
    assert paypal(*CREATE, "--sandbox", "--yes")["next"].endswith("send INV2-1 --sandbox")
    assert account.hosts == {"api-m.sandbox.paypal.com"}


def test_a_missing_permission_drops_the_old_token_so_the_next_run_gets_a_new_one(account):
    account.answers["v1/customer/disputes"] = {"items": []}
    account.refuse = 403
    said = refused("disputes")
    assert "Customer disputes" in said and "insufficient permissions" in said
    account.refuse = None
    paypal("disputes")
    assert account.tokens == ["token-1", "token-2"]


def test_an_error_names_the_field_and_an_id_cannot_leave_its_place_in_the_address(account):
    assert "Requested ID was not found" in refused("invoice", "show", "../../v1/x")
    assert account.asked[0][1] == "v2/invoicing/invoices/..%2F..%2Fv1%2Fx"
