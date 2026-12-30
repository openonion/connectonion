"""Unit tests for iMessage as an inbox (`co imessage`, #1919).

LLM-Note: Tests for connectonion.inbox.imessage

What it tests:
- listen: a first run starts from the newest message; later rounds deliver each new incoming
  message once and save the ROWID cursor after the batch; the owner's own messages are kept in
  own.jsonl and never queued; Tapbacks and group events are skipped
- the row as a Message: chat.guid as the chat, the handle as the sender, Apple-epoch nanoseconds,
  text from attributedBody when text is NULL (one-byte and 0x81 lengths), an unreadable blob is
  marked, attachments named by kind with the local file as media, inline replies quoted, a group
  marked mentioned=false
- a replaced chat.db (ROWIDs below the cursor) is followed; a cursor for another database is
  ignored; an unreadable database stops the listener; a locked one is retried
- send: osascript gets the text and recipient as arguments, never in the script; a chat.guid is
  sent with `chat id`, a phone number to a participant; the guid is read back from chat.db;
  Automation refusal and an unknown chat say what to do
- check: not macOS, no database, no Full Disk Access, not signed in, all well
- the CLI: `co imessage` is registered with the shared verbs; send, reply and check route here

Components under test:
- Module: connectonion/inbox/imessage.py
- connectonion/cli/main.py (`co imessage`), cli/commands/listen_commands.py, inbox/store.py chats()

No Mac: chat.db is a temporary SQLite file with the tables Messages uses, and osascript is a fake.
"""

import json
import re
import sqlite3
import subprocess

import pytest
from typer.testing import CliRunner

from connectonion.inbox import PROVIDERS, ListenerStopped
from connectonion.inbox import imessage as module
from connectonion.inbox.imessage import IMessage, apple_time, decode_attributed_body, is_chat_id
from connectonion.inbox.store import Inbox

SCHEMA = """
CREATE TABLE handle (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT, service TEXT);
CREATE TABLE chat (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT, chat_identifier TEXT,
                   display_name TEXT, style INTEGER);
CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
CREATE TABLE message (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT, text TEXT,
                      attributedBody BLOB, handle_id INTEGER DEFAULT 0, date INTEGER,
                      is_from_me INTEGER DEFAULT 0, service TEXT DEFAULT 'iMessage',
                      cache_has_attachments INTEGER DEFAULT 0,
                      associated_message_type INTEGER DEFAULT 0, item_type INTEGER DEFAULT 0,
                      thread_originator_guid TEXT);
CREATE TABLE attachment (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, mime_type TEXT,
                         transfer_name TEXT);
CREATE TABLE message_attachment_join (message_id INTEGER, attachment_id INTEGER);
"""

DIRECT = "iMessage;-;+61412345678"
GROUP = "iMessage;+;chat123456789"
# 2026-12-19T00:00:00Z in Apple-epoch nanoseconds.
DEC_19 = (1797638400 - 978307200) * 10**9


def blob(text: str) -> bytes:
    """An attributedBody shaped like the ones Messages writes."""
    data = text.encode("utf-8")
    size = bytes([len(data)]) if len(data) < 0x80 else b"\x81" + len(data).to_bytes(2, "little")
    return (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00"
            b"\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + size + data
            + b"\x86\x84\x02iI\x01\x0b\x92\x84\x84\x84\x0cNSDictionary\x00")


