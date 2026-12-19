"""Read-only shared mailbox pilot, #3738. All Graph requests are synthetic."""
import json
from unittest.mock import Mock

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import auth_commands, outlook_commands
from connectonion.cli.main import app
from connectonion.provider_credentials import ProviderCredentials, ProviderCredentialError, refresh_credentials
from connectonion.useful_tools.outlook import Outlook

MAILBOX = "quotes@example.test"
ROOT = f"/users/{MAILBOX}"
APP_ID = "00000000-0000-0000-0000-000000000001"
SCOPES = "User.Read Mail.Read Mail.Read.Shared"
MESSAGE = {"id": "graph-id", "internetMessageId": "<mail@example.test>", "webLink": "https://example.test/a",
           "parentFolderId": "child", "hasAttachments": True, "receivedDateTime": "2026-12-02T00:00:00Z"}


@pytest.fixture
def outlook(monkeypatch):
    client = Outlook.__new__(Outlook)
    client._credentials = ProviderCredentials("microsoft", {"MICROSOFT_SCOPES": SCOPES,
                                                           "MICROSOFT_EMAIL": "reader@example.test"})
    client._allow_external_attachments = True
    monkeypatch.setattr(outlook_commands, "_outlook", lambda: client)
    monkeypatch.setattr(outlook_commands, "resolve_provider_credentials", lambda key: client._credentials)
    return client


def invoke(*args):
    result = CliRunner().invoke(app, ["outlook", *args, "--mailbox", MAILBOX])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def test_paths_and_unbounded_window(outlook):
    calls = []
    def graph(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path == ROOT + "/mailFolders":
            return {"value": [{"id": "i", "displayName": "Inbox", "childFolderCount": 1}]}
        if path.endswith("/childFolders"):
            return {"value": [{"id": "child", "displayName": "Auto Quotes"}]}
        if path == ROOT + "/mailFolders/child/messages":
            return {"value": [dict(MESSAGE, id=str(n)) for n in range(10)],
                    "@odata.nextLink": outlook.GRAPH_API_URL + path + "?skip=10"}
        assert path == ROOT + "/mailFolders/child/messages?skip=10"
        return {"value": [MESSAGE]}
    outlook._request = graph
    paths = json.loads(invoke("folders", "--json"))
    assert [row["path"] for row in paths] == ["Inbox", "Inbox/Auto Quotes"]
    rows = json.loads(invoke("inbox", "--folder", "Inbox/Auto Quotes", "--since", "2026-12-01",
                             "--until", "2026-12-04", "--json"))
    assert len(rows) == 11
    assert rows[-1]["folderPath"] == "Inbox/Auto Quotes"
    for key in ("internetMessageId", "webLink", "parentFolderId", "hasAttachments", "id"):
        assert rows[-1][key] == MESSAGE[key]
    assert all(method == "GET" for method, _, _ in calls)
    assert all(c[2]["headers"]["Prefer"] == 'IdType="ImmutableId"' for c in calls[-2:])
    assert "receivedDateTime ge 2026-12-01" in calls[-2][2]["params"]["$filter"]
    assert "params" not in calls[-1][2]


def test_shared_json_read_no_side_effects(outlook):
    outlook._request = Mock(return_value={**MESSAGE, "body": {"content": "hello"}})
    assert json.loads(invoke("read", "graph-id", "--json"))["body"]["content"] == "hello"
    assert outlook._request.call_args.args == ("GET", ROOT + "/messages/graph-id")
    blocked = CliRunner().invoke(app, ["outlook", "read", "graph-id", "--mailbox", MAILBOX, "--mark-read"])
    assert blocked.exit_code != 0
    assert outlook._request.call_count == 1


def test_download_item_attachment(outlook, tmp_path):
    mime = b"Subject: Test\r\n\r\nmessage"
    outlook._request = Mock(side_effect=[{"value": [
        {"@odata.type": "#microsoft.graph.itemAttachment", "id": "forward", "name": "../invoice.msg"},
        {"@odata.type": "#microsoft.graph.referenceAttachment", "id": "skip"}]}, mime])
    invoke("download", "graph-id", "--dir", str(tmp_path))
    assert (tmp_path / "invoice.eml").read_bytes() == mime
    assert outlook._request.call_args.args == ("GET", ROOT + "/messages/graph-id/attachments/forward/$value")


def test_shared_grant_required_before_network(outlook):
    outlook._credentials.values["MICROSOFT_SCOPES"] = "Mail.Read"
    outlook._request = Mock()
    with pytest.raises(ValueError, match="Mail.Read.Shared"):
        outlook.list_folders(mailbox=MAILBOX)
    outlook._request.assert_not_called()


def test_read_only_sign_in_does_not_open_broad_consent(monkeypatch):
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "test")
    response = Mock(status_code=200)
    response.json.return_value = {"auth_url": "https://example.test/?state=s&scope=Mail.Read+Mail.Send"}
    monkeypatch.setattr(auth_commands.requests, "get", Mock(return_value=response))
    opened = Mock()
    monkeypatch.setattr(auth_commands.webbrowser, "open", opened)
    result = CliRunner().invoke(app, ["auth", "microsoft", "--read-only"])
    assert result.exit_code == 1 and "read-only" in result.output
    opened.assert_not_called()
    assert "admin-consent" not in result.output


