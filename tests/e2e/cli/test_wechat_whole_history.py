"""`co wechat search` and `read` cover the whole history on this Mac, and say what they could not see (#3355).

They used to read only the message databases with a key (1 of 11 on the owner's Mac), only the newest 3,000
messages of each chat, and only the first database a chat appeared in, and said nothing about the rest.
Real encrypted databases, invented chats: the same layout WeChat 4.1 uses, with one key per database.
"""
import json
from datetime import datetime, timezone

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import wechat_commands as wc
from connectonion.cli.main import app
from connectonion.useful_tools import wechat as engine
from tests.unit.test_wechat_read import KEY, _sqlcipher

runner = CliRunner()
FRIENDS = [("wxid_me", "", "Me"), ("wxid_quinn", "Quinn", ""), ("wxid_ines", "Ines", ""), ("88@chatroom", "", "Book club")]
QUOTE, LINK = (57 << 32) | 49, (5 << 32) | 49


def _at(year, month=1, day=1, second=0):
    return int(datetime(year, month, day, 12, 0, second, tzinfo=timezone.utc).timestamp())


def _chats(rows):
    """A message_N.db: rows are (chat, local_id, type, sender, created, text)."""
    def build(conn):
        people = [name for name, *_ in FRIENDS]
        conn.execute("CREATE TABLE Name2Id (user_name TEXT, is_session INTEGER)")
        conn.executemany("INSERT INTO Name2Id VALUES (?, 1)", [(p,) for p in people])
        for chat in {row[0] for row in rows}:
            table = engine.message_table(chat)
            conn.execute(f'CREATE TABLE "{table}" (local_id INTEGER, local_type INTEGER, sort_seq INTEGER, '
                         'real_sender_id INTEGER, create_time INTEGER, message_content, WCDB_CT_message_content INTEGER)')
            conn.executemany(f'INSERT INTO "{table}" VALUES (?, ?, ?, ?, ?, ?, 0)',
                             [(i, kind, at * 1000, people.index(who) + 1, at, text)
                              for name, i, kind, who, at, text in rows if name == chat])
    return build


