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
    if args.startswith("role list"):
        data = [{**data[0], "permission_names": []}]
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


def test_readable_roles_and_audit(http):
    roles = [{"id": "1", "permissions": "2056"}]
    for args, data in [("server show 1", {"roles": roles}), ("role list 1", roles)]:
        http[1].extend([(200, data)] * 2)
        assert "ADMINISTRATOR" in run(*args.split()).stdout
        result = json.loads(run(*args.split(), "--json").stdout)
        row = (result if isinstance(result, list) else result["roles"])[0]
        assert row["permissions"] == "2056"
        assert row["permission_names"] == ["ADMINISTRATOR", "SEND_MESSAGES"]
    http[1].append((200, {"audit_log_entries": [{"action_type": i} for i in (25, 28, 31, 33, 42, 80, 121, 999)]}))
    output = run("server", "audit", "1").stdout
    for label in ("MEMBER_ROLE_UPDATE", "BOT_ADD", "ROLE_UPDATE", "ROLE_POSITION_UPDATE",
                  "INVITE_DELETE", "INTEGRATION_CREATE", "APPLICATION_COMMAND_PERMISSION_UPDATE", "action 999"):
        assert label in output


def test_channel_labels_history_and_cursors(http):
    http[1].extend([(200, [{"id": "1", "type": i} for i in (10, 11, 12, 13, 14, 16, 20)]),
                    (200, [{"id": "4", "author": {}, "embeds": [{"title": "Release"}],
                            "attachments": [{"filename": "notes.zip"}]}]), (200, []),
                    (200, [{"user": {"id": "7"}}])])
    output = run("channel", "list", "1").stdout
    for name in ("announcement thread", "public thread", "private thread", "stage", "directory", "media", "type 20"):
        assert name in output
    result = run("channel", "history", "1", "--limit", "1")
    assert "Release" in result.stdout and "notes.zip" in result.stdout and "--before 4" in result.stderr
    empty = " ".join(run("channel", "history", "1").stdout.split())
    assert "No messages on this page" in empty and "may be empty" in empty
    result = run("member", "list", "1", "--limit", "1", "--json")
    assert "--after 7" in result.stderr and len(json.loads(result.stdout)) == 1


@pytest.mark.parametrize("source", ["--from-env", "--token-stdin"])
def test_scripted_setup(http, monkeypatch, tmp_path, source):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
    if source == "--token-stdin":
        monkeypatch.delenv("DISCORD_BOT_TOKEN")
    path = tmp_path / "keys.env"
    assert "Preview" in run("setup", source).stdout
    assert not path.exists() and not http[0]
    http[1].extend([(200, {"id": "21", "bot": False}), (200, {"id": "21", "bot": True, "username": "test-bot"})])
    for expected in (1, 0):
        result = CliRunner().invoke(app, ["discord", "setup", source, "--yes", "--json"], input="test-bot\n")
        assert result.exit_code == expected and "test-bot" not in result.output
        if expected:
            assert not path.exists()
    assert path.read_text().strip() == "DISCORD_BOT_TOKEN=test-bot"


@pytest.mark.parametrize("args", [
    "setup --token-stdin --from-env", "channel overwrite 2 3 --type role --allow UNKNOWN",
    "channel overwrite 2 3 --type role --deny 8 --allow ADMINISTRATOR",
    "channel overwrite 2 3 --type user", "channel lock 2 --role ../", "channel archive 2 --category 0",
    "automod create 1 Rule --preset keywords", "automod create 1 R --preset spam --mention-limit 3",
    "automod create 1 R --preset mention-spam --mention-limit 51", "channel purge 2 --limit 101",
    "export 1 --out unused --channel 0", "doctor xxx", "scan 1 --channel ../",
])
def test_new_invalid_inputs_are_offline(http, args):
    run(*args.split(), code=2)
    assert not http[0]


