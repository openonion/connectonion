"""What the Dec 20 audit of the experimental connectors fixed (#2153).

Each test is one thing a person ran into, or would have, before a real
account ever touched these commands: a traceback for a typo in a path, an
error that never said why, a token kept from another account, a refused
Reddit post that looked posted, a scope co cannot ask for, a preview that
did not say which item it would change.
"""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, provider_credentials
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
ANSWER = {"access_token": "token", "expires_in": 3600, "provider_field": {"unchanged": True}}


@pytest.fixture
def settings(monkeypatch):
    values = {}
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: values.get(name, "fake-secret"))
    monkeypatch.setattr(api, "oauth_token", lambda provider: provider + "-access")
    return values


@pytest.fixture
def calls(monkeypatch, settings):
    captured = []

    def respond(method, url, **kwargs):
        captured.append((method, url, kwargs))
        return httpx.Response(200, json=ANSWER)

    monkeypatch.setattr(httpx, "request", respond)
    return captured


def test_a_missing_input_file_is_one_line_not_a_traceback(calls):
    result = runner.invoke(app, ["hubspot", "create", "--input-file", "/no/such/file.json", "--yes"])
    assert isinstance(result.exception, api.ExperimentError)
    assert "no such file" in str(result.exception)
    assert not calls


def test_input_that_is_not_json_says_so(calls, tmp_path):
    path = tmp_path / "contact.json"
    path.write_text("not json", encoding="utf-8")
    result = runner.invoke(app, ["airtable", "create", "base", "table", "--input-file", str(path)])
    assert isinstance(result.exception, api.ExperimentError)
    assert "is not valid JSON" in str(result.exception)


def test_a_failure_says_what_the_status_means_and_what_the_provider_said(monkeypatch):
    answer = {"error": {"message": "Google Docs API has not been used in project 123 before or it is disabled."}}
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(403, json=answer))
    with pytest.raises(api.ExperimentError) as failure:
        api.request("https://docs.googleapis.com/v1/documents/x", token="tok-123456")
    message = str(failure.value)
    assert "HTTP 403" in message and "lacks permission" in message
    assert "Google Docs API has not been used" in message
    assert failure.value.status == 403
    # A read needs no warning about retrying a write.
    assert "retrying a write" not in message


def test_the_provider_reason_never_carries_a_credential_it_echoes(monkeypatch):
    answer = {"message": "token tok-123456 and key k-987654 are invalid"}
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(401, json=answer))
    with pytest.raises(api.ExperimentError) as failure:
        api.request("https://api.trello.com/1/members/me?key=k-987654", token="tok-123456", method="POST")
    message = str(failure.value)
    assert "tok-123456" not in message and "k-987654" not in message
    assert "[redacted]" in message and "wrong, expired or revoked" in message
    assert "retrying a write" in message


def test_basic_auth_passwords_are_redacted_too(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(401, json={"error": "bad pw-555555"}))
    with pytest.raises(api.ExperimentError) as failure:
        api.request("https://x.zendesk.com/api/v2/tickets.json", auth=httpx.BasicAuth("me/token", "pw-555555"))
    assert "pw-555555" not in str(failure.value)


def scopes(monkeypatch, provider_scopes):
    record = SimpleNamespace(scopes=provider_scopes)
    monkeypatch.setattr(provider_credentials, "resolve_provider_credentials", lambda provider: record)


@pytest.mark.parametrize("args,granted,said", [
    (["gtasks", "lists"], {"drive", "calendar"}, "does not include Google Tasks"),
    (["meet", "records"], {"drive", "calendar"}, "does not include Google Meet records"),
    (["gdocs", "create", "Report", "--yes"], {"drive.readonly"}, "read-only Drive access"),
    (["excel", "update", "f", "Sheet1", "A1", "--input-file", "-", "--yes"], {"Files.Read.All"},
     "needs file write access (Files.ReadWrite) even to read"),
    (["excel", "sheets", "f"], {"Files.Read.All"}, "grants files read-only"),
    (["teams-meeting", "transcripts", "m1"], {"OnlineMeetings.Read"}, "Next: co auth microsoft --transcripts"),
    (["todo", "lists"], {"Mail.Read"}, "does not include To Do"),
])
def test_a_scope_co_cannot_or_did_not_ask_for_stops_before_the_request(args, granted, said, calls, monkeypatch):
    scopes(monkeypatch, granted)
    result = runner.invoke(app, args, input='[["a"]]')
    assert isinstance(result.exception, api.ExperimentError), result.output
    assert said in str(result.exception)
    assert not calls


