"""Read-only Discord queries. All messages and Gateway events are fixtures."""
import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox.discord import Discord
from connectonion.inbox.discord_user import DiscordUser
from connectonion.inbox.store import Inbox, Message


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    monkeypatch.setenv("DISCORD_USER_CHANNELS", "13")
    inbox = Inbox("discord")
    user = DiscordUser(box=inbox)
    user._dispatch({"t": "READY", "d": {"private_channels": [{"type": 1, "id": "11"}]}}, inbox, raw=False)
    user._dispatch({"t": "CHANNEL_CREATE", "d": {"type": 3, "id": "12"}}, inbox, raw=False)
    for i, client in enumerate([user, user, user, user, Discord()], 1):
        data = {"id": str(i), "channel_id": str(10 + i), "content": f"Agenda {i}",
                "author": {"id": "22", "username": "Ellis"}, "private_extra": "do not print",
                "timestamp": f"2026-12-0{i}T12:00:00+00:00"}
        if i == 3:
            data["guild_id"] = "234"
        client._dispatch({"t": "MESSAGE_CREATE", "d": data}, inbox, raw=True)
    inbox.deliver(Message(id="6", chat="16", text="Agenda 6", sender="22", at="2026-12-06T12:00:00Z"))
    return inbox


def run(*args, code=0):
    result = CliRunner().invoke(app, ["discord", *args])
    assert result.exit_code == code, (result.output, result.exception)
    return result


def test_inbox_separates_personal_dms_from_groups_guilds_bot_and_unknown(box):
    rows = json.loads(run("inbox", "--json").stdout)
    assert [m["id"] for m in rows] == ["6", "5", "4", "3", "2", "1"]
    assert [m["chat_type"] for m in rows] == ["unknown", "bot-dm", "unknown", "server", "group-dm", "direct"]
    assert [m["id"] for m in json.loads(run("inbox", "--dm", "--json").stdout)] == ["1"]
    chats = run("chats").stdout
    for row in rows:
        assert f"{row['chat']}\t{row['chat_type']}\t" in chats


def test_read_and_search_do_not_claim_or_leak_raw_data(box):
    before = {p.name: p.read_bytes() for p in box.new.iterdir()}
    result = run("search", "aGeNdA", "--sender", "Ellis", "--since", "2026-12-02", "-n", "2", "--json")
    assert [m["id"] for m in json.loads(result.stdout)] == ["5", "4"]
    assert "do not print" not in result.output
    assert json.loads(run("read", "1", "--json").stdout)["text"] == "Agenda 1"
    assert "raw" not in json.loads(run("read", "1", "--json").stdout)
    assert "Agenda 2" in run("search", "agenda", "--chat", "12").stdout
    assert "Agenda 2" not in run("search", "agenda", "--dm").stdout
    assert "local" in run("read", "98", code=1).stderr
    assert before == {p.name: p.read_bytes() for p in box.new.iterdir()}
    assert not list(box.cur.iterdir()) and not box.completed.exists()


def test_no_history_is_not_an_empty_discord_account(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    empty = run("inbox")
    assert "local" in empty.stdout.lower()
    assert "co discord check" not in empty.stderr
    assert json.loads(run("search", "agenda", "--json").stdout) == []
    run("search", "  ", code=2)
    run("inbox", "--since", "invalid", code=2)
    assert not (tmp_path / "discord" / "listen.pid").exists()


def test_malformed_id_cannot_break_other_messages(box):
    with box.received.open("a") as stream:
        stream.write('{"id":7,"chat":"333","text":"Agenda"}\n')
    assert [r["id"] for r in json.loads(run("search", "Agenda", "--dm", "--json").stdout)] == ["1"]
