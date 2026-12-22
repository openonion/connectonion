"""
Purpose: decrypt the owner's own WeChat for Mac SQLCipher databases locally, read-only (#3146)
LLM-Note:
  Dependencies: imports from [hashlib, hmac, sqlite3, pathlib, cryptography.hazmat, useful_tools/bounded_fs] | imported by [cli/commands/wechat_commands.py] | no new package: `cryptography` is already a transitive dependency
  Data flow: decrypt_db(path, key_hex) -> plaintext SQLite bytes (SQLCipher 4 page format: 16-byte salt header, per-page AES-256-CBC + HMAC-SHA512) | open_readonly(bytes) -> in-memory sqlite3.Connection via deserialize (no plaintext on disk) | tables(conn) -> [(name, rows)]
  State/Effects: pure/read-only — decrypt_db reads one encrypted file and returns bytes; it never writes, and open_readonly keeps the plaintext in memory
  Integration: the SQLCipher-4-default profile (page 4096, kdf_iter 256000, HMAC-SHA512, PBKDF2-HMAC-SHA512) is what WeChat 4.x uses; the page engine is validated against an independent sqlcipher-CLI oracle (tests/fixtures/wechat/)
  Errors: WrongKeyError when a page HMAC does not verify (wrong key, or not a SQLCipher 4 DB) — raised on page 1 so a bad key fails fast
"""

import hashlib
import hmac as hmaclib
import sqlite3
import time
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .bounded_fs import DEFAULT_TIMEOUT, BoundedTimeout, glob_bounded, listdir_bounded, walk_bounded

# SQLCipher 4 defaults, which WeChat 4.x uses.
PAGE = 4096
IV_LEN = 16
HMAC_LEN = 64          # HMAC-SHA512 output
RESERVE = IV_LEN + HMAC_LEN  # per-page trailer: IV + HMAC
HMAC_SALT_MASK = 0x3A
SQLITE_HEADER = b"SQLite format 3\x00"


class WrongKeyError(ValueError):
    """The key did not decrypt the database (page HMAC mismatch)."""


def key_bytes(key_hex: str) -> bytes:
    """Parse a SQLCipher raw key, given as x'<64 hex>' or bare 64 hex chars, into 32 bytes."""
    text = key_hex.strip()
    if text.startswith("x'") and text.endswith("'"):
        text = text[2:-1]
    raw = bytes.fromhex(text)
    if len(raw) != 32:
        raise ValueError("WeChat key must be 32 bytes (64 hex characters)")
    return raw


def _decrypt_page(page: bytes, number: int, key: bytes, hmac_key: bytes) -> bytes:
    """One SQLCipher 4 page, numbered from 1, to its plaintext page (page 1 gets the SQLite header back)."""
    start = 16 if number == 1 else 0
    end = PAGE - RESERVE
    iv = page[end:end + IV_LEN]
    stored = page[end + IV_LEN:end + IV_LEN + HMAC_LEN]
    mac = hmaclib.new(hmac_key, page[start:end + IV_LEN] + number.to_bytes(4, "little"), hashlib.sha512).digest()
    if not hmaclib.compare_digest(mac, stored):
        raise WrongKeyError(f"wrong key, or not a SQLCipher 4 database (HMAC mismatch on page {number})")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    plain = decryptor.update(page[start:end]) + decryptor.finalize()
    # Keep the page size; the trailer bytes are reserved per the header.
    return (SQLITE_HEADER + plain if number == 1 else plain) + b"\x00" * RESERVE


def _wal_pages(path: Path) -> list[tuple[int, bytes]]:
    """The committed frames of a database's -wal file, as (page number, encrypted page), oldest first.

    WeChat 4.x keeps its databases in WAL mode, so the newest messages sit in `<db>-wal` until WeChat
    checkpoints. A frame counts when its salts match the WAL header's and a later frame commits it.
    """
    wal = Path(str(path) + "-wal")
    if not wal.is_file() or wal.stat().st_size < 32 + 24 + PAGE:
        return []
    data = wal.read_bytes()
    salts = data[16:24]
    frames, committed, offset = [], [], 32
    while offset + 24 + PAGE <= len(data):
        header = data[offset:offset + 24]
        if header[8:16] != salts:
            break
        frames.append((int.from_bytes(header[:4], "big"), data[offset + 24:offset + 24 + PAGE]))
        if int.from_bytes(header[4:8], "big"):  # a commit frame: everything up to here is in the database
            committed = list(frames)
        offset += 24 + PAGE
    return committed


