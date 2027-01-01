"""`co jotform` (#4229), offline: one form with invented guests, in the shapes of Jotform's own clients."""

import csv
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
QUESTIONS = {
    "1": {"qid": "1", "type": "control_head", "text": "Workshop", "order": "1"},
    "4": {"qid": "4", "type": "control_email", "text": "Email", "order": "3", "required": "Yes"},
    "3": {"qid": "3", "type": "control_fullname", "text": "Full name", "order": "2"},
    "5": {"qid": "5", "type": "control_checkbox", "text": "Days", "order": "4"},
}


def sent(number, **answers):
    """One person's answers. 2026-07-01 09:00 in New York is 13:00 UTC; Jotform writes the first."""
    return {"id": str(number), "ip": "192.0.2.7", "created_at": "2026-07-01 09:00:00",
            "answers": {qid: {"text": one["text"], **({"answer": answers[f"q{qid}"]} if f"q{qid}" in answers else {})}
                        for qid, one in QUESTIONS.items()}}


@pytest.fixture
def jotform(monkeypatch):
    """The account. calls holds what was asked; a test changes people, left, settings or refuse."""
    account = SimpleNamespace(calls=[], refuse=None, left=900, settings={"JOTFORM_API_KEY": "secret-key"},
                              people=[sent(1, q3="Mia", q4="mia@example.com", q5=["Mon", "Fri"])])

    def respond(method, url, headers, params, **kwargs):
        account.calls.append((url, headers, params))
        if account.refuse:
            return account.refuse
        content = QUESTIONS
        if url.endswith("/user/forms"):
            content = [{"id": "77", "title": "Workshop", "status": "ENABLED", "count": "2", "new": "1", "url": "https://form.jotform.com/77"}]
        elif url.endswith("/submissions"):
            content = account.people[params["offset"]:params["offset"] + params["limit"]]
        return httpx.Response(200, json={"responseCode": 200, "content": content, "limit-left": account.left})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: account.settings.get(name))
    return account


def run(*args):
    result = runner.invoke(app, ["jotform", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, ["jotform", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def first(result):
    return json.loads(result.stdout.splitlines()[0])


def test_forms_lists_ids_and_how_many_answered(jotform):
    form = first(run("forms"))["forms"][0]
    assert (form["id"], form["answers"], form["new"]) == ("77", 2, 1)


def test_questions_come_in_the_forms_order_without_its_headings(jotform):
    assert [one["question"] for one in first(run("questions", "77"))] == ["Full name", "Email", "Days"]


def test_answers_stand_next_to_their_questions_and_the_ip_address_is_left_out(jotform):
    result = run("answers", "77")
    assert first(result)["answers"] == [{"question": "Full name", "answer": "Mia"}, {"question": "Email", "answer": "mia@example.com"},
                                        {"question": "Days", "answer": ["Mon", "Fri"]}]
    assert "192.0.2.7" not in result.output


def test_jotforms_new_york_time_is_printed_as_utc(jotform):
    assert first(run("answers", "77"))["submitted_at"] == "2026-07-01T13:00:00Z"


def test_since_is_asked_in_jotforms_new_york_time(jotform):
    run("answers", "77", "--since", "2026-07-01T13:00:00Z")
    assert json.loads(jotform.calls[-1][2]["filter"]) == {"created_at:gt": "2026-07-01 08:59:59"}


def test_since_takes_days_and_hours_ago(jotform):
    run("answers", "77", "--since", "7d")
    asked = json.loads(jotform.calls[-1][2]["filter"])["created_at:gt"]
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    assert abs(datetime.fromisoformat(asked + "+00:00") - week_ago) < timedelta(hours=6)


def test_what_is_not_a_time_is_refused(jotform):
    assert "is not a time" in failure("answers", "77", "--since", "friday")


def test_only_prints_the_questions_asked_for(jotform):
    result = run("answers", "77", "--only", "5")
    assert "Days" in result.stdout and "mia@example.com" not in result.stdout


@pytest.mark.parametrize("wrong", ["9", "1"])
def test_only_refuses_a_question_that_nobody_can_answer(jotform, wrong):
    assert "co jotform questions 77" in failure("answers", "77", "--only", wrong)
    assert len(jotform.calls) == 1


def test_a_name_in_parts_is_printed_as_jotform_writes_it(jotform):
    jotform.people = [sent(1)]
    jotform.people[0]["answers"]["3"].update(answer={"first": "Mia", "last": "Lee"}, prettyFormat="Mia Lee")
    assert first(run("answers", "77"))["answers"] == [{"question": "Full name", "answer": "Mia Lee"}]


def test_more_than_a_thousand_answers_come_in_pages(jotform):
    jotform.people = [sent(number, q3=f"Guest {number}") for number in range(1500)]
    assert "Answers here: 1500." in run("answers", "77", "-n", "3000").stderr
    assert [call[2]["offset"] for call in jotform.calls[1:]] == [0, 1000]


def test_a_full_page_says_where_to_go_on(jotform):
    jotform.people = [sent(number) for number in range(5)]
    assert "--offset 4" in run("answers", "77", "-n", "2", "--offset", "2").stderr


def test_it_stops_before_it_uses_up_the_days_requests(jotform):
    jotform.people, jotform.left = [sent(number) for number in range(2500)], 50
    said = run("answers", "77", "-n", "3000").stderr
    assert "50 requests left today" in said and "--offset 1000" in said


def test_an_answer_that_moved_to_the_next_page_is_printed_once(jotform):
    jotform.people = [sent(number) for number in range(1000)] + [sent(999), sent(1000)]
    assert "Answers here: 1001." in run("answers", "77", "-n", "2000").stderr


def test_a_csv_file_does_not_run_a_strangers_formula_and_keeps_phone_numbers(jotform, tmp_path):
    jotform.people = [sent(1, q3='=HYPERLINK("https://example.com")', q4="+1 (555) 010-0100", q5=["Mon", "Fri"])]
    run("answers", "77", "--csv", str(tmp_path / "a.csv"))
    with open(tmp_path / "a.csv", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["submitted_at", "Full name", "Email", "Days"]
    assert rows[1][1:] == ['\'=HYPERLINK("https://example.com")', "+1 (555) 010-0100", "Mon, Fri"]


def test_a_file_that_is_there_is_not_overwritten(jotform, tmp_path):
    (tmp_path / "a.csv").write_text("mine")
    assert "already there" in failure("answers", "77", "--csv", str(tmp_path / "a.csv"))
    assert (tmp_path / "a.csv").read_text() == "mine"
    assert "no folder" in failure("answers", "77", "--csv", str(tmp_path / "none" / "a.csv"))


@pytest.mark.parametrize("answer", [
    httpx.Response(401, json={"responseCode": 401, "message": "You're not authorized with secret-key"}),
    httpx.Response(200, json={"responseCode": 301, "message": "This account is kept elsewhere"}),
])
def test_a_refused_key_also_names_the_region_and_is_never_shown(jotform, answer):
    jotform.refuse = answer
    said = failure("forms")
    assert "JOTFORM_REGION eu" in said and "secret-key" not in said


def test_the_region_chooses_the_address_and_the_key_travels_in_a_header(jotform):
    jotform.settings["JOTFORM_REGION"] = "eu"
    run("forms")
    url, headers, params = jotform.calls[0]
    assert url.startswith("https://eu-api.jotform.com/") and headers == {"APIKEY": "secret-key"}
    assert "secret-key" not in str(params)
    jotform.settings["JOTFORM_REGION"] = "mars"
    assert "us, eu or hipaa" in failure("forms")
