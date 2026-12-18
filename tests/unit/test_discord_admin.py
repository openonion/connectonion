"""Exercise the actual Discord CLI against a controlled Discord HTTP boundary."""

import json
from urllib.parse import quote

import pytest
import requests
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox.discord import API


@pytest.fixture
def http(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "test-bot")
    monkeypatch.setenv("DISCORD_USER_TOKEN", "never-use")
    calls = []
    replies = []

    def request(method, url, **kwargs):
        assert url.startswith(API + "/")
        assert kwargs["headers"]["Authorization"] == "Bot test-bot"
        assert kwargs["allow_redirects"] is False
        calls.append((method, url[len(API):], kwargs))
        status, data = replies.pop(0)
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(data).encode() if data is not None else b""
        return response

    monkeypatch.setattr(requests, "request", request)
    return calls, replies


def run(*args, code=0):
    result = CliRunner().invoke(app, ["discord", *args])
    assert result.exit_code == code, (args, result.output, result.exception)
    return result


def test_no_personal_session_fallback(http, monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    result = run("server", "list", code=3)
    assert "DISCORD_BOT_TOKEN" in result.stderr and "Next:" in result.stderr
    assert not http[0]


def test_discover_and_create_channel(http):
    calls, replies = http
    replies.extend([(200, [{"id": "123", "name": "Workshop"}]),
                    (200, []), (201, {"id": "999", "name": "notes", "type": 0}),
                    (200, [{"id": "999", "name": "notes", "type": 0}])])
    servers = run("server", "list")
    assert "Workshop" in servers.stdout and "co discord channel list 123" in servers.stderr
    assert "No " in run("channel", "list", "123").stdout
    args = ["channel", "create", "123", "notes", "--parent", "22", "--reason", "Q&A / 讨论"]
    preview = json.loads(run(*args, "--json").stdout)
    assert preview["preview"] and len(calls) == 2
    result = run(*args, "--yes")
    assert "999" in result.stdout and "channel list 123" in result.stderr
    method, path, kw = calls[-1]
    assert (method, path) == ("POST", "/guilds/123/channels")
    assert kw["json"] == {"type": 0, "name": "notes", "parent_id": "22"}
    assert kw["headers"]["X-Audit-Log-Reason"] == quote("Q&A / 讨论", safe="")
    assert json.loads(run("channel", "list", "123", "--json").stdout)[0]["id"] == "999"


@pytest.mark.parametrize("args,method,path", [
    ("server rename 1 New", "PATCH", "/guilds/1"),
    ("channel edit 2 --slowmode 0", "PATCH", "/channels/2"),
    ("channel delete 2", "DELETE", "/channels/2"),
    ("role create 1 Ops", "POST", "/guilds/1/roles"),
    ("role edit 1 3 --name Mods", "PATCH", "/guilds/1/roles/3"),
    ("role delete 1 3", "DELETE", "/guilds/1/roles/3"),
    ("member grant 1 2 3", "PUT", "/guilds/1/members/2/roles/3"),
    ("member revoke 1 2 3", "DELETE", "/guilds/1/members/2/roles/3"),
    ("member nick 1 2 Alex", "PATCH", "/guilds/1/members/2"),
    ("member kick 1 2", "DELETE", "/guilds/1/members/2"),
    ("member ban 1 2", "PUT", "/guilds/1/bans/2"),
    ("member unban 1 2", "DELETE", "/guilds/1/bans/2"),
    ("member timeout 1 2 0", "PATCH", "/guilds/1/members/2"),
    ("invite create 2", "POST", "/channels/2/invites"),
    ("invite revoke a_b-5", "DELETE", "/invites/a_b-5"),
    ("channel pin 1 2", "PUT", "/channels/1/messages/pins/2"),
    ("channel unpin 1 2", "DELETE", "/channels/1/messages/pins/2"),
    ("channel send 1 @everyone", "POST", "/channels/1/messages"),
    ("edit 2 @everyone --channel 1", "PATCH", "/channels/1/messages/2"),
    ("delete 2 --channel 1", "DELETE", "/channels/1/messages/2"),
    ("react 2 👍 --channel 1", "PUT", "/channels/1/messages/2/reactions/%F0%9F%91%8D/@me"),
    ("react 2 yay:123 --channel 1 --remove", "DELETE", "/channels/1/messages/2/reactions/yay%3A123/@me"),
])
def test_previews_and_writes(http, args, method, path):
    calls, replies = http
    assert "Preview" in run(*args.split()).stdout
    assert calls == []
    replies.append((204, None) if method in ("DELETE", "PUT") else (200, {"id": "22", "code": "abc"}))
    result = run(*args.split(), "--yes", "--json")
    assert json.loads(result.stdout) and len(calls) == 1
    assert calls[0][:2] == (method, path)
    body = calls[0][2].get("json")
    if "@everyone" in args:
        assert body["allowed_mentions"]["parse"] == []
    if "timeout" in args:
        assert body == {"communication_disabled_until": None}
    if "slowmode" in args:
        assert body == {"rate_limit_per_user": 0}
    if args.startswith("invite create"):
        assert body["max_uses"] == 1 and body["max_age"] == 86400
    if args.startswith("member ban"):
        assert body == {"delete_message_seconds": 0}


@pytest.mark.parametrize("args", [
    "member kick 1 ../2", "member timeout 1 2 40321", "channel edit 1",
    "channel create 1 hi --kind category --parent 2", "invite revoke ..",
    "role edit 1 2 --permissions -1", "channel history 2 --limit 101",
    "react 1 .. --channel 2", "member grant 0 2 3",
])
def test_invalid_inputs_never_reach_discord(http, args):
    run(*args.split(), code=2)
    assert not http[0]


@pytest.mark.parametrize("status", [401, 403, 404, 429, 502])
def test_refusals_do_not_echo_tokens_or_retry_writes(http, status):
    calls, replies = http
    replies.append((status, {"message": "test-bot", "retry_after": 75}))
    result = run("role", "create", "1", "Testing", "--yes", code=1)
    assert str(status) in result.stderr and "Next:" in result.stderr
    assert "test-bot" not in result.output and len(calls) == 1
    if status == 429:
        assert "75" in result.stderr


@pytest.mark.parametrize("args,path,data", [
    ("server show 1", "/guilds/1", {"id": "1", "roles": [{"id": "2"}]}),
    ("server audit 1", "/guilds/1/audit-logs", {"audit_log_entries": [{"id": "1", "action_type": 12}]}),
    ("server threads 1", "/guilds/1/threads/active", {"threads": [{"id": "1", "name": "notes"}]}),
    ("server events 1", "/guilds/1/scheduled-events", [{"id": "2", "name": "Hangout"}]),
    ("server emojis 1", "/guilds/1/emojis", [{"id": "2", "name": "yay"}]),
    ("role list 1", "/guilds/1/roles", [{"id": "1", "permissions": "0"}]),
    ("member list 1 --after 2", "/guilds/1/members", [{"user": {"id": "3", "username": "Ellis"}}]),
    ("member show 1 2", "/guilds/1/members/2", {"user": {"id": "2"}, "roles": ["3"]}),
    ("member bans 1", "/guilds/1/bans", [{"user": {"id": "2"}, "reason": "spam"}]),
    ("invite list 1", "/guilds/1/invites", [{"code": "abc", "uses": 0}]),
    ("channel show 2", "/channels/2", {"id": "2", "type": 4, "guild_id": "1"}),
    ("channel history 2 --before 3", "/channels/2/messages", [{"id": "2", "author": {"id": "4"}}]),
    ("channel pins 2", "/channels/2/messages/pins", {"items": [{"message": {"id": "2"}}], "has_more": True}),
])
def test_lists_and_details(http, args, path, data):
    calls, replies = http
    replies.extend([(200, data), (200, data)])
    result = run(*args.split())
    assert "Next:" in result.stderr and result.stdout
    assert json.loads(run(*args.split(), "--json").stdout) == data
    assert calls[-1][:2] == ("GET", path)
    if "--after" in args:
        assert calls[-1][2]["params"]["after"] == "2"
    if "--before" in args:
        assert calls[-1][2]["params"]["before"] == "3"
    if args.startswith("channel show"):
        assert "history" not in result.stderr
    if args.startswith("server show"):
        assert "{'id':" not in result.stdout


def test_bot_setup_saves_only_a_verified_bot(http, monkeypatch, tmp_path):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
    monkeypatch.setattr("getpass.getpass", lambda *a, **kw: "test-bot")
    calls, replies = http
    path = tmp_path / "keys.env"
    result = run("setup")
    assert not calls and "Preview" in result.stdout and not path.exists()
    replies.extend([(401, {}), (200, {"id": "123", "bot": True, "username": "Ops"})])
    assert "test-bot" not in run("setup", "--yes", code=1).output
    assert not path.exists()
    result = run("setup", "--yes")
    assert "test-bot" not in result.output and "client_id=123" in result.stdout
    assert path.read_text().strip() == "DISCORD_BOT_TOKEN=test-bot"
    assert path.stat().st_mode & 0o777 == 0o600


def test_bot_install_link_does_not_request_admin(http):
    http[1].append((200, {"id": "123", "bot": True, "username": "Ops"}))
    result = run("bot", "--json")
    assert "permissions=0" in json.loads(result.stdout)["install"]


def test_local_sent_message_id_lookup(http):
    from connectonion.inbox.store import Inbox
    Inbox("discord").record_sent(chat="987", text="hello", provider_id="123")
    assert "/channels/987/messages/123" in run("edit", "123", "corrected").stdout
    assert "--channel" in run("delete", "456", code=2).stderr
    assert not http[0]


def test_preview_without_token_and_network_failure(http, monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    result = run("member", "kick", "1", "2")
    assert "Preview" in result.stdout and "None" not in result.stdout
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "test-bot")

    def offline(*a, **kw):
        raise requests.Timeout("test-bot")

    monkeypatch.setattr(requests, "request", offline)
    result = run("server", "list", code=1)
    assert "Timeout" in result.stderr and "test-bot" not in result.output


def test_preview_distinguishes_opposite_actions_and_empty_topics(http):
    args = ["react", "234", "👍", "--channel", "123"]
    add = run(*args).stdout
    remove = run(*args, "--remove").stdout
    assert "👍" in add and "--remove" not in add
    assert "👍" in remove and "--remove" in remove
    assert "(clear)" in run("channel", "edit", "123", "--topic", "").stdout
    assert not http[0]
