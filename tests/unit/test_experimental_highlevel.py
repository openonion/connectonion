"""`co highlevel` (#4231), offline: invented contacts and deals in the shapes of HighLevel's OpenAPI files (v4)."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, highlevel
from connectonion.cli.main import app

runner = CliRunner()
ADA = {"id": "sx6wyHhbFdRXh302LLNR", "firstName": "Ada", "lastName": "Lee", "email": "ada@example.com", "dnd": True}
NO_SCOPE = {"code": "UNAUTHORIZED", "message": "The token is not authorized for this scope."}


def _deal(number, stage):
    return {"id": f"d{number}", "name": f"Deal {number}", "monetaryValue": 500, "pipelineStageId": stage, "status": "open",
            "contactId": ADA["id"], "contact": {"id": ADA["id"], "name": "Ada Lee"}}


@pytest.fixture
def agency(monkeypatch):
    """HighLevel, with answers a test can replace. agency.calls holds (method, path, body, headers)."""
    agency = SimpleNamespace(calls=[], fail={}, answers={
        "contacts/search": {"contacts": [ADA], "total": 1},
        f"contacts/{ADA['id']}": {"contact": ADA},
        "opportunities/pipelines": {"pipelines": [
            {"name": "Websites", "stages": [{"id": "s1", "name": "New lead"}, {"id": "s2", "name": "Proposal sent"}]},
            {"name": "Repairs", "stages": [{"id": "s3", "name": "Proposal sent"}]}]},
        "opportunities/search": {"opportunities": [_deal(1, "s2"), _deal(2, "s3")], "total": 2},
        "notes/": {"id": "N1"}})

    def respond(method, url, headers=None, json=None, **kwargs):
        path = url.removeprefix(highlevel.API + "/")
        agency.calls.append(SimpleNamespace(method=method, path=path, body=json, headers=headers))
        if path in agency.fail:
            code, error = agency.fail[path]
            return httpx.Response(code, json={"error": error})
        return httpx.Response(200, json=agency.answers[path])

    monkeypatch.setenv("HIGHLEVEL_TOKEN", "pit-invented")
    monkeypatch.setattr(api.httpx, "request", respond)
    return agency


def co(*args):
    result = runner.invoke(app, ["highlevel", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def _filters(agency):
    return {one["field"]: one["value"] for one in agency.calls[-1].body["filters"]}


def test_a_contact_is_found_and_do_not_disturb_is_shown(agency):
    code, found = co("contacts", "Lee")
    assert code == 0 and found["contacts"][0]["name"] == "Ada Lee" and found["contacts"][0]["do_not_contact"] is True
    assert "note" not in found and agency.calls[0].headers["Version"] == "v4"


def test_more_contacts_than_shown_are_mentioned(agency):
    agency.answers["contacts/search"]["total"] = 41
    assert "1 of 41" in co("contacts", "Lee", "-n", 1)[1]["note"]


@pytest.mark.parametrize("words", ["L", "  Le ", "x" * 76])
def test_a_search_that_highlevel_would_refuse_is_never_sent(agency, words):
    code, said = co("contacts", words)
    assert code == 1 and "3 to 75" in said and not agency.calls


def test_deals_are_open_ones_unless_asked_otherwise(agency):
    co("deals")
    assert _filters(agency) == {"status": "open"}
    co("deals", "--status", "all")
    assert _filters(agency) == {}


def test_a_stage_name_covers_every_pipeline_that_has_it(agency):
    code, found = co("deals", "--stage", "proposal SENT")
    assert code == 0 and _filters(agency)["pipeline_stage_id"] == ["s2", "s3"]
    assert [one["pipeline"] for one in found["deals"]] == ["Websites", "Repairs"]


def test_an_unknown_stage_is_answered_with_the_names_there_are(agency):
    code, said = co("deals", "--stage", "Won")
    assert code == 1 and "New lead, Proposal sent" in said and len(agency.calls) == 1


def test_an_unknown_status_is_refused_before_anything_is_read(agency):
    code, said = co("deals", "--status", "waiting")
    assert code == 1 and "abandoned" in said and not agency.calls


def test_a_deal_without_a_contact_or_a_known_stage_is_still_listed(agency):
    agency.answers["opportunities/search"] = {"opportunities": [{"id": "d9", "name": "Loose", "contactId": None}], "total": 1}
    code, found = co("deals")
    assert code == 0 and found["deals"][0]["stage"] is None and found["deals"][0]["contact"]["id"] is None


def test_a_note_is_previewed_with_the_name_and_the_warning_about_workflows(agency):
    code, shown = co("note", ADA["id"], "Asked for a March start")
    assert code == 0 and shown["target"]["contact"]["name"] == "Ada Lee" and "workflow" in shown["note"]
    assert {call.method for call in agency.calls} == {"GET"}


def test_a_note_is_added_to_that_contact_alone(agency):
    code, made = co("note", ADA["id"], "Asked for a March start", "--yes")
    assert code == 0 and made == {"added": "N1", "contact": "Ada Lee"}
    assert agency.calls[-1].body == {"body": "Asked for a March start",
                                     "relations": [{"objectKey": "contact", "recordId": ADA["id"]}]}


def test_an_empty_note_is_refused_before_anything_is_read(agency):
    assert co("note", ADA["id"], "  ", "--yes")[0] == 1 and not agency.calls


def test_a_note_for_nobody_is_not_sent(agency):
    agency.fail["contacts/gone"] = (404, {"code": "RESOURCE_NOT_FOUND", "message": "Contact not found"})
    code, said = co("note", "gone", "Hello", "--yes")
    assert code == 1 and "co highlevel contacts" in said and len(agency.calls) == 1


def test_a_missing_permission_is_named_and_the_token_is_not_blamed(agency):
    agency.fail["notes/"] = (401, NO_SCOPE)
    code, said = co("note", ADA["id"], "Hello", "--yes")
    assert code == 1 and "notes.write" in said and "The token works" in said and "co env set" not in said


def test_a_wrong_token_names_the_setting_and_stays_quiet(agency):
    agency.fail["contacts/search"] = (401, {"code": "UNAUTHORIZED", "message": "Invalid JWT"})
    code, said = co("contacts", "Lee")
    assert code == 1 and "co env set HIGHLEVEL_TOKEN" in said and "pit-invented" not in said