def test_permissions_and_targets(http):
    rows = [{"type": i, "id": str(i + 2), "allow": "1024", "deny": "2048"} for i in range(2)]
    http[1].extend([(200, {"guild_id": "1", "permission_overwrites": rows}),
                    (200, [{"id": "2", "name": "Support"}]), (200, {"nick": "Ellis"})])
    result = run("channel", "permissions", "4")
    assert all(s in result.stdout for s in ("Ellis", "Support", "VIEW_CHANNEL", "SEND_MESSAGES"))


@pytest.mark.parametrize("args,method,path,body", [
    ("channel overwrite 2 3 --type member --allow VIEW_CHANNEL,ADD_REACTIONS --deny 2048",
     "PUT", "/channels/2/permissions/3", {"type": 1, "allow": "1088", "deny": "2048"}),
    ("channel overwrite-delete 2 3", "DELETE", "/channels/2/permissions/3", None),
    ("automod delete 1 2", "DELETE", "/guilds/1/auto-moderation/rules/2", None),
])
def test_overwrite_and_rule_writes(http, args, method, path, body):
    assert "Preview" in run(*args.split()).stdout and not http[0]
    http[1].append((204, None))
    run(*args.split(), "--yes", "--reason", "test")
    assert http[0][0][:2] == (method, path)
    assert http[0][0][2]["json"] == body
    assert http[0][0][2]["headers"]["X-Audit-Log-Reason"] == "test"


LOCK_BITS = (1 << 38) | 2048 | 64


@pytest.mark.parametrize("args,target,allow,deny", [
    ("lock 2", "1", 16, LOCK_BITS | 32),
    ("unlock 2 --role 3", "3", 16, 32),
    ("private 2", "1", 16, 1056),
])
def test_restrictions_preserve_other_bits(http, args, target, allow, deny):
    assert "Preview" in run("channel", *args.split()).stdout and not http[0]
    old = {"id": target, "type": 0, "allow": str(16 if args.startswith("unlock") else 16 | (1024 if args.startswith("private") else 64)),
           "deny": str(32 | LOCK_BITS if args.startswith("unlock") else 32)}
    http[1].extend([(200, {"guild_id": "1", "permission_overwrites": [old]}), (204, None)])
    run("channel", *args.split(), "--yes")
    method, path, kw = http[0][-1]
    assert (method, path) == ("PUT", f"/channels/2/permissions/{target}")
    assert kw["json"] == {"type": 0, "allow": str(allow), "deny": str(deny)}


def test_archive_preserves_members_and_never_creates_category(http):
    args = ["channel", "archive", "2"]
    assert json.loads(run(*args, "--json").stdout)["preview"] and not http[0]
    member = {"type": 1, "id": "3", "allow": "8", "deny": "0"}
    channel = {"type": 0, "name": "old", "guild_id": "1", "permission_overwrites": [member]}
    http[1].extend([(200, channel), (200, []), (200, channel),
                    (200, [{"name": "Archived", "type": 4, "id": "6"}]), (200, channel)])
    run(*args, "--yes", code=2)
    run(*args, "--yes")
    assert [c[0] for c in http[0]] == ["GET"] * 4 + ["PATCH"]
    body = http[0][-1][2]["json"]
    assert body["parent_id"] == "6" and body["name"] == "archived-old"
    assert body["permission_overwrites"] == [member, {"type": 0, "id": "1", "allow": "0", "deny": str(LOCK_BITS)}]


@pytest.mark.parametrize("preset,trigger,metadata", [
    ("keywords --keywords a,b", 1, {"keyword_filter": ["a", "b"]}),
    ("spam", 3, None), ("mention-spam --mention-limit 7", 5, {"mention_total_limit": 7}),
])
def test_automod(http, preset, trigger, metadata):
    args = ["automod", "create", "1", "Rule", "--preset", *preset.split(), "--alert-channel", "2"]
    preview = json.loads(run(*args, "--json").stdout)
    assert not http[0]
    http[1].extend([(200, {"id": "3"}), (200, [{"id": "3", "name": "Rule"}])])
    run(*args, "--yes")
    body = http[0][0][2]["json"]
    assert body == preview["body"] and body["enabled"] and body["trigger_type"] == trigger
    assert body.get("trigger_metadata") == metadata
    assert body["actions"] == [{"type": 1}, {"type": 2, "metadata": {"channel_id": "2"}}]
    assert "Rule" in run("automod", "list", "1").stdout
    assert http[0][-1][:2] == ("GET", "/guilds/1/auto-moderation/rules")


