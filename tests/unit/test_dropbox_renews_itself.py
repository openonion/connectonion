"""`co dropbox connect` saves a sign-in that renews itself; a plain DROPBOX_TOKEN still works.

Dropbox access tokens end after a few hours, so a saved DROPBOX_TOKEN made
every later command fail until someone generated another by hand.
"""

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.main import app

runner = CliRunner()
APP = {"DROPBOX_APP_KEY": "app-key", "DROPBOX_APP_SECRET": "app-secret"}


@pytest.fixture
def dropbox(monkeypatch, tmp_path):
    """A stand-in Dropbox that accepts only the newest access token it issued."""
    settings, saved, calls = dict(APP), {}, []
    state = {"issued": 0, "refresh": "refresh-1"}

    def respond(method, url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/oauth2/token"):
            state["issued"] += 1
            answer = {"access_token": f"access-{state['issued']}", "expires_in": 14400}
            if kwargs["data"]["grant_type"] == "authorization_code" and state["refresh"]:
                answer["refresh_token"] = state["refresh"]
            return httpx.Response(200, json=answer)
        fresh = kwargs["headers"]["Authorization"] in (f"Bearer access-{state['issued']}", "Bearer by-hand")
        return httpx.Response(200 if fresh else 401, json={"entries": []} if fresh else {"error_summary": "expired"})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", settings.get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: saved.update({name: value}))
    return settings, saved, calls, state


def test_connect_prints_a_link_that_asks_for_a_renewable_sign_in(dropbox):
    result = runner.invoke(app, ["dropbox", "connect"])
    link = next(line for line in result.stdout.splitlines() if line.startswith("https://"))
    query = parse_qs(urlparse(link).query)
    assert query == {"client_id": ["app-key"], "response_type": ["code"], "token_access_type": ["offline"]}
    assert dropbox[2] == [] and "app-secret" not in result.output


def test_connect_with_the_code_saves_the_refresh_token_and_never_prints_it(dropbox):
    _, saved, calls, _ = dropbox
    result = runner.invoke(app, ["dropbox", "connect", "the-code"])
    assert result.exit_code == 0, result.output
    assert saved == {"DROPBOX_REFRESH_TOKEN": "refresh-1"}
    assert calls[0][1]["data"] == {"grant_type": "authorization_code", "code": "the-code",
                                   "client_id": "app-key", "client_secret": "app-secret"}
    assert "refresh-1" not in result.output and "access-1" not in result.output


def test_a_sign_in_that_cannot_renew_is_not_saved(dropbox):
    dropbox[3]["refresh"] = None
    result = runner.invoke(app, ["dropbox", "connect", "the-code"])
    assert result.exit_code != 0 and dropbox[1] == {}


def test_one_access_token_serves_several_commands_and_a_refused_one_is_renewed(dropbox):
    settings, _, calls, state = dropbox
    settings["DROPBOX_REFRESH_TOKEN"] = "refresh-1"
    for _ in range(2):
        assert runner.invoke(app, ["dropbox", "list"]).exit_code == 0
    assert state["issued"] == 1
    state["issued"] = 5  # Dropbox no longer accepts access-1
    result = runner.invoke(app, ["dropbox", "info", "/a.pdf"])
    assert result.exit_code == 0 and json.loads(result.stdout) == {"entries": []}
    assert calls[-2][1]["data"]["grant_type"] == "refresh_token"


def test_a_token_made_by_hand_still_works_without_an_app(dropbox):
    settings, _, calls, _ = dropbox
    settings.clear()
    settings["DROPBOX_TOKEN"] = "by-hand"
    assert runner.invoke(app, ["dropbox", "list"]).exit_code == 0
    assert len(calls) == 1


def test_with_neither_it_says_how_to_connect(dropbox):
    result = runner.invoke(app, ["dropbox", "list"])
    assert result.exit_code != 0 and "Next: co dropbox connect" in str(result.exception)
    assert dropbox[2] == []
