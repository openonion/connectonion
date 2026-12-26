"""The experiments added after #2159: Google Tasks, meeting transcripts, maps, rentals, Xero and social posting.

Offline only, like test_experimental_connectors.py: one request per read, the
preview/--yes boundary on every write, and the few pieces of real logic
(token caching, WebVTT to lines, Meet speaker names).
"""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, meetings
from connectonion.cli.main import app

runner = CliRunner()

ANSWER = {"access_token": "token", "expires_in": 3600, "accessJwt": "jwt", "did": "did:plc:me", "sub": "member",
          "id": "me-id", "provider_field": {"unchanged": True}}
SETTINGS = {"CO_MAPS": None, "MASTODON_URL": "https://mastodon.example", "BLUESKY_PDS": None}


@pytest.fixture
def calls(monkeypatch):
    captured = []

    def respond(method, url, **kwargs):
        captured.append((method, url, kwargs))
        return httpx.Response(200, json=ANSWER)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(api, "oauth_token", lambda provider: provider + "-access")
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: SETTINGS.get(name, "fake-secret"))
    return captured


@pytest.mark.parametrize("args,url", [
    (["gtasks", "lists"], "https://tasks.googleapis.com/tasks/v1/users/@me/lists"),
    (["gtasks", "tasks", "list 1"], "https://tasks.googleapis.com/tasks/v1/lists/list%201/tasks"),
    (["meet", "records"], "https://meet.googleapis.com/v2/conferenceRecords"),
    (["meet", "transcripts", "abc"], "https://meet.googleapis.com/v2/conferenceRecords/abc/transcripts"),
    (["teams-meeting", "transcripts", "m1"], "https://graph.microsoft.com/v1.0/me/onlineMeetings/m1/transcripts"),
    (["maps", "place", "Marina Bay Sands"], "https://places.googleapis.com/v1/places:searchText"),
    (["maps", "route", "A", "B", "--mode", "walk"], "https://routes.googleapis.com/directions/v2:computeRoutes"),
    (["hostaway", "reservations", "--from", "2027-01-01"], "https://api.hostaway.com/v1/reservations"),
    (["guesty", "listings"], "https://open-api.guesty.com/v1/listings"),
    (["xero", "pnl", "2026-07-01", "2026-12-31"], "https://api.xero.com/api.xro/2.0/Reports/ProfitAndLoss"),
    (["mastodon", "whoami"], "https://mastodon.example/api/v1/accounts/verify_credentials"),
    (["reddit", "whoami"], "https://oauth.reddit.com/api/v1/me"),
    (["linkedin", "whoami"], "https://api.linkedin.com/v2/userinfo"),
    (["bluesky", "feed"], "https://bsky.social/xrpc/app.bsky.feed.getAuthorFeed"),
])
def test_reads_reach_the_provider_and_print_its_json(args, url, calls):
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert calls[-1][1] == url
    assert json.loads(result.stdout)["provider_field"] == {"unchanged": True}


@pytest.mark.parametrize("args,url", [
    (["gtasks", "create", "Call the plumber", "--due", "2027-01-05"], "https://tasks.googleapis.com/tasks/v1/lists/%40default/tasks"),
    (["gtasks", "complete", "t1"], "https://tasks.googleapis.com/tasks/v1/lists/%40default/tasks/t1"),
    (["bluesky", "post", "hello"], "https://bsky.social/xrpc/com.atproto.repo.createRecord"),
    (["mastodon", "post", "hello"], "https://mastodon.example/api/v1/statuses"),
    (["reddit", "post", "test", "Hello", "--text", "body"], "https://oauth.reddit.com/api/submit"),
    (["linkedin", "post", "hello"], "https://api.linkedin.com/rest/posts"),
])
def test_every_write_previews_without_credentials_and_needs_yes(args, url, calls, monkeypatch):
    def no_credentials(*args):
        pytest.fail("A preview must not read credentials")

    with monkeypatch.context() as context:
        context.setattr(environment, "setting", no_credentials)
        context.setattr(api, "oauth_token", no_credentials)
        preview = runner.invoke(app, args)
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.stdout)["next"].startswith("Repeat the same command with --yes")
    assert not calls
    applied = runner.invoke(app, args + ["--yes"])
    assert applied.exit_code == 0, applied.output
    assert calls[-1][1] == url and calls[-1][0] in {"POST", "PATCH"}