def message(i, text="hello", user="7", days=0):
    from datetime import datetime, timedelta, timezone
    return {"id": str(i), "author": {"id": user, "username": "Ellis"}, "content": text,
            "timestamp": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}


@pytest.mark.parametrize("n", [0, 1, 2])
def test_recent_purge(http, n):
    args = ["channel", "purge", "2", "--user", "7", "--contains", "hello"]
    rows = [message(3, days=15), message(4, user="4"), message(5, "ignored"), *[message(i+10) for i in range(n)]]
    http[1].extend([(200, rows), (200, rows), (204, None)])
    preview = run(*args)
    assert len(http[0]) == 1 and http[0][0][0] == "GET"
    if n:
        assert "Ellis" in preview.stdout and "10" in preview.stdout
    assert json.loads(run(*args, "--yes", "--json").stdout)["deleted"] == n
    if n == 2:
        assert http[0][-1][:2] == ("POST", "/channels/2/messages/bulk-delete")
        assert http[0][-1][2]["json"] == {"messages": ["10", "11"]}
    elif n:
        assert http[0][-1][:2] == ("DELETE", "/channels/2/messages/10")
    else:
        assert len(http[0]) == 2


def test_export_threads_paging_and_denials(http, monkeypatch, tmp_path):
    delays = []
    monkeypatch.setattr("time.sleep", delays.append)
    channels = [{"id": "1", "type": 0, "name": "../../outside"}, {"id": "2", "type": 15},
                {"id": "3", "type": 2}, {"id": "4", "type": 4}]
    active = {"id": "5", "type": 11, "parent_id": "1"}
    archived = {"id": "6", "type": 11, "thread_metadata": {"archive_timestamp": "yesterday"}}
    http[1].extend([(429, {"retry_after": 0.25}), (200, channels), (200, {"threads": [active]}),
                    (200, {"threads": [archived], "has_more": True}), (200, {"threads": []}),
                    (200, {"threads": [{"id": "7", "type": 12}]}),
                    (200, {"threads": [{"id": "8", "type": 11}]}),
                    (200, [message(i) for i in range(101, 1, -1)]), (200, [message(1)]),
                    (403, {}), *[(200, [message(9)])] * 4])
    out = tmp_path / "out"
    manifest = json.loads(run("export", "9", "--out", str(out), "--format", "both", "--json").stdout)
    assert manifest == json.loads((out / "manifest.json").read_text())
    assert delays == [0.25] and manifest["skipped"][0]["id"] == "3"
    assert {c["id"]: c["count"] for c in manifest["channels"]} == {"1": 101, "2": 0, "5": 1, "6": 1, "7": 1, "8": 1}
    assert [int(m["id"]) for m in json.loads((out / "1.json").read_text())] == list(range(1, 102))
    assert (out / "1.md").read_text().index("(1)") < (out / "1.md").read_text().index("(101)")
    assert all(c[0] == "GET" for c in http[0])
    assert http[0][4][2]["params"]["before"] == "yesterday"
    assert http[0][8][2]["params"] == {"before": "2", "limit": 100}
    assert http[0][5][1] == "/channels/1/threads/archived/private"
    assert http[0][6][1] == "/channels/2/threads/archived/public"


