"""`co calendly` (#4206), offline: a small calendar that answers like Calendly's reference. All names are invented."""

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
BASE = "https://api.calendly.com"
DAY = (datetime.now(timezone.utc) + timedelta(days=10)).replace(hour=2, minute=0, second=0, microsecond=0)
START = DAY.strftime("%Y-%m-%dT%H:%M:%SZ")
GUEST = ["--name", "Sam", "--email", "sam@example.com"]
ASKED = [{"name": "Company", "position": 0, "enabled": True, "required": True},
         {"name": "Topic", "position": 0, "enabled": True, "required": False},
         {"name": "Retired question", "position": 1, "enabled": False, "required": True}]
BOOKED = {"event": f"{BASE}/scheduled_events/E1", "cancel_url": "https://calendly.com/cancellations/E1",
          "reschedule_url": "https://calendly.com/reschedulings/E1"}


@pytest.fixture
def calendly(monkeypatch):
    """The account. calls holds what was asked; a test changes the meeting type, the free times or an answer."""
    account = SimpleNamespace(calls=[], refuse={}, free=[DAY, DAY + timedelta(minutes=30)], meeting={
        "uri": f"{BASE}/event_types/T1", "name": "Short call", "duration": 30, "pooling_type": None,
        "scheduling_url": "https://calendly.com/example/short", "locations": [{"kind": "zoom_conference"}],
        "custom_questions": []})
    pages = {"next_page_token": None}

    def respond(method, url, **kwargs):
        path = url.removeprefix(BASE + "/")
        account.calls.append((method, path, kwargs))
        if (method, path) in account.refuse:
            return account.refuse[method, path]
        answers = {
            "users/me": {"resource": {"uri": f"{BASE}/users/U1", "timezone": "Asia/Shanghai"}},
            "event_types": {"collection": [account.meeting], "pagination": pages},
            "event_types/T1": {"resource": account.meeting},
            "event_type_available_times": {"collection": [
                {"status": "available", "start_time": one.strftime("%Y-%m-%dT%H:%M:%S.000000Z")} for one in account.free]},
            "invitees": {"resource": BOOKED},
            "scheduled_events": {"collection": [{"uri": BOOKED["event"], "name": "Short call", "start_time": START}],
                                 "pagination": pages},
            "scheduled_events/E1/invitees": {"collection": [{"name": "Sam", "email": "sam@example.com"}]},
        }
        return httpx.Response(200, json=answers[path])

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "secret-token")
    return account


