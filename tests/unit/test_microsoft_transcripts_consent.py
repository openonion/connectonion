"""`co auth microsoft --transcripts` adds Teams transcripts to the saved sign-in, alone.

Aaron wants Teams transcripts pulled straight from the command line. The scope
they need, OnlineMeetingTranscript.Read.All, takes an administrator's consent;
in the normal sign-in it would fail the whole consent for most work accounts.
So it is its own step, asked for only by someone who wants transcripts, and
whatever happens there the working sign-in is kept: nothing is saved until
the new approval has been exchanged for a token that covers everything the
account approved before.
"""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import typer
from typer.testing import CliRunner

from connectonion import provider_credentials
from connectonion.backend import backend_url
from connectonion.cli.commands import auth_commands
from connectonion.cli.main import app
from connectonion.environment import read_env_file, selected_env_file


runner = CliRunner()
SCOPE = "OnlineMeetingTranscript.Read.All"
LATER = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()


@pytest.fixture
def signed_in(monkeypatch):
    path = selected_env_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    provider_credentials.save_authorization("microsoft", path, {
        "access_token": "old-access", "refresh_token": "old-refresh", "expires_at": LATER,
        "scopes": "Mail.ReadWrite,Calendars.Read,OnlineMeetings.Read", "microsoft_email": "me@contoso.com"})
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")
    return path


def granted(email="me@contoso.com", scopes=f"User.Read,{SCOPE}"):
    return {"access_token": "narrow-access", "refresh_token": "new-refresh", "expires_at": LATER,
            "scopes": scopes, "microsoft_email": email}


def refreshes(monkeypatch, status=200):
    calls = []

    def post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        return httpx.Response(status, json={"access_token": "full-access", "refresh_token": "rotated-refresh",
                                            "expires_at": LATER, "expires_in": 3600},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


def saved(path):
    return read_env_file(path)


def run(capsys):
    with pytest.raises(typer.Exit):
        auth_commands.handle_microsoft_add("transcripts")
    return capsys.readouterr().out.replace("\n", " ")


def test_it_asks_microsoft_for_the_transcripts_profile_and_saves_the_union(signed_in, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: asked.append(profile) or granted())
    calls = refreshes(monkeypatch)
    auth_commands.handle_microsoft_add("transcripts")
    values = saved(signed_in)
    assert asked == ["transcripts"]
    # The new refresh token was exchanged first, and the token saved is the refreshed one, not the narrow one.
    assert calls == [{"refresh_token": "new-refresh"}]
    assert values["MICROSOFT_ACCESS_TOKEN"] == "full-access"
    assert values["MICROSOFT_REFRESH_TOKEN"] == "rotated-refresh"
    assert values["MICROSOFT_SCOPES"] == f"Mail.ReadWrite,Calendars.Read,OnlineMeetings.Read,{SCOPE}"
    assert values["MICROSOFT_EMAIL"] == "me@contoso.com"
    assert "co teams-meeting recent" in capsys.readouterr().out


def test_a_refused_approval_keeps_the_sign_in_and_names_the_transcripts_admin_link(signed_in, monkeypatch, capsys):
    before = saved(signed_in)

    def refuse(key, profile):
        raise auth_commands._Refused("access_denied AADSTS90094")

    monkeypatch.setattr(auth_commands, "_authorize_microsoft", refuse)
    out = run(capsys)
    assert saved(signed_in) == before
    assert "unchanged" in out
    assert f"{backend_url()}/api/v1/oauth/microsoft/admin-consent?profile=transcripts" in out.replace(" ", "")


def test_approving_as_another_account_changes_nothing(signed_in, monkeypatch, capsys):
    before = saved(signed_in)
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: granted("other@contoso.com"))
    out = run(capsys)
    assert saved(signed_in) == before and "other@contoso.com" in out and "me@contoso.com" in out


def test_an_answer_without_the_scope_changes_nothing(signed_in, monkeypatch, capsys):
    before = saved(signed_in)
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: granted(scopes="User.Read"))
    run(capsys)
    assert saved(signed_in) == before


def test_a_failed_exchange_keeps_the_old_sign_in(signed_in, monkeypatch, capsys):
    before = saved(signed_in)
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: granted())
    refreshes(monkeypatch, status=400)
    out = run(capsys)
    assert saved(signed_in) == before and "unchanged" in out


def test_without_a_microsoft_sign_in_it_says_to_sign_in_first(monkeypatch, capsys):
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: pytest.fail("no consent asked"))
    assert "Next: co auth microsoft" in run(capsys)


def test_already_approved_asks_nothing(signed_in, monkeypatch, capsys):
    values = saved(signed_in)
    provider_credentials.save_authorization("microsoft", signed_in, {
        "access_token": "a", "refresh_token": "r", "expires_at": LATER,
        "scopes": f"Mail.ReadWrite,{SCOPE}", "microsoft_email": "me@contoso.com"})
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", lambda key, profile: pytest.fail("no consent asked"))
    auth_commands.handle_microsoft_add("transcripts")
    assert "already approved" in capsys.readouterr().out


@pytest.mark.parametrize("extra", [["--core"], ["--add"], ["--read-only"]])
def test_transcripts_goes_alone(extra):
    result = runner.invoke(app, ["auth", "microsoft", "--transcripts", *extra])
    assert result.exit_code == 2


def test_transcripts_is_only_for_microsoft():
    assert runner.invoke(app, ["auth", "google", "--transcripts"]).exit_code == 2


@pytest.mark.parametrize("core", [False, True])
def test_the_normal_sign_in_still_asks_for_its_own_profile(monkeypatch, core):
    asked = []
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")
    monkeypatch.setattr(auth_commands, "_authorize_microsoft",
                        lambda key, profile: asked.append(profile) or granted(scopes="Mail.ReadWrite"))
    monkeypatch.setattr(auth_commands, "_finish_microsoft", lambda credentials, add=False: None)
    auth_commands.handle_microsoft_auth(core=core)
    assert asked == ["core" if core else "full"]