def test_export_masks_nested_strings_and_limits_selection(http, tmp_path):
    secrets = ["sk-proj-" + "a"*32, "ghp_" + "b"*36, "AKIA1234567890123456", "Bearer abc123",
               "password='hidden phrase'", "A"*24 + ".abcdef." + "b"*30,
               "-----BEGIN RSA PRIVATE KEY-----\nhidden\n-----END RSA PRIVATE KEY-----"]
    msg = message(4, " ".join(secrets))
    msg.update(embeds=[{"description": "test-bot"}], attachments=[{"filename": secrets[1]}])
    http[1].extend([(200, [{"id": "1", "type": 0, "name": "password=hidden"}, {"id": "2", "type": 0}]),
                    (200, [msg])])
    out = tmp_path / "export"
    result = run("export", "9", "--out", str(out), "--format", "both", "--channel", "1",
                 "--max-messages", "1", "--no-threads", "--redact", "--json")
    assert len(http[0]) == 2 and http[0][-1][2]["params"] == {"limit": 1}
    text = result.output + "".join(p.read_text() for p in out.iterdir())
    assert "[redacted]" in text
    for secret in [*secrets, "test-bot", "hidden", "abc123", "PRIVATE KEY"]:
        assert secret not in text


def test_export_retry_bound_and_header(http, monkeypatch, tmp_path):
    delays = []
    monkeypatch.setattr("time.sleep", delays.append)
    fake = requests.request

    def limited(*args, **kwargs):
        response = fake(*args, **kwargs)
        response.headers["Retry-After"] = "1.5"
        return response

    monkeypatch.setattr(requests, "request", limited)
    http[1].extend([(429, {})] * 4)
    run("export", "1", "--out", str(tmp_path / "out"), code=1)
    assert delays == [1.5] * 3 and len(http[0]) == 4


def test_scan_announcement_is_not_a_question(http):
    announcement = (
        "Hey everyone,\n\n"
        "I want to apologize for not checking the Discord community for a long time. That's on me, "
        "and we are going to make this space much better going forward.\n\n"
        "We're reorganizing the server right now to keep channels clean and active, and I'm setting up "
        "AI-assisted moderation for spam detection and faster support so questions don't get missed.\n\n"
        "Thanks for sticking around, and feel free to share what you're building with ConnectOnion!\n\nAaron"
    )
    http[1].extend([(200, [{"id": "1", "type": 0}]), (200, [message(1, announcement)])])
    assert "No findings" in run("scan", "9").stdout


@pytest.mark.parametrize("text,source,expected", [
    ("how do I install connectonion", "user", True),
    ("<@123> Could you help", "user", True),
    ("<@!123> anyone here", "user", True),
    ("This works? Thanks!", "user", True),
    ("支持吗？", "user", True),
    ("# How will I choose a co-founder?\n" + "Article body. " * 10, "user", False),
    ("#### Questions for Developers\n" + "Some details. " * 30 + "Thoughts?", "user", False),
    ("How do we start? " + "x"*400, "user", False),
    ("# Can someone help?", "user", True),
    ("## Background?\n" + "Details. " * 15 + "Can anyone help?", "user", True),
    ("Questions go in support", "user", False),
    ("See https://example.org/docs?page=1", "user", False),
    ("How to install", "bot", False),
    ("What changed this week", "webhook", False),
    ("Is this working?", "bot", True),
    ("Feedback? Let us know.", "webhook", True),
])
def test_scan_question_signals(http, text, source, expected):
    msg = message(1, text)
    if source == "bot":
        msg["author"]["bot"] = True
    if source == "webhook":
        msg["webhook_id"] = "42"
    http[1].extend([(200, [{"id": "1", "type": 0}]), (200, [msg])])
    findings = json.loads(run("scan", "9", "--json").stdout)["findings"]
    assert any(f["kind"] == "question" for f in findings) == expected


def test_scan_masks_and_reports_findings(http):
    page = [message(10, "How do I deploy? password=hidden"), message(9, "discord.gg/remote"),
            message(8, "@here"), message(7, "Repeated message"), message(6, "Repeated message"), message(5, "why?", user="8"),
            message(4, "sk-oldoldold", days=12)]
    page[2]["member"] = {"roles": []}
    http[1].extend([(200, [{"id": "1", "type": 0}, {"id": "2", "type": 4}]),
                    (200, page), (200, {"guild": {"id": "8"}}), (200, [])])
    result = run("scan", "9", "--channel", "1", "--days", "2", "--json")
    assert "hidden" not in result.output and "oldoldold" not in result.output
    data = json.loads(result.stdout)
    assert data["messages"] == 6
    assert {r["reason"] for r in data["findings"]} == {
        "possible secret leak", "unanswered question", "mass mention", "repeated content",
        "five messages in 30 seconds", "external invite"}
    assert all(r["id"] != "5" for r in data["findings"])
    assert all(c[0] == "GET" for c in http[0])


