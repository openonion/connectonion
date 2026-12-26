"""Unit tests for the iMessage history commands: `co imessage recent | read | search`.

LLM-Note: Tests for connectonion.inbox.imessage_history and cli/commands/imessage_commands.py

What it tests:
- one conversation per person or group, although Messages keeps one chat row per service (iMessage, SMS)
- naming a chat: chat id (any service prefix), phone with or without its country code, email, group name;
  several matches are listed, never guessed between
- read: the newest N, oldest first; own messages as "me"; Tapbacks left out; text from attributedBody; --since
- search: text, attributedBody, Chinese, attachment names; newest first across chats; undecodable text is counted
- chat.db is never written and the listener's inbox is never touched
- the CLI: --json is one object per line on stdout alone; exit 3 names the missing permission; exit 1 for no
  chat or several; a message cannot send control characters to the terminal

No Mac: chat.db is a temporary SQLite file with the tables Messages uses. Every name and number is invented.
"""

import hashlib
import json
import sqlite3

import pytest

from connectonion.inbox import imessage_history as history
from connectonion.inbox.imessage import IMessage

SCHEMA = """
CREATE TABLE handle (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT, service TEXT);
CREATE TABLE chat (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT, chat_identifier TEXT,
                   display_name TEXT, style INTEGER);
CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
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

ALEX, SAM, MIA = "+61412345678", "sam@example.com", "+8613800000000"
ALEX_CHAT, ALEX_SMS = f"iMessage;-;{ALEX}", f"SMS;-;{ALEX}"
CLIMBING, NAMELESS = "iMessage;+;chat111", "iMessage;+;chat222"
MINUTE = 60 * 10**9
START = (1797638400 - 978307200) * 10**9  # 2026-12-19T00:00:00Z in Apple-epoch nanoseconds


def blob(text: str) -> bytes:
    """An attributedBody shaped like the ones Messages writes."""
    data = text.encode("utf-8")
    size = bytes([len(data)]) if len(data) < 0x80 else b"\x81" + len(data).to_bytes(2, "little")
    return b"\x04\x0bstreamtyped\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + size + data + b"\x86\x84"


class ChatDb:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.handles, self.chats, self.count = {}, {}, 0
        for handle in (ALEX, SAM, MIA):
            self.handles[handle] = self.db.execute("INSERT INTO handle (id) VALUES (?)", (handle,)).lastrowid
        for guid, name, style, people in ((ALEX_CHAT, None, 45, [ALEX]), (ALEX_SMS, None, 45, [ALEX]),
                                          (CLIMBING, "Climbing", 43, [ALEX, SAM]), (NAMELESS, "", 43, [SAM, MIA])):
            chat = self.db.execute("INSERT INTO chat (guid, chat_identifier, display_name, style) VALUES (?, ?, ?, ?)",
                                   (guid, guid.split(";")[2], name, style)).lastrowid
            self.chats[guid] = chat
            self.db.executemany("INSERT INTO chat_handle_join VALUES (?, ?)",
                                [(chat, self.handles[p]) for p in people])
        self.db.commit()

    def add(self, chat, sender, text, *, at=None, attributed=None, file=None, **columns):
        """A message `at` minutes after the start; by default a minute after the last one."""
        self.count += 1
        at = self.count if at is None else at
        row = self.db.execute(
            "INSERT INTO message (guid, text, attributedBody, handle_id, date, is_from_me) VALUES (?, ?, ?, ?, ?, ?)",
            (f"GUID-{self.count}", text, attributed, self.handles.get(sender, 0), START + at * MINUTE,
             int(sender == "me"))).lastrowid
        for column, value in columns.items():
            self.db.execute(f"UPDATE message SET {column} = ? WHERE ROWID = ?", (value, row))
        if file:
            self.db.execute("UPDATE message SET cache_has_attachments = 1 WHERE ROWID = ?", (row,))
            attachment = self.db.execute("INSERT INTO attachment (filename, mime_type, transfer_name) "
                                         "VALUES (?, ?, ?)", (f"/nowhere/{file}", "application/pdf", file)).lastrowid
            self.db.execute("INSERT INTO message_attachment_join VALUES (?, ?)", (row, attachment))
        self.db.execute("INSERT INTO chat_message_join VALUES (?, ?)", (self.chats[chat], row))
        self.db.commit()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CO_IMESSAGE_DB", "CO_IMESSAGE_EVERY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def chatdb(tmp_path):
    db = ChatDb(tmp_path / "chat.db")
    yield db
    db.db.close()


@pytest.fixture
def talk(chatdb):
    """A small invented history: Alex on SMS then iMessage, a named group and a nameless one."""
    chatdb.add(ALEX_SMS, ALEX, "are you up?")
    chatdb.add(ALEX_CHAT, ALEX, "the invoice is attached", file="Invoice-42.pdf")
    chatdb.add(ALEX_CHAT, "me", None, attributed=blob("got it, 合同也收到了"))
    chatdb.add(CLIMBING, SAM, "gym at six?")
    chatdb.add(NAMELESS, MIA, "明天见")
    return chatdb


def ask(chatdb, work):
    app = IMessage(db=str(chatdb.path), platform="darwin")
    with app.connect() as db:
        return work(app, db)


def only(db, who):
    [chat] = history.find(history.conversations(db), who)
    return chat


class TestRecent:
    def test_one_entry_per_conversation_newest_first(self, talk):
        rows, total = ask(talk, lambda app, db: history.recent(app, db, 20))
        assert [row["id"] for row in rows] == [NAMELESS, CLIMBING, ALEX_CHAT] and total == 3
        assert [row["name"] for row in rows] == [f"{SAM}, {MIA}", "Climbing", ALEX]
        assert [row["kind"] for row in rows] == ["group", "group", "direct"]
        assert rows[2]["last"]["text"] == "got it, 合同也收到了" and rows[2]["last"]["sender"] == "me"

    def test_a_tapback_is_not_the_last_message(self, talk):
        talk.add(CLIMBING, ALEX, "Liked “gym at six?”", associated_message_type=2001)
        rows, _ = ask(talk, lambda app, db: history.recent(app, db, 1))
        assert rows[0]["id"] == CLIMBING and rows[0]["last"]["text"] == "gym at six?"

    def test_the_limit_still_says_how_many_there_are(self, talk):
        rows, total = ask(talk, lambda app, db: history.recent(app, db, 1))
        assert (len(rows), total) == (1, 3)


class TestFind:
    @pytest.mark.parametrize("who, expected", [
        (ALEX_CHAT, [ALEX]), (ALEX_SMS, [ALEX]), (f"any;-;{ALEX}", [ALEX]),
        (ALEX, [ALEX]), ("+61 412 345 678", [ALEX]), ("0412 345 678", [ALEX]), ("61412345678", [ALEX]),
        ("+1412345678", []), ("345678", []),
        ("climbing", ["chat111"]), ("Climb", ["chat111"]), ("chat222", ["chat222"]),
        ("Mum", []), ("", []), ("   ", []),
    ])
    def test_who_names_which_chat(self, talk, who, expected):
        found = ask(talk, lambda app, db: history.find(history.conversations(db), who))
        assert [chat["key"] for chat in found] == expected

    def test_two_groups_that_fit_are_both_returned(self, talk):
        talk.db.execute("UPDATE chat SET display_name = 'Climbing trip' WHERE guid = ?", (NAMELESS,))
        talk.db.commit()
        find = lambda who: ask(talk, lambda app, db: history.find(history.conversations(db), who))  # noqa: E731
        assert len(find("climb")) == 2
        assert [chat["name"] for chat in find("climbing")] == ["Climbing"]  # the whole name wins


class TestRead:
    def test_both_services_of_one_person_in_order(self, talk):
        rows, more = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 30))
        assert [row["text"] for row in rows] == ["are you up?", "the invoice is attached", "got it, 合同也收到了"]
        assert [row["from_me"] for row in rows] == [False, False, True] and more is False
        assert {row["chat"] for row in rows} == {ALEX_CHAT}  # the id that `send` takes back
        assert rows[1]["files"] == [{"name": "Invoice-42.pdf", "path": "/nowhere/Invoice-42.pdf"}]

    def test_the_newest_n_oldest_first_and_whether_there_are_more(self, talk):
        rows, more = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 2))
        assert [row["id"] for row in rows] == ["GUID-2", "GUID-3"] and more is True

    def test_tapbacks_do_not_count_towards_n(self, talk):
        for _ in range(3):
            talk.add(ALEX_CHAT, ALEX, "Loved it", associated_message_type=2000)
        rows, more = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 3))
        assert [row["id"] for row in rows] == ["GUID-1", "GUID-2", "GUID-3"] and more is False

    def test_since_leaves_out_what_is_older(self, talk):
        since = 1797638400 + 3 * 60
        rows, _ = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 30, since))
        assert [row["id"] for row in rows] == ["GUID-3"]

    def test_a_long_chat_is_read_in_chunks_without_a_gap(self, talk):
        for number in range(history.CHUNK * 2 + 5):
            talk.add(CLIMBING, SAM, f"message {number}")
        rows, _ = ask(talk, lambda app, db: history.read(app, db, only(db, "Climbing"), 1000))
        assert [row["text"] for row in rows[1:]] == [f"message {n}" for n in range(history.CHUNK * 2 + 5)]

    def test_dates_order_the_chat_not_row_numbers(self, talk):
        talk.add(ALEX_CHAT, ALEX, "synced late from the iPhone", at=0)
        rows, _ = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 30))
        assert rows[0]["text"] == "synced late from the iPhone"


class TestSearch:
    def find(self, chatdb, words, last=20, who=None, since=None):
        return ask(chatdb, lambda app, db: history.search(app, db, words, last, only(db, who) if who else None, since))

    def test_text_blobs_and_file_names_all_match(self, talk):
        assert [row["id"] for row in self.find(talk, "GYM")[0]] == ["GUID-4"]
        assert [row["id"] for row in self.find(talk, "合同")[0]] == ["GUID-3"]
        assert [row["id"] for row in self.find(talk, "invoice-42")[0]] == ["GUID-2"]

    def test_newest_first_across_chats_with_a_chat_name(self, talk):
        talk.add(ALEX_SMS, ALEX, "gym closed")
        rows, more, _ = self.find(talk, "gym")
        assert [(row["id"], row["chat_name"]) for row in rows] == [("GUID-6", ALEX), ("GUID-4", "Climbing")]
        assert more is False
        assert self.find(talk, "gym", last=1)[1] is True

    def test_one_chat_only(self, talk):
        talk.add(ALEX_CHAT, ALEX, "gym closed")
        assert [row["id"] for row in self.find(talk, "gym", who="Climbing")[0]] == ["GUID-4"]

    def test_text_that_cannot_be_decoded_is_counted(self, talk):
        talk.add(ALEX_CHAT, ALEX, None, attributed=b"a new format")
        rows, _, unread = self.find(talk, "gym")
        assert len(rows) == 1 and unread == 1

    def test_tapbacks_are_not_matches(self, talk):
        talk.add(CLIMBING, ALEX, "Liked “gym at six?”", associated_message_type=2001)
        assert len(self.find(talk, "gym")[0]) == 1


def test_an_older_macos_with_missing_columns_still_reads(talk):
    talk.db.execute("ALTER TABLE message DROP COLUMN thread_originator_guid")
    talk.db.commit()
    rows, _ = ask(talk, lambda app, db: history.read(app, db, only(db, ALEX), 1))
    assert rows[0]["id"] == "GUID-3"


class TestCli:
    @pytest.fixture
    def co(self, talk, monkeypatch, tmp_path):
        from typer.testing import CliRunner

        from connectonion.cli import main as cli_main
        from connectonion.inbox import PROVIDERS

        def refuse(*args, **kwargs):
            raise AssertionError("a read command must not run osascript")

        self.inboxes = tmp_path / "inboxes"
        monkeypatch.setenv("CO_INBOX_HOME", str(self.inboxes))
        monkeypatch.setitem(PROVIDERS, "imessage", ("connectonion.inbox.imessage", "IMessage",
                                                    {"db": str(talk.path), "platform": "darwin", "runner": refuse}))
        return lambda *words: CliRunner().invoke(cli_main.app, ["imessage", *words])

    def test_recent_starts_each_line_with_the_id_the_other_verbs_take(self, co):
        result = co("recent")
        assert result.exit_code == 0, result.output
        lines = [line.split("\t") for line in result.stdout.splitlines() if "\t" in line]
        assert [line[0] for line in lines] == [NAMELESS, CLIMBING, ALEX_CHAT]
        assert f'Next: co imessage read "{NAMELESS}"' in result.stdout

    @pytest.mark.parametrize("words", [("recent",), ("read", ALEX), ("search", "gym")])
    def test_json_is_one_object_per_line_and_nothing_else_on_stdout(self, co, words):
        result = co(*words, "--json")
        assert result.exit_code == 0, result.output
        assert result.stdout.strip() and all(json.loads(line) for line in result.stdout.splitlines())
        assert "Next: co imessage" in result.stderr

    def test_read_shows_sender_and_file_name(self, co):
        result = co("read", "0412 345 678", "-n", "2")
        assert f"{ALEX}  the invoice is attached (Invoice-42.pdf)" in result.stdout
        assert "me  got it, 合同也收到了" in result.stdout
        assert "there are older ones" in result.stderr

    def test_search_names_the_chat_to_read(self, co):
        result = co("search", "gym")
        assert CLIMBING in result.stdout and "Climbing" in result.stdout
        assert f'Next: co imessage read "{CLIMBING}"' in result.stdout

    def test_no_match_says_what_was_searched(self, co):
        result = co("search", "nothing like this")
        assert result.exit_code == 0 and "Only what is on this Mac" in result.stderr

    def test_no_chat_exits_1_and_says_names_are_not_read(self, co):
        result = co("read", "Mum")
        assert result.exit_code == 1 and result.stdout == ""
        assert "Contacts are not read" in result.stderr and "Next: co imessage recent" in result.stderr

    def test_several_chats_are_listed_not_guessed(self, co, talk):
        talk.db.execute("UPDATE chat SET display_name = 'Climbing trip' WHERE guid = ?", (NAMELESS,))
        talk.db.commit()
        result = co("read", "climb")
        assert result.exit_code == 1 and CLIMBING in result.stderr and NAMELESS in result.stderr

    def test_a_bad_window_and_blank_words_are_usage_errors(self, co):
        assert co("read", ALEX, "--since", "yesterdayish").exit_code == 2
        assert co("search", "  ").exit_code == 2

    def test_a_message_cannot_steer_the_terminal(self, co, talk):
        talk.add(CLIMBING, SAM, "look \x1b[2J\x1b]0;owned\x07 here")
        for words in (("recent",), ("read", "Climbing"), ("search", "look")):
            assert "\x1b[2J" not in co(*words).stdout and "\x07" not in co(*words).stdout

    def test_without_full_disk_access_it_exits_3_and_names_the_setting(self, co, monkeypatch):
        import connectonion.inbox.imessage as module

        def denied(*args, **kwargs):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(module, "open", denied, raising=False)
        result = co("search", "gym")
        assert result.exit_code == 3 and "Full Disk Access" in result.stderr

    def test_nothing_is_written(self, co, talk):
        before = hashlib.sha256(talk.path.read_bytes()).hexdigest()
        for words in (("recent",), ("read", ALEX), ("search", "gym")):
            assert co(*words).exit_code == 0
        assert hashlib.sha256(talk.path.read_bytes()).hexdigest() == before
        assert not self.inboxes.exists()
