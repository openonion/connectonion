"""Local Google handoff: no status polling, no remote credential store."""
from urllib.parse import urlencode
import base64
import json
from unittest.mock import Mock
import pytest
from nacl.public import PublicKey, SealedBox
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.cli.commands import auth_commands, google_auth


def consent_url(*tools, include="false"):
    names = ("userinfo.email", "userinfo.profile", *tools)
    query = urlencode({"state": "test-state", "include_granted_scopes": include,
                       "scope": " ".join(google_auth.PREFIX + name for name in names)})
    return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + query}


@pytest.fixture
def flow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(google_auth, "load_api_key", lambda: "test-account")
    server, expected, result = Mock(), {}, {}
    monkeypatch.setattr(auth_commands, "_microsoft_callback_server", lambda **kw: (server, "http://127.0.0.1:1234/callback", expected, result))
    response = Mock(status_code=200)
    response.json.return_value = consent_url("youtube.readonly")
    get = Mock(return_value=response)
    monkeypatch.setattr(google_auth.requests, "get", get)
    payload = dict(access_token="test-access", refresh_token="test-refresh", expires_at="2099-01-01T00:00:00Z",
                   scopes="youtube.readonly", google_email="user@example.invalid")
    def consent(url):
        public_key = get.call_args.kwargs["params"]["handoff_public_key"]
        result["ciphertext"] = base64.urlsafe_b64encode(SealedBox(PublicKey(bytes.fromhex(public_key))).encrypt(json.dumps(payload).encode())).decode()
    monkeypatch.setattr(google_auth.webbrowser, "open", consent)
    return tmp_path, server, result, response, get, payload


@pytest.mark.parametrize("scopes", ["youtube.readonly", "youtube.readonly, youtube.readonly"])
def test_handoff_saves_only_locally_and_keeps_actual_grant(flow, scopes):
    path, server, _, _, get, _ = flow
    args = ["auth", "google", "--scopes", scopes]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    saved = (path / "config/keys.env").read_text()
    assert "GOOGLE_SCOPES=youtube.readonly" in saved
    assert "GOOGLE_REFRESH_TOKEN=test-refresh" in saved
    assert "test-refresh" not in result.output and "test-access" not in result.output
    assert get.call_count == 1 and get.call_args.args[0].endswith("/google/init")
    assert get.call_args.kwargs["params"].get("scopes") == "youtube.readonly"
    server.server_close.assert_called_once()


def test_cancel_preserves_existing_credentials(flow, monkeypatch):
    path, server, callback, _, _, _ = flow
    config = path / "config"
    config.mkdir()
    (config / "keys.env").write_text("GOOGLE_REFRESH_TOKEN=old\n")
    monkeypatch.setattr(google_auth.webbrowser, "open", lambda url: callback.update(error="denied"))
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1
    assert (config / "keys.env").read_text() == "GOOGLE_REFRESH_TOKEN=old\n"
    assert "co auth google" in result.output
    server.server_close.assert_called_once()


def test_bad_ciphertext_cannot_overwrite_credentials(flow, monkeypatch):
    path, _, callback, _, _, _ = flow
    monkeypatch.setattr(google_auth.webbrowser, "open", lambda url: callback.update(ciphertext="invalid"))
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1
    assert not (path / "config/keys.env").exists()


def test_wrong_consent_host_not_opened(flow, monkeypatch):
    _, _, _, response, _, _ = flow
    response.json.return_value = {"auth_url": "https://evil.invalid/?state=test"}
    browser = Mock()
    monkeypatch.setattr(google_auth.webbrowser, "open", browser)
    assert CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"]).exit_code == 1
    browser.assert_not_called()


def test_scope_typo_is_usage_error_before_network(flow):
    _, _, _, _, get, _ = flow
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "unknown"])
    assert result.exit_code == 2
    get.assert_not_called()


def test_backend_error_does_not_print_body(flow):
    _, _, _, response, _, _ = flow
    response.status_code = 500
    response.text = "private-provider-body"
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1
    assert "private-provider-body" not in result.output


def test_default_goes_straight_to_google_and_saves_only_checked_scopes(flow, monkeypatch):
    path, _, _, response, get, payload = flow
    expected = ("gmail.send", "gmail.readonly", "gmail.modify", "calendar",
                "drive", "youtube", "contacts", "contacts.other.readonly")
    response.json.return_value = consent_url(*expected)
    payload["scopes"] = "gmail.send"
    browser = Mock(wraps=google_auth.webbrowser.open)
    monkeypatch.setattr(google_auth.webbrowser, "open", browser)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("unexpected terminal prompt"))
    result = CliRunner().invoke(app, ["auth", "google"])
    assert result.exit_code == 0, result.output
    browser.assert_called_once_with(response.json.return_value["auth_url"])
    assert get.call_args.kwargs["params"]["scopes"] == ",".join(expected)
    assert "Granted: gmail.send" in result.output
    saved = (path / "config/keys.env").read_text()
    assert "GOOGLE_SCOPES=gmail.send" in saved and "drive" not in saved


@pytest.mark.parametrize("request_url", [
    consent_url("youtube.readonly", "drive"),
    consent_url("youtube.readonly", include="true"),
])
def test_broker_cannot_add_permissions(flow, monkeypatch, request_url):
    flow[3].json.return_value = request_url
    browser = Mock()
    monkeypatch.setattr(google_auth.webbrowser, "open", browser)
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1
    browser.assert_not_called()


def test_multiple_choices_and_partial_grant(flow):
    flow[3].json.return_value = consent_url("gmail.send", "youtube.readonly")
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "gmail.send,youtube.readonly"])
    assert result.exit_code == 0 and "Not granted: gmail.send" in result.output
    assert flow[4].call_args.kwargs["params"]["scopes"] == "gmail.send,youtube.readonly"
    saved = (flow[0] / "config/keys.env").read_text()
    assert "GOOGLE_SCOPES=youtube.readonly" in saved and "gmail.send" not in saved


def test_broader_grant_does_not_replace_connection(flow):
    flow[5]["scopes"] = "youtube.readonly,drive"
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1 and "outside the request" in result.output
    assert not (flow[0] / "config/keys.env").exists()


def test_send_only_account_can_send_but_not_read(flow, monkeypatch):
    from connectonion.useful_tools.gmail import Gmail
    send = Mock()
    monkeypatch.setattr(Gmail, "send", send)
    flow[3].json.return_value = consent_url("gmail.send")
    flow[5]["scopes"] = "gmail.send"
    runner = CliRunner()
    assert runner.invoke(app, ["auth", "google", "--scopes", "gmail.send"]).exit_code == 0
    result = runner.invoke(app, ["gmail", "send", "example@example.invalid", "test", "body"])
    assert result.exit_code == 0, result.output
    send.assert_called_once()
    assert runner.invoke(app, ["gmail", "inbox"]).exit_code == 1


def test_identity_only_response_preserves_previous_grant(flow):
    config = flow[0] / "config"
    config.mkdir()
    old = config / "keys.env"
    old.write_text("GOOGLE_REFRESH_TOKEN=previous\n")
    flow[5]["scopes"] = ""
    result = CliRunner().invoke(app, ["auth", "google", "--scopes", "youtube.readonly"])
    assert result.exit_code == 1 and "No Google tool permissions granted" in result.output
    assert "previous" not in result.output
    assert "Google connected" not in result.output
    assert old.read_text() == "GOOGLE_REFRESH_TOKEN=previous\n"