def test_no_send_on_read_only_token(outlook, monkeypatch):
    send = Mock()
    monkeypatch.setattr(httpx, "request", send)
    with pytest.raises(ValueError, match="co auth microsoft"):
        outlook.send("to@example.test", "hello", "test")
    send.assert_not_called()


def test_tenant_sign_in_and_rotation(monkeypatch, tmp_path):
    monkeypatch.setattr("connectonion.environment.selected_env_file", lambda: tmp_path / "keys.env")
    saved = Mock()
    monkeypatch.setattr(auth_commands, "_save_microsoft_to_env", saved)
    monkeypatch.setattr("time.sleep", lambda t: None)
    token = {"access_token": "a", "refresh_token": "r", "expires_in": 3600, "scope": SCOPES}
    post = Mock(side_effect=[httpx.Response(200, json={"device_code": "d", "expires_in": 200, "interval": 5,
                                                       "message": "Sign in with the test code."}),
                             httpx.Response(400, json={"error": "authorization_pending"}),
                             httpx.Response(200, json=token)])
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", Mock(return_value=httpx.Response(200, json={"mail": "r@example.test"})))
    result = CliRunner().invoke(app, ["auth", "microsoft", "--read-only", "--app-id", APP_ID, "--tenant", APP_ID])
    assert result.exit_code == 0, (result.output, result.exception)
    assert set(post.call_args_list[0].kwargs["data"]["scope"].split()) == {*SCOPES.split(), "offline_access"}
    data = saved.call_args.args[1]
    assert data["microsoft_email"] == "r@example.test"
    from connectonion.provider_credentials import _validated_values
    record = ProviderCredentials("microsoft", {})
    record.values = _validated_values(record, data)
    post = Mock(return_value=httpx.Response(200, json=dict(token, access_token="b", refresh_token="s")))
    monkeypatch.setattr("connectonion.provider_credentials.publish_values", lambda *a, **k: None)
    assert refresh_credentials(record, backend="unused", api_key="", post=post) == "b"
    assert post.call_args.args[0] == f"https://login.microsoftonline.com/{APP_ID}/oauth2/v2.0/token"
    assert record.get("REFRESH_TOKEN") == "s"
    post.return_value = httpx.Response(200, json=dict(token, scope=SCOPES + " Mail.Send"))
    with pytest.raises(ProviderCredentialError):
        refresh_credentials(record, backend="unused", api_key="", post=post)
    assert record.get("REFRESH_TOKEN") == "s"


def test_plain_listing_cannot_be_used_for_a_different_mailbox(outlook, tmp_path, monkeypatch):
    monkeypatch.setattr(outlook_commands, "LISTINGS", tmp_path)
    token = outlook_commands._save_listing(outlook, [MESSAGE], MAILBOX)
    with pytest.raises(ValueError, match="another account"):
        outlook_commands._resolve_email_id(outlook, "1", listing=token)
    assert outlook_commands._resolve_email_id(outlook, "1", listing=token, mailbox=MAILBOX) == MESSAGE["id"]


@pytest.mark.parametrize("link", ["https://example.test/next", Outlook.GRAPH_API_URL + ROOT + "/mailFolders"])
def test_invalid_pagination_never_leaks_or_loops(outlook, link):
    outlook._request = Mock(return_value={"value": [], "@odata.nextLink": link})
    with pytest.raises(ValueError):
        outlook.list_folders(mailbox=MAILBOX)
    assert outlook._request.call_count == 1


def test_controlled_window_enforces_limit_and_unread(outlook):
    outlook._request = Mock(return_value={"value": [MESSAGE, dict(MESSAGE, id="2")],
                                           "@odata.nextLink": outlook.GRAPH_API_URL + "/next"})
    rows = json.loads(invoke("inbox", "--unread", "--last", "1", "--since", "2026-12-01", "--until", "2026-12-04", "--json"))
    assert len(rows) == 1
    assert outlook._request.call_count == 1
    assert "isRead eq false" in outlook._request.call_args.kwargs["params"]["$filter"]


