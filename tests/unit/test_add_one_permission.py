"""`co auth google --tasks|--meet` and `co auth microsoft --excel` add one permission to a saved sign-in.

The commands that need these permissions shipped before any sign-in could
grant them. Google issues a token for exactly the list asked for, so the new
permission is asked for together with the ones already saved: a token for
Tasks alone would leave `co gmail` unable to read mail. In every case a
refusal, another account or a missing permission keeps the working sign-in.
"""

import base64
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import httpx
import pytest
from nacl.public import PublicKey, SealedBox
from typer.testing import CliRunner

from connectonion import provider_credentials
from connectonion.cli.commands import auth_commands, google_auth
from connectonion.cli.main import app
from connectonion.environment import read_env_file, selected_env_file

runner = CliRunner()
LATER = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()


def save(provider, scopes, email="me@example.invalid"):
    path = selected_env_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    provider_credentials.save_authorization(provider, path, {
        "access_token": "old-access", "refresh_token": "old-refresh", "expires_at": LATER,
        "scopes": scopes, f"{provider}_email": email})
    return path


@pytest.fixture
def google(monkeypatch):
    """The browser consent, answered with whatever the test puts in `answer`."""
    monkeypatch.setattr(google_auth, "load_api_key", lambda: "key")
    expected, result, answer = {}, {}, {}
    monkeypatch.setattr(auth_commands, "_microsoft_callback_server",
                        lambda **kw: (Mock(), "http://127.0.0.1:1234/callback", expected, result))
    response = Mock(status_code=200)
    def auth_url():
        from urllib.parse import urlencode
        scopes = get.call_args.kwargs["params"]["scopes"].split(",") + ["userinfo.email", "userinfo.profile"]
        query = urlencode({"state": "s", "include_granted_scopes": "false",
                           "scope": " ".join(google_auth.PREFIX + scope for scope in scopes)})
        return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + query}

    response.json.side_effect = auth_url
    get = Mock(return_value=response)
    monkeypatch.setattr(google_auth.requests, "get", get)

    def consent(url):
        params = get.call_args.kwargs["params"]
        payload = {"access_token": "new-access", "refresh_token": "new-refresh", "expires_at": LATER,
                   "scopes": params["scopes"], "google_email": "me@example.invalid", **answer}
        box = SealedBox(PublicKey(bytes.fromhex(params["handoff_public_key"])))
        result["ciphertext"] = base64.urlsafe_b64encode(box.encrypt(json.dumps(payload).encode())).decode()

    monkeypatch.setattr(google_auth.webbrowser, "open", consent)
    return get, answer


@pytest.mark.parametrize("flag,scope,command", [("--tasks", "tasks", "co gtasks lists"),
                                                ("--meet", "meetings.space.readonly", "co meet records")])
def test_google_asks_for_the_saved_permissions_plus_one(google, flag, scope, command):
    get, _ = google
    path = save("google", "gmail.readonly,calendar")
    result = runner.invoke(app, ["auth", "google", flag])
    assert result.exit_code == 0, result.output
    wanted = {"gmail.readonly", "calendar", scope}
    assert set(get.call_args.kwargs["params"]["scopes"].split(",")) == wanted
    values = read_env_file(path)
    assert set(values["GOOGLE_SCOPES"].split(",")) == wanted and values["GOOGLE_REFRESH_TOKEN"] == "new-refresh"
    assert command in result.output


@pytest.mark.parametrize("answer,named", [
    ({"scopes": "gmail.readonly,calendar"}, "tasks"),
    ({"scopes": "tasks,calendar"}, "gmail.readonly"),
    ({"google_email": "other@example.invalid"}, "other@example.invalid"),
])
def test_google_keeps_the_sign_in_when_the_approval_would_lose_something(google, answer, named):
    google[1].update(answer)
    path = save("google", "gmail.readonly,calendar")
    before = read_env_file(path)
    result = runner.invoke(app, ["auth", "google", "--tasks"])
    assert result.exit_code == 1
    assert named in result.output and "unchanged" in result.output
    assert read_env_file(path) == before


def test_google_needs_a_sign_in_to_add_to(google):
    result = runner.invoke(app, ["auth", "google", "--tasks"])
    assert result.exit_code == 1 and "Next: co auth google" in result.output
    google[0].assert_not_called()


def test_google_already_approved_asks_nothing(google):
    save("google", "gmail.readonly,tasks")
    result = runner.invoke(app, ["auth", "google", "--tasks"])
    assert result.exit_code == 0 and "already approved" in result.output
    google[0].assert_not_called()


def test_the_normal_google_sign_in_asks_for_neither(google):
    runner.invoke(app, ["auth", "google"])
    requested = google[0].call_args.kwargs["params"]["scopes"].split(",")
    assert requested == list(google_auth.DEFAULT_SCOPES)
    assert not {"tasks", "meetings.space.readonly"}.intersection(requested)


def test_microsoft_excel_adds_file_write_access_alone(monkeypatch):
    path = save("microsoft", "Mail.ReadWrite,Files.Read.All")
    asked = []
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: asked.append(profile) or {
        "access_token": "narrow", "refresh_token": "new-refresh", "expires_at": LATER,
        "scopes": "User.Read,Files.ReadWrite", "microsoft_email": "me@example.invalid"})
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(
        200, json={"access_token": "full", "refresh_token": "rotated", "expires_at": LATER, "expires_in": 3600},
        request=httpx.Request("POST", url)))
    result = runner.invoke(app, ["auth", "microsoft", "--excel"])
    assert result.exit_code == 0, result.output
    assert asked == ["excel"]
    assert read_env_file(path)["MICROSOFT_SCOPES"] == "Mail.ReadWrite,Files.Read.All,Files.ReadWrite"
    assert "co excel sheets" in result.output


def test_microsoft_excel_refused_keeps_the_sign_in_and_links_its_own_approval(monkeypatch):
    path = save("microsoft", "Mail.ReadWrite")
    before = read_env_file(path)
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")

    def refuse(key, profile):
        raise auth_commands._Refused("access_denied")

    monkeypatch.setattr(auth_commands, "_authorize_microsoft", refuse)
    result = runner.invoke(app, ["auth", "microsoft", "--excel"])
    assert result.exit_code == 1 and "admin-consent?profile=excel" in result.output
    assert read_env_file(path) == before


@pytest.mark.parametrize("args", [
    ["google", "--excel"], ["microsoft", "--tasks"], ["microsoft", "--meet"], ["google", "--tasks", "--meet"],
    ["microsoft", "--excel", "--transcripts"], ["microsoft", "--excel", "--core"],
    ["google", "--tasks", "--scopes", "calendar"], ["--tasks"],
])
def test_each_goes_alone_and_with_its_own_provider(args):
    assert runner.invoke(app, ["auth", *args]).exit_code == 2


@pytest.mark.parametrize("args,command,provider,scopes", [
    (["gtasks", "lists"], "co auth google --tasks", "google", "gmail.readonly"),
    (["meet", "records"], "co auth google --meet", "google", "gmail.readonly"),
    (["excel", "sheets", "ID"], "co auth microsoft --excel", "microsoft", "Files.Read.All"),
])
def test_a_command_without_its_permission_names_the_step_that_adds_it(args, command, provider, scopes, monkeypatch):
    save(provider, scopes)
    monkeypatch.setattr(httpx, "request", lambda *a, **k: pytest.fail("nothing is sent"))
    result = runner.invoke(app, args)
    assert result.exit_code != 0 and f"Next: {command}" in str(result.exception)
