"""`co typeform` (#4208), offline: one form and its answers in the shapes of Typeform's reference. All people are invented."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
US, EU = "https://api.typeform.com", "https://api.eu.typeform.com"
FORM = {"id": "abc123", "title": "Lunch", "_links": {"display": "https://form.typeform.com/to/abc123",
                                                    "responses": f"{EU}/forms/abc123/responses"},
        "fields": [{"id": "q1", "title": "Your name", "type": "short_text", "validations": {"required": True}},
                   {"id": "q2", "title": "Which day?", "type": "multiple_choice",
                    "properties": {"choices": [{"label": "Monday"}, {"label": "Friday"}]}},
                   {"id": "g1", "title": "Food", "type": "group",
                    "properties": {"fields": [{"id": "q3", "title": "Allergies?", "type": "long_text"}]}}]}
MIA = {"submitted_at": "2026-12-02T09:00:00Z", "token": "tok1", "metadata": {"network_id": "ab12", "user_agent": "Phone"},
       "answers": [{"type": "text", "text": "Mia", "field": {"id": "q1"}},
                   {"type": "choices", "choices": {"labels": ["Friday"], "other": "Sunday"}, "field": {"id": "q2"}},
                   {"type": "text", "text": "nuts", "field": {"id": "q3"}}]}
SURVEY = {"title": "Lunch", "fields": [{"title": "Your name", "type": "short_text"}]}


@pytest.fixture
def typeform(monkeypatch):
    """The account. calls holds what was asked; a test changes form, found or refuse."""
    account = SimpleNamespace(calls=[], refuse=None, form=json.loads(json.dumps(FORM)),
                              found={"total_items": 1, "page_count": 1, "items": [MIA]})

    def respond(method, url, **kwargs):
        account.calls.append((method, url, kwargs))
        if account.refuse:
            return account.refuse
        if url.endswith("/responses"):
            return httpx.Response(200, json=account.found)
        if url.endswith("/forms") and method == "GET":
            return httpx.Response(200, json={"items": [account.form], "page_count": 1, "total_items": 1})
        return httpx.Response(200, json=account.form)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "secret-token")
    return account


def run(*args, **kwargs):
    result = runner.invoke(app, ["typeform", *args], **kwargs)
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args, **kwargs):
    error = runner.invoke(app, ["typeform", *args], **kwargs).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_forms_lists_the_id_and_the_link(typeform):
    assert json.loads(run("forms").stdout)["forms"][0]["link"] == "https://form.typeform.com/to/abc123"


def test_read_also_lists_the_questions_inside_a_group(typeform):
    questions = json.loads(run("read", "abc123").stdout)["questions"]
    assert [one["question"] for one in questions] == ["Your name", "Which day?", "Food", "Allergies?"]
    assert questions[0]["required"] and questions[1]["choices"] == ["Monday", "Friday"]


def test_the_forms_link_works_as_its_id(typeform):
    run("read", "https://form.typeform.com/to/abc123?typeform-source=mail")
    assert typeform.calls[0][1] == f"{US}/forms/abc123"


def test_each_answer_stands_next_to_its_question_and_the_browser_is_left_out(typeform):
    result = run("responses", "abc123")
    line = json.loads(result.stdout.splitlines()[0])
    assert line["answers"] == [{"question": "Your name", "answer": "Mia"},
                               {"question": "Which day?", "answer": ["Friday", "Sunday"]},
                               {"question": "Allergies?", "answer": "nuts"}]
    assert "ab12" not in result.stdout
    assert "30 minutes" in result.stderr


def test_answers_are_read_in_the_region_that_the_form_names(typeform):
    run("responses", "abc123")
    assert typeform.calls[-1][1] == f"{EU}/forms/abc123/responses"


def test_the_token_is_never_sent_to_an_address_that_is_not_typeforms(typeform):
    typeform.form["_links"]["responses"] = "https://api.typeform.com.example.org/forms/abc123/responses"
    assert "not known as Typeform" in failure("responses", "abc123")
    assert len(typeform.calls) == 1


def test_more_pages_are_said_with_the_token_to_go_on(typeform):
    typeform.found["total_items"] = 5
    assert "--before tok1" in run("responses", "abc123", "-n", "1").stderr
    assert "--before" not in run("responses", "abc123").stderr


def test_a_plain_day_is_utc_and_an_offset_is_kept(typeform):
    run("responses", "abc123", "--since", "2026-12-01", "--until", "2026-12-02T09:00+08:00")
    asked = typeform.calls[-1][2]["params"]
    assert (asked["since"], asked["until"]) == ("2026-12-01T00:00:00Z", "2026-12-02T01:00:00Z")


def test_what_is_not_a_date_is_refused_before_anything_is_read(typeform):
    assert "is not a date" in failure("responses", "abc123", "--since", "yesterday")
    assert typeform.calls == []


def test_only_asks_typeform_for_those_questions_and_refuses_unknown_ones(typeform):
    run("responses", "abc123", "--only", "q1,q3")
    assert typeform.calls[-1][2]["params"]["fields"] == "q1,q3"
    assert "no question q9" in failure("responses", "abc123", "--only", "q9")


def test_create_previews_that_the_form_is_open_to_anyone(typeform):
    preview = json.loads(run("create", "--input-file", "-", input=json.dumps(SURVEY)).stdout)
    assert "Anyone with the link" in preview["note"]
    assert preview["body"]["settings"] == {"is_public": True}
    assert typeform.calls == []


def test_a_form_can_stay_closed_and_yes_creates_it(typeform):
    closed = {**SURVEY, "settings": {"is_public": False}}
    made = json.loads(run("create", "--input-file", "-", "--yes", input=json.dumps(closed)).stdout)
    assert made["link"] == "https://form.typeform.com/to/abc123" and made["public"] is False
    assert typeform.calls[0][:2] == ("POST", f"{US}/forms")
    assert typeform.calls[0][2]["json"] == closed


@pytest.mark.parametrize("survey, said", [
    ([], "must hold"),
    ({"title": "Lunch", "fields": []}, "must hold"),
    ({"title": "Lunch", "fields": [{"title": "Name", "type": "text"}]}, "use one of"),
    ({"title": "Lunch", "fields": [{"type": "short_text"}]}, "has no title"),
    ({"title": "Lunch", "fields": [{"title": "Day", "type": "dropdown"}]}, "without choices"),
])
def test_a_wrong_form_file_is_refused_before_anything_is_sent(typeform, survey, said):
    assert said in failure("create", "--input-file", "-", "--yes", input=json.dumps(survey))
    assert typeform.calls == []


@pytest.mark.parametrize("status, said", [(401, "make a new token"), (403, "scopes"), (404, "co typeform forms")])
def test_a_refusal_says_what_to_do_and_never_shows_the_token(typeform, status, said):
    typeform.refuse = httpx.Response(status, json={"description": "No access for secret-token"})
    message = failure("read", "abc123")
    assert said in message and "secret-token" not in message


def test_typeforms_own_detail_about_a_wrong_field_is_shown(typeform):
    typeform.refuse = httpx.Response(400, json={"description": "payload validation error",
                                                "details": [{"description": "steps must be 10 or less"}]})
    assert "steps must be 10 or less" in failure("create", "--input-file", "-", "--yes", input=json.dumps(SURVEY))
