"""#4212: Shopify order detail, your tasks in ClickUp and TickTick, and Salesforce field names."""

import json
from datetime import datetime

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, enterprise
from connectonion.cli.main import app

runner = CliRunner()
SETTINGS = {"SHOPIFY_URL": "https://example.myshopify.com", "TICKTICK_HOST": None}


@pytest.fixture
def service(monkeypatch):
    """One answer for every request, except ClickUp's `user`; asked holds the requests."""
    state = {"answer": {"data": {"orders": {"nodes": [{"name": "#1001"}]}}}, "asked": []}

    def respond(method, url, **kwargs):
        state["asked"].append((method, url, kwargs))
        return httpx.Response(200, json={"user": {"id": 77}} if url.endswith("/user") else state["answer"])

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: SETTINGS.get(name, "secret"))
    return state


def run(*args):
    return runner.invoke(app, list(args))


def test_shopify_orders_come_newest_first(service):
    """Without reverse Shopify starts at the shop's first order, and the command said "recent"."""
    assert run("shopify", "orders", "--since", "2027-01-05").exit_code == 0
    sent = service["asked"][0][2]["json"]
    assert "sortKey: CREATED_AT, reverse: true" in sent["query"]
    assert sent["variables"] == {"first": 20, "after": None, "query": "created_at:>=2027-01-05"}


def test_shopify_order_is_looked_up_by_its_number(service):
    result = run("shopify", "order", "#1001")
    assert json.loads(result.stdout) == service["answer"]
    assert service["asked"][0][2]["json"]["variables"] == {"query": 'name:"#1001"'}


def test_a_shopify_order_that_is_not_there_says_so(service):
    service["answer"] = {"data": {"orders": {"nodes": []}}}
    result = run("shopify", "order", "#9")
    assert isinstance(result.exception, api.ExperimentError) and "No order #9" in str(result.exception)


def test_clickup_mine_asks_for_my_tasks_in_the_whole_workspace(service):
    assert run("clickup", "mine", "9").exit_code == 0
    _, url, sent = service["asked"][-1]
    assert url.endswith("/api/v2/team/9/task")
    assert sent["params"] == {"assignees[]": 77, "subtasks": "true", "order_by": "due_date", "page": 0}


def test_clickup_today_ends_at_the_next_midnight_here(service):
    assert run("clickup", "mine", "9", "--today").exit_code == 0
    end = datetime.fromtimestamp(service["asked"][-1][2]["params"]["due_date_lt"] / 1000)
    assert (end.hour, end.minute) == (0, 0) and 0 < (end - datetime.now()).total_seconds() <= 25 * 3600


def test_clickup_create_with_a_due_date_and_an_assignee(service):
    result = run("clickup", "create", "5", "Fix", "--due", "2027-01-05", "--assignee", "77", "--yes")
    assert result.exit_code == 0, result.output
    sent = service["asked"][0][2]["json"]
    assert sent == {"name": "Fix", "due_date": enterprise._milliseconds(datetime(2027, 1, 5, 12)),
                    "due_date_time": False, "assignees": [77]}


def test_ticktick_today_asks_for_open_tasks_up_to_the_end_of_today(service):
    service["answer"] = []
    assert run("ticktick", "today").exit_code == 0
    method, url, sent = service["asked"][0]
    assert (method, url) == ("POST", "https://api.ticktick.com/open/v1/task/filter")
    end = datetime.strptime(sent["json"]["endDate"], "%Y-%m-%dT%H:%M:%S.%f%z")
    assert sent["json"]["status"] == [0] and "startDate" not in sent["json"]
    assert end.replace(tzinfo=None).time().isoformat() == "23:59:59" and end.utcoffset() is not None


def test_salesforce_fields_keeps_what_a_query_or_a_new_record_needs(service, monkeypatch):
    common = {"label": "L", "createable": True, "updateable": True, "nillable": False, "defaultedOnCreate": False,
              "picklistValues": [], "referenceTo": [], "byteLength": 765}
    described = {"fields": [
        {**common, "name": "StageName", "type": "picklist",
         "picklistValues": [{"value": "Won", "active": True}, {"value": "Old", "active": False}]},
        {**common, "name": "AccountId", "type": "reference", "nillable": True, "referenceTo": ["Account"]}]}
    asked = []
    monkeypatch.setattr(enterprise, "salesforce", lambda path: asked.append(path) or described)
    stage, account = json.loads(run("salesforce", "fields", "Opportunity").stdout)["fields"]
    assert asked == ["sobjects/Opportunity/describe"]
    assert stage == {"name": "StageName", "label": "L", "type": "picklist", "createable": True, "updateable": True,
                     "required": True, "values": ["Won"]}
    assert account["refers_to"] == ["Account"] and account["required"] is False