def test_scan_excludes_staff_local_invite_and_answered_question(http):
    page = [message(3, "@everyone discord.gg/local"), message(2, "why?")]
    page[0].update(member={"roles": ["3"]}, message_reference={"message_id": "2"})
    http[1].extend([(200, [{"id": "1", "type": 0}]), (200, page),
                    (200, [{"id": "3", "permissions": "8"}]), (200, {"guild": {"id": "9"}})])
    assert "No findings" in run("scan", "9").stdout


@pytest.mark.parametrize("bits,content,code", [("8", "hi", 0), ("1024", "hi", 1), ("8", "", 1)])
def test_doctor_capabilities_and_message_content(http, bits, content, code):
    http[1].extend([(200, {"id": "5", "bot": True}), (200, [{"id": "1", "permissions": bits}]),
                    (200, [{"id": "2", "type": 0}]), (200, [message(3, content)])])
    result = run("doctor", "1", "--json", code=code)
    report = json.loads(result.stdout)
    assert report["healthy"] == (code == 0) and "VIEW_CHANNEL" in report["available"]
    assert ("MANAGE_ROLES" in report["missing"]) == (bits != "8")
    if not content:
        assert "Message Content Intent" in result.stderr


def test_doctor_without_server_and_role_fallback(http):
    identity = [(200, {"id": "5", "bot": True, "username": "Ops"}), (200, [{"id": "1", "name": "Workshop"}])]
    http[1].extend(identity * 2 + [(200, {"roles": ["4"]}), (200, [{"id": "4", "permissions": "8"}]),
                                  (200, [{"id": "2", "type": 0}]), (200, [message(3)])])
    assert "Workshop" in run("doctor").stdout
    assert "MANAGE_GUILD" in run("doctor", "1").stdout
    assert http[0][4][1] == "/users/@me/guilds/1/member"


def test_export_joined_private_fallback_and_token_safety(http, tmp_path):
    http[1].extend([(200, [{"id": "1", "type": 0}]), (403, {}),
                    (200, {"threads": []}), (403, {}),
                    (200, {"threads": [{"id": "2", "type": 12, "parent_id": "1"}]}),
                    (200, []), (200, [message(10, "test-bot")])])
    out = tmp_path / "history"
    data = json.loads(run("export", "3", "--out", str(out), "--json").stdout)
    assert len(data["skipped"]) == 2 and "test-bot" not in (out / "2.json").read_text()
    assert http[0][4][1] == "/channels/1/users/@me/threads/archived/private"


def test_scan_embed_redaction_and_skipped_channel(http):
    row = message(3, "")
    row["embeds"] = [{"fields": [{"value": "API_KEY=veryprivate"}]}]
    http[1].extend([(200, [{"id": "1", "type": 0}, {"id": "2", "type": 5}]),
                    (403, {}), (200, [row])])
    result = run("scan", "3", "--json")
    assert "veryprivate" not in result.output
    data = json.loads(result.stdout)
    assert data["skipped"] == ["1"] and data["findings"][0]["kind"] == "secret"