class ChatDb:
    """A chat.db on disk that the test writes and the provider only reads."""

    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO handle (id, service) VALUES ('+61412345678', 'iMessage')")
        self.db.execute("INSERT INTO handle (id, service) VALUES ('sam@example.com', 'iMessage')")
        self.db.execute("INSERT INTO chat (guid, chat_identifier, style) VALUES (?, '+61412345678', 45)", (DIRECT,))
        self.db.execute("INSERT INTO chat (guid, chat_identifier, display_name, style) "
                        "VALUES (?, 'chat123456789', 'Climbing', 43)", (GROUP,))
        self.db.commit()
        self.count = 0

    def add(self, text="hello", *, chat=1, handle=1, mine=False, date=DEC_19, attributed=None,
            attachment=None, guid=None, **columns) -> str:
        self.count += 1
        guid = guid or f"GUID-{self.count}"
        cursor = self.db.execute(
            "INSERT INTO message (guid, text, attributedBody, handle_id, date, is_from_me) VALUES (?, ?, ?, ?, ?, ?)",
            (guid, text, attributed, 0 if mine else handle, date, int(mine)))
        rowid = cursor.lastrowid
        for column, value in columns.items():
            self.db.execute(f"UPDATE message SET {column} = ? WHERE ROWID = ?", (value, rowid))
        if chat:
            self.db.execute("INSERT INTO chat_message_join VALUES (?, ?)", (chat, rowid))
        if attachment:
            self.db.execute("UPDATE message SET cache_has_attachments = 1 WHERE ROWID = ?", (rowid,))
            a = self.db.execute("INSERT INTO attachment (filename, mime_type, transfer_name) VALUES (?, ?, ?)",
                                attachment).lastrowid
            self.db.execute("INSERT INTO message_attachment_join VALUES (?, ?)", (rowid, a))
        self.db.commit()
        return guid


class FakeOsascript:
    """Records every osascript call; can write the sent row into chat.db as Messages would."""

    def __init__(self, chatdb=None, returncode=0, stdout="", stderr=""):
        self.chatdb, self.returncode, self.stdout, self.stderr = chatdb, returncode, stdout, stderr
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        assert command[0] == "osascript"
        if self.chatdb is not None and self.returncode == 0 and "send theText to chat id theTarget" in command:
            self.chatdb.add(command[-1], mine=True, guid="SENT-GUID")
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, self.stderr)

    @staticmethod
    def split(command):
        """(script lines, argv) of one call."""
        lines, i = [], 1
        while i < len(command) and command[i] == "-e":
            lines.append(command[i + 1])
            i += 2
        return lines, command[i:]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CO_IMESSAGE_DB", "CO_IMESSAGE_EVERY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def chatdb(tmp_path):
    return ChatDb(tmp_path / "chat.db")


@pytest.fixture
def box(tmp_path):
    return Inbox("imessage", home=tmp_path / "imessage")


def mac(chatdb, runner=None):
    return IMessage(db=str(chatdb.path), platform="darwin", runner=runner or FakeOsascript())


def run(listener, box, rounds=1):
    listener.run(box, sleep=lambda _: None, rounds=rounds)


def queued(box):
    return [m.text for m in box.list_messages()]


