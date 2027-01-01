"""`co gigs` (#4370), offline: new dates once, and the hour a sale opens on both clocks. The answers have the shape of the
samples in Ticketmaster's documentation, with invented artists."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app

runner = CliRunner()
OWLS, TRIBUTE = {"name": "The Paper Owls", "id": "K1"}, {"name": "The Paper Owls Tribute", "id": "K2"}


def event(number="E1", city="Sydney Olympic Park", zone="Australia/Sydney", status="offsale", start=None, sale="2027-03-18T14:00:00Z",
          presales=(), **more):
    return {"id": number, "name": "The Paper Owls", "url": f"https://tickets.example/{number}", "test": False,
            "sales": {"public": {"startDateTime": sale, "startTBD": False}, "presales": list(presales)},
            "dates": {"start": start or {"localDate": "2099-07-27", "localTime": "19:30:00", "timeTBA": False},
                      "timezone": zone, "status": {"code": status}},
            "_embedded": {"venues": [{"name": "Hall", "city": {"name": city}, "country": {"countryCode": "AU"}}],
                          "attractions": [OWLS]}, **more}


def in_hours(hours):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def ticketmaster(monkeypatch, tmp_path):
    """Ticketmaster with shop.artists and shop.events; shop.calls holds the parameters of each request."""
    shop = SimpleNamespace(artists=[TRIBUTE, OWLS], events=[event()], total=None, answer=None, calls=[],
                           settings={"TICKETMASTER_API_KEY": "secret-key-1"})

    def respond(method, url, params=None, **kwargs):
        shop.calls.append((method, params))
        if shop.answer:
            return shop.answer
        what = url.rsplit("/", 1)[-1].removesuffix(".json")
        items = shop.events if what == "events" else shop.artists
        if "id" in params:
            items = [one for one in items if one["id"] == params["id"]]
        found = {"_embedded": {what: items}} if items else {}
        return httpx.Response(200, json={**found, "page": {"totalElements": shop.total or len(items)}})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: shop.settings.get(name))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    return shop


def run(*args):
    return runner.invoke(app, ["gigs", *map(str, args)])


def gigs(*args):
    result = run(*args)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def follow():
    return gigs("follow", "the paper owls", "--city", "sydney")


def test_a_sale_has_the_hour_at_the_show_and_the_hour_here(ticketmaster):
    ticketmaster.events = [event(zone="America/New_York")]
    sale = gigs("search", "owls")["shows"][0]["sales"][0]
    assert sale["opens_at_the_show"] == "2027-03-18T10:00:00-04:00"
    assert datetime.fromisoformat(sale["opens_here"]) == datetime(2027, 3, 18, 14, tzinfo=timezone.utc)


@pytest.mark.parametrize("flagged", [True, False])
def test_a_time_that_is_not_set_is_null_and_not_a_guess(ticketmaster, flagged):
    ticketmaster.events = [event(start={"localDate": "2099-12-31", "dateTBD": True, "localTime": "00:00:00", "timeTBA": True},
                                 sales={"public": {"startDateTime": "1900-01-01T06:00:00Z", "startTBD": flagged}})]
    show = gigs("search", "owls")["shows"][0]
    assert (show["date"], show["time"], show["sales"][0]["opens_here"]) == (None, None, None)


def test_a_show_with_almost_no_details_is_still_listed(ticketmaster):
    ticketmaster.events = [{"id": "E1", "name": "Bare"}]
    assert gigs("search", "bare")["shows"][0]["venue"] is None


def test_an_unknown_time_zone_gives_only_the_hour_here(ticketmaster):
    ticketmaster.events = [event(zone=None)]
    sale = gigs("search", "owls")["shows"][0]["sales"][0]
    assert sale["opens_at_the_show"] is None and sale["opens_here"]


def test_the_city_matches_a_part_and_the_others_are_named(ticketmaster):
    ticketmaster.events = [event(), event("E2", city="Perth"), event("E3", test=True)]
    answer = gigs("search", "owls", "--city", "Sydney", "--country", "AU")
    assert [one["id"] for one in answer["shows"]] == ["E1"] and answer["other_cities"] == ["Perth"]
    assert ticketmaster.calls[0][1]["countryCode"] == "AU"


def test_nothing_found_is_an_empty_list(ticketmaster):
    ticketmaster.events = []
    assert gigs("search", "nobody") == {"shows": [], "other_cities": []}


def test_dates_that_were_not_read_are_counted(ticketmaster):
    ticketmaster.total = 250
    assert gigs("search", "owls")["not_read"].startswith("249 later dates")
    follow()
    assert "The Paper Owls, sydney" in gigs("new")["not_read"]


def test_only_the_exact_artist_is_followed(ticketmaster):
    assert follow()["following"] == "The Paper Owls, sydney"
    assert ticketmaster.calls[-1][1]["attractionId"] == "K1"
    assert "The Paper Owls Tribute (id K2)" in str(run("follow", "Paper Owls").exception)
    assert gigs("follow", "K2")["following"] == "The Paper Owls Tribute"


def test_two_artists_with_one_name_are_told_apart_by_id(ticketmaster):
    ticketmaster.artists = [OWLS, {**OWLS, "id": "K9"}]
    said = str(run("follow", "The Paper Owls").exception)
    assert "2 artists" in said and "id K1" in said and "id K9" in said


def test_a_new_date_is_told_once(ticketmaster):
    follow()
    assert gigs("new")["shows"] == []
    ticketmaster.events.append(event("E2"))
    assert [(one["news"], one["id"]) for one in gigs("new")["shows"]] == [("new", "E2")]
    assert gigs("new")["shows"] == []


def test_a_changed_or_cancelled_show_is_told_with_what_it_was(ticketmaster):
    follow()
    ticketmaster.events = [event(sale="2027-03-19T14:00:00Z")]
    told = gigs("new")["shows"][0]
    assert told["news"] == "changed" and told["was"] == {"sales": {"public sale": "2027-03-18T14:00:00+00:00"}}
    ticketmaster.events = [event(sale="2027-03-19T14:00:00Z", status="canceled")]
    assert gigs("new")["shows"][0]["was"] == {"status": None}


def test_tickets_going_on_sale_is_no_change_of_the_show(ticketmaster):
    follow()
    ticketmaster.events = [event(status="onsale")]
    assert gigs("new")["shows"] == []


def test_a_show_that_is_missing_for_a_day_is_not_new_again(ticketmaster):
    follow()
    ticketmaster.events = []
    gigs("new")
    ticketmaster.events = [event()]
    assert gigs("new")["shows"] == []


def test_upcoming_lists_presales_and_sales_in_order_with_a_reminder(ticketmaster):
    presale = {"name": "Fan Club", "startDateTime": in_hours(24)}
    ticketmaster.events = [event(sale=in_hours(48), presales=[presale]), event("E2", sale=in_hours(24 * 9)),
                           event("E3", sale=in_hours(-1)), event("E4", sale=in_hours(5), status="canceled")]
    follow()
    sales = gigs("upcoming")["sales"]
    assert [(one["id"], one["what"]) for one in sales] == [("E1", "Fan Club"), ("E1", "public sale")]
    opens, remind = (datetime.fromisoformat(sales[0][field]) for field in ("opens_here", "remind_at"))
    assert opens - remind == timedelta(minutes=10)


def test_a_refused_or_missing_key_is_explained_and_never_printed(ticketmaster):
    ticketmaster.answer = httpx.Response(401, json={"fault": {"faultstring": "Invalid ApiKey secret-key-1"}})
    result = run("search", "owls")
    assert "refused" in str(result.exception) and "secret-key-1" not in str(result.exception) + result.output
    ticketmaster.settings.clear()
    assert "co env set TICKETMASTER_API_KEY" in str(run("search", "owls").exception)


def test_following_nobody_and_unfollowing(ticketmaster):
    assert "No artist is followed" in str(run("new").exception)
    follow()
    assert "The Paper Owls, sydney" in str(run("unfollow", "Owls").exception)
    assert gigs("unfollow", "The Paper Owls, sydney")["all_followed"] == []
    assert all(method == "GET" for method, _ in ticketmaster.calls)
