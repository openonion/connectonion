"""The shared read-only Google login and the weekly comparison, offline, with invented numbers."""

import json
import threading
from datetime import date
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, build_opener

import httpx
import pytest
import typer
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import enterprise, google_reports, site_week
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SITE = "https://shop.example/"
WEEK = ["ga4", "pages", "123", "--with-search", SITE, "--week", "2026-01-14"]
NOW, BEFORE = "2026-01-12", "2026-01-05"


def views(host, path, when, count):
    return {"dimensionValues": [{"value": host}, {"value": path}, {"value": when}], "metricValues": [{"value": str(count)}]}


def clicks(link, count, impressions):
    return {"keys": [link], "clicks": float(count), "impressions": float(impressions), "ctr": 0.1, "position": 4.2}


@pytest.fixture
def google(monkeypatch):
    """Both services; a test changes what they answer."""
    said = {"asked": [], "about": {}, "views": {"rows": [views("www.shop.example", "/guide/", "now", 90),
                                                         views("www.shop.example", "/guide/", "before", 30)],
                                                "rowCount": 2, "metadata": {"timeZone": "Australia/Sydney"}},
            NOW: [clicks("https://shop.example/guide", 12, 300)], BEFORE: [clicks("https://shop.example/guide?ref=a", 2, 100)]}

    def respond(method, url, json=None, **kwargs):
        said["asked"].append((url, json))
        if url.startswith("https://analyticsdata."):
            return httpx.Response(200, json=said["views"])
        if json["dimensions"] == ["date"]:
            return httpx.Response(200, json={"rows": [], "metadata": said["about"]})
        return httpx.Response(200, json={"rows": said[json["startDate"]]} if said[json["startDate"]] else {})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(enterprise, "_analytics_login", lambda: ("token", None))
    monkeypatch.setattr(site_week, "access", lambda scope: ("token", "my-project"))
    return said


