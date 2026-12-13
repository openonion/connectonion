"""Discord backfill through the real CLI with a local, deterministic HTTP boundary."""
import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox import discord_user
from connectonion.inbox.store import Inbox, Message


def event(mid, author="6", channel="12", **kw):
    return {"id": str(mid), "author": {"id": author, "username": "test"}, "channel_id": channel,
            "content": f"note {mid}", "timestamp": f"2026-12-01T00:00:{int(mid) % 60:02}+00:00", **kw}


@pytest.fixture
def source(monkeypatch, tmp_path):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    monkeypatch.setenv("DISCORD_USER_TOKEN", "fake-secret")
    box = Inbox("discord")
    calls, pages = [], []
    channels = [{"id": "10", "type": 1, "last_message_id": "2"},
                {"id": "11", "type": 3, "last_message_id": "599"},
                {"id": "12", "type": 1, "last_message_id": "101"},
                {"id": "13", "type": 0, "last_message_id": "600"},
                {"id": "14", "type": 1, "last_message_id": "601", "recipients": [{"bot": True}]}]

    def respond(request):
        assert request.method == "GET"
        calls.append(request)
        path = request.url.path
        if path.endswith("/users/@me"):
            return httpx.Response(200, json={"id": "5"})
        if path.endswith("/users/@me/channels"):
            return httpx.Response(200, json=channels)
        assert path.endswith("/channels/12/messages") or path.endswith("/channels/10/messages")
        return pages.pop(0)

    def account():
        return discord_user.DiscordUser(box=box, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(discord_user, "account", account)
    return box, calls, pages


def run(*args, code=0):
    result = CliRunner().invoke(app, ["discord", *args])
    assert result.exit_code == code, (result.output, result.exception)
    return result


def test_preview_is_offline(source):
    box, calls, _ = source
    assert json.loads(run("backfill", "--json").stdout)["preview"]
    run("backfill", "--chat", "12", "--chats", "2", code=2)
    run("backfill", "--before", "10", code=2)
    run("backfill", "--limit", "0", code=2)
    assert not calls and not box.received.exists()


def test_backfill_history_dedup_order_and_replay(source):
    box, calls, pages = source
    box.deliver(Message(id="50", chat="12", text="live", at="2026-12-01T00:00:50Z", sender="6", chat_type="direct"))
    before = list(box.new.iterdir())
    sample = [event(24), event(23, "5"), event(22), event(22), event(21, content="", attachments=[
        {"content_type": "image/png", "url": "secret-link"}])]
    pages.extend(httpx.Response(200, json=sample) for _ in range(2))
    first = run("backfill", "--yes", "--json")
    data = json.loads(first.stdout)
    assert (data["received"], data["sent"]) == (3, 1)
    assert "note" not in first.output and "secret-link" not in first.output
    assert calls[-1].url.path.endswith("/channels/12/messages")
    again = json.loads(run("backfill", "--yes", "--json").stdout)
    assert again["received"] == again["sent"] == 0
    assert [m["id"] for m in box.own_records()] == ["23"]
    assert [m["id"] for m in json.loads(run("inbox", "--dm", "--json").stdout)] == ["50", "24", "22", "21"]
    found = json.loads(run("search", "note", "--dm", "--include-sent", "--json").stdout)
    assert [m["id"] for m in found] == ["24", "23", "22"]
    assert found[1]["from_me"] and found[0]["history"]
    assert json.loads(run("read", "23", "--json").stdout)["from_me"]
    assert not box.deliver(Message(id="22", chat="12", sender="6", text="retry", at=""))
    assert list(box.new.iterdir()) == before and not box.completed.exists()


def test_pagination_and_cursor(source):
    box, calls, pages = source
    pages.extend([httpx.Response(200, json=[event(i) for i in range(201, 101, -1)]),
                  httpx.Response(200, json=[event(101)])])
    result = json.loads(run("backfill", "--yes", "--limit", "101", "--chat", "12",
                            "--before", "202", "--json").stdout)
    assert result["received"] == 101
    assert dict(calls[-2].url.params) == {"limit": "100", "before": "202"}
    assert dict(calls[-1].url.params) == {"limit": "1", "before": "102"}
    assert result["chats"][0]["before"] == "101"
    assert not box.unread()


@pytest.mark.parametrize("chat", ["11", "13", "14", "99"])
def test_never_read_groups_servers_or_unknown_ids(source, chat):
    box, calls, pages = source
    run("backfill", "--yes", "--chat", chat, code=1)
    assert not any(c.url.path.endswith("/messages") for c in calls)
    assert not box.received.exists()


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_stop_at_first_error_and_never_print_response(source, status):
    box, calls, pages = source
    pages.append(httpx.Response(status, json={"message": "fake-secret"}))
    result = run("backfill", "--yes", "--chats", "2", code=1)
    assert "fake-secret" not in result.output and len([c for c in calls if c.url.path.endswith("/messages")]) == 1
    assert not box.received.exists()
    if status == 401:
        run("backfill", "--yes", code=3)
        assert len(calls) == 3


def test_invalid_second_chat_discards_entire_batch(source):
    box, calls, pages = source
    pages.extend([httpx.Response(200, json=[event(12)]), httpx.Response(200, json=[event(11, channel="13")])])
    run("backfill", "--yes", "--chats", "2", code=1)
    assert not box.received.exists() and not box.unread()


@pytest.mark.parametrize("payload", [{"code": 40002, "message": "fake-secret"}, {"captcha_key": ["fake-secret"]}])
def test_challenge_stops_without_disclosing_details(source, payload):
    box, calls, pages = source
    pages.append(httpx.Response(403, json=payload))
    assert "fake-secret" not in run("backfill", "--yes", code=1).output
    run("backfill", "--yes", code=3)
    assert len(calls) == 3 and not box.received.exists()
    assert "fake-secret" not in (box.root / discord_user.STOPPED_FILE).read_text()
    assert "fake-secret" not in box.logfile.read_text()


def test_cursor_must_move_backwards(source):
    box, calls, pages = source
    pages.append(httpx.Response(200, json=[event(50)]))
    run("backfill", "--chat", "12", "--before", "50", "--yes", code=1)
    assert not box.received.exists()


def test_previous_send_also_gets_a_searchable_archive_record(source):
    box, _, pages = source
    box.record_sent(chat="12", text="note 9", provider_id="9")
    pages.append(httpx.Response(200, json=[event(9, "5")]))
    run("backfill", "--yes")
    assert len(json.loads(run("inbox", "--dm", "--include-sent", "--json").stdout)) == 1
    assert len(box._ours("12", None)) == 1


@pytest.mark.parametrize("label", [None, "unknown"])
def test_legacy_overlap_is_confirmed_only_for_the_actual_record(source, label):
    box, _, pages = source
    for mid in ("8", "9"):
        box.deliver(Message(id=mid, chat="12", text="old", at="", sender="6", chat_type=label))
    original = box.received.read_bytes()
    pages.append(httpx.Response(200, json=[event(9)]))
    run("backfill", "--yes")
    assert [m["id"] for m in json.loads(run("inbox", "--dm", "--json").stdout)] == ["9"]
    assert box.chats()[0]["chat_type"] == "direct"
    assert box.received.read_bytes() == original and len(box.unread()) == 2


def test_preview_shows_cursor_and_scope(source):
    output = run("backfill", "--chat", "12", "--before", "999").output
    assert "999" in output and "received and sent" in output