class TestListen:
    def test_a_first_listen_starts_now_and_then_delivers_each_new_message_once(self, chatdb, box):
        chatdb.add("years of history")
        listener = mac(chatdb)
        run(listener, box)
        assert queued(box) == []
        chatdb.add("are you free tonight?")
        chatdb.add("bring the rope", chat=2, handle=2)
        run(listener, box)
        run(listener, box)
        assert sorted(queued(box)) == ["are you free tonight?", "bring the rope"]
        assert json.loads((box.root / "imessage-cursor.json").read_text())["rowid"] == 3

    def test_the_owners_own_messages_are_kept_not_queued(self, chatdb, box):
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add("typed on my iPhone", mine=True)
        run(listener, box, rounds=2)
        assert queued(box) == []
        own = box.own_records()
        assert [(r["text"], r["sender"], r["chat"]) for r in own] == [("typed on my iPhone", "me", DIRECT)]

    def test_tapbacks_and_group_events_are_not_messages(self, chatdb, box):
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add("Loved “hello”", associated_message_type=2000)
        chatdb.add(None, item_type=2)
        chatdb.add("real one")
        run(listener, box)
        assert queued(box) == ["real one"]

    def test_the_message_carries_chat_sender_time_and_group(self, chatdb, box):
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add("hi", guid="A-GUID")
        chatdb.add("group hi", chat=2, handle=2, guid="B-GUID")
        run(listener, box)
        direct, group = box.lookup("A-GUID"), box.lookup("B-GUID")
        assert (direct.chat, direct.sender, direct.at, direct.mentioned) == (DIRECT, "+61412345678",
                                                                             "2026-12-19T00:00:00Z", True)
        assert (group.chat, group.sender, group.mentioned, group.chat_type) == (GROUP, "sam@example.com",
                                                                                False, "group")
        groups = {row["chat"]: row["group"] for row in box.chats()}
        assert groups == {DIRECT: False, GROUP: True}

    def test_text_comes_from_attributed_body_when_text_is_null(self, chatdb, box):
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add(None, attributed=blob("hidden in the blob"))
        chatdb.add(None, attributed=blob("long " * 40))
        chatdb.add(None, attributed=b"\x04\x0bstreamtyped garbage")
        run(listener, box)
        texts = sorted(queued(box))
        assert texts[0] == "[message text could not be read]"
        assert texts[1] == "hidden in the blob"
        assert texts[2] == ("long " * 40).strip()
        kinds = {m.text: m.kind for m in box.list_messages()}
        assert kinds["[message text could not be read]"] == "unreadable"

    def test_an_attachment_is_named_and_points_at_the_file_on_this_mac(self, chatdb, box, tmp_path):
        photo = tmp_path / "IMG_0001.heic"
        photo.write_bytes(b"x" * 42)
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add("\ufffc", attachment=(str(photo), "image/heic", "IMG_0001.heic"))
        chatdb.add("the plan", attachment=(str(tmp_path / "gone.pdf"), "application/pdf", "plan.pdf"))
        run(listener, box)
        document, image = sorted(box.list_messages(), key=lambda m: m.kind)
        assert (document.kind, document.text) == ("document", "the plan")
        assert "error" in document.media
        assert (image.kind, image.text) == ("image", "[image]")
        assert image.media == {"path": str(photo), "mime": "image/heic", "size": 42}
        assert image.attachments[0]["name"] == "IMG_0001.heic"

    def test_an_inline_reply_quotes_what_it_answers(self, chatdb, box):
        listener = mac(chatdb)
        run(listener, box)
        chatdb.add("which day?", mine=True, guid="Q-GUID")
        chatdb.add("Saturday", thread_originator_guid="Q-GUID", guid="R-GUID")
        run(listener, box)
        quoted = box.lookup("R-GUID").quoted
        assert quoted == {"id": "Q-GUID", "sender": "me", "text": "which day?", "kind": "text", "from_me": True}

    def test_a_replaced_database_is_followed_from_its_newest_row(self, chatdb, box):
        listener = mac(chatdb)
        (box.root / "imessage-cursor.json").write_text(json.dumps({"db": str(chatdb.path), "rowid": 900}))
        chatdb.add("before")
        run(listener, box)
        chatdb.add("after the restore")
        run(listener, box)
        assert queued(box) == ["after the restore"]

    def test_a_cursor_for_another_database_is_ignored(self, chatdb, box):
        (box.root / "imessage-cursor.json").write_text(json.dumps({"db": "/elsewhere/chat.db", "rowid": 0}))
        chatdb.add("old")
        run(mac(chatdb), box)
        assert queued(box) == []

    def test_an_unreadable_database_stops_the_listener(self, tmp_path, box):
        listener = IMessage(db=str(tmp_path / "missing" / "chat.db"), platform="darwin")
        with pytest.raises(ListenerStopped, match="Full Disk Access"):
            run(listener, box)
        assert box.connection_state()["state"] == "stopped"

    def test_a_locked_database_is_retried(self, chatdb, box, monkeypatch):
        listener = mac(chatdb)
        run(listener, box)
        real = IMessage._round
        calls = []

        def flaky(self, *args):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(self, *args)

        monkeypatch.setattr(IMessage, "_round", flaky)
        chatdb.add("after the lock")
        run(listener, box, rounds=2)
        assert queued(box) == ["after the lock"]
        assert box.connection_state()["state"] == "connected"