def answer(*args):
    result = runner.invoke(app, [*WEEK, *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_one_page_written_three_ways_is_one_line(google):
    said = answer()
    assert said["pages_found"] == 1
    assert said["pages"][0] == {
        "page": "shop.example/guide", "views_now": 90, "views_before": 30, "clicks_now": 12, "clicks_before": 2,
        "impressions_now": 300, "impressions_before": 100, "views_change": "up", "clicks_change": "too little to say",
        "impressions_change": "up"}


def test_both_services_are_asked_for_the_same_full_weeks(google):
    said = answer()
    ranges = google["asked"][1][1]["dateRanges"]
    assert [(r["startDate"], r["endDate"]) for r in ranges] == [(NOW, "2026-01-18"), (BEFORE, "2026-01-11")]
    assert [body["endDate"] for _, body in google["asked"][2:]] == ["2026-01-18", "2026-01-11"]
    assert said["search_dates"] == {"startDate": NOW, "endDate": "2026-01-18"}


@pytest.mark.parametrize("name", ["first_incomplete_date", "firstIncompleteDate"])
def test_unfinished_search_days_are_cut_from_both_weeks(google, name):
    google["about"] = {name: "2026-01-16"}
    said = answer()
    assert [body["endDate"] for _, body in google["asked"][2:]] == ["2026-01-15", "2026-01-08"]
    assert "4 of the 7" in said["cannot_know"][-1]


def test_no_finished_search_day_leaves_clicks_out_instead_of_zero(google):
    google["about"] = {"first_incomplete_date": "2026-01-10"}
    said = answer()
    assert said["search_dates"] is None and "clicks_now" not in said["pages"][0] and "clicks_now" not in said["total"]
    assert len(google["asked"]) == 2


def test_a_quiet_site_gets_too_little_to_say(google):
    google["views"]["rows"] = [views("shop.example", "/", "now", 9), views("shop.example", "/", "before", 3)]
    assert answer()["total"]["views_change"] == "too little to say"


def test_a_site_with_no_visit_at_all_is_an_answer(google):
    google["views"] = {"metadata": {"emptyReason": "NO_DATA"}}
    google[NOW] = google[BEFORE] = []
    said = answer()
    assert said["pages"] == [] and said["total"]["views_change"] == "too little to say"


@pytest.mark.parametrize("now,before,verdict", [
    (11, 8, "too little to say"), (110, 100, "no clear change"), (140, 100, "up"), (100, 140, "down"), (20, 0, "up")])
def test_a_change_must_be_larger_than_chance(now, before, verdict):
    assert site_week.change(now, before) == verdict


def test_clear_changes_come_first_and_a_cut_list_says_so(google):
    google["views"]["rows"] = [views("shop.example", "/busy", w, 500) for w in ("now", "before")] + [
        views("shop.example", "/new", "now", 60), views("shop.example", "/small", "now", 2)]
    said = answer("-n", "2")
    assert [page["page"] for page in said["pages"]] == ["shop.example/new", "shop.example/busy"]
    assert (said["pages_shown"], said["pages_found"]) == (2, 4)


def test_sampled_and_cut_analytics_numbers_are_named(google):
    google["views"]["metadata"]["subjectToThresholding"] = True
    google["views"]["rowCount"] = 7
    notes = " ".join(answer()["cannot_know"])
    assert "sampled or withheld" in notes and "7 rows and 2 were read" in notes and "Australia/Sydney" in notes


def test_an_address_in_another_script_is_the_same_page():
    assert site_week.address("Shop.Example", "/%E6%96%87/") == site_week.address("shop.example", "/文")


def test_last_is_the_last_full_week_and_a_running_week_is_refused():
    assert site_week.monday("last", date(2026, 1, 19)) == date(2026, 1, 12)
    assert site_week.monday("last", date(2026, 1, 18)) == date(2026, 1, 5)
    with pytest.raises(typer.BadParameter):
        site_week.monday("2026-01-14", date(2026, 1, 18))


@pytest.mark.parametrize("args", [
    ["ga4", "pages", "123", "--week", "last"], [*WEEK, "--since", "2026-01-01"], [*WEEK[:-1], "soon"],
    ["ga4", "pages", "G-ABC", "--with-search", SITE], ["ga4", "pages", "123", "--with-search", "shop"]])
def test_what_does_not_fit_is_refused_before_google_is_asked(google, args):
    assert runner.invoke(app, args).exit_code == 2
    assert not google["asked"]


CLIENT = {"installed": {"client_id": "invented-id", "client_secret": "invented-secret"}}


@pytest.fixture
def signing_in(tmp_path, monkeypatch):
    """The person approves at once; Google's token answer is said["token"]."""
    from connectonion import address, environment

    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    address.save(address.generate(), environment.global_config_dir())
    file = tmp_path / "client.json"
    file.write_text(json.dumps(CLIENT), encoding="utf-8")
    said = {"back": lambda query: {"code": "one-time", "state": query["state"][0]}, "file": str(file), "form": None,
            "token": {"scope": " ".join(google_reports.SCOPES), "refresh_token": "invented-refresh"}, "threads": []}

    def approve(link):
        query = parse_qs(urlsplit(link).query)
        back = httpx.URL(query["redirect_uri"][0], params=said["back"](query))
        visit = threading.Thread(target=lambda: build_opener(ProxyHandler({})).open(str(back)).read())
        said.update(link=link)
        said["threads"].append(visit)
        visit.start()

    def token(url, form=None, **kwargs):
        said["form"] = form
        return said["token"]

    monkeypatch.setattr(google_reports.webbrowser, "open", approve)
    monkeypatch.setattr(google_reports, "request", token)
    yield said
    for visit in said["threads"]:
        visit.join(5)


def sign_in(said):
    return runner.invoke(app, ["ga4", "login", "--input-file", said["file"], "--wait", "10"])


def test_the_login_is_saved_encrypted_and_opens_both_commands(signing_in, tmp_path):
    result = sign_in(signing_in)
    assert result.exit_code == 0, result.output
    assert "invented-secret" not in result.output and "invented-refresh" not in result.output
    assert signing_in["form"]["code"] == "one-time"
    assert not any(b"invented-refresh" in file.read_bytes() for file in tmp_path.rglob("*") if file.is_file())
    assert google_reports.saved_login().refresh_token == "invented-refresh"


def test_search_console_reads_with_it_and_submits_without_it(signing_in, monkeypatch):
    import google.auth
    from google.auth.exceptions import DefaultCredentialsError
    from googleapiclient.http import HttpRequest

    defaults = []
    monkeypatch.setattr(google.auth, "default", lambda scopes: defaults.append(scopes) or (_ for _ in ()).throw(DefaultCredentialsError()))
    monkeypatch.setattr(HttpRequest, "execute", lambda self: {"siteEntry": []})
    sign_in(signing_in)
    assert runner.invoke(app, ["gsc", "sites"]).exit_code == 0 and not defaults
    assert runner.invoke(app, ["gsc", "submit", SITE, SITE + "sitemap.xml", "--yes"]).exit_code == 1
    assert defaults == [["https://www.googleapis.com/auth/webmasters"]]


def test_only_two_read_only_permissions_are_asked_for(signing_in):
    sign_in(signing_in)
    asked = parse_qs(urlsplit(signing_in["link"]).query)["scope"][0].split()
    assert sorted(scope.rsplit("/", 1)[1] for scope in asked) == ["analytics.readonly", "webmasters.readonly"]


def test_an_unticked_permission_saves_nothing(signing_in):
    signing_in["token"]["scope"] = google_reports.PREFIX + "analytics.readonly"
    assert "webmasters.readonly" in str(sign_in(signing_in).exception)
    assert google_reports.saved_login() is None


def test_a_refusal_at_google_saves_nothing(signing_in):
    signing_in["back"] = lambda query: {"error": "access_denied", "state": query["state"][0]}
    assert "access_denied" in str(sign_in(signing_in).exception)
    assert signing_in["form"] is None


def test_a_login_that_google_will_end_says_when(signing_in):
    signing_in["token"]["refresh_token_expires_in"] = 604799
    assert "in 7 days" in sign_in(signing_in).output


def test_a_credentials_file_named_by_the_person_goes_first(signing_in, monkeypatch):
    sign_in(signing_in)
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "somewhere.json")
    assert google_reports.saved_login() is None


def test_a_client_of_the_wrong_kind_is_refused_before_the_browser_opens(signing_in, tmp_path):
    (tmp_path / "client.json").write_text(json.dumps({"web": CLIENT["installed"]}), encoding="utf-8")
    assert "Desktop app" in str(sign_in(signing_in).exception)
    assert "link" not in signing_in


def test_a_sign_in_that_ended_names_the_way_back(monkeypatch):
    import google.auth
    from google.auth.exceptions import RefreshError

    monkeypatch.setattr(google_reports, "saved_login", lambda: None)
    monkeypatch.setattr(google.auth, "default", lambda scopes: (_ for _ in ()).throw(RefreshError("private detail")))
    with pytest.raises(ExperimentError, match="co ga4 login") as error:
        google_reports.access("webmasters.readonly")
    assert "private detail" not in str(error.value)