def run(*args):
    result = runner.invoke(app, ["calendly", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["calendly", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def booked(account):
    return [kwargs["json"] for method, _, kwargs in account.calls if method == "POST"]


def test_types_number_the_questions_because_calendlys_positions_repeat(calendly):
    calendly.meeting["custom_questions"] = ASKED
    questions = run("types")["types"][0]["questions"]
    assert [(one["number"], one["question"]) for one in questions] == [("1", "Company"), ("2", "Topic")]


def test_slots_show_utc_and_the_accounts_own_time_zone(calendly):
    answer = run("slots", "T1", "--from", str(DAY.date()))
    assert answer["timezone"] == "Asia/Shanghai"
    assert answer["slots"][0]["start"] == START
    assert answer["slots"][0]["local"].endswith("10:00")


def test_the_last_day_is_included_and_days_are_the_users_days(calendly):
    day = str(DAY.date())
    run("slots", "T1", "--from", day, "--to", day, "--timezone", "Asia/Shanghai")
    asked = calendly.calls[-1][2]["params"]
    midnight = DAY.replace(hour=16) - timedelta(days=1)
    assert asked["start_time"] == midnight.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert asked["end_time"] == (midnight + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_today_starts_now_because_calendly_refuses_a_range_in_the_past(calendly):
    run("slots", "T1")
    assert calendly.calls[-1][2]["params"]["start_time"] > datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("days", [("2027-01-01", "2027-02-01"), ("2027-01-09", "2027-01-05")])
def test_more_than_31_days_or_a_backward_range_is_refused(calendly, days):
    assert "range of 1 to 31 days" in failure("slots", "T1", "--from", days[0], "--to", days[1])
    assert "event_type_available_times" not in [path for _, path, _ in calendly.calls]


def test_no_free_time_says_what_to_ask_next(calendly):
    calendly.free = []
    assert "later days" in run("slots", "T1")["note"]


def test_a_word_that_is_no_day_or_no_time_zone_is_refused(calendly):
    assert "is not a date" in failure("slots", "T1", "--from", "tomorrow")
    assert "is not a time zone" in failure("slots", "T1", "--timezone", "Mars/Olympus")


def test_booking_previews_and_names_the_way_back(calendly):
    preview = run("book", "T1", START, *GUEST)
    assert "cancel_url" in preview["note"]
    assert preview["body"]["location"] == {"kind": "zoom_conference"}
    assert booked(calendly) == []


def test_yes_books_the_same_moment_whatever_offset_it_was_written_in(calendly):
    in_shanghai = (DAY + timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    answer = run("book", "T1", in_shanghai, *GUEST, "--timezone", "America/New_York", "--yes")
    assert answer["cancel_url"] == BOOKED["cancel_url"]
    assert [body["start_time"] for body in booked(calendly)] == [START]
    assert booked(calendly)[0]["invitee"]["timezone"] == "America/New_York"


def test_a_time_without_a_zone_is_refused_before_anything_is_asked(calendly):
    assert "time zone" in failure("book", "T1", START.rstrip("Z"), *GUEST, "--yes")
    assert calendly.calls == []


def test_a_slot_that_is_gone_is_not_booked_and_the_nearest_ones_are_named(calendly):
    calendly.free = [DAY + timedelta(hours=1)]
    said = failure("book", "T1", START, *GUEST, "--yes")
    assert "is not free" in said and (DAY + timedelta(hours=1)).strftime("%H:%M:%SZ") in said
    assert booked(calendly) == []


def test_a_slot_taken_between_the_check_and_the_booking_is_said_plainly(calendly):
    calendly.refuse["POST", "invitees"] = httpx.Response(404, json={"title": "Resource Not Found"})
    assert "nothing was booked" in failure("book", "T1", START, *GUEST, "--yes")


def test_several_places_need_a_choice_and_the_guests_own_needs_a_detail(calendly):
    calendly.meeting["locations"] = [{"kind": "zoom_conference"}, {"kind": "outbound_call"}]
    assert "zoom_conference, outbound_call" in failure("book", "T1", START, *GUEST)
    assert "--detail" in failure("book", "T1", START, *GUEST, "--where", "outbound_call")
    body = run("book", "T1", START, *GUEST, "--where", "outbound_call", "--detail", "+15550100")["body"]
    assert body["location"] == {"kind": "outbound_call", "location": "+15550100"}


def test_a_round_robin_or_a_type_without_a_place_sends_no_location(calendly):
    calendly.meeting["pooling_type"] = "round_robin"
    assert "location" not in run("book", "T1", START, *GUEST)["body"]
    calendly.meeting.update(pooling_type=None, locations=None)
    assert "location" not in run("book", "T1", START, *GUEST)["body"]


def test_a_required_question_must_be_answered_and_keeps_calendlys_position(calendly):
    calendly.meeting["custom_questions"] = ASKED
    assert "1: Company" in failure("book", "T1", START, *GUEST)
    assert "no question 3" in failure("book", "T1", START, *GUEST, "--answer", "3=x")
    body = run("book", "T1", START, *GUEST, "--answer", "1=A=B Ltd")["body"]
    assert body["questions_and_answers"] == [{"question": "Company", "answer": "A=B Ltd", "position": 0}]


def test_events_show_guests_only_when_asked(calendly):
    assert "guests" not in run("events")["events"][0]
    assert run("events", "--guests")["events"][0]["guests"][0]["name"] == "Sam"


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_says_how_to_make_a_new_one_and_never_shows_it(calendly, status):
    calendly.refuse["GET", "users/me"] = httpx.Response(status, json={"message": "Insufficient scope for secret-token"})
    said = failure("types")
    assert "co env set CALENDLY_TOKEN" in said and "secret-token" not in said


def test_calendlys_detail_is_shown_and_not_only_its_general_message(calendly):
    calendly.refuse["POST", "invitees"] = httpx.Response(400, json={
        "message": "The supplied parameters are invalid.", "details": [{"message": "Specified location kind is not configured."}]})
    assert "location kind is not configured" in failure("book", "T1", START, *GUEST, "--yes")