def test_a_forwarded_email_is_saved_under_a_name_windows_accepts(outlook, tmp_path):
    # Attached emails are named by their subject, and "RE:"/"FW:" carry a colon
    # that Windows refuses in a file name, so the whole download failed there.
    outlook._request = Mock(side_effect=[{"value": [
        {"@odata.type": "#microsoft.graph.itemAttachment", "id": "fw", "name": 'FW: Quote? "Q4" <draft>'}]},
        b"Subject: Quote\r\n\r\nbody"])
    invoke("download", "graph-id", "--dir", str(tmp_path))
    assert [p.name for p in tmp_path.iterdir()] == ["FW_ Quote_ _Q4_ _draft_.eml"]


def test_a_read_only_refresh_without_scopes_keeps_the_saved_ones():
    # A broker refresh may omit scopes (as it may the email and refresh token);
    # that is not a wider grant, so the read-only account keeps working.
    from datetime import datetime, timedelta, timezone
    record = ProviderCredentials("microsoft", {
        "MICROSOFT_ACCESS_TOKEN": "a", "MICROSOFT_REFRESH_TOKEN": "r", "MICROSOFT_EMAIL": "r@example.test",
        "MICROSOFT_SCOPES": SCOPES, "MICROSOFT_MAIL_READER": "1"})
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    post = Mock(return_value=httpx.Response(200, json={"access_token": "b", "expires_at": expires}))
    import connectonion.provider_credentials as module
    original, module.publish_values = module.publish_values, lambda *a, **k: None
    try:
        assert refresh_credentials(record, backend="https://broker.invalid", api_key="k", post=post) == "b"
    finally:
        module.publish_values = original
    assert record.get("SCOPES") == SCOPES and record.get("MAIL_READER") == "1"
    post.return_value = httpx.Response(200, json={"access_token": "c", "expires_at": expires,
                                                  "scopes": SCOPES + " Mail.Send"})
    with pytest.raises(ProviderCredentialError):
        refresh_credentials(record, backend="https://broker.invalid", api_key="k", post=post)


def test_a_read_only_refresh_asks_the_broker_for_the_read_only_profile():
    # Without it the broker refreshes with .default: every scope the user or their
    # tenant admin ever approved, which the reader then refuses as too wide.
    from datetime import datetime, timedelta, timezone
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    import connectonion.provider_credentials as module
    original, module.publish_values = module.publish_values, lambda *a, **k: None
    try:
        for reader, profile in (({"MICROSOFT_MAIL_READER": "1"}, {"profile": "read-only"}), ({}, {})):
            record = ProviderCredentials("microsoft", {
                "MICROSOFT_ACCESS_TOKEN": "a", "MICROSOFT_REFRESH_TOKEN": "r", "MICROSOFT_EMAIL": "r@example.test",
                "MICROSOFT_SCOPES": SCOPES, **reader})
            post = Mock(return_value=httpx.Response(200, json={"access_token": "b", "expires_at": expires}))
            refresh_credentials(record, backend="https://broker.invalid", api_key="k", post=post)
            assert post.call_args.kwargs["json"] == {"refresh_token": "r", **profile}
    finally:
        module.publish_values = original


def test_a_refused_read_only_sign_in_gives_the_read_only_admin_link(monkeypatch):
    # The full admin link would ask an IT admin to approve sending and writing too.
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "test")

    def refused(api_key, profile):
        assert profile == "read-only"
        raise auth_commands._Refused("access_denied AADSTS65001")
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", refused)
    result = CliRunner().invoke(app, ["auth", "microsoft", "--read-only"])
    assert result.exit_code == 1
    assert "/api/v1/oauth/microsoft/admin-consent?profile=read-only" in result.output
    assert "reading mail only" in result.output
    assert "Next: co auth microsoft --read-only" in result.output


def test_a_widened_read_only_sign_in_says_why_without_the_admin_link(monkeypatch):
    # An admin link cannot help when the account already approved more than reading.
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "test")

    def widened(api_key, profile):
        raise auth_commands._Refused("scope_widened")
    monkeypatch.setattr(auth_commands, "_authorize_microsoft", widened)
    result = CliRunner().invoke(app, ["auth", "microsoft", "--read-only"])
    assert result.exit_code == 1 and "more than read-only mail" in result.output
    assert "admin-consent" not in result.output


