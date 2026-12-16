"""Nightly agent briefings. Enrolment and delivery both require current, verified policy."""

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unicodedata

from ..network.trust import flow, nodes
from . import fleet_wire as wire, tags, task_db, task_questions, task_records
from .files import Notebook, RemError, maintenance_lock

SCHEMA = """
CREATE TABLE IF NOT EXISTS briefing_sources (peer TEXT PRIMARY KEY, local TEXT, sender TEXT);
CREATE TABLE IF NOT EXISTS briefing_policy (
    peer TEXT PRIMARY KEY, local TEXT, recipient TEXT, topics TEXT, task TEXT, revision TEXT, approved INTEGER DEFAULT 0, stopped INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS briefing_sent (
    peer TEXT, hash TEXT, page TEXT, envelope TEXT, at TEXT, PRIMARY KEY(peer, hash));
CREATE TABLE IF NOT EXISTS briefing_received (
    peer TEXT, hash TEXT, text TEXT, envelope TEXT, at TEXT, PRIMARY KEY(peer, hash));
CREATE TABLE IF NOT EXISTS briefing_schedule (local TEXT PRIMARY KEY, day TEXT);
CREATE TABLE IF NOT EXISTS briefing_imports (local TEXT, peer TEXT, sha TEXT, PRIMARY KEY(local, peer, sha));
CREATE TABLE IF NOT EXISTS briefing_queued (peer TEXT, hash TEXT, PRIMARY KEY(peer, hash));
CREATE TABLE IF NOT EXISTS briefing_runs (
    peer TEXT, at TEXT, outcome TEXT, reason TEXT, count INTEGER, envelope TEXT);
"""


@contextmanager
def _db(root):
    if not task_db.active(root):
        raise RemError("Enable SQLite Tasks with co rem task migrate --sqlite --write first.")
    with task_db._open(task_db.path(root), "rw") as db:
        db.executescript(SCHEMA)
        yield db


def _recipient(index, peer):
    node, verified = nodes.resolve(index, peer)
    policy = index["nodes"].get(node, {})
    if (
        not wire.ADDRESS.fullmatch(peer)
        or not verified
        or policy.get("kind") not in ("agent", "device")
        or policy.get("level") not in ("contact", "whitelisted", "admin")
    ):
        raise RemError("Choose a verified agent or device with contact access.")
    return node


def propose(root, keys, peer, topics):
    selected = sorted(set(map(tags.normalise, topics)))
    if not selected or not all(selected) or peer == keys["address"]:
        raise RemError("Choose another agent and at least one topic.")
    with maintenance_lock(root), _db(root) as db:
        name = _recipient(nodes.compile(root), peer)
        rule = (peer, keys["address"], name, json.dumps(selected))
        previous = db.execute(
            "SELECT peer,local,recipient,topics,task,stopped FROM briefing_policy WHERE peer=?", (peer,)
        ).fetchone()
        if previous and previous[:4] == rule and not previous[5]:
            return {"task": previous[4], "recipient": name}
        if sum(row["title"].startswith("Nightly updates for ") for row in task_questions.pending(root)) >= 3:
            raise RemError("Review the three open briefing requests in Today first.")
        question = task_questions.new_task(
            f"Nightly updates for {name}?",
            f"Send public project updates tagged {', '.join(selected)} to {name} ({peer}) via the agent inbox each night?",
            ["Enable nightly", "Do not send"],
            who="night",
            source="briefing:" + wire.digest(rule),
        )
        db.execute("BEGIN IMMEDIATE")
        task_db._save(db, task_db._origin(db), question)
        revision = hashlib.sha256(question["history"][-1]["text"].encode()).hexdigest()
        db.execute("INSERT OR REPLACE INTO briefing_policy VALUES (?,?,?,?,?,?,0,0)", (*rule, question["id"], revision))
        return {"task": question["id"], "recipient": name}


def answer(root, task, revision, option):
    """The original Today decision and policy update share a transaction. Imported events have no authority."""
    with _db(root) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE briefing_policy SET approved=?,revision=NULL WHERE task=? AND revision=? AND stopped=0",
            (int(option == "Enable nightly"), task["id"], revision),
        )
        if not changed.rowcount:
            raise RemError("The briefing changed. Review its current proposal in Today.")
        task_db._save(db, task_db._origin(db), task)


def stop(root, peer):
    with maintenance_lock(root), _db(root) as db:
        if not db.execute("UPDATE briefing_policy SET stopped=1 WHERE peer=?", (peer,)).rowcount:
            raise RemError("No briefing for this address.")
        return {"stopped": peer}


def status(root):
    with _db(root) as db:
        rows = db.execute("SELECT peer,local,recipient,topics,task,stopped,approved FROM briefing_policy").fetchall()
        results = []
        for peer, local, name, topics, task, stopped, approved in rows:
            decision = task_records.read(root, task)
            enabled = not stopped and bool(approved) and decision["status"] == "done"
            count, last = db.execute("SELECT count(*),max(at) FROM briefing_sent WHERE peer=?", (peer,)).fetchone()
            latest = db.execute(
                "SELECT outcome,reason FROM briefing_runs WHERE peer=? ORDER BY rowid DESC LIMIT 1", (peer,)
            ).fetchone()
            results.append(
                dict(
                    peer=peer,
                    local=local,
                    recipient=name,
                    topics=json.loads(topics),
                    enabled=enabled,
                    waiting=not stopped and bool(decision["asking"]),
                    sent=count,
                    last=last,
                    latest=latest,
                )
            )
        return results


