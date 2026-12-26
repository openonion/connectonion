"""`co meta` (#4232), offline: invented Pages, forms and leads in the shapes of Meta's lead ads guide."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, meta
from connectonion.cli.main import app

runner = CliRunner()


def _lead(number, **answers):
    answers = answers or {"full_name": [f"Person {number}"], "phone_number": ["+15550100"], "work": ["roof", "floor"]}
    return {"id": str(number), "created_time": "2026-12-01T00:00:00+0000", "ad_name": "Spring",
            "field_data": [{"name": name, "values": values} for name, values in answers.items()]}


@pytest.fixture
def graph(monkeypatch):
    """Meta, with answers a test can replace. graph.calls holds (path, params, token); lists are cut into pages of limit."""
    graph = SimpleNamespace(calls=[], fail={}, rows={
        "me/permissions": [{"permission": name, "status": "granted"} for name in meta.NEEDED],
        "me/accounts": [{"id": "1", "name": "Roofs", "access_token": "roofs-token"}, {"id": "2", "name": "Floors", "access_token": "floors-token"}],
        "1/leadgen_forms": [{"id": "111", "name": "Quote", "leads_count": 3}],
        "2/leadgen_forms": [{"id": "222", "name": "Visit", "leads_count": 0}],
        "111/leads": [_lead(n) for n in range(3)], "111/test_leads": [_lead(9)]})

    def respond(method, url, headers=None, params=None, **kwargs):
        path = url.removeprefix(meta.API + "/")
        token = headers["Authorization"].removeprefix("Bearer ")
        graph.calls.append(SimpleNamespace(method=method, path=path, params=params, token=token))
        if path in graph.fail:
            code, message = graph.fail[path]
            return httpx.Response(code, json={"error": {"message": message, "code": 200}})
        rows, start = graph.rows[path], int(params.get("after", 0))
        end = start + params.get("limit", 100)
        more = {"next": f"{url}?access_token={token}&after={end}"} if end < len(rows) else {}
        return httpx.Response(200, json={"data": rows[start:end], "paging": {"cursors": {"after": str(end)}, **more}})

    monkeypatch.setenv("META_TOKEN", "user-token")
    monkeypatch.setattr(api.httpx, "request", respond)
    return graph


def co(*args):
    result = runner.invoke(app, ["meta", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def test_the_forms_of_every_page_are_listed_with_that_pages_own_token(graph):
    code, found = co("lead-forms")
    assert code == 0 and [(one["page"], one["id"]) for one in found["forms"]] == [("Roofs", "111"), ("Floors", "222")]
    assert [call.token for call in graph.calls] == ["user-token", "roofs-token", "floors-token"]
    assert "token" not in json.dumps(found) and "problems" not in found


def test_a_page_that_refuses_does_not_hide_the_others(graph):
    graph.fail["2/leadgen_forms"] = (403, "Requires leads access")
    code, found = co("lead-forms")
    assert code == 0 and len(found["forms"]) == 1 and "Requires leads access" in found["problems"][0]["problem"]


def test_when_every_page_refuses_it_is_an_error(graph):
    graph.fail = {"1/leadgen_forms": (403, "No"), "2/leadgen_forms": (403, "No")}
    code, said = co("lead-forms")
    assert code == 1 and "Leads Access Manager" in said


def test_a_token_without_pages_says_where_they_are_chosen(graph):
    graph.rows["me/accounts"] = []
    code, said = co("lead-forms")
    assert code == 1 and "choose yours" in said


def test_answers_are_printed_by_name(graph):
    code, found = co("leads", 111, "-n", 1)
    assert code == 0 and found["leads"][0]["answers"] == {"full_name": "Person 0", "phone_number": "+15550100", "work": ["roof", "floor"]}
    assert "more than these 1" in found["note"]


def test_all_pages_are_read_and_the_link_with_the_token_is_not_used(graph):
    graph.rows["111/leads"] = [_lead(n) for n in range(230)]
    code, found = co("leads", 111, "-n", 1000)
    assert code == 0 and len({one["id"] for one in found["leads"]}) == 230 and "note" not in found
    assert [call.params.get("after") for call in graph.calls] == [None, "100", "200"]


def test_only_the_answers_asked_for_are_printed(graph):
    code, found = co("leads", 111, "--only", "phone_number")
    assert code == 0 and found["leads"][0]["answers"] == {"phone_number": "+15550100"}


def test_an_answer_nobody_gave_is_named_without_printing_a_person(graph):
    code, said = co("leads", 111, "--only", "phone_number,budget")
    assert code == 1 and "called budget" in said and "full_name, phone_number, work" in said and "Person" not in said


def test_since_becomes_metas_own_time_filter(graph):
    co("leads", 111, "--since", "1d")
    rule = json.loads(graph.calls[0].params["filtering"])[0]
    day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).timestamp()
    assert rule["field"] == "time_created" and rule["operator"] == "GREATER_THAN" and abs(rule["value"] - day_ago) < 60


@pytest.mark.parametrize("args", [("abc",), ("111", "--since", "soon"), ("111", "--since", "2999-01-01"), ("111", "--test", "--since", "1d")])
def test_what_cannot_be_right_is_refused_before_meta_is_asked(graph, args):
    assert co("leads", *args)[0] == 1 and not graph.calls


def test_the_test_lead_has_its_own_place(graph):
    code, found = co("leads", 111, "--test")
    assert code == 0 and [one["id"] for one in found["leads"]] == ["9"]


def test_a_missing_permission_is_named(graph):
    graph.fail["111/leads"] = (403, "Missing permissions")
    graph.rows["me/permissions"][0]["status"] = "declined"
    code, said = co("leads", 111)
    assert code == 1 and "lacks leads_retrieval." in said and "META_TOKEN" in said


def test_an_unknown_form_is_not_blamed_on_the_token(graph):
    graph.fail["333/leads"] = (400, "Object does not exist, cannot be loaded due to missing permissions")
    code, said = co("leads", 333)
    assert code == 1 and "every permission" in said and "co meta lead-forms" in said


def test_a_token_that_ended_names_the_setting_and_stays_quiet(graph):
    graph.fail = {"111/leads": (400, "Session has expired"), "me/permissions": (400, "Session has expired")}
    code, said = co("leads", 111)
    assert code == 1 and "co env set META_TOKEN" in said and "user-token" not in said


def test_nothing_here_writes(graph):
    co("lead-forms"), co("leads", 111)
    assert {call.method for call in graph.calls} == {"GET"}
