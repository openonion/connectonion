"""Exercise the installed CLI from outside the checkout using only synthetic SQLite files."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from contextlib import closing

import zstandard


def fixture(root, account="测试 A", text="合同已签"):
    data = root / account / "db_storage"
    for name in ("contact", "session", "message"):
        (data / name).mkdir(parents=True)
    with closing(sqlite3.connect(data / "contact/contact.db")) as db, db:
        db.execute("CREATE TABLE contact(username, remark, nick_name, alias, local_type)")
        db.executemany("INSERT INTO contact VALUES (?, '小林', '', '', 1)", [("wx_a",), ("wx_b",)])
    with closing(sqlite3.connect(data / "session/session.db")) as db, db:
        db.execute("CREATE TABLE SessionTable(username, summary, last_timestamp, unread_count, is_hidden, sort_timestamp)")
        db.execute("INSERT INTO SessionTable VALUES ('wx_a', ?, 1700000001000, 0, 0, 2)", (text,))
        db.execute("INSERT INTO SessionTable VALUES ('wx_b', '明天', 1700000000, 0, 0, 1)")
    table = "Msg_" + hashlib.md5(b"wx_a", usedforsecurity=False).hexdigest()
    for n, at, body in [(0, 1700000001000, text), (1, 1700000000, '合同草稿')]:
        with closing(sqlite3.connect(data / f"message/message_{n}.db")) as db, db:
            db.execute("CREATE TABLE Name2Id(user_name)")
            db.execute("INSERT INTO Name2Id VALUES ('wx_a')")
            db.execute(f"CREATE TABLE {table}(local_id, local_type, create_time, real_sender_id, "
                       "message_content, WCDB_CT_message_content, sort_seq)")
            value = body.encode() if n else zstandard.ZstdCompressor().compress(body.encode())
            db.execute(f"INSERT INTO {table} VALUES (1, 1, ?, 1, ?, ?, ?)", (at, value, 0 if n else 4, n))
    return data


def verify(home):
    root = home / "导出 Chat #1"
    data = fixture(root)
    fixture(root, "测试 B", "隔离数据")
    args = ["--snapshot", str(root), "--account", "测试 A"]
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "LANG", "TMP", "TEMP"}}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONUTF8="1", NO_COLOR="1",
               CONNECTONION_BACKEND_URL="http://127.0.0.1:9")

    def co(*words, code=0):
        r = subprocess.run(["co", "wechat", *words], cwd=home, env=env, capture_output=True,
                           timeout=60, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        assert r.returncode == code and "Traceback" not in r.stderr, (r.returncode, r.stdout, r.stderr)
        assert "隔离数据" not in r.stdout + r.stderr
        if code:
            assert not r.stdout.strip(), r.stdout
            return r.stderr
        return r.stdout

    def files():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}

    before = files()
    assert "--snapshot" in co("--help")
    assert "wx_a" in co(*args)
    assert "offline" in co(*args, "doctor").lower()
    assert json.loads(co(*args, "contacts", "--friends", "--json"))["matched"] == 2
    history = co(*args, "read", "wx_a")
    assert history.index("合同草稿") < history.index("合同已签")
    assert "2023-11-14" in history
    search = co(*args, "search", "合同")
    assert search.index("合同已签") < search.index("合同草稿")
    assert "wx_b" in co(*args, "read", "小林", code=2)
    with closing(sqlite3.connect(data / "message/message_1.db")) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        assert "locked" in co(*args, "search", "合同", code=2).lower()
    assert "missing" in co("--snapshot", str(root), "--account", "absent", "doctor", code=2).lower()
    assert before == files()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder).resolve())
    print("Offline WeChat export: installed CLI passed")