# Only explicitly public, cited bullets on owner-opened projects qualify. Quotes,
# raw references and unknown markup are withheld even when a page is public.
PRIVATE = re.compile(
    r'[@$€£¥<>`"“”{}\[\]]|https?:|\b(?:NDA|confidential|salary|health|family|bank|legal|'
    r"password|token|key|secret|credentials?|private|personal|sensitive|gmail|outlook|"
    r"wechat|perhaps|maybe|unconfirmed|guess|opinion|money|invoice|dispute)\b|"
    r"保密|隐私|家庭|个人|敏感|密码|银行|工资|猜测|未经证实|[\w-]{32,}",
    re.I,
)


def _text(line):
    match = re.fullmatch(r"- \[public\] (.{1,480}?)\s+(?:\[\d+\]\s*)+", line)
    if not match:
        return ""
    text = unicodedata.normalize("NFC", " ".join(match[1].replace("**", "").split()))
    return "" if PRIVATE.search(text) else text


def _items(root, index, rule):
    book = Notebook(root)
    red = nodes.red_lines(root)
    for node, policy in index["nodes"].items():
        if not node.startswith("projects/") or (policy.get("public") or {}).get("mode") != "auto":
            continue
        page = node + ".md"
        if not book.exists(page):
            continue
        raw = book.read(page)
        labels = tags.page_tags(raw)
        if not labels or not set(labels) <= set(rule["topics"]) or tags.page_privacy(page, raw, legacy=True):
            continue
        section = ""
        for line in raw.splitlines():
            if line.startswith("#"):
                section = line.strip()
            if section not in ("## Facts", "## Where it stands") or not (text := _text(line)):
                continue
            fact = {"title": text, "tags": labels, "level": "public"}
            risk, _, _ = flow.classify(index, red, [fact], [rule["peer"]])
            if risk in ("low", "recoverable"):
                yield {"text": text, "hash": wire.digest(text), "page": page}


def _pair(local, peer, publisher):
    return dict(local=local, peer=peer, page="briefing/v1", publisher=publisher)


def _send(keys, peer, path):
    from ..network.connect import connect
    from ..network.file_send import send_file

    remote = connect(peer, keys=keys)

    async def deliver():
        return await asyncio.wait_for(send_file(remote, path, path.name), timeout=20)

    receipt = asyncio.run(deliver())
    return receipt.get("sha256") == hashlib.sha256(path.read_bytes()).hexdigest()


def _deliver(db, keys, peer, items, send):
    # Only FILE_STORED counts. A backend queue receipt cannot confirm inbox delivery.
    envelope = wire.digest([peer, sorted(items)])
    body = [{"id": envelope, "items": [{"hash": h, "text": items[h]["text"]} for h in sorted(items)]}]
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / f"rem-briefing-{envelope}.bundle"
        wire.write_packet(path, _pair(keys["address"], peer, keys["address"]), keys, "briefing", body)
        confirmed = send(peer, path) if send else _send(keys, peer, path)
    now = datetime.now(timezone.utc).isoformat()
    if confirmed:
        db.executemany(
            "INSERT INTO briefing_sent VALUES(?,?,?,?,?)",
            [(peer, h, item["page"], envelope, now) for h, item in items.items()],
        )
    db.execute(
        "INSERT INTO briefing_runs VALUES(?,?,?,?,?,?)",
        (
            peer,
            now,
            "sent" if confirmed else "failed",
            "Inbox receipt" if confirmed else "No receipt",
            len(items),
            envelope,
        ),
    )
    return confirmed


def run(root, keys, send=None):
    """Called with the notebook maintenance lock held."""
    index = nodes.compile(root)
    report = dict(sent=0, waiting=0, failed=0, held=0)
    for rule in status(root):
        if not rule["enabled"]:
            report["waiting"] += int(rule["waiting"])
            continue
        peer = rule["peer"]
        try:
            if rule["local"] != keys["address"] or _recipient(index, peer) != rule["recipient"]:
                raise RemError("The identity changed.")
            with _db(root) as db:
                sent = {r[0] for r in db.execute("SELECT hash FROM briefing_sent WHERE peer=?", (peer,))}
                items = {item["hash"]: item for item in _items(root, index, rule) if item["hash"] not in sent}
                if items:
                    delivered = _deliver(db, keys, peer, items, send)
                    report["sent" if delivered else "failed"] += len(items)
        except Exception as error:  # A disconnected peer must not abort the other recipients or the night.
            with _db(root) as db:
                db.execute(
                    "INSERT INTO briefing_runs VALUES(?,?,?,?,?,?)",
                    (peer, datetime.now(timezone.utc).isoformat(), "held", type(error).__name__, 0, None),
                )
            report["held"] += 1
    return report


