"""`co luma` and `co eventbrite` (#4265), offline: one event file, two sites, invented guests."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
EVENT = """title: Agents & evals
start: 2099-02-10 18:30
end: 2099-02-10 21:00
timezone: Australia/Sydney
place: 1 Example St, Sydney
capacity: 60
currency: AUD
text: |
  Three talks.

  Bring <a laptop>.
"""


@pytest.fixture
def site(monkeypatch, tmp_path):
    """Both sites. answers maps (method, end of the path) to the answer; calls holds what was sent."""
    site = SimpleNamespace(calls=[], file=tmp_path / "event.yaml", answers={
        ("POST", "/events/create"): {"id": "evt-1"},
        ("GET", "/events/get"): {"name": "Agents", "url": "https://luma.com/x", "visibility": "private"},
        ("POST", "/events/update"): {},
        ("GET", "/users/me/organizations/"): {"organizations": [{"id": "77", "name": "Club"}]},
        ("POST", "/venues/"): {"id": "5"},
        ("POST", "/organizations/77/events/"): {"id": "9", "status": "draft", "url": "https://www.eventbrite.com/e/9"},
        ("POST", "/ticket_classes/"): {"id": "3"},
        ("GET", "/events/9/"): {"name": {"text": "Agents"}, "status": "draft"},
        ("POST", "/publish/"): {"published": True},
    })
    site.file.write_text(EVENT, encoding="utf-8")

    def respond(method, url, **kwargs):
        site.calls.append((method, url, kwargs))
        answer = next(answer for (verb, end), answer in site.answers.items() if verb == method and url.endswith(end))
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: f"secret-{name}")
    return site


def ok(*args):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = runner.invoke(app, list(args))
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    return str(result.exception)


@pytest.mark.parametrize("name", ["luma", "eventbrite"])
def test_a_preview_reads_like_the_page_and_sends_nothing(site, name):
    seen = ok(name, "create", "--input-file", str(site.file))
    assert seen["body"]["when"] == "Tuesday 10 February 2099, 18:30 to 21:00 (Australia/Sydney, UTC+11:00)"
    assert seen["body"]["tickets"] == "free, 60 places"
    assert site.calls == []


def test_a_luma_event_starts_unlisted_and_in_utc(site):
    answer = ok("luma", "create", "--input-file", str(site.file), "--yes")
    sent = site.calls[0][2]
    assert sent["json"]["visibility"] == "private"
    assert sent["json"]["start_at"] == "2099-02-10T07:30:00Z"
    assert sent["json"]["geo_address_json"] == {"type": "manual", "address": "1 Example St, Sydney"}
    assert sent["headers"]["x-luma-api-key"] == "secret-LUMA_API_KEY"
    assert answer["listed"] is False and "secret" not in json.dumps(answer)


def test_an_online_event_sends_the_link_and_no_address(site):
    site.file.write_text(EVENT.replace("place: 1 Example St, Sydney", "link: https://example.com/room"), encoding="utf-8")
    ok("luma", "create", "--input-file", str(site.file), "--yes")
    sent = site.calls[0][2]["json"]
    assert sent["meeting_url"] == "https://example.com/room" and "geo_address_json" not in sent


def test_an_eventbrite_draft_gets_a_venue_and_a_free_ticket_and_stays_a_draft(site):
    answer = ok("eventbrite", "create", "--input-file", str(site.file), "--yes")
    assert answer["status"] == "draft"
    event = next(call[2]["json"]["event"] for call in site.calls if call[1].endswith("/77/events/"))
    assert event["venue_id"] == "5" and event["name"]["html"] == "Agents &amp; evals"
    assert event["description"]["html"].startswith("<p>Three talks.</p><p>Bring &lt;a laptop&gt;.")
    assert site.calls[-1][2]["json"] == {"ticket_class": {"name": "Free", "free": True, "quantity_total": 60}}
    assert not any(url.endswith("/publish/") for _, url, _ in site.calls)


def test_an_online_link_stays_off_the_public_eventbrite_page(site):
    site.file.write_text(EVENT.replace("place: 1 Example St, Sydney", "link: https://example.com/room"), encoding="utf-8")
    assert "strangers" in ok("eventbrite", "create", "--input-file", str(site.file), "--yes")["note"]
    assert "example.com" not in json.dumps([call[2].get("json") for call in site.calls])


def test_a_place_and_a_link_together_are_refused(site):
    site.file.write_text(EVENT + "link: https://example.com/room\n", encoding="utf-8")
    assert "either place" in refused("luma", "create", "--input-file", str(site.file))


@pytest.mark.parametrize("trouble", [httpx.ConnectError("gone"), httpx.Response(400, json={"error": "ARGUMENTS_ERROR"})])
def test_a_draft_left_without_its_ticket_is_named(site, trouble):
    site.answers[("POST", "/ticket_classes/")] = trouble
    said = refused("eventbrite", "create", "--input-file", str(site.file), "--yes")
    assert "draft 9 exists" in said and "do not create the event again" in said


def test_two_organizations_are_listed_and_nothing_is_created(site):
    site.answers[("GET", "/users/me/organizations/")] = {"organizations": [{"id": "77", "name": "Club"}, {"id": "78"}]}
    assert "77 (Club), 78" in refused("eventbrite", "create", "--input-file", str(site.file), "--yes")
    assert [call[0] for call in site.calls] == ["GET"]


@pytest.mark.parametrize("command", [("luma", "evt-1"), ("eventbrite", "9")])
def test_publish_shows_the_event_first_and_acts_only_with_yes(site, command):
    name, event = command
    assert ok(name, "publish", event)["body"]["name"] == "Agents"
    assert {call[0] for call in site.calls} == {"GET"}
    ok(name, "publish", event, "--yes")
    assert site.calls[-1][0] == "POST"


def test_guests_come_from_every_page_without_their_check_in_codes(site, monkeypatch):
    def guest(name, status):
        return {"user_name": name, "user_email": f"{name}@example.com", "approval_status": status,
                "check_in_qr_code": "code", "event_tickets": []}
    pages = {None: {"entries": [guest("ada", "approved")], "has_more": True, "next_cursor": "c2"},
             "c2": {"entries": [guest("bo", "declined")], "has_more": False}}
    monkeypatch.setattr(httpx, "request", lambda method, url, params, **_: httpx.Response(
        200, json=pages[params.get("pagination_cursor")]))
    seen = ok("luma", "guests", "evt-1")
    assert seen["count"] == {"approved": 1, "declined": 1}
    assert [one["name"] for one in seen["guests"]] == ["ada", "bo"] and "code" not in json.dumps(seen)


def test_a_list_that_does_not_end_is_cut_and_says_so(site):
    site.answers[("GET", "/attendees/")] = {
        "attendees": [{"profile": {"name": "Ada"}, "status": "Attending"}],
        "pagination": {"has_more_items": True, "continuation": "again"}}
    assert "the site has more" in ok("eventbrite", "guests", "9")["note"]


@pytest.mark.parametrize("old, new, says", [
    ("18:30", "half past six", "not a date and time"),
    ("2099-02-10 18:30", "2099-02-10", "local date and time"),
    ("2099-02-10 18:30", "2099-02-10T18:30:00+08:00", "local date and time"),
    ("21:00", "18:00", "end must be after start"),
    ("2099", "2001", "has passed"),
    ("Australia/Sydney", "AEST5", "no time zone"),
    ("place:", "venue:", "unknown venue"),
    ("place: 1 Example St, Sydney", "link: http://example.com", "https://"),
    ("place: 1 Example St, Sydney\n", "", "give either place"),
    ("capacity: 60", "capacity: many", "whole number"),
    ("title: Agents & evals", "title: a: b", "not valid YAML"),
])
def test_a_file_that_would_mislead_a_guest_is_refused(site, old, new, says):
    site.file.write_text(EVENT.replace(old, new), encoding="utf-8")
    assert says in refused("luma", "create", "--input-file", str(site.file), "--yes")
    assert site.calls == []


def test_a_time_that_the_clocks_skip_is_refused(site):
    text = EVENT.replace("2099-02-10 18:30", "2027-10-03 02:30").replace("2099-02-10 21:00", "2027-10-03 05:00")
    site.file.write_text(text, encoding="utf-8")
    assert "does not exist in Australia/Sydney" in refused("luma", "create", "--input-file", str(site.file))


def test_eventbrite_asks_for_the_currency_of_a_free_event(site):
    site.file.write_text(EVENT.replace("currency: AUD\n", ""), encoding="utf-8")
    assert "currency: AUD" in refused("eventbrite", "create", "--input-file", str(site.file))


@pytest.mark.parametrize("answer", [httpx.Response(200, text="<html>"), httpx.Response(200, json=[]), {}])
def test_an_answer_that_is_not_the_api_is_one_line(site, answer):
    site.answers[("POST", "/events/create")] = answer
    assert "what it did is unknown" in refused("luma", "create", "--input-file", str(site.file), "--yes")