class TestSend:
    def test_text_and_recipient_travel_as_arguments_never_in_the_script(self, chatdb):
        osa = FakeOsascript(chatdb)
        text = 'He said "tell application \\"Finder\\"" and\nleft'
        assert mac(chatdb, osa).send(DIRECT, text) == "SENT-GUID"
        lines, argv = osa.split(osa.calls[0])
        assert argv == ["chat", DIRECT, text]
        assert not any(text in line or DIRECT in line for line in lines)
        assert lines[0] == "on run argv"

    def test_a_phone_number_goes_to_a_participant_of_the_imessage_account(self, chatdb, monkeypatch):
        monkeypatch.setattr(module, "SENT_LOOKUP_SECONDS", 0)
        osa = FakeOsascript()
        sent = mac(chatdb, osa).send("+61412345678", "-starts with a dash")
        assert sent.startswith("unconfirmed-")  # Messages wrote no row in the fake
        lines, argv = osa.split(osa.calls[0])
        assert argv == ["handle", "+61412345678", "-starts with a dash"]
        assert "send theText to participant theTarget of theAccount" in lines

    def test_a_missing_automation_permission_says_where_to_allow_it(self, chatdb):
        osa = FakeOsascript(returncode=1, stderr="execution error: Not authorized to send Apple events "
                                                 "to Messages. (-1743)")
        with pytest.raises(RuntimeError, match="Privacy & Security > Automation"):
            mac(chatdb, osa).send(DIRECT, "hi")

    def test_an_unknown_chat_points_at_chats(self, chatdb):
        osa = FakeOsascript(returncode=1, stderr="execution error: Messages got an error: Can’t get chat id "
                                                 "\"iMessage;-;nobody\". (-1728)")
        with pytest.raises(RuntimeError, match="Next: co imessage chats"):
            mac(chatdb, osa).send("iMessage;-;nobody", "hi")

    def test_send_refuses_off_a_mac(self, chatdb):
        osa = FakeOsascript()
        with pytest.raises(RuntimeError, match="only on macOS"):
            IMessage(db=str(chatdb.path), platform="linux", runner=osa).send(DIRECT, "hi")
        assert osa.calls == []