def test_a_sign_in_with_no_saved_scope_list_is_let_through(calls, monkeypatch):
    scopes(monkeypatch, set())
    assert runner.invoke(app, ["gtasks", "lists"]).exit_code == 0
    assert calls


def test_teams_find_still_works_with_the_normal_sign_in(calls, monkeypatch):
    scopes(monkeypatch, {"OnlineMeetings.Read"})
    result = runner.invoke(app, ["teams-meeting", "find", "https://teams.microsoft.com/l/meetup-join/x"])
    assert result.exit_code == 0, result.output


def test_changing_the_client_id_gets_that_accounts_token_not_the_old_one(calls, settings):
    settings["XERO_CLIENT_ID"] = "first-client"
    assert runner.invoke(app, ["xero", "invoices"]).exit_code == 0
    settings["XERO_CLIENT_ID"] = "second-client"
    assert runner.invoke(app, ["xero", "invoices"]).exit_code == 0
    assert len([c for c in calls if c[1].endswith("/connect/token")]) == 2


def test_a_revoked_cached_token_is_dropped_and_a_read_runs_once_more(monkeypatch, settings):
    answers = iter([httpx.Response(200, json=ANSWER), httpx.Response(401, json={}),
                    httpx.Response(200, json=ANSWER), httpx.Response(200, json={"result": "ok"})])
    seen = []

    def respond(method, url, **kwargs):
        seen.append(url)
        return next(answers)

    monkeypatch.setattr(httpx, "request", respond)
    result = runner.invoke(app, ["hostaway", "listings"])
    assert result.exit_code == 0, result.output
    assert [url.rsplit("/", 1)[-1] for url in seen] == ["accessTokens", "listings", "accessTokens", "listings"]


def test_guesty_does_not_spend_a_second_token_request_on_a_401(monkeypatch, settings):
    answers = iter([httpx.Response(200, json=ANSWER), httpx.Response(401, json={})])
    monkeypatch.setattr(httpx, "request", lambda method, url, **kwargs: next(answers))
    result = runner.invoke(app, ["guesty", "listings"])
    assert isinstance(result.exception, api.ExperimentError)
    # The bad token is gone, so the next run asks for a fresh one.
    path, saved = api._token_cache()
    assert not any(name.startswith("guesty:") for name in saved)


def test_a_reddit_post_reddit_refused_is_an_error_not_a_success(monkeypatch, settings):
    refused = {"json": {"errors": [["SUBREDDIT_NOEXIST", "that subreddit doesn't exist", "sr"]]}}
    answers = iter([httpx.Response(200, json=ANSWER), httpx.Response(200, json=refused)])
    monkeypatch.setattr(httpx, "request", lambda method, url, **kwargs: next(answers))
    result = runner.invoke(app, ["reddit", "post", "nope", "Hi", "--text", "a", "--yes"])
    assert isinstance(result.exception, api.ExperimentError)
    assert "SUBREDDIT_NOEXIST" in str(result.exception) and "Nothing was published" in str(result.exception)


@pytest.mark.parametrize("args,target", [
    (["todo", "complete", "list-1", "task-9"], {"list": "list-1", "task": "task-9"}),
    (["trello", "move", "card-3", "list-2"], {"card": "card-3"}),
    (["trello", "comment", "card-3", "Sent"], {"card": "card-3"}),
    (["zendesk", "reply", "42", "--input-file", "-", "--public"], {"ticket": "42", "public": True}),
    (["gtasks", "complete", "t1", "--list", "L"], {"list": "L", "task": "t1"}),
    (["todoist", "complete", "7"], {"task": "7"}),
])
def test_a_preview_names_the_item_it_would_change(args, target, calls):
    result = runner.invoke(app, args, input="thanks")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["target"] == target
    assert not calls
