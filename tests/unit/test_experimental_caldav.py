"""`co caldav` (#4318), offline: a calendar server's answers, cut to what is read here. All names are invented."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments import caldav as module
from connectonion.cli.main import app

pytest.importorskip("icalendar")
pytest.importorskip("recurring_ical_events")

runner = CliRunner()
HOME = "/dav/calendars/sam%40example.com/"
CHOIR = HOME + "home/choir.ics"
BERLIN = ["--tz", "Europe/Berlin"]


def ics(*events):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN"]
    for event in events:
        lines += ["BEGIN:VEVENT", "UID:one", "DTSTAMP:20260101T000000Z", *event, "END:VEVENT"]
    return "\r\n".join([*lines, "END:VCALENDAR", ""])


SERIES = ["SUMMARY:Choir", "DTSTART;TZID=Europe/Berlin:20260106T190000", "DTEND;TZID=Europe/Berlin:20260106T203000",
          "RRULE:FREQ=WEEKLY;BYDAY=TU", "EXDATE;TZID=Europe/Berlin:20260113T190000"]
MOVED = ["SUMMARY:Choir (moved)", "RECURRENCE-ID;TZID=Europe/Berlin:20260120T190000",
         "DTSTART;TZID=Europe/Berlin:20260121T180000", "DTEND;TZID=Europe/Berlin:20260121T193000"]


def listing(*items):
    inside = "".join(f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{prop}</d:prop></d:propstat></d:response>"
                     for href, prop in items)
    return httpx.Response(207, text=f'<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">{inside}</d:multistatus>')


def calendar(name, rights="<d:write/>", kind="VEVENT"):
    return (f"<d:displayname>{name}</d:displayname><d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
            f"<d:current-user-privilege-set><d:privilege>{rights}</d:privilege></d:current-user-privilege-set>"
            f'<c:supported-calendar-component-set><c:comp name="{kind}"/></c:supported-calendar-component-set>')


@pytest.fixture
def server(monkeypatch):
    """A calendar server at cloud.example.com. server.calls holds what was sent, server.answers can be replaced."""
    server = SimpleNamespace(calls=[], settings={"CALDAV_URL": "https://cloud.example.com", "CALDAV_USERNAME": "sam",
                                                 "CALDAV_PASSWORD": "not-a-real-password"})
    server.events = {CHOIR: ics(MOVED, SERIES)}
    server.answers = {
        ("PROPFIND", "/"): httpx.Response(405),
        ("PROPFIND", "/.well-known/caldav"): httpx.Response(301, headers={"location": "/dav/"}),
        ("PROPFIND", "/dav/"): listing(("/dav/", "<d:current-user-principal><d:href>/dav/me/</d:href></d:current-user-principal>")),
        ("PROPFIND", "/dav/me/"): listing(("/dav/me/", f"<c:calendar-home-set><d:href>{HOME}</d:href></c:calendar-home-set>")),
        ("PROPFIND", HOME): listing((HOME, "<d:resourcetype><d:collection/></d:resourcetype>"), (HOME + "home/", calendar("Home")),
                                    (HOME + "todo/", calendar("Chores", kind="VTODO")),
                                    (HOME + "birthdays/", calendar("Birthdays", rights="<d:read/>"))),
        ("REPORT", HOME + "birthdays/"): listing(),
        ("PUT", None): httpx.Response(201), ("DELETE", None): httpx.Response(204),
    }

    def respond(method, url, **sent):
        path = httpx.URL(url).raw_path.decode() or "/"
        server.calls.append((method, url, sent))
        if (method, path) == ("REPORT", HOME + "home/"):
            answer = listing(*((href, f"<c:calendar-data>{text}</c:calendar-data>") for href, text in server.events.items()))
        elif method == "GET":
            answer = httpx.Response(200, text=server.events[path], headers={"etag": '"v1"'}) if path in server.events else httpx.Response(404)
        else:
            answer = server.answers.get((method, path)) or server.answers[(method, None)]
        if isinstance(answer, Exception):
            raise answer
        answer.request = httpx.Request(method, url)
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: server.settings.get(name))
    server.writes = lambda: [call for call in server.calls if call[0] in ("PUT", "DELETE")]
    return server


@pytest.fixture
def show(server, capsys):
    """The events between two moments in a zone, as co caldav list prints them."""
    def show(start, end, zone="Europe/Berlin"):
        zone = module._zone(zone)
        module._show(None, *(module.datetime.fromisoformat(one).replace(tzinfo=zone) for one in (start, end)))
        return json.loads(capsys.readouterr().out)["events"]
    return show


def caldav(*args):
    result = runner.invoke(app, ["caldav", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    error = runner.invoke(app, ["caldav", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_calendars_are_found_from_the_bare_address(server):
    assert caldav("calendars") == [{"name": "Home", "writable": True}, {"name": "Birthdays", "writable": False}]


def test_a_repeating_event_skips_its_cancelled_date_and_follows_its_moved_one(show):
    found = show("2026-01-06T00:00", "2026-01-28T00:00")
    assert [(one["title"], one["start"]) for one in found] == [
        ("Choir", "2026-01-06T19:00+01:00"), ("Choir (moved)", "2026-01-21T18:00+01:00"), ("Choir", "2026-01-27T19:00+01:00")]
    assert all(one["repeats"] for one in found)


def test_a_weekly_event_stays_at_its_local_hour_when_the_clocks_change(show):
    found = show("2026-03-23T00:00", "2026-04-01T00:00", zone="UTC")
    assert [one["start"] for one in found] == ["2026-03-24T18:00+00:00", "2026-03-31T17:00+00:00"]


def test_a_whole_day_event_shows_its_real_last_day_in_every_time_zone(server, show):
    server.events = {CHOIR: ics(["SUMMARY:Trip", "DTSTART;VALUE=DATE:20260108", "DTEND;VALUE=DATE:20260110"])}
    for zone in ("Pacific/Auckland", "America/Los_Angeles"):
        assert show("2026-01-07T00:00", "2026-01-08T00:00", zone) == []
        [trip] = show("2026-01-09T00:00", "2026-01-10T00:00", zone)
        assert (trip["start"], trip["last_day"]) == ("2026-01-08", "2026-01-09") and "end" not in trip
        assert show("2026-01-10T00:00", "2026-01-11T00:00", zone) == []


def test_a_server_that_fails_to_list_is_not_an_empty_day(server):
    server.answers[("REPORT", HOME + "birthdays/")] = httpx.Response(503)
    assert "HTTP 503" in refused("today")


def test_an_event_is_read_as_the_series_and_not_as_its_moved_date(server):
    choir = caldav("read", CHOIR, *BERLIN)
    assert (choir["title"], choir["start"], choir["version"]) == ("Choir", "2026-01-06T19:00+01:00", "v1")
    assert choir["repeats"].startswith("FREQ=WEEKLY;BYDAY=TU")


def test_creating_previews_first_and_then_never_overwrites(server):
    words = ["create", "Dentist", "2027-01-08T10:00", "2027-01-08T11:00", *BERLIN]
    assert caldav(*words)["body"]["start"] == "2027-01-08T10:00+01:00" and not server.writes()
    created = caldav(*words, "--yes")["created"]
    [(method, url, sent)] = server.writes()
    assert method == "PUT" and url.endswith(created) and created.startswith(HOME + "home/")
    assert sent["headers"]["If-None-Match"] == "*"
    assert b"DTSTART;TZID=Europe/Berlin:20270108T100000" in sent["content"] and b"BEGIN:VTIMEZONE" in sent["content"]


def test_whole_days_are_stored_with_the_day_after_the_last(server):
    caldav("create", "Holiday", "2027-01-11", "2027-01-15", "--yes")
    assert b"DTEND;VALUE=DATE:20270116" in server.writes()[0][2]["content"]


@pytest.mark.parametrize("start, end", [("tomorrow", "2027-01-08"), ("2027-01-08", "2027-01-08T10:00"),
                                        ("2027-01-08T10:00", "2027-01-08T10:00"), ("2027-01-09", "2027-01-08")])
def test_times_that_make_no_event_are_refused_before_anything_is_sent(server, start, end):
    assert "Next: write 2027-01-08T10:00" in refused("create", "X", start, end, "--yes")
    assert not server.calls


def test_a_calendar_that_can_only_be_read_is_refused_before_a_write(server):
    assert "can only be read" in refused("create", "X", "2027-01-08", "2027-01-08", "--calendar", "birthdays", "--yes")
    assert not server.writes()


def test_feishu_is_read_only_whatever_it_says(server):
    server.settings["CALDAV_URL"] = "https://caldav.feishu.cn"
    assert {one["writable"] for one in caldav("calendars")} == {False}


def test_a_delete_names_everyone_who_may_hear_of_it_and_that_every_date_goes(server):
    server.events[CHOIR] = ics([*SERIES, "ATTENDEE:mailto:ana@example.com", "ATTENDEE:mailto:bo@example.com"])
    note = caldav("delete", CHOIR)["note"]
    assert "every date" in note and "ana@example.com, bo@example.com" in note and "--version v1" in note
    assert not server.writes()


def test_a_delete_is_tied_to_the_version_that_was_read(server):
    assert "not that version" in refused("delete", CHOIR, "--version", "v0", "--yes") and not server.writes()
    assert caldav("delete", CHOIR, "--version", "v1", "--yes") == {"deleted": CHOIR}
    assert server.writes()[0][2]["headers"]["If-Match"] == '"v1"'


def test_an_event_changed_at_the_last_moment_is_not_deleted(server):
    server.answers[("DELETE", None)] = httpx.Response(412)
    assert "nothing was written" in refused("delete", CHOIR, "--yes")


@pytest.mark.parametrize("what", [HOME + "home/", HOME + "home", HOME + "home/..", HOME + "home/%2e", HOME + "home/?x",
                                  "https://elsewhere.example/home/x.ics", HOME + "home/a/b.ics"])
def test_only_a_single_event_can_be_named_never_a_calendar_or_another_server(server, what):
    assert "is not an event in this account" in refused("delete", what, "--yes")
    assert not server.writes() and not any(call[0] == "GET" for call in server.calls)


def test_a_wrong_password_asks_for_an_app_password_and_does_not_repeat_it(server):
    server.answers[("PROPFIND", "/")] = httpx.Response(401)
    said = refused("calendars")
    assert "app password" in said and "not-a-real-password" not in said


def test_the_password_does_not_follow_a_redirect_to_plain_http(server):
    server.answers[("PROPFIND", "/.well-known/caldav")] = httpx.Response(301, headers={"location": "http://cloud.example.com/dav/"})
    assert "unencrypted" in refused("calendars")
    assert all(url.startswith("https:") for _, url, _ in server.calls)


@pytest.mark.parametrize("address, link", [("https://cloud.example.com", "http://cloud.example.com/dav/me/"),
                                           ("http://192.168.1.20", "http://elsewhere.example/dav/me/")])
def test_the_password_does_not_follow_a_link_to_plain_http(server, address, link):
    server.settings["CALDAV_URL"] = address
    server.answers[("PROPFIND", "/")] = listing(("/", f"<d:current-user-principal><d:href>{link}</d:href></d:current-user-principal>"))
    assert "unencrypted" in refused("calendars")
    assert [url for _, url, _ in server.calls] == [address]


@pytest.mark.parametrize("damaged", [["DTSTART:garbage"], ["SUMMARY:No date"]])
def test_one_damaged_event_is_named_and_does_not_hide_the_others(server, capsys, damaged):
    server.events[HOME + "home/bad.ics"] = ics(damaged)
    zone = module._zone("Europe/Berlin")
    module._show("Home", module.datetime(2026, 1, 27, tzinfo=zone), module.datetime(2026, 1, 28, tzinfo=zone))
    said = json.loads(capsys.readouterr().out)
    assert [one["title"] for one in said["events"]] == ["Choir"] and said["unreadable"] == [HOME + "home/bad.ics"]


def test_a_task_is_not_read_as_an_event(server):
    server.events[CHOIR] = "\r\n".join(["BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:t", "SUMMARY:Wash up", "END:VTODO", "END:VCALENDAR", ""])
    assert "not an event" in refused("read", CHOIR)


def test_a_web_page_that_is_no_calendar_server_is_named_as_such(server):
    server.answers[("PROPFIND", "/.well-known/caldav")] = httpx.Response(404)
    assert "not as a calendar server" in refused("calendars")


def test_a_lost_answer_to_a_write_says_it_may_have_happened(server):
    server.answers[("PUT", None)] = httpx.ReadTimeout("timed out")
    assert "may still have been done" in refused("create", "X", "2027-01-08", "2027-01-08", "--yes")