def test_a_widened_read_only_refresh_names_the_fix_and_keeps_the_saved_account():
    record = ProviderCredentials("microsoft", {
        "MICROSOFT_ACCESS_TOKEN": "a", "MICROSOFT_REFRESH_TOKEN": "r", "MICROSOFT_EMAIL": "r@example.test",
        "MICROSOFT_SCOPES": SCOPES, "MICROSOFT_MAIL_READER": "1"})
    post = Mock(return_value=httpx.Response(403, json={"detail": {"error": "scope_widened", "message": "x"}}))
    with pytest.raises(ProviderCredentialError) as refused:
        refresh_credentials(record, backend="https://broker.invalid", api_key="k", post=post)
    assert "more than read-only" in str(refused.value)
    assert refused.value.next_command == "co auth microsoft --read-only"
    assert record.get("ACCESS_TOKEN") == "a"


def _signed_in_over_ssh(monkeypatch, pasted):
    # A headless server over SSH: the handoff lands on 127.0.0.1 of the person's
    # laptop, so they paste the address their browser could not load.
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "test")
    monkeypatch.setattr(auth_commands, "_remote_session", lambda: True)
    monkeypatch.setattr(auth_commands, "_interactive", lambda: True)
    response = Mock(status_code=200)
    response.json.return_value = {"auth_url": "https://login.example.test/?state=s1&scope="
                                  "openid+offline_access+User.Read+Mail.Read+Mail.Read.Shared"}
    monkeypatch.setattr(auth_commands.requests, "get", Mock(return_value=response))
    monkeypatch.setattr(auth_commands.webbrowser, "open", Mock(side_effect=AssertionError("no browser here")))
    monkeypatch.setattr("builtins.input", lambda prompt="": pasted)
    decrypt = Mock(return_value={"access_token": "a", "refresh_token": "r", "expires_at": "2030-01-01T00:00:00",
                                 "microsoft_email": "r@example.test", "scopes": "User.Read,Mail.Read,Mail.Read.Shared"})
    monkeypatch.setattr(auth_commands, "_decrypt_microsoft_handoff", decrypt)
    return decrypt


def test_a_pasted_handoff_address_finishes_the_sign_in(monkeypatch):
    decrypt = _signed_in_over_ssh(monkeypatch, "http://127.0.0.1:50123/callback?state=s1&ciphertext=sealed")
    credentials = auth_commands._authorize_microsoft("test", "read-only")
    assert decrypt.call_args.args[1] == "sealed"
    assert credentials["mail_reader"] == "1" and credentials["scopes"] == "Mail.Read Mail.Read.Shared User.Read"


def test_a_pasted_address_from_another_sign_in_is_refused(monkeypatch):
    decrypt = _signed_in_over_ssh(monkeypatch, "http://127.0.0.1:50123/callback?state=other&ciphertext=sealed")
    with pytest.raises(auth_commands.typer.Exit):
        auth_commands._authorize_microsoft("test", "read-only")
    decrypt.assert_not_called()


def test_a_pasted_address_without_the_sign_in_result_is_refused(monkeypatch):
    decrypt = _signed_in_over_ssh(monkeypatch, "http://127.0.0.1:50123/callback?state=s1")
    with pytest.raises(auth_commands.typer.Exit):
        auth_commands._authorize_microsoft("test", "read-only")
    decrypt.assert_not_called()


def test_a_long_pasted_address_reaches_co_whole_through_a_terminal():
    # Sealed Microsoft tokens make the address several KB; a terminal's own line
    # editing keeps 1024 (macOS) or 4095 (Linux) characters and then stops reading.
    import os, pty, select, signal, sys, time
    if sys.platform == "win32":
        pytest.skip("POSIX terminals only")
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(sys.executable, [sys.executable, "-c",
                 "from connectonion.cli.commands import auth_commands as a\n"
                 "f = a._pasted_callback('s1'); print('LEN=%d END' % len(f['ciphertext']))"])
    os.set_blocking(fd, False)
    data = ("http://127.0.0.1:1/callback?state=s1&ciphertext=" + "x" * 7000 + "\r").encode()
    out, sent, end = b"", 0, time.time() + 40
    while time.time() < end and b"END" not in out:
        readable, writable, _ = select.select([fd], [fd] if sent < len(data) else [], [], 0.1)
        if readable:
            out += os.read(fd, 65536)
        if writable and b"Address: " in out:
            sent += os.write(fd, data[sent:sent + 256])
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    assert b"LEN=7000 END" in out