def test_setup_no_input_or_override(http, monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    run("setup", "--from-env", "--yes", code=3)
    run("setup", "--token-stdin", "--yes", code=2)
    assert not http[0]


def test_doctor_inconclusive_and_missing_membership(http):
    identity = [(200, {"id": "1", "bot": True}), (200, [{"id": "2", "permissions": "8"}])]
    http[1].extend(identity + [(200, [])] + identity)
    assert "inconclusive" in run("doctor", "2", code=1).stdout
    assert "install" in run("doctor", "3", code=1).stderr


@pytest.mark.parametrize("text", [
    "https://openai.com/index/elon-musk-" + "a"*30,
    "https://example.org/request-information-addressing-risk-" + "a"*30,
    "https://cdn.discordapp.com/attachments/1/2/image.png?ex=123&is=456&hm=" + "a"*64 + "&nonce=91756&token=preview",
    "https://example.org/?page_token=next&api_key=docs&sort=ascending",
    "sk-shortexample ghp_shortexample github_pat_shortexample AKIA12345678abcd1234",
    "prefixghp_" + "a"*36 + " prefixgithub_pat_" + "a"*80 + " prefixAKIA1234567890123456",
])
def test_discord_public_text_is_preserved(text):
    from connectonion.cli.commands.discord_export import mask
    assert mask(text) == text


@pytest.mark.parametrize("secret", [
    "sk-" + "a"*20, "ghs_" + "a"*36, "github_pat_" + "a"*80, "AKIA1234567890123456",
    "password: x", "API_KEY=...", "token = ...", 'client_secret = "hidden phrase"',
    "account: alice password hunter2", "account: alice password : hunter2",
    "https://example.org/?access_token=" + "Ab1x"*8 + "&page=2",
])
def test_discord_real_credentials_masked_in_scan(secret):
    from connectonion.cli.commands.discord_health import _findings
    findings = list(_findings("1", "2", [message(1, secret)], {}))
    assert [f["kind"] for f in findings] == ["secret"]
    assert findings[0]["snippet"].endswith(("[redacted]", "[redacted]&page=2"))


def test_scan_spam_bursts():
    from datetime import datetime, timedelta, timezone
    from connectonion.cli.commands.discord_health import _findings

    def reasons(times, text="Deploy success!", source="human"):
        page = []
        now = datetime.now(timezone.utc)
        for i, seconds in enumerate(times):
            msg = message(i, text if i % 2 else text.upper().replace(" ", "  "))
            msg["timestamp"] = (now - timedelta(seconds=seconds)).isoformat()
            if source == "bot":
                msg["author"]["bot"] = True
            elif source == "webhook":
                msg["webhook_id"] = "123"
            elif source == "different":
                msg["author"]["id"] = str(i)
            page.append(msg)
        return [f["reason"] for f in _findings("1", "2", page, {})]

    for text in ("1", "ok", "好的", "Yes"):
        assert reasons([0, 1], text) == []
    for source in ("bot", "webhook", "different"):
        assert reasons(range(6), source=source) == []
    assert reasons([0, 601]) == []
    assert reasons([0, 60, 120, 900, 901]) == ["repeated content"] * 2
    assert reasons([0, 7, 14, 21, 28, 35, 42, 100, 101, 102, 103, 104], "ok") == [
        "five messages in 30 seconds"] * 2


def test_export_preserves_cdn_query_in_both_formats(http, tmp_path):
    cdn = ("https://cdn.example/play-icon-large.png:::::.jpeg?lk3s=55bbe6a9&nonce=91756"
           "&x-signature=sk-" + "a"*32 + "&page_token=" + "b"*32 + "&x-expires=123")
    url = cdn + "&key=" + "c"*32 + "&size=large"
    msg = message(1, url)
    msg["embeds"] = [{"image": {"url": url}}]
    http[1].extend([(200, [{"id": "1", "type": 0}]), (200, [msg])])
    out = tmp_path / "out"
    run("export", "9", "--out", str(out), "--format", "both", "--no-threads", "--redact")
    expected = cdn + "&[redacted]&size=large"
    row = json.loads((out / "1.json").read_text())[0]
    assert row["embeds"][0]["image"]["url"] == row["content"] == expected
    assert expected in (out / "1.md").read_text()


def test_scan_retries_rate_limited_reads(http, monkeypatch):
    delays = []
    monkeypatch.setattr("time.sleep", delays.append)
    calls, replies = http
    limited = (429, {"retry_after": 0.462})
    replies.extend([limited, (200, [{"id": "1", "type": 0}]), limited, (200, [])])
    result = run("scan", "9", "--days", "3650", "--limit", "5000", "--json")
    assert json.loads(result.stdout)["findings"] == []
    assert delays == [0.462, 0.462]
    assert calls[0] == calls[1] and calls[2] == calls[3]
