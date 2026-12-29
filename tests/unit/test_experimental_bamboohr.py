"""`co bamboohr` (#4375), offline: names and dates only, empty is not nobody, and no leave asked for before --yes."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
WEEK = {"Sunday": "0", "Monday": "8", "Tuesday": "8", "Wednesday": "8", "Thursday": "8", "Friday": "4", "Saturday": "0"}
LEAVE = ["request", "--from", "2027-01-25", "--to", "2027-01-31", "--type", "vacation"]


@pytest.fixture
def bamboo(monkeypatch):
    """BambooHR, with answers a test can replace. bamboo.calls holds method, path and what was sent."""
    bamboo = SimpleNamespace(calls=[], settings={"BAMBOOHR_COMPANY": "acme", "BAMBOOHR_API_KEY": "very-secret"})
    bamboo.answers = {
        "employees/0": (200, {"id": "42", "displayName": "Ana Wu"}),
        "employees/42/time_off/calculator": (200, [
            {"timeOffType": "78", "name": "Vacation", "units": "hours", "balance": "96.00", "policyType": "accruing"},
            {"timeOffType": "80", "name": "Bereavement", "units": "hours", "balance": "0.00", "policyType": "discretionary"}]),
        "time_off/whos_out": (200, [
            {"type": "timeOff", "employeeId": 9, "name": "Bo Tan", "start": "2027-01-25", "end": "2027-01-26"},
            {"type": "holiday", "name": "Australia Day", "start": "2027-01-26", "end": "2027-01-26"}]),
        "meta/time_off/types": (200, {
            "timeOffTypes": [{"id": "78", "name": "Vacation", "units": "hours"}, {"id": "77", "name": "Study", "units": "days"}],
            "defaultHours": [{"name": name, "amount": amount} for name, amount in WEEK.items()]}),
        "time_off/requests": (200, []),
        "employees/42/time_off/request": (201, {"id": 501, "status": {"status": "requested"}}),
        "employees/directory": (200, {"employees": [
            {"id": "9", "displayName": "Mia Chen", "jobTitle": "Designer", "mobilePhone": "0400 000 000"},
            {"id": "10", "displayName": "Mia Lee", "jobTitle": "Engineer"}]}),
        "new-hire-packets": (200, {"totalCount": 2, "newHirePackets": [
            {"employeeId": 9, "createdDatetime": "2025-01-01", "status": "cancelled"},
            {"employeeId": 9, "createdDatetime": "2026-12-19", "status": "sent", "sentDatetime": "2026-12-20",
             "requiresPersonalInformation": True, "requiresPhoto": False, "showPayrollDirectDeposit": True}]}),
    }

    def respond(method, url, **kwargs):
        start = "https://acme.bamboohr.com/api/v1/"
        assert url.startswith(start)
        bamboo.calls.append((method, url[len(start):], kwargs))
        code, body = bamboo.answers[url[len(start):]]
        return httpx.Response(code, json=body)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: bamboo.settings.get(name))
    return bamboo


def run(*args):
    result = runner.invoke(app, ["bamboohr", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = runner.invoke(app, ["bamboohr", *args])
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    assert "Next:" in str(result.exception)
    return str(result.exception)


def writes(bamboo) -> list:
    return [kwargs["json"] for method, _, kwargs in bamboo.calls if method != "GET"]


def test_away_prints_names_and_dates_apart_from_holidays(bamboo):
    found = run("away")
    assert found["away"] == [{"name": "Bo Tan", "from": "2027-01-25", "to": "2027-01-26"}]
    assert found["holidays"][0]["name"] == "Australia Day"


def test_away_ignores_the_filter_saved_in_bamboohr(bamboo):
    run("away", "--next", "7d")
    assert bamboo.calls[0][2]["params"]["filter"] == "off"


def test_an_empty_answer_does_not_say_that_nobody_is_away(bamboo):
    bamboo.answers["time_off/whos_out"] = (200, [])
    assert "does not mean that nobody is away" in run("away")["note"]


@pytest.mark.parametrize("days", ["0d", "91d", "two weeks"])
def test_away_refuses_a_time_it_cannot_ask_for(bamboo, days):
    refused("away", "--next", days)
    assert bamboo.calls == []


def test_balance_is_read_with_the_persons_real_id(bamboo):
    found = run("balance", "--on", "2027-01-22")
    assert [path for _, path, _ in bamboo.calls] == ["employees/0", "employees/42/time_off/calculator"]
    assert found["leave"][0]["left"] == "96.00"
    assert "0 does not mean none" in found["leave"][1]["note"]


def test_a_request_counts_the_companys_own_days_and_sends_nothing(bamboo):
    shown = run(*LEAVE)
    assert shown["target"]["days"] == {"2027-01-25": 8, "2027-01-26": 0, "2027-01-27": 8, "2027-01-28": 8, "2027-01-29": 4,
                                       "2027-01-30": 0, "2027-01-31": 0}
    assert shown["target"]["total"] == 28 and shown["target"]["left_on_the_last_day_before_this"] == "96.00"
    assert writes(bamboo) == []


def test_leave_kept_in_days_counts_whole_days(bamboo):
    assert run(*LEAVE[:-1], "study")["target"]["total"] == 4


def test_with_yes_it_stays_a_request_and_is_never_approved_by_co(bamboo):
    assert run(*LEAVE, "--yes")["requested"] == 501
    assert [(body["status"], body["timeOffTypeId"], body["amount"]) for body in writes(bamboo)] == [("requested", "78", 28)]


def test_a_name_that_the_company_does_not_use_lists_the_ones_it_does(bamboo):
    assert "Vacation, Study" in refused(*LEAVE[:-1], "annual", "--yes")
    assert writes(bamboo) == []


def test_leave_in_the_same_time_stops_a_second_request(bamboo):
    bamboo.answers["time_off/requests"] = (200, [{"employeeId": "42", "start": "2027-01-28", "end": "2027-02-02"}])
    assert "already have leave" in refused(*LEAVE, "--yes")
    assert writes(bamboo) == []


@pytest.mark.parametrize("first, last", [("2027-01-30", "2027-01-31"), ("2027-01-20", "2027-01-19")])
def test_days_off_and_a_backward_time_are_refused(bamboo, first, last):
    refused("request", "--from", first, "--to", last, "--type", "Vacation", "--yes")
    assert writes(bamboo) == []


def test_onboarding_shows_the_newest_papers_and_nothing_private(bamboo):
    found = run("onboarding", "mia chen")
    assert found["papers"] == "sent, not opened yet" and found["they_ask_for"] == ["personal details"]
    assert "0400" not in json.dumps(found) and "ayroll" not in json.dumps(found)


def test_ambiguous_search_requests_a_full_name_without_printing_directory_entries(bamboo):
    said = refused("onboarding", "Mia")
    assert "2 people match" in said and "<full name>" in said
    assert all(word not in said for word in ("Chen", "Lee", "Designer", "Engineer"))


def test_partial_match_does_not_print_the_directory_name(bamboo):
    found = run("onboarding", "Chen")
    assert found["papers"] == "sent, not opened yet"
    assert found["query"] == "Chen" and "Mia" not in json.dumps(found)


def test_blank_search_does_not_match_the_directory(bamboo):
    assert "Give a colleague" in refused("onboarding", " ")


@pytest.mark.parametrize("code, says", [(401, "refused the key"), (403, "may not see")])
def test_no_access_is_said_plainly_and_without_the_key(bamboo, code, says):
    bamboo.answers["employees/0"] = (code, None)
    said = refused("balance")
    assert says in said and "very-secret" not in said


def test_a_company_name_cannot_lead_the_key_elsewhere(bamboo):
    bamboo.settings["BAMBOOHR_COMPANY"] = "example.com/acme"
    refused("away")
    assert bamboo.calls == []
