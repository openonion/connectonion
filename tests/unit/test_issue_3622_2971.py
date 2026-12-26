"""#3622: status from a daemon older than its own staleness check says so.
#2971: WhatsApp chats show the group's name once `group ls` has read it."""
from connectonion.cli.browser_agent.client import _with_older_daemon_note
from connectonion.cli.commands import listen_commands, whatsapp_commands
from connectonion.inbox.store import Inbox, Message


def test_a_status_without_a_daemon_line_says_the_daemon_is_older():
    old = _with_older_daemon_note("status", 0, "Browser: open · headless=false\nTabs (1):")
    assert "predates ConnectOnion 1.9.9a1" in old and "co browser close" in old
    current = "Daemon: pid 7 · co 1.9.9a5\nBrowser: open"
    assert _with_older_daemon_note("status", 0, current) == current
    assert _with_older_daemon_note("go_to https://example.com", 0, "ok") == "ok"


def test_chats_shows_a_group_name_saved_by_group_ls(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    group = "120363000000000001@g.us"
    Inbox("whatsapp").deliver(Message(id="M1", chat=group, sender="111@lid", sender_name="Corin",
                                      text="see you at ten", at="2026-12-20T01:00:00Z"))
    listen_commands.handle_chats("whatsapp")
    first = capsys.readouterr()
    assert "group ls has named them" in first.out + first.err
    whatsapp_commands._remember_group_names([{"chat": group, "name": "Garden Club", "members": 4}])
    listen_commands.handle_chats("whatsapp")
    assert "\tGarden Club: Corin\tsee you at ten" in capsys.readouterr().out