def _index(rows):
    """message_fts.db: the same rows as WeChat's own search index keeps them."""
    def build(conn):
        people = [name for name, *_ in FRIENDS]
        conn.execute("CREATE TABLE name2id (username TEXT)")
        conn.executemany("INSERT INTO name2id VALUES (?)", [(p,) for p in people])
        for part in range(4):
            conn.execute(f"CREATE TABLE message_fts_v4_{part}_content (id INTEGER PRIMARY KEY, c0, c1, c2, c3, c4, c5, c6)")
        for name, i, kind, who, at, text in rows:
            conn.execute(f"INSERT INTO message_fts_v4_{i % 4}_content (c0, c1, c2, c3, c4, c5, c6) VALUES (?,?,?,?,?,?,?)",
                         (text, i, at * 1000, kind, people.index(name) + 1, people.index(who) + 1, at))
    return build


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """Returns make(databases, index, no_key): a WeChat folder with those databases, keys saved for all but no_key."""
    storage, home = tmp_path / "account" / "db_storage", tmp_path / "co"
    monkeypatch.setattr(wc.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(wc, "_container_status", lambda: ("ok", storage.parent))
    monkeypatch.setattr(wc, "KEYS_ENV", home / "keys.env")
    monkeypatch.setattr(wc, "KEY_MAP", home / "keys.json")
    monkeypatch.setattr(wc, "LISTING", home / "last-list.json")
    monkeypatch.delenv(wc.KEY_NAME, raising=False)
    home.mkdir()

    def make(databases, index=None, no_key=()):
        keys = {}
        def write(folder, name, build):
            (storage / folder).mkdir(parents=True, exist_ok=True)
            salt = _sqlcipher(storage / folder / name, build)
            if name not in no_key:
                keys[salt.hex()] = KEY
        write("contact", "contact.db", lambda c: (
            c.execute("CREATE TABLE contact (username TEXT, remark TEXT, nick_name TEXT)"),
            c.executemany("INSERT INTO contact VALUES (?, ?, ?)", FRIENDS)))
        for n, rows in enumerate(databases):
            write("message", f"message_{n}.db", _chats(rows))
        if index is not None:
            write("message", "message_fts.db", _index(index))
        wc.KEY_MAP.write_text(json.dumps(keys))
    return make


def co(*words):
    result = runner.invoke(app, ["wechat", *words], terminal_width=200)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


NEW = ("wxid_quinn", 1, 1, "wxid_quinn", _at(2026, 11), "合同今天寄出")
OLD = ("wxid_ines", 1, 1, "wxid_ines", _at(2021, 3), "合同收到了")


def test_search_finds_history_only_the_index_holds_and_says_where_it_came_from(mac):
    mac([[NEW], [OLD]], index=[NEW, OLD], no_key=("message_1.db",))
    out = co("search", "合同").output
    assert "合同今天寄出" in out and "合同收到了" in out and "2021-03-01" in out
    assert out.count("合同今天寄出") == 1  # in message_0.db and in the index: one message, shown once
    assert "message_1.db could not be opened (no key)" in out and "own search index" in " ".join(out.split())
    assert "co wechat key capture" in out and "Not complete" not in out


@pytest.mark.parametrize("index,no_key", [(None, ("message_1.db",)), ([NEW, OLD], ("message_1.db", "message_fts.db"))])
def test_a_part_nothing_can_read_is_named_even_when_there_are_hits(mac, index, no_key):
    mac([[NEW], [OLD]], index=index, no_key=no_key)
    for words in (("search", "合同"), ("search", "没有这句"), ("read", "Ines")):
        out = co(*words).output
        assert "Not complete" in out and "message_1.db" in out and "co wechat key capture" in out, words


def test_nothing_missing_means_no_warning(mac):
    mac([[NEW], [OLD]], index=[NEW, OLD])
    out = co("search", "合同").output
    assert out.count("合同") == 2 and "Not complete" not in out and "key capture" not in out


def test_search_goes_past_the_newest_three_thousand_messages_of_a_chat(mac):
    first = ("wxid_quinn", 1, 1, "wxid_quinn", _at(2019), "第一次见面")
    chatter = [("wxid_quinn", i, 1, "wxid_me", _at(2020) + i, f"message {i}") for i in range(2, 3202)]
    mac([[first, *chatter]])
    assert "第一次见面" in co("search", "第一次见面").output
    out = co("search", "message", "--limit", "5").output
    assert "newest 5 of 3,200" in out  # a cut list says it is cut


def test_read_joins_a_chat_spread_over_several_databases(mac):
    later = ("wxid_quinn", 1, 1, "wxid_me", _at(2026, 11, 2), "收到，谢谢")
    middle = ("wxid_quinn", 9, 3, "wxid_quinn", _at(2024), "")
    oldest = ("wxid_quinn", 1, 1, "wxid_quinn", _at(2020), "你好")
    mac([[oldest], [NEW, later], [middle]], index=[oldest, middle, NEW, later], no_key=("message_2.db",))
    out = co("read", "Quinn").output
    assert [out.index(text) for text in ("你好", "[图片]", "合同今天寄出", "收到，谢谢")] == sorted(
        out.index(text) for text in ("你好", "[图片]", "合同今天寄出", "收到，谢谢"))
    out = co("read", "Quinn", "--limit", "1").output
    assert "收到，谢谢" in out and "你好" not in out and "last 1 of 4" in out


def test_quoted_replies_links_and_files_are_found_by_what_they_say_not_by_their_xml(mac):
    xml = '88:\n<msg><appmsg appid=""><title>{}</title><type>{}</type></appmsg></msg>'
    mac([[("88@chatroom", 1, QUOTE, "wxid_ines", _at(2025), xml.format("周五 &amp; 周六都行", 57).replace("88:", "wxid_ines:")),
          ("wxid_quinn", 2, LINK, "wxid_quinn", _at(2025, 2), xml.format("<![CDATA[报价单.pdf]]>", 6)[4:])]])
    assert "周五 & 周六都行" in co("search", "周六").output
    assert "报价单.pdf" in co("search", "报价单").output
    assert "No messages" in co("search", "appmsg").output
    read = co("read", "Book club").output
    assert "Ines" in read and "周五 & 周六都行" in read and "[链接或文件]" not in read  # a reply is not a link
    assert "[链接或文件] 报价单.pdf" in co("read", "Quinn").output


def test_messages_print_as_they_were_written(mac):
    text = "look in [/usr/local] or [bold], :smile:"
    mac([[("wxid_quinn", 1, 1, "wxid_quinn", _at(2025), text)]])
    assert text in co("search", "usr").output
    assert text in co("read", "Quinn").output


def test_a_match_deep_in_a_long_message_is_shown(mac):
    mac([[("wxid_quinn", 1, 1, "wxid_quinn", _at(2025), "前" * 400 + "密语" + "后" * 400)]])
    assert "密语" in co("search", "密语").output


def test_one_key_saved_with_key_set_still_opens_every_database(mac):
    mac([[NEW]])
    wc.KEY_MAP.unlink()
    wc.KEYS_ENV.write_text(f"{wc.KEY_NAME}={KEY}\n")
    out = co("search", "合同").output
    assert "合同今天寄出" in out and "Not complete" not in out


def test_someone_no_longer_in_the_contacts_is_found_and_can_be_read(mac, monkeypatch):
    mac([[("wxid_ines", 1, 1, "wxid_ines", _at(2022), "搬家了")]])
    monkeypatch.setattr(wc, "_contacts", lambda storage: {"wxid_me": "Me"})
    assert "wxid_ines" in co("search", "搬家").output
    assert "搬家了" in co("read", "wxid_ines").output
    unknown = co("read", "nobody")
    assert unknown.exit_code == 2 and "No chat matches nobody" in unknown.output


def test_an_index_with_another_layout_is_reported_not_taken_as_empty(mac, monkeypatch):
    mac([[NEW], [OLD]], index=[NEW, OLD], no_key=("message_1.db",))
    monkeypatch.setattr(engine, "_fts_tables", lambda conn: [])
    out = " ".join(co("search", "收到了").output.split())
    assert "Not complete" in out and "a layout co does not know" in out