class TestCheck:
    def test_not_a_mac(self, chatdb):
        problems = IMessage(db=str(chatdb.path), platform="linux").check()
        assert len(problems) == 1 and "only on macOS" in problems[0] and "linux" in problems[0]

    def test_no_database(self, tmp_path):
        problems = IMessage(db=str(tmp_path / "chat.db"), platform="darwin").check()
        assert "sign in" in problems[0] and "Next: co imessage check" in problems[0]

    def test_no_full_disk_access(self, chatdb, monkeypatch):
        import builtins
        real = builtins.open

        def refused(path, *args, **kwargs):
            if str(path) == str(chatdb.path):
                raise PermissionError(1, "Operation not permitted")
            return real(path, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", refused)
        problems = mac(chatdb).check()
        assert "Full Disk Access" in problems[0]

    def test_not_a_messages_database(self, tmp_path):
        other = tmp_path / "other.db"
        sqlite3.connect(other).execute("CREATE TABLE t (x)").connection.commit()
        problems = IMessage(db=str(other), platform="darwin").check()
        assert "not a Messages database" in problems[0]

    def test_not_signed_in(self, chatdb):
        assert "not signed in" in mac(chatdb, FakeOsascript(stdout="0\n")).check()[0]

    def test_automation_refused(self, chatdb):
        osa = FakeOsascript(returncode=1, stderr="Not authorized to send Apple events to Messages. (-1743)")
        assert "Automation" in mac(chatdb, osa).check()[0]

    def test_all_well(self, chatdb):
        assert mac(chatdb, FakeOsascript(stdout="1\n")).check() == []


class TestPieces:
    def test_apple_time_takes_seconds_and_nanoseconds(self):
        assert apple_time(DEC_19) == apple_time(DEC_19 // 10**9) == "2026-12-19T00:00:00Z"

    def test_decode_returns_none_for_nothing(self):
        assert decode_attributed_body(None) is None
        assert decode_attributed_body(b"no string here") is None

    def test_chat_ids_and_handles(self):
        assert is_chat_id(DIRECT) and is_chat_id(GROUP) and is_chat_id("any;-;sam@example.com")
        assert not is_chat_id("+61412345678") and not is_chat_id("sam@example.com")


ANSI = re.compile(r"\x1b\[[0-9;]*m")


class TestCli:
    @pytest.fixture
    def cli(self, chatdb, monkeypatch, tmp_path):
        from connectonion.cli import main as cli_main
        osa = FakeOsascript(chatdb, stdout="1\n")
        monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inboxes"))
        monkeypatch.setitem(PROVIDERS, "imessage", ("connectonion.inbox.imessage", "IMessage",
                                                    {"db": str(chatdb.path), "platform": "darwin", "runner": osa}))
        return cli_main, osa

    def test_imessage_is_an_inbox_provider(self):
        assert PROVIDERS["imessage"][:2] == ("connectonion.inbox.imessage", "IMessage")

    def test_the_group_lists_the_shared_verbs_and_says_it_is_experimental(self):
        from connectonion.cli import main as cli_main
        page = ANSI.sub("", CliRunner().invoke(cli_main.app, ["imessage", "--help"], env={"COLUMNS": "200"}).output)
        assert "Experimental:" in page and "macOS only" in page
        assert "Not yet tested against a real account" in page
        assert "https://github.com/openonion/connectonion/issues" in page
        words = {line.replace("│", " ").split()[0] for line in page.splitlines() if line.replace("│", " ").split()}
        assert {"listen", "receive", "send", "reply", "done", "check", "ls", "chats", "log", "consume"} <= words

    def test_check_off_a_mac_exits_3_and_says_why(self, monkeypatch):
        from connectonion.cli import main as cli_main
        monkeypatch.setitem(PROVIDERS, "imessage", (*PROVIDERS["imessage"][:2], {"platform": "linux"}))
        result = CliRunner().invoke(cli_main.app, ["imessage", "check"])
        assert result.exit_code == 3
        assert "only on macOS" in ANSI.sub("", result.output)

    def test_send_routes_to_messages_and_prints_the_guid(self, cli, tmp_path):
        cli_main, osa = cli
        result = CliRunner().invoke(cli_main.app, ["imessage", "send", DIRECT, "on my way"])
        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == "SENT-GUID"
        assert osa.split(osa.calls[-1])[1] == ["chat", DIRECT, "on my way"]
        sent = [json.loads(line) for line in (tmp_path / "inboxes" / "imessage" / "sent.jsonl").read_text().splitlines()]
        assert (sent[-1]["chat"], sent[-1]["id"]) == (DIRECT, "SENT-GUID")

    def test_reply_answers_in_the_chat_the_message_came_from(self, cli, chatdb, tmp_path):
        cli_main, osa = cli
        box = Inbox("imessage")
        listener = IMessage(db=str(chatdb.path), platform="darwin", runner=osa)
        run(listener, box)
        chatdb.add("lunch?", chat=2, handle=2, guid="ASK-GUID")
        run(listener, box)
        result = CliRunner().invoke(cli_main.app, ["imessage", "reply", "ASK-GUID", "yes"])
        assert result.exit_code == 0, result.output
        assert osa.split(osa.calls[-1])[1] == ["chat", GROUP, "yes"]
        assert box.list_messages() == []

    def test_check_on_a_mac_reports_configured_and_names_listen(self, cli):
        cli_main, _ = cli
        result = CliRunner().invoke(cli_main.app, ["imessage", "check"])
        page = ANSI.sub("", result.output)
        assert "imessage configured" in page
        # Set up, but nothing listening yet: check still exits 3 and says what to run.
        assert result.exit_code == 3 and "Next: co imessage listen" in page

    def test_edit_refuses_and_names_imessage(self, cli):
        cli_main, osa = cli
        result = CliRunner().invoke(cli_main.app, ["imessage", "edit", "SENT-GUID", "fixed"])
        assert result.exit_code == 1
        assert "AppleScript" in ANSI.sub("", result.output)
        assert osa.calls == []