def decrypt_db(path: Path, key_hex: str) -> bytes:
    """Decrypt a SQLCipher 4 database file, with its committed -wal frames applied, to plaintext SQLite bytes.

    Validated against an independent sqlcipher-CLI oracle. Raises WrongKeyError on the first page if the key
    is wrong or the file is not a SQLCipher 4 database. The result is marked as a rollback-journal database
    (header bytes 18-19), because an in-memory copy of a WAL database cannot be opened as one.
    """
    key = key_bytes(key_hex)
    data = Path(path).read_bytes()
    if len(data) < PAGE or len(data) % PAGE != 0:
        raise WrongKeyError(f"{path} is not a whole number of {PAGE}-byte pages")
    hmac_key = hashlib.pbkdf2_hmac("sha512", key, bytes(b ^ HMAC_SALT_MASK for b in data[:16]), 2, dklen=32)
    pages = [_decrypt_page(data[i * PAGE:(i + 1) * PAGE], i + 1, key, hmac_key) for i in range(len(data) // PAGE)]
    for number, page in _wal_pages(path):
        while len(pages) < number:
            pages.append(b"\x00" * PAGE)
        pages[number - 1] = _decrypt_page(page, number, key, hmac_key)
    out = bytearray(b"".join(pages))
    out[18] = out[19] = 1
    return bytes(out)


def db_salt(path: Path) -> str:
    """A database's salt (its first 16 bytes) as hex: each WeChat 4.1 database has its own key, found by salt."""
    with open(path, "rb") as handle:
        return handle.read(16).hex()


def open_readonly(db_bytes: bytes) -> sqlite3.Connection:
    """Open decrypted bytes as an in-memory, read-only SQLite connection (no plaintext on disk)."""
    conn = sqlite3.connect(":memory:")
    conn.deserialize(db_bytes)
    conn.row_factory = sqlite3.Row
    return conn


def tables(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """List user tables and their row counts, for schema discovery."""
    names = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    result = []
    for name in names:
        try:
            count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        except sqlite3.DatabaseError:
            count = -1
        result.append((name, count))
    return result


def message_dbs(db_storage: Path) -> list[Path]:
    """Every *.db file under a WeChat db_storage directory, sorted; BoundedTimeout when the walk won't finish."""
    return walk_bounded(db_storage, "*.db", timeout=DEFAULT_TIMEOUT)


# ---------- reading chats (WeChat 4.1 for Mac schema, seen 2026-11-21) ----------
# session/session.db SessionTable: one row per conversation. contact/contact.db contact: names.
# message/message_<n>.db holds one table per conversation, Msg_<md5(username)>.
KINDS = {1: "", 3: "[图片]", 34: "[语音]", 42: "[名片]", 43: "[视频]", 47: "[表情]", 48: "[位置]",
         49: "[链接或文件]", 50: "[通话]", 10000: "[系统消息]"}


def text_of(content, compressed) -> str:
    """A message's text: WeChat stores some bodies zstd-compressed (WCDB_CT_message_content = 4)."""
    if isinstance(content, bytes):
        if compressed == 4 or content[:4] == b"\x28\xb5\x2f\xfd":
            import zstandard
            content = zstandard.ZstdDecompressor().decompress(content, max_output_size=1 << 22)
        content = content.decode("utf-8", "replace")
    return content or ""


def title_of(content: str) -> str:
    """What a link, file or quoted reply says: its <title>, since WeChat stores these messages as XML."""
    found = _re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", content, _re.S)
    if found:
        return unescape(found[1]).strip()
    return "" if "<msg" in content or "<appmsg" in content else content.strip()


QUOTED_REPLY = 57


def _row(message_id, chat, known, created, local_type, content, sender) -> dict:
    """One message as the rows REM and the CLI read. A group message carries its sender as "wxid:\n" before the text."""
    local_type = int(local_type or 0)
    kind, subtype = local_type & 0xFFFF, local_type >> 32
    text = content if kind in (1, 10000) else KINDS.get(kind, "[其他]")
    if chat.endswith("@chatroom") and ":\n" in text[:80]:
        sender, text = text.split(":\n", 1)
    row = {"id": str(message_id), "chat": chat, "chat_name": known.get(chat, chat),
           "at": datetime.fromtimestamp(int(created or 0), timezone.utc).isoformat(),
           "text": text.strip(), "sender": sender, "sender_name": known.get(sender, sender),
           "kind": "text" if kind == 1 else "system" if kind == 10000 else "media"}
    # A quoted reply, a link and a file are one type to WeChat. text stays the placeholder co rem stores as evidence.
    title = title_of(content.split(":\n", 1)[-1] if ":\n" in content[:80] else content) if kind == 49 else ""
    return {**row, "title": title, "reply": subtype == QUOTED_REPLY} if title else row


def names(contact_conn: sqlite3.Connection) -> dict[str, str]:
    """username -> the name the owner sees: their remark, else the nickname, else the username."""
    return {row["username"]: (row["remark"] or row["nick_name"] or row["username"])
            for row in contact_conn.execute("SELECT username, remark, nick_name FROM contact")}


def verified_accounts(contact_conn: sqlite3.Connection) -> set[str]:
    """Usernames WeChat marks as verified (verify_flag set): official accounts, brands, companies and services.

    On the owner's 4.1 contact table people carry verify_flag 0; a verified account carries a non-zero flag. A
    table without the column (another WeChat version) has no verified accounts to leave out, rather than no people.
    """
    columns = {row[1] for row in contact_conn.execute("PRAGMA table_info(contact)")}
    if "verify_flag" not in columns:
        return set()
    return {row["username"] for row in contact_conn.execute("SELECT username FROM contact WHERE verify_flag != 0")}


FTS_DB = "message_fts.db"
NO_INDEX = "not on this Mac"
UNKNOWN_INDEX = "a layout co does not know"


def _fts(db_storage: Path, skipped: list | None = None, key_of=None):
    """The full-text index, open in memory, or None with the reason added to `skipped`."""
    skipped = skipped if skipped is not None else []
    path = Path(db_storage) / "message" / FTS_DB
    if not path.is_file():
        skipped.append({"item": FTS_DB, "reason": NO_INDEX, "fix": KEY_FIX})
        return None
    key = (key_of or key_for)(path)
    if not key:
        skipped.append({"item": FTS_DB, "reason": NO_KEY, "fix": KEY_FIX})
        return None
    try:
        return open_readonly(decrypt_db(path, key))
    except (WrongKeyError, sqlite3.DatabaseError):
        skipped.append({"item": FTS_DB, "reason": WRONG_KEY, "fix": KEY_FIX})
        return None


def _fts_tables(conn: sqlite3.Connection) -> list[str]:
    """The index's text tables, message_fts_v4_0_content and on."""
    return sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                  if _re.fullmatch(r"message_fts_v4_\d+_content", r[0]))


def fts_chat_ids(db_storage: Path) -> set[str]:
    """The chats the full-text index holds messages for: the cheap read text_coverage counts (#3353)."""
    conn = _fts(db_storage)
    if conn is None:
        return set()
    name = {r[0]: r[1] for r in conn.execute("SELECT rowid, username FROM name2id")}
    sessions = set()
    for table in _fts_tables(conn):
        sessions |= {r[0] for r in conn.execute(f'SELECT DISTINCT c4 FROM "{table}"')}
    return {name[s] for s in sessions if s in name}


def _index_rows(conn: sqlite3.Connection, known: dict, chat: str | None = None) -> Iterator[dict]:
    """The index's messages, only `chat`'s when given. A chat the index has no name for comes with chat ""."""
    name = {r[0]: r[1] for r in conn.execute("SELECT rowid, username FROM name2id")}
    wanted = [rowid for rowid, username in name.items() if username == chat]
    where = f"WHERE c4 IN ({','.join('?' * len(wanted))})" if chat else ""
    for table in _fts_tables(conn):
        for content, local_id, kind, session, sender, created in conn.execute(
                f'SELECT c0, c1, c3, c4, c5, c6 FROM "{table}" {where}', wanted):
            yield _row(local_id, name.get(session, ""), known, created, kind, str(content or ""), name.get(sender, ""))


def fts_messages(db_storage: Path, known: dict | None = None) -> list[dict]:
    """Every message in WeChat's full-text index, as all_messages' rows. Read-only, in memory.

    `message/message_fts.db` opens with the keys already captured and holds the text of chats whose own
    message_N.db has no key, such as history migrated from the phone (#3347: on the owner's machine 597,618
    messages, 1,428 of 1,659 friends, against 24 from the one keyed message_0.db). Its rows are read from the
    FTS5 content tables (c0..c6 = acontent, message_local_id, sort_seq, local_type, session_id, sender_id,
    create_time), which need no tokenizer; ids resolve through this database's own name2id. [] without a key.
    """
    conn = _fts(db_storage)
    return [row for row in _index_rows(conn, known or {}) if row["chat"]] if conn is not None else []


def _merged(full: Iterable[dict], indexed: Iterable[dict]) -> Iterator[dict]:
    """Every full row, then the indexed ones not among them. Local IDs can restart in each numbered database."""
    seen = set()
    for row in full:
        if "id" in row:
            seen.add((row["chat"], row["id"], row.get("at", "")))
        yield row
    for row in indexed:
        key = row["chat"], row["id"], row.get("at", "")
        if key not in seen and (row["chat"], row["id"], "") not in seen:
            seen.add(key)
            yield row


def every_message(db_storage: Path, known: dict) -> list[dict]:
    """The full and the indexed history together, for co rem."""
    return list(_merged(all_messages(db_storage, known), fts_messages(db_storage, known)))


def history(db_storage: Path, known: dict, skipped: list, chat: str | None = None, key_of=None) -> Iterator[dict]:
    """Every message this Mac holds, only `chat`'s when given: what `co wechat read` and `search` go through (#3355).

    The same two places as every_message, one database in memory at a time. What could not be read is in
    `skipped` once the rows are used up. The index is listed there only when it had to stand in for a
    database and could not: with every message database open, nothing is missing without it.
    """
    try:
        paths = chat_databases(db_storage)
    except BoundedTimeout as exc:
        paths = []
        skipped.append({"item": "message databases", "reason": exc.reason, "fix": "co wechat doctor"})

    def indexed():
        unread = []
        conn = _fts(db_storage, unread, key_of)
        if conn is not None and not _fts_tables(conn):
            unread.append({"item": FTS_DB, "reason": UNKNOWN_INDEX, "fix": KEY_FIX})
        if skipped:
            skipped.extend(unread)
        if conn is not None:
            yield from _index_rows(conn, known, chat)

    return _merged(_full_rows(paths, known, skipped, chat, key_of), indexed())


def friends(contact_conn: sqlite3.Connection) -> list[dict]:
    """The owner's address book: contacts with local_type 1, as {username, remark, nick_name}.

    WeChat 4.1 for Mac keeps everyone it has ever seen in `contact`; local_type 1 is a friend the owner added,
    3 is someone only met in a group (#3347). Groups and official accounts are the caller's to leave out. A table
    without the column (another WeChat version) has no address book to offer, rather than everyone as a friend.
    """
    columns = {row[1] for row in contact_conn.execute("PRAGMA table_info(contact)")}
    if "local_type" not in columns:
        return []
    return [{"username": row["username"], "remark": row["remark"] or "", "nick_name": row["nick_name"] or ""}
            for row in contact_conn.execute("SELECT username, remark, nick_name FROM contact WHERE local_type = 1")]


def sessions(session_conn: sqlite3.Connection, known: dict[str, str], limit: int = 30) -> list[dict]:
    """Recent conversations, newest first: who, the last message's summary, its time and the unread count."""
    rows = session_conn.execute(
        "SELECT username, summary, last_timestamp, unread_count FROM SessionTable "
        "WHERE is_hidden = 0 ORDER BY sort_timestamp DESC LIMIT ?", (limit,))
    return [{"username": r["username"], "name": known.get(r["username"], r["username"]),
             "summary": text_of(r["summary"], 0), "time": r["last_timestamp"], "unread": r["unread_count"]}
            for r in rows]


def message_table(username: str) -> str:
    # WeChat's own naming, not a secret: each chat's table is Msg_<md5 of the username>.
    return "Msg_" + hashlib.md5(username.encode(), usedforsecurity=False).hexdigest()


# ---------- reading straight from WeChat for Mac, for co rem (no intermediate files) ----------
import json as _json
import re as _re

WECHAT_CONTAINER = Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"
KEY_MAP = Path.home() / ".co" / "wechat" / "keys.json"
# The db_storage a successful look-up found, so REM finds it again with one stat (#3489).
ACCOUNT_CACHE = Path.home() / ".co" / "wechat" / "account.json"
# A folder that did not list: remembered for a few minutes so the first status pays the
# deadline and the next ones do not (#3523). `co wechat doctor` and granting access clear it.
BLOCKED_CACHE = Path.home() / ".co" / "wechat" / "blocked.json"
BLOCKED_SECONDS = 300.0

_last_problem: str | None = None


def remembered_block() -> str | None:
    """The reason a recent look gave up, while it is still recent; None when there is none."""
    try:
        saved = _json.loads(BLOCKED_CACHE.read_text())
        until, reason = float(saved.get("until", 0)), str(saved.get("reason") or "")
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return reason if reason and time.time() < until else None


def remember_block(reason: str) -> None:
    """Keep a failed look on disk so the next command in this few minutes does not wait again."""
    try:
        BLOCKED_CACHE.parent.mkdir(parents=True, exist_ok=True)
        BLOCKED_CACHE.write_text(_json.dumps({"reason": reason, "until": time.time() + BLOCKED_SECONDS}))
    except OSError:
        pass


def forget_block() -> None:
    """Ask again now: Full Disk Access was granted, or the owner ran doctor by hand."""
    try:
        BLOCKED_CACHE.unlink()
    except OSError:
        pass


def container_problem() -> str | None:
    """Why the last look at WeChat's folder found nothing (a deadline, a denial); None when there was no problem."""
    return _last_problem


def wechat_present() -> bool:
    """Whether WeChat's data folder is here: one stat, never a directory read, so no privacy prompt can block (#3489)."""
    try:
        return WECHAT_CONTAINER.is_dir()
    except OSError:
        return False


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def saved_db_storage() -> Path | None:
    """The db_storage a successful look-up saved, verified with stat only; None when it is not there any more."""
    try:
        value = _json.loads(ACCOUNT_CACHE.read_text()).get("db_storage")
    except (OSError, ValueError):
        return None
    if not value:
        return None
    path = Path(value)
    try:
        return path if path.is_dir() else None
    except OSError:
        return None


def remember_db_storage(db_storage: Path) -> None:
    """Save the account's db_storage, so later calls need no look at the folder at all."""
    try:
        ACCOUNT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ACCOUNT_CACHE.write_text(_json.dumps({"db_storage": str(db_storage)}))
    except OSError:
        pass


def locate_db_storage(timeout: float | None = None) -> Path | None:
    """The db_storage of the account WeChat wrote last, or None when WeChat's data isn't here.

    A saved account is checked with stat only. Otherwise a single shallow look at the top level finds the
    account folders, under a deadline: that read can block on macOS' privacy check or a wedged volume, and
    it must never hang the caller (#3489). It never recurses. Raises BoundedTimeout, with the readable
    reason in container_problem(), when the look did not return in time.
    """
    global _last_problem
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    _last_problem = None
    # A look that gave up in the last few minutes is still true; waiting the deadline again on
    # every command bought nothing (#3523).
    blocked = remembered_block()
    if blocked:
        _last_problem = blocked
        raise BoundedTimeout(blocked)
    try:
        saved = saved_db_storage()
        if saved is not None and WECHAT_CONTAINER in saved.parents:
            return saved
        if not wechat_present():
            return None
        accounts = [a for a in listdir_bounded(WECHAT_CONTAINER, timeout=timeout) if _is_dir(a / "db_storage")]
        if not accounts:
            return None

        def latest(account: Path) -> float:
            try:
                return max((p.stat().st_mtime for p in glob_bounded(account / "db_storage" / "session",
                                                                    "session.db*", timeout=timeout)), default=0)
            except OSError:  # a session folder that will not list cannot say which account is newest
                return 0

        db_storage = max(accounts, key=latest) / "db_storage"
        remember_db_storage(db_storage)
        return db_storage
    except BoundedTimeout as exc:
        _last_problem = exc.reason
        remember_block(exc.reason)
        raise
    except PermissionError:
        _last_problem = "macOS has not granted access to WeChat's folder (Full Disk Access)"
        raise


def db_storage_in_use() -> Path | None:
    """The db_storage of the account WeChat wrote last, or None when WeChat's data isn't here/readable.

    Never waits past the deadline and never raises: a folder that will not list is reported through
    container_problem(), so a REM status run comes back with a reason instead of hanging (#3489).
    """
    global _last_problem
    try:
        return locate_db_storage()
    except OSError as exc:
        if _last_problem is None:
            _last_problem = f"WeChat's folder could not be read: {exc}"
        return None


def owner_username(db_storage: Path) -> str:
    """The account's own WeChat id; its folder is the id plus a short suffix (wxid_xxx_ab12)."""
    name = db_storage.parent.name
    return name.rsplit("_", 1)[0] if name.startswith("wxid_") and name.count("_") >= 2 else name


def key_for(path: Path) -> str | None:
    """The saved key for one database, by its salt (co wechat key capture writes the map)."""
    try:
        keys = _json.loads(KEY_MAP.read_text())
    except (OSError, ValueError):
        return None
    return keys.get(db_salt(path))


# Why a database was not read, and what fixes it (#3351, #3353): a skip is always recorded, never silent.
NO_KEY = "no key (a new database, e.g. after migrating chat history)"
WRONG_KEY = "the saved key no longer opens it"
KEY_FIX = "co wechat key capture"


def key_opens(path: Path, key_hex: str) -> bool:
    """Whether a key opens a database: page 1's HMAC only, so a 100 MB file is checked in microseconds."""
    with open(path, "rb") as handle:
        page = handle.read(PAGE)
    if len(page) < PAGE:
        return False
    key = key_bytes(key_hex)
    hmac_key = hashlib.pbkdf2_hmac("sha512", key, bytes(b ^ HMAC_SALT_MASK for b in page[:16]), 2, dklen=32)
    try:
        _decrypt_page(page, 1, key, hmac_key)
    except WrongKeyError:
        return False
    return True


def chat_databases(db_storage: Path) -> list[Path]:
    """The message databases that hold chats (message_0.db, message_1.db, …), sorted.

    Raises BoundedTimeout when the message folder does not list in time, so the caller records it (#3489).
    """
    return glob_bounded(Path(db_storage) / "message", "*message_[0-9]*.db", timeout=DEFAULT_TIMEOUT)


def message_coverage(db_storage: Path) -> dict:
    """How much of WeChat's chat history is readable: {source, found, read, skipped, missing_keys}.

    WeChat 4.1 has one key per database; a database made after the last key capture (migrating history from
    the phone writes several) has none, and used to be skipped without a word (#3351).
    """
    skipped, read = [], 0
    try:
        found = chat_databases(db_storage)
    except BoundedTimeout as exc:
        # A folder that will not list in time is a recorded skip, never a silent zero and never a hang (#3489).
        return {"source": "wechat", "found": 0, "read": 0, "missing_keys": 0,
                "skipped": [{"item": "message databases", "reason": exc.reason, "fix": "co wechat doctor"}]}
    for path in found:
        key = key_for(path)
        reason = NO_KEY if not key else None if key_opens(path, key) else WRONG_KEY
        if reason:
            skipped.append({"item": path.name, "reason": reason, "fix": KEY_FIX})
        else:
            read += 1
    # The address book too: without it no WeChat contact can become a person (wechat_people returns nothing).
    contact = Path(db_storage) / "contact" / "contact.db"
    contact_key = key_for(contact) if contact.is_file() else None
    if contact.is_file() and not (contact_key and key_opens(contact, contact_key)):
        skipped = skipped + [{"item": "contact.db", "reason": NO_KEY if not contact_key else WRONG_KEY, "fix": KEY_FIX}]
    coverage = {"source": "wechat", "found": len(found), "read": read, "skipped": skipped,
                "missing_keys": sum(1 for s in skipped if s["reason"] == NO_KEY)}
    text = text_coverage(db_storage)
    return {**coverage, "text": text} if text else coverage


def friend_count(db_storage: Path) -> int | None:
    """How many friends the address book holds (contact local_type 1, not groups or official accounts); None if unreadable."""
    path = Path(db_storage) / "contact" / "contact.db"
    key = key_for(path) if path.is_file() else None
    if not key:
        return None
    conn = open_readonly(decrypt_db(path, key))
    columns = {row[1] for row in conn.execute("PRAGMA table_info(contact)")}
    if "local_type" not in columns:
        return None
    return conn.execute("SELECT COUNT(*) FROM contact WHERE local_type = 1 AND username NOT LIKE '%@chatroom' "
                        "AND username NOT LIKE 'gh\\_%' ESCAPE '\\'").fetchone()[0]


def text_coverage(db_storage: Path) -> dict | None:
    """Friends whose chat text REM can read, against the friend total: {friends, with_chats, missing}.

    The migrated text lives in the keyed message_fts.db; its reader is `fts_messages` (#3347). Until that reader
    exists this returns None, and the coverage line shows full-row coverage only.
    """
    # Prefer a reader of chat ids only (cheap); fall back to the full text reader. Both come from #3347.
    ids, rows = globals().get("fts_chat_ids"), globals().get("fts_messages")
    friends = friend_count(db_storage)
    if friends is None or not (ids or rows):
        return None
    chats = ids(db_storage) if ids else {row["chat"] for row in rows(db_storage)}
    with_chats = len({chat for chat in chats if not str(chat).endswith("@chatroom")})
    return {"friends": friends, "with_chats": with_chats, "missing": max(friends - with_chats, 0)}


def coverage_line(coverage: dict, language: str = "zh") -> str:
    """What exists, what was read, what is missing and its fix, in one line a person or an agent reads.

    Two parts (#3353): the friends whose chat text is readable (when the text reader is there), and the message
    databases a key opens: a missing key hides media and full rows, and is fixed by a new key capture.
    """
    found, keyed, missing = coverage["found"], coverage["read"], coverage["missing_keys"]
    other = len(coverage["skipped"]) - missing
    text = coverage.get("text")
    # The first skip's own fix: a missing key wants a capture, a folder that timed out wants doctor (#3489).
    fix = f" → {coverage['skipped'][0]['fix']}" if coverage["skipped"] else ""
    if language == "zh":
        head = (f"微信：好友 {text['friends']:,} · 找到聊天 {text['with_chats']:,} · 还缺 {text['missing']:,}；"
                if text else "微信：")
        gap = "".join([f" · 缺 {missing}" if missing else "", f" · {other} 个打不开" if other else ""])
        return f"{head}消息库 {found} · 有密钥 {keyed}{gap}{fix}"
    head = (f"WeChat: friends {text['friends']:,} · with chats {text['with_chats']:,} · missing {text['missing']:,}; "
            if text else "WeChat: ")
    gap = "".join([f" · {missing} missing a key" if missing else "", f" · {other} unreadable" if other else ""])
    return f"{head}message databases {found} · keyed {keyed}{gap}{fix}"


def _database_rows(conn: sqlite3.Connection, known: dict, chat: str | None = None) -> Iterator[dict]:
    """One message database's messages, only `chat`'s when given. A chat table no name matches comes with chat ""."""
    sender_of = {r[0]: r[1] for r in conn.execute("SELECT rowid, user_name FROM Name2Id")}
    by_table = {message_table(u): u for u in ([chat] if chat else [*known, *sender_of.values()])}
    # One table per chat, Msg_<32 hex>; indexes and helper tables share the prefix.
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
              if _re.fullmatch(r"Msg_[0-9a-f]{32}", r[0]) and (not chat or r[0] in by_table)]
    for table in tables:
        for r in conn.execute(f'SELECT local_id, local_type, create_time, real_sender_id, message_content, '
                              f'WCDB_CT_message_content FROM "{table}" ORDER BY sort_seq'):
            content = text_of(r[4], r[5]) if r[1] & 0xFFFF in (1, 49, 10000) else ""
            yield _row(r[0], by_table.get(table, ""), known, r[2], r[1], content, sender_of.get(r[3], ""))


def _full_rows(paths: list[Path], known: dict, skipped: list, chat: str | None = None, key_of=None) -> Iterator[dict]:
    """The messages of each database a key opens, one database in memory at a time; the others go to `skipped`."""
    for path in paths:
        key = (key_of or key_for)(path)
        if not key:
            skipped.append({"item": path.name, "reason": NO_KEY, "fix": KEY_FIX})
            continue
        try:
            conn = open_readonly(decrypt_db(path, key))
        except (WrongKeyError, sqlite3.DatabaseError) as error:
            skipped.append({"item": path.name, "reason": f"{WRONG_KEY} ({type(error).__name__})", "fix": KEY_FIX})
            continue
        yield from _database_rows(conn, known, chat)


def all_messages(db_storage: Path, known: dict, skipped: list | None = None) -> list[dict]:
    """Every message in every readable chat database, as plain rows. Read-only, in memory.

    A row: {id, chat, chat_name, at (ISO), text, sender, sender_name, kind}, and title when a link, file or
    quoted reply has one. The caller decides which chats to keep and which side is the owner's. A database
    that can't be read is appended to `skipped` with its reason and fix (pass a list to see them); it is
    never dropped without a record.
    """
    skipped = skipped if skipped is not None else []
    return [row for row in _full_rows(chat_databases(db_storage), known, skipped) if row["chat"]]


# WeChat's contact table mixes three things the owner thinks of differently (#3355): friends he added
# (local_type 1), people he only shares a group with (local_type 3), and groups / official accounts.
def contact_kind(username: str, local_type) -> str:
    """friend, group, account (an official or service account), or other (seen in a group, not a friend)."""
    if username.endswith("@chatroom"):
        return "group"
    if username.startswith("gh_"):
        return "account"
    return "friend" if local_type == 1 else "other"


def contacts(contact_conn: sqlite3.Connection, owner: str = "") -> list[dict]:
    """Every row of the contact table as {username, name, remark, nick_name, alias, kind}, the owner left out.

    name is what the owner sees: his remark, else their nickname, else the username."""
    columns = {row[1] for row in contact_conn.execute("PRAGMA table_info(contact)")}
    alias = "alias" if "alias" in columns else "''"
    local_type = "local_type" if "local_type" in columns else "0"
    rows = []
    for r in contact_conn.execute(f"SELECT username, remark, nick_name, {alias}, {local_type} FROM contact"):
        username = r[0] or ""
        if not username or username == owner:
            continue
        rows.append({"username": username, "name": r[1] or r[2] or username, "remark": r[1] or "",
                     "nick_name": r[2] or "", "alias": r[3] or "", "kind": contact_kind(username, r[4])})
    return rows
