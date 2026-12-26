"""`co school` (#4292), offline: calendar files in, a list of what is due out.

MOODLE is what Moodle 5.1 wrote, CANVAS what Canvas's own CalendarEvent::IcalEvent wrote, with invented courses.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments import api, school
from connectonion.cli.main import app

runner = CliRunner()
CANVAS_LINK = "https://canvas.example/feeds/calendars/user_FAKESECRET.ics"
MOODLE_LINK = "https://moodle.example/calendar/export_execute.php?userid=3&authtoken=FAKESECRET&preset_what=all&preset_time="
CANVAS = """BEGIN:VCALENDAR\r
METHOD:PUBLISH\r
X-WR-CALNAME:Mia Example Calendar (Canvas)\r
BEGIN:VEVENT\r
UID:event-assignment-101\r
DTSTART;VALUE=DATE;VALUE=DATE:20261228\r
DESCRIPTION:Upload one PDF.\\n带实验数据\\n\r
SUMMARY:Lab report 3: 报告\\, final\\; version [COMP9900]\r
URL;VALUE=URI:https://canvas.example/calendar?include_contexts=course_7\r
 &month=12&year=2026#assignment_101\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:event-calendar-event-55\r
DTSTART:20261227T010000Z\r
DTEND:20261227T030000Z\r
LOCATION:Room 5\\, West wing\r
SUMMARY:Guest lecture [COMP1511]\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:event-calendar-event-56\r
DTSTART;VALUE=DATE;VALUE=DATE:20261231\r
LOCATION:\r
SUMMARY:Campus closed [COMP9900]\r
END:VEVENT\r
END:VCALENDAR\r
"""
MOODLE = """BEGIN:VCALENDAR\r
PRODID:-//Moodle Pty Ltd//NONSGML Moodle Version 2025100610.01//EN\r
BEGIN:VEVENT\r
UID:4@moodle.example\r
SUMMARY:Quiz 1 closes\r
DESCRIPTION:Links:\\n------\\n[1] https://moodle.example/m\r
\tod/quiz/view.php?id=3\\n\r
\t\r
DTSTART:20261230T220000Z\r
DTEND:20261230T220000Z\r
CATEGORIES:COMP9900\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:2@moodle.example\r
SUMMARY:Far away report is due\r
DTSTART:20270115T060000Z\r
DTEND:20270115T060000Z\r
CATEGORIES:HIST2000\r
END:VEVENT\r
END:VCALENDAR\r
"""


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 26, 6, 0, tzinfo=timezone.utc).astimezone(tz)


@pytest.fixture
def web(monkeypatch):
    """Two schools, and an encrypted store that is a dictionary."""
    web = SimpleNamespace(links={}, calls=[], answers={"canvas.example": CANVAS, "moodle.example": MOODLE})

    def respond(method, url, **sent):
        web.calls.append((url, sent["params"]))
        answer = web.answers[httpx.URL(url).host]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, text=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(school, "datetime", Clock)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: web.links.get(name.lower()))
    monkeypatch.setattr(secret_store, "stored_names", lambda folder: sorted(web.links))
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: web.links.update({name.lower(): value}))
    monkeypatch.setattr(secret_store, "drop", lambda folder, name: web.links.pop(name.lower(), None) is not None)
    return web


def run(*args):
    result = runner.invoke(app, ["school", *args])
    assert result.exception is None, result.exception
    assert "FAKESECRET" not in result.output
    return json.loads(result.stdout.splitlines()[0])


def failure(*args):
    error = runner.invoke(app, ["school", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "FAKESECRET" not in str(error)
    return str(error)


def due(*args):
    return run("due", "--tz", "Australia/Sydney", *args)


def test_add_reads_the_calendar_and_saves_the_link(web):
    assert run("add", CANVAS_LINK)["items"] == 3
    assert web.links == {"school_calendar": CANVAS_LINK}


def test_the_whole_moodle_link_is_asked_for(web):
    run("add", MOODLE_LINK + "recentupcoming")
    assert web.calls == [("https://moodle.example/calendar/export_execute.php",
                          {"userid": "3", "authtoken": "FAKESECRET", "preset_what": "all", "preset_time": "recentupcoming"})]


def test_two_schools_are_one_list_with_the_soonest_first(web):
    run("add", CANVAS_LINK, "--child", "mia")
    run("add", MOODLE_LINK + "recentupcoming", "--child", "Leo")
    assert [(one["title"], one["child"], one["when"]) for one in due()["items"]] == [
        ("Guest lecture", "mia", "2026-12-27T12:00+11:00"),
        ("Lab report 3: 报告, final; version", "mia", "2026-12-28"),
        ("Quiz 1 closes", "leo", "2026-12-31T09:00+11:00"),
        ("Campus closed", "mia", "2026-12-31"),
    ]


def test_canvas_homework_without_a_time_is_due_at_the_end_of_that_day(web):
    run("add", CANVAS_LINK)
    items = {one["id"]: one for one in due()["items"]}
    assert items["event-assignment-101"]["time"].startswith("23:59")
    assert items["event-calendar-event-56"]["time"] == "all day"
    assert items["event-assignment-101"]["course"] == "COMP9900"


def test_what_lasts_has_an_end_and_a_deadline_has_none(web):
    run("add", CANVAS_LINK, "--child", "a")
    run("add", MOODLE_LINK, "--child", "b")
    items = {one["id"]: one for one in due()["items"]}
    assert items["event-calendar-event-55"]["ends"] == "2026-12-27T14:00+11:00"
    assert items["event-calendar-event-55"]["place"] == "Room 5, West wing"
    assert "ends" not in items["4@moodle.example"]


@pytest.mark.parametrize("hours, listed", [(19, True), (20, True), (22, False)])  # it starts, runs, is over
def test_a_class_stays_on_the_list_until_it_is_over(web, monkeypatch, hours, listed):
    run("add", CANVAS_LINK)
    later = Clock.now(timezone.utc) + timedelta(hours=hours)
    monkeypatch.setattr(Clock, "now", classmethod(lambda cls, tz=None: later.astimezone(tz)))
    assert ("Guest lecture" in [one["title"] for one in due()["items"]]) is listed


def test_days_and_course_narrow_the_list(web):
    run("add", MOODLE_LINK + "recentupcoming")
    assert [one["title"] for one in due("--days", "7")["items"]] == ["Quiz 1 closes"]
    assert [one["title"] for one in due("--days", "40", "--course", "hist")["items"]] == ["Far away report is due"]


def test_a_moodle_link_for_one_week_says_that_it_holds_one_week(web):
    run("add", MOODLE_LINK + "weeknow")
    assert "holds only this week" in due("--days", "30")["notes"][1]
    run("add", MOODLE_LINK + "recentupcoming", "--replace")
    assert len(due()["notes"]) == 1 and "handed in" in due()["notes"][0]


def test_show_gives_the_text_and_the_whole_link(web):
    run("add", CANVAS_LINK)
    item = run("show", "event-assignment-101")
    assert item["text"] == "Upload one PDF.\n带实验数据"
    assert item["link"] == "https://canvas.example/calendar?include_contexts=course_7&month=12&year=2026#assignment_101"


def test_a_folded_line_is_joined(web):
    run("add", MOODLE_LINK)
    assert "[1] https://moodle.example/mod/quiz/view.php?id=3" in run("show", "4@moodle.example")["text"]


def test_a_second_calendar_does_not_replace_the_first_unasked(web):
    run("add", CANVAS_LINK)
    assert "--child" in failure("add", MOODLE_LINK)
    assert web.links == {"school_calendar": CANVAS_LINK}


def test_remove_forgets_the_link(web):
    run("add", CANVAS_LINK, "--child", "mia")
    run("remove", "--child", "Mia")
    assert not web.links
    assert "No calendar is saved" in failure("remove", "--child", "mia")


@pytest.mark.parametrize("answer, said", [
    (httpx.Response(200, text="Invalid authentication"), "not with a calendar"),
    (httpx.Response(303, headers={"location": "https://moodle.example/login"}), "HTTP 303"),
    (httpx.Response(404, text="gone"), "HTTP 404"),
    (httpx.ConnectError("refused"), "not answering"),
])
def test_a_link_that_gives_no_calendar_is_not_saved(web, answer, said):
    web.answers["moodle.example"] = answer
    assert said in failure("add", MOODLE_LINK)
    assert not web.links


@pytest.mark.parametrize("line", ["DTSTART;TZID=Europe/Berlin:20261228T180000", "DTSTART:20261228T180000Z\r\nRRULE:FREQ=WEEKLY"])
def test_another_programs_calendar_is_refused(web, line):
    web.answers["canvas.example"] = f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nSUMMARY:Club\r\n{line}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    assert "not written by Canvas or Moodle" in failure("add", CANVAS_LINK)
    assert not web.links


@pytest.mark.parametrize("args, said", [
    (["add", "my calendar"], "not a web link"),
    (["add", CANVAS_LINK.replace("https:", "http:")], "not encrypted"),
    (["add", CANVAS_LINK, "--child", "小明"], "English letters"),
    (["due"], "co school add"),
    (["due", "--tz", "Mars"], "not a time zone"),
])
def test_wrong_input_is_refused_before_anything_is_read(web, args, said):
    assert said in failure(*args)
    assert not web.calls