def receive(root, keys, peer, path, *, local_file=False):
    """Validate sender, destination, receipt and every item before adding a source."""
    _recipient(nodes.compile(root), peer)
    pair = _pair(keys["address"], peer, peer)
    packets = wire.read_packet(path, pair, keys, "briefing", local_file=local_file)
    try:
        (packet,) = packets
        items = {i["hash"]: i["text"] for i in packet["items"]}
        if (
            not items
            or packet["id"] != wire.digest([keys["address"], sorted(items)])
            or any(not isinstance(text, str) or h != wire.digest(text) for h, text in items.items())
        ):
            raise ValueError()
    except (TypeError, KeyError, ValueError):
        raise RemError("Invalid briefing envelope.") from None
    with _db(root) as db:
        now = datetime.now(timezone.utc).isoformat()
        db.executemany(
            "INSERT OR IGNORE INTO briefing_received VALUES(?,?,?,?,?)",
            [(peer, h, text, packet["id"], now) for h, text in items.items()],
        )
        return db.total_changes


def inbox(root):
    with _db(root) as db:
        return [
            dict(peer=peer, text=text, at=at)
            for peer, text, at in db.execute("SELECT peer,text,at FROM briefing_received ORDER BY rowid")
        ]


def follow(root, keys, peer, enabled):
    with maintenance_lock(root), _db(root) as db:
        if enabled:
            sender = _recipient(nodes.compile(root), peer)
            db.execute("INSERT OR REPLACE INTO briefing_sources VALUES(?,?,?)", (peer, keys["address"], sender))
        else:
            db.execute("DELETE FROM briefing_sources WHERE peer=?", (peer,))
        return {"peer": peer, "following": enabled}


def _collect(root, keys):
    from ..network.host.file_inbox import files_dir, received
    from ..project import project_co_dir
    from .files import state_path, write_json

    with _db(root) as db:
        allowed = dict(db.execute("SELECT peer,sender FROM briefing_sources WHERE local=?", (keys["address"],)))
    if not allowed:
        return {"received": 0, "refused": 0}
    index = nodes.compile(root)
    directory = project_co_dir()
    count = refused = 0
    local = keys["address"]
    with _db(root) as db:
        seen = set(db.execute("SELECT peer,sha FROM briefing_imports WHERE local=?", (local,)))
    for receipt in received(directory):
        peer = receipt["from"]
        if peer not in allowed or not re.fullmatch("rem-briefing-[0-9a-f]{64}[.]bundle", receipt["name"]):
            continue
        try:
            if _recipient(index, peer) != allowed[peer]:
                raise RemError("Briefing sender has changed.")
            key = (peer, receipt["sha256"])
            if key in seen:
                continue
            count += receive(root, keys, peer, files_dir(directory) / receipt["path"])
            with _db(root) as db:
                db.execute("INSERT OR IGNORE INTO briefing_imports VALUES(?,?,?)", (local, *key))
            seen.add(key)
        except (OSError, RemError):
            refused += 1
    with _db(root) as db:
        pending = db.execute(
            "SELECT peer,hash,text,at FROM briefing_received LEFT JOIN briefing_queued USING(peer,hash) "
            "WHERE briefing_queued.hash IS NULL"
        ).fetchall()
    for peer, digest, text, at in pending:
        if peer not in allowed:
            continue
        try:
            if _recipient(index, peer) != allowed[peer]:
                continue
        except RemError:
            refused += 1
            continue
        key = wire.digest([peer, text])
        path = state_path(root, f"capture-queue/{key}.json")
        if not path.exists():
            write_json(
                path,
                dict(
                    source="briefing:" + key,
                    role="other",
                    speaker=peer,
                    timestamp=at,
                    text=text,
                    reference="agent:" + peer,
                    project="",
                ),
            )
        with _db(root) as db:
            db.execute("INSERT OR IGNORE INTO briefing_queued VALUES(?,?)", (peer, digest))
    return {"received": count, "refused": refused}


def exchange(root, keys):
    return {**run(root, keys), **_collect(root, keys)}


def scheduled(root):
    if not task_db.active(root):
        return {}
    with task_db._open(task_db.path(root)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='briefing_policy'").fetchone():
            return {}
    from ..network.connect import _this_callers_identity

    from .service import notebook_today

    keys = _this_callers_identity()
    if not keys:
        return {"held": "No Host identity"}
    local, day = keys["address"], notebook_today(root).isoformat()
    with _db(root) as db:
        if db.execute("SELECT 1 FROM briefing_schedule WHERE local=? AND day=?", (local, day)).fetchone():
            return {}
        if not db.execute(
            "SELECT 1 FROM briefing_sources WHERE local=? UNION ALL "
            "SELECT 1 FROM briefing_policy WHERE local=? AND approved=1 AND stopped=0", (local, local)
        ).fetchone():
            return {}
    # The caller holds the notebook lock. Manual exchanges remain available between nights.
    summary = exchange(root, keys)
    with _db(root) as db:
        db.execute("INSERT OR REPLACE INTO briefing_schedule VALUES(?,?)", (local, day))
    return summary