def test_linkedin_posts_as_the_token_member(calls):
    assert runner.invoke(app, ["linkedin", "post", "hello", "--yes"]).exit_code == 0
    assert calls[-1][2]["json"]["author"] == "urn:li:person:member"
    assert calls[-1][2]["headers"]["X-Restli-Protocol-Version"] == "2.0.0"


def test_linkedin_asks_for_a_version_it_has_not_retired(calls):
    """202511 was pinned here and LinkedIn retired it on 2026-11-16, so every post was refused."""
    runner.invoke(app, ["linkedin", "post", "hello", "--yes"])
    assert calls[-1][2]["headers"]["LinkedIn-Version"] >= "202611"


@pytest.mark.parametrize("typed,sent", [
    ("Shipped (finally)", r"Shipped \(finally\)"),
    ("co_ai * 2 [beta] <a@b>", r"co\_ai \* 2 \[beta\] \<a\@b\>"),
    ("New: #agents and issue#5", r"New: #agents and issue\#5"),
    ("C:\\tmp", r"C:\\tmp"),
    ("普通文字 #智能体", "普通文字 #智能体"),
])
def test_linkedin_publishes_punctuation_as_typed(typed, sent, calls):
    preview = json.loads(runner.invoke(app, ["linkedin", "post", typed]).stdout)
    assert preview["body"]["commentary"] == typed
    assert runner.invoke(app, ["linkedin", "post", typed, "--yes"]).exit_code == 0
    assert calls[-1][2]["json"]["commentary"] == sent


def test_linkedin_prints_the_new_posts_id(calls, monkeypatch):
    def respond(method, url, **kwargs):
        if method == "GET":
            return httpx.Response(200, json=ANSWER)
        return httpx.Response(201, headers={"x-restli-id": "urn:li:share:7"})

    monkeypatch.setattr(httpx, "request", respond)
    result = runner.invoke(app, ["linkedin", "post", "hello", "--yes"])
    assert json.loads(result.stdout) == {"status": 201, "id": "urn:li:share:7"}


def test_reddit_post_needs_exactly_one_of_text_or_url(calls):
    assert runner.invoke(app, ["reddit", "post", "test", "Hello"]).exit_code != 0
    assert runner.invoke(app, ["reddit", "post", "test", "Hello", "--text", "a", "--url", "https://x.example"]).exit_code != 0
    assert not calls


def test_a_client_credentials_token_is_reused_until_it_expires(calls):
    for _ in range(3):
        assert runner.invoke(app, ["guesty", "listings"]).exit_code == 0
    token_requests = [c for c in calls if c[1].endswith("/oauth2/token")]
    assert len(token_requests) == 1
    assert token_requests[0][2]["data"]["grant_type"] == "client_credentials"
    assert all(c[2]["headers"].get("Authorization") == "Bearer token" for c in calls if "/v1/listings" in c[1])


def test_mastodon_refuses_an_instance_address_that_is_not_plain_https(calls, monkeypatch):
    monkeypatch.setitem(SETTINGS, "MASTODON_URL", "http://mastodon.example")
    result = runner.invoke(app, ["mastodon", "whoami"])
    assert isinstance(result.exception, api.ExperimentError)
    assert not calls


def test_vtt_becomes_time_speaker_and_words():
    vtt = ("WEBVTT\n\n0f6c1d2e-aaaa-bbbb-cccc-1234567890ab/12-0\n00:00:03.120 --> 00:00:05.000\n"
           "<v Nadia Marsh>Shall we start?</v>\n\n00:00:06.000 --> 00:00:08.000\n<v Sam Lee>Yes.</v>\n")
    assert meetings.vtt_lines(vtt) == ["00:00:03  Nadia Marsh: Shall we start?", "00:00:06  Sam Lee: Yes."]


def test_meet_text_names_each_speaker(monkeypatch):
    pages = {
        "entries": {"transcriptEntries": [{"participant": "conferenceRecords/r/participants/p1",
                                           "text": "Hello", "startTime": "2026-12-20T09:00:05Z"}]},
        "participants": {"participants": [{"name": "conferenceRecords/r/participants/p1",
                                           "signedinUser": {"displayName": "Nadia Marsh"}}]},
    }
    monkeypatch.setattr(meetings, "google", lambda url, **kwargs: pages[url.rsplit("/", 1)[1]])
    result = runner.invoke(app, ["meet", "text", "conferenceRecords/r/transcripts/t"])
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "09:00:05  Nadia Marsh: Hello"


def test_teams_find_accepts_only_a_teams_join_link(calls):
    assert runner.invoke(app, ["teams-meeting", "find", "https://evil.example/join"]).exit_code != 0
    assert not calls
