"""#4212: HubSpot, Zendesk and Confluence could be listed, not searched, and hardly changed."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
SETTINGS = {"JIRA_URL": "https://example.atlassian.net", "ZENDESK_URL": "https://example.zendesk.com"}


@pytest.fixture
def asked(monkeypatch):
    """Every request; a Confluence page read answers version 4."""
    requests = []

    def respond(method, url, **kwargs):
        requests.append((method, url.split(".com/")[-1].split(".net/")[-1], kwargs))
        return httpx.Response(200, json={"id": "9", "title": "Policy", "version": {"number": 4}})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: SETTINGS.get(name, "secret"))
    return requests


def run(*args, stdin=None):
    return runner.invoke(app, list(args), input=stdin)


def test_hubspot_search_sends_the_words_and_the_page(asked):
    assert run("hubspot", "search", "deals", "Acme", "--after", "20").exit_code == 0
    method, path, sent = asked[0]
    assert (method, path) == ("POST", "crm/v3/objects/deals/search")
    assert sent["json"] == {"query": "Acme", "limit": 20, "after": "20",
                            "properties": ["dealname", "dealstage", "amount", "closedate"]}


def test_hubspot_update_keeps_an_equals_sign_in_the_value_and_can_clear(asked):
    result = run("hubspot", "update", "contacts", "7", "--set", "website=https://a.example/?q=1", "--set", "phone=", "--yes")
    assert result.exit_code == 0, result.output
    assert asked[0][:2] == ("PATCH", "crm/v3/objects/contacts/7")
    assert asked[0][2]["json"] == {"properties": {"website": "https://a.example/?q=1", "phone": ""}}


@pytest.mark.parametrize("change", ["amount", "=5"])
def test_hubspot_update_without_a_name_and_value_changes_nothing(asked, change):
    result = run("hubspot", "update", "deals", "7", "--set", change, "--yes")
    assert isinstance(result.exception, api.ExperimentError) and "NAME=VALUE" in str(result.exception)
    assert asked == []


@pytest.mark.parametrize("kind,association", [("contacts", 202), ("deals", 214)])
def test_hubspot_note_is_tied_to_its_record(asked, kind, association):
    assert run("hubspot", "note", kind, "7", "Asked for a quote", "--yes").exit_code == 0
    method, path, sent = asked[0]
    assert (method, path) == ("POST", "crm/v3/objects/notes")
    assert sent["json"]["properties"]["hs_note_body"] == "Asked for a quote"
    assert sent["json"]["associations"] == [{"to": {"id": "7"}, "types": [
        {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": association}]}]


def test_zendesk_search_finds_tickets_only(asked):
    assert run("zendesk", "search", "refund status:open", "--page", "2").exit_code == 0
    params = asked[0][2]["params"]
    assert asked[0][1] == "api/v2/search.json"
    assert params["query"] == "type:ticket refund status:open" and params["page"] == 2


def test_zendesk_status_warns_before_and_changes_only_the_status(asked):
    preview = json.loads(run("zendesk", "status", "42", "solved").stdout)
    assert "email the customer" in preview["note"] and preview["target"] == {"ticket": "42"} and asked == []
    assert run("zendesk", "status", "42", "solved", "--yes").exit_code == 0
    assert asked[0][:2] == ("PUT", "api/v2/tickets/42.json")
    assert asked[0][2]["json"] == {"ticket": {"status": "solved"}}


def test_zendesk_refuses_a_status_it_does_not_have(asked):
    assert run("zendesk", "status", "42", "done", "--yes").exit_code != 0
    assert asked == []


def test_a_quote_in_the_words_cannot_change_the_confluence_query(asked):
    assert run("confluence", "search", 'a" OR type = blogpost OR text ~ "b', "--space", "HR").exit_code == 0
    assert asked[0][1] == "wiki/rest/api/search"
    assert asked[0][2]["params"]["cql"] == (
        'type = page AND text ~ "a\\" OR type = blogpost OR text ~ \\"b" AND space = "HR"')


def update(*more):
    return run("confluence", "update", "9", "--input-file", "-", *more, stdin="<p>New</p>")


def test_confluence_update_replaces_that_version_and_keeps_the_title(asked):
    result = update("--version", "4", "--yes")
    assert result.exit_code == 0, result.output
    assert [request[:2] for request in asked] == [("GET", "wiki/api/v2/pages/9"), ("PUT", "wiki/api/v2/pages/9")]
    assert asked[1][2]["json"] == {"id": "9", "status": "current", "title": "Policy", "version": {"number": 5},
                                   "body": {"representation": "storage", "value": "<p>New</p>"}}


def test_confluence_update_can_rename(asked):
    assert update("--version", "4", "--title", "Travel", "--yes").exit_code == 0
    assert asked[1][2]["json"]["title"] == "Travel"


def test_confluence_update_does_not_overwrite_somebody_else_s_edit(asked):
    result = update("--version", "3", "--yes")
    assert "Next: co confluence read 9" in str(result.exception) and "Nothing was changed" in str(result.exception)
    assert [request[0] for request in asked] == ["GET"]


def test_confluence_update_previews_without_asking_confluence(asked):
    assert json.loads(update("--version", "4").stdout)["body"]["version"] == {"number": 5}
    assert asked == []
