"""Bots: one file each, bots/<slug>.json — one Bot, one session, one chat, its memory inside (#3726 D9).

The owner, 2026-12-12: «每一个 BOT 就是一个 session……只有一个 session、一个 chat、一个 BOT。那 memory 也是在里面。»
A Bot file holds, in our own Agent session structure:

    id, slug, name, title, avatar, role, pack, status        who it is
    runtime {harness, provider, model}                         what it runs on, the owner's choice
    instructions                                               its job, from the role pack, the owner may edit
    memory [{kind, text, at}]                                  rules, preferences, facts and its work log
    skills, automations
    session {messages, trace, requester, ...}                  its one conversation
    host {status, prompt, result, revision, ...}               the Host's own bookkeeping for that session

Codex Bot turns use ephemeral threads with recent messages from this file. Claude Code can resume its native id.
The file stays the long-term record. The Host's SessionStorage reads and writes `bot-<slug>`
here, so no second copy exists. A role pack (bot_packs/<role>.md) is the template a new Bot is made from; five are
created on the first pass, the other two on request. A Bot that exists is never rewritten by provisioning.
"""

import hashlib
import json
import os
import re
import tomllib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .files import WRITE_WAIT_SECONDS, Notebook, RemError, maintenance_lock, read_json, state_path, write_json

PACKS = Path(__file__).with_name("bot_packs")
FIELDS = ("role", "pack", "status", "icon", "skills", "automations", "device", "model", "harness", "provider", "id")
STATUSES = ("active", "paused", "retired")
DONE_SHOWN = 10


def parse_card(text: str) -> tuple[dict, str]:
    """(header fields, body). A card without a header, or with one that is not a mapping, is all body."""
    if not text.startswith("---\n"):
        return {}, text
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        return {}, text
    fields = yaml.safe_load(head)
    if not isinstance(fields, dict):
        return {}, text
    return {key: fields[key] for key in FIELDS if fields.get(key) not in (None, "", [])}, body.lstrip("\n")


def packs() -> list[dict]:
    """Every role pack shipped with REM, defaults first, each with its header fields and body."""
    found = []
    for path in sorted(PACKS.glob("*.md")):
        head, _, body = path.read_text(encoding="utf-8")[4:].partition("\n---\n")
        found.append({**yaml.safe_load(head), "body": body.strip()})
    return sorted(found, key=lambda pack: (not pack["default"], ROLE_ORDER.index(pack["role"])))


ROLE_ORDER = ["context_manager", "correspondence", "research", "product", "code", "marketing", "creator_ops"]


def slug(role: str) -> str:
    return role.replace("_", "-")


SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def bot_file(root, slug_: str) -> Path:
    if not SLUG.fullmatch(slug_ or ""):
        raise RemError("Invalid Bot.")
    return Path(root) / "bots" / f"{slug_}.json"


def read_bot(root, slug_: str) -> dict | None:
    path = bot_file(root, slug_)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@contextmanager
def _bot_lock(root, slug_, *, shared=False):
    import fcntl
    path = bot_file(root, slug_)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f".{slug_}.lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield path


def legacy_instance(info):
    """Freeze a legacy file identity before the first atomic session rewrite."""
    return hashlib.sha256(json.dumps([info.st_dev, info.st_ino, info.st_ctime_ns]).encode()).hexdigest()


def update_bot(root, slug_: str, change) -> dict:
    """Read, change and write one Bot file under its own lock; `change` gets the current dict (or None)."""
    with _bot_lock(root, slug_) as path:
        current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        data = change(current)
        if data is not current or not path.is_file():
            if current and not data.get("delivery_instance"):
                data = dict(data, delivery_instance=current.get("delivery_instance") or legacy_instance(path.stat()))
            temp = path.with_name(f".{slug_}.json.tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            temp.replace(path)
        return data


def new_bot(pack: dict) -> dict:
    """A new Bot from its role pack: identity, runtime, job, empty memory, an empty conversation."""
    slug_ = slug(pack["role"])
    return {"id": "bot-" + slug_, "slug": slug_, "name": pack["name"], "title": pack["title"], "avatar": pack["icon"],
            "role": pack["role"], "pack": pack["version"], "status": "active",
            "runtime": {"harness": pack["harness"], "provider": "", "model": ""},
            "instructions": pack["body"], "memory": [], "skills": pack["skills"],
            "automations": [{"name": a["name"], "when": a["when"], "on": False} for a in pack.get("automations") or []],
            "session": {"session_id": "bot-" + slug_, "messages": [], "trace": []}, "host": {}}


def _from_card(raw: str, pack: dict | None, slug_: str) -> dict:
    """An a17/a18 card (bots/<slug>.md) as a Bot file: its header, its job, and its Notes as standing rules."""
    fields, body = parse_card(raw)
    head = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), slug_)
    name, _, title = head.partition(" · ")
    job, _, notes = body.split("\n", 1)[-1].partition("## Notes")
    rules = [line.strip()[2:].strip() for line in notes.splitlines() if line.strip().startswith("- ")]
    bot = new_bot(pack) if pack else {"id": "bot-" + slug_, "slug": slug_, "memory": [], "skills": [], "automations": [],
                                       "session": {"session_id": "bot-" + slug_, "messages": [], "trace": []}, "host": {}}
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {**bot, "name": name.strip(), "title": title.strip() or bot.get("title", ""), "instructions": job.strip(),
            "avatar": fields.get("icon", bot.get("avatar", "bot")), "role": fields.get("role", bot.get("role", "")),
            "status": fields.get("status", "active"), "skills": fields.get("skills", bot.get("skills", [])),
            "runtime": {"harness": fields.get("harness", bot.get("runtime", {}).get("harness", "codex")),
                        "provider": fields.get("provider", ""), "model": fields.get("model", "")},
            "memory": [{"kind": "rule", "text": rule, "at": stamp} for rule in rules]}


def session_card(root, session_id):
    """(runtime fields, what the Bot reads first, its revision) for a native session (#3726 D9.5)."""
    # A turn registered while settings are being saved must see the committed engine.
    slug_ = session_id.removeprefix("bot-")
    with _bot_lock(root, slug_, shared=True):
        bot = read_bot(root, slug_)
    if bot is None:
        raise RemError("Unknown Bot.")
    memory = "\n".join(f"- {m['text']}" for m in bot.get("memory", []))
    body = f"# {bot['name']}\n\n{bot.get('instructions', '')}" + (f"\n\n## What you remember\n{memory}" if memory else "")
    body += ("\n\n## Your memory\nTo remember something for later, run `co rem bots remember "
             f"{bot['slug']} \"...\"`; to drop it, `co rem bots forget {bot['slug']} N` (N from `co rem bots memory {bot['slug']}`).")
    body += ("\n\nFor a Task that needs email review, use connectonion.rem.task_records.ask with the Task id, "
             "your Bot path, the review question, from_=your session id and draft_id=the prepared REM draft id. "
             "Leave sending to the owner in the reader.")
    runtime_ = bot.get("runtime", {})
    check_device(runtime_.get("device"))
    fields = {key: value for key, value in runtime_.items() if value}
    return fields, body, hashlib.sha256(body.encode() + json.dumps(runtime_, sort_keys=True).encode()).hexdigest()


def check_device(device):
    from .policy_own import this_device
    if device and device != this_device():
        raise RemError("This device has no connected execution Host. Select this computer.")


def configure(root, bot, harness, provider, model, device=""):
    check_device(device)
    if harness not in ("codex", "claude-code", "antigravity") or not all(isinstance(v, str) for v in (model, provider)):
        raise RemError("Choose a runtime, provider and model.")
    if harness == "codex" and provider not in ("", "openai", "ollama", "lmstudio"):
        config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        if not config.is_file() or provider not in tomllib.loads(config.read_text(encoding="utf-8")).get("model_providers", {}):
            raise RemError("Unknown Codex provider.")
    if harness == "claude-code" and provider not in ("", "anthropic", "bedrock", "vertex", "foundry"):
        raise RemError("Unknown Claude Code provider.")
    if harness == "antigravity" and provider not in ("", "google"):
        raise RemError("Antigravity signs in with your Google account; leave Provider empty.")
    slug_ = str(bot).removeprefix("bots/")
    if read_bot(root, slug_) is None:
        raise RemError("Unknown Bot.")
    runtime_ = {"harness": harness, "provider": provider.strip(), "model": model.strip(), "device": device}
    return update_bot(root, slug_, lambda data: {**data, "runtime": runtime_})["runtime"]


def remember(root, slug_: str, text: str, kind: str = "rule") -> list:
    if kind not in ("rule", "preference", "fact", "log") or not isinstance(text, str) or not text.strip():
        raise RemError("Say what to remember.")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if read_bot(root, slug_) is None:
        raise RemError("Unknown Bot.")
    return update_bot(root, slug_, lambda data: {**data, "memory": [*data.get("memory", []),
                                                                     {"kind": kind, "text": text.strip(), "at": stamp}]})["memory"]


def forget(root, slug_: str, number: int) -> list:
    bot = read_bot(root, slug_)
    if bot is None or not isinstance(number, int) or not 1 <= number <= len(bot.get("memory", [])):
        raise RemError("No such memory.")
    return update_bot(root, slug_, lambda data: {**data, "memory": [m for i, m in enumerate(data["memory"], 1)
                                                                     if i != number]})["memory"]


def _legacy_replies(root, bot, receipt_id):
    from . import tasks
    folder = tasks.directory(root, receipt_id)
    for attempt in [folder, *(folder.parent / "history").glob(folder.name + "-*")]:
        relative = attempt.relative_to(root / ".state").as_posix()
        receipt = read_json(state_path(root, f"{relative}/receipt.json"), {})
        if receipt.get("bot") != bot or receipt.get("result") != "completed":
            continue
        for filename in ("result.md", "last.md"):
            report = state_path(root, f"{relative}/{filename}")
            if report.is_file() and (reply := report.read_text(encoding="utf-8").strip()):
                yield receipt["finished_at"], {"role": "assistant", "content": reply}
                break


def _legacy_messages(root, path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        if not line.endswith("\n"):
            break
        entry = json.loads(line)
        role = entry.get("role", entry.get("kind"))
        speaker = "user" if role in ("message", "owner", "user", "answer") else "assistant"
        rows.append((entry.get("at", ""), {"role": speaker, "content": entry["text"]}))
        if receipt_id := entry.get("receipt"):
            rows.extend(_legacy_replies(root, "bots/" + path.parent.name, receipt_id))
    rows.sort(key=lambda row: datetime.fromisoformat(row[0]).timestamp() if row[0] else 0)
    return [message for _, message in rows]


def seed(storage, session_id, owner, root=None):
    """Give a Bot's one session its owner, and fold an a17 chat log (`.state/bots/<slug>/messages.jsonl`) into it once."""
    from ..network.host.session.storage import Session, session_owner
    path = state_path(root, "bots/" + session_id[4:] + "/messages.jsonl") if root else None

    def claim(existing):
        record = existing or Session(session_id=session_id, status="done", prompt="",
                                     session={"session_id": session_id, "messages": [], "trace": []},
                                     metadata={"bot": True})
        if not session_owner(record):
            record = record.model_copy(update={"session": {**record.session,
                                                           "requester": {"address": owner, "level": "admin"}}})
        if path and path.is_file() and not record.metadata.get("a17_messages"):
            if session_owner(record) != owner:
                raise RemError("Cannot migrate messages into a session belonging to another owner.")
            record = record.model_copy(update={
                "session": {**record.session, "messages": _legacy_messages(root, path) + record.session.get("messages", [])},
                "metadata": {**record.metadata, "a17_messages": True}})
        return record

    record = storage.atomic_update(session_id, claim)
    if path and path.is_file() and record.metadata.get("a17_messages"):
        path.replace(path.with_suffix(".migrated"))
    return record


def host_binding(root):
    from .reader import _cached
    path = _cached(root, "bot-host.json", optional=True)
    return read_json(path, {}) if path else {}


ADDRESS = re.compile(r"0x[0-9a-f]{64}")


def host_owner(directory):
    """The first real admin address: an admins.txt on a real Mac also held test leftovers like `0xadmintest`."""
    path = Path(directory) / "admins.txt"
    if path.is_file():
        return next((line.strip().lower() for line in path.read_text().splitlines()
                     if ADDRESS.fullmatch(line.strip().lower())), None)
    return None


def session_view(record, running=False, *, root=None, session_id=None) -> dict:
    """What a Bot's page shows: its one session as a chat (#3726 D8, D9). The owner's and the Bot's own words in order,
    each run's steps beside the reply they led to; the system prompt and internal reminders stay out."""
    session = (record.session if record else None) or {}
    from .bot_files import visible

    def visible_message(m):
        note = m.get("rem_consultation")
        if isinstance(note, dict) and m["role"] == "user":
            return {"role": "assistant", "text": f"↪ {note.get('from')} · {note.get('text')}",
                    "from_bot": note.get("from"), "message_id": note.get("id")}
        item = {"role": m["role"], "text": m["content"]}
        if m["role"] == "user" and m.get("rem_client_message_id"):
            item["client_message_id"] = m["rem_client_message_id"]
        if files := visible(m):
            item["files"] = files
        if m.get("rem_receipt") and m["role"] == "assistant":
            item["consultation"] = m["rem_receipt"]
        return item

    messages = [visible_message(m) for m in session.get("messages", [])
                if m.get("role") in ("user", "assistant") and not m.get("internal")
                and isinstance(m.get("content"), str) and m["content"].strip()]
    from . import tasks
    from .work import decision_reference, display
    matched = set()
    for message in messages:
        if message["role"] == "user":
            if reference := decision_reference(message["text"]):
                # A pasted decision envelope is plain chat unless this session
                # actually received the recorded answer.
                if root is None or not session_id or reference in matched:
                    continue
                receipt = tasks.answer_receipt(root, reference)
                if (receipt.get("bot_session") != session_id
                        or receipt.get("prompt") != message["text"].partition("\nReply: ")[2]):
                    continue
                matched.add(reference)
                message["reply_to"] = reference
            message["text"] = display(message["text"])
    steps = {}
    for event in session.get("trace", []):
        if event.get("type") == "provider_invocation" and event.get("invocationId"):
            steps.setdefault(event["invocationId"], {}).update(
                {key: event[key] for key in ("status", "provider", "currentSummary", "elapsedMs") if key in event})
    view = {"messages": messages, "steps": list(steps.values()), "running": bool(running)}
    if not running and getattr(record, "status", None) in ("failed", "interrupted"):
        view["failed"] = True
        if record.status == "interrupted":
            view["interrupted"] = True
        elif (getattr(record, "metadata", None) or {}).get("bot_connection_failed") is True:
            view["connection_failed"] = True
    return view


def _migrate_card(root, slug_: str, pack: dict | None, storage=None) -> bool:
    """An a17/a18 card and its Host session become the Bot's one file; the card is kept beside it as `.md.migrated`."""
    card_path = Path(root) / "bots" / f"{slug_}.md"
    if not card_path.is_file() or bot_file(root, slug_).is_file():
        return False
    bot = _from_card(card_path.read_text(encoding="utf-8"), pack, slug_)
    old = storage.legacy_get("bot-" + slug_) if storage is not None and hasattr(storage, "legacy_get") else None
    if old is not None:
        bot["session"] = {**(old.session or {}), "session_id": "bot-" + slug_}
        bot["host"] = {key: value for key, value in old.model_dump(mode="json").items() if key not in ("session_id", "session")}
    update_bot(root, slug_, lambda _: bot)
    card_path.replace(card_path.with_suffix(".md.migrated"))
    return True


def provision(root: Path, roles=(), *, defaults: bool = True, storage=None, owner=None) -> dict:
    """Create the Bots that are missing: the default packs, plus any role asked for. Idempotent. An a17/a18 card is
    migrated into its Bot file instead of being created anew."""
    known = {pack["role"]: pack for pack in packs()}
    unknown = [role for role in roles if role not in known]
    if unknown:
        raise RemError(f"No role pack {unknown[0]!r}; choose from {', '.join(known)}")
    wanted = [role for role, pack in known.items() if defaults and pack["default"] or role in roles]
    created, kept = [], []
    for card_path in sorted((Path(root) / "bots").glob("*.md")):
        _migrate_card(root, card_path.stem, known.get(card_path.stem.replace("-", "_")), storage)
    for role in wanted:
        slug_ = slug(role)
        if bot_file(root, slug_).is_file():
            kept.append(f"bots/{slug_}")
        else:
            update_bot(root, slug_, lambda current, pack=known[role]: current or new_bot(pack))
            created.append(f"bots/{slug_}")
    if owner and storage is not None:
        for row in listing(root):
            seed(storage, "bot-" + row["slug"], owner, root)
    return {"created": created, "kept": kept}


def provision_now(root: Path, roles=(), *, defaults: bool = True, **host) -> dict:
    """`provision` for the owner's command and the reader's button, waiting its turn behind the night's writes."""
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return provision(root, roles, defaults=defaults, **host)


def first_pass(root: Path) -> dict | None:
    """The night's step: create the default Bots once, the first time a notebook has none (and migrate a17/a18 cards
    the first time it meets them). A Bot the owner deleted stays deleted; `co rem bots provision` brings one back."""
    marker = state_path(root, "bots.json")
    folder = Path(root) / "bots"
    if any(folder.glob("*.md")):
        return provision(root, defaults=False)
    if read_json(marker, {}).get("provisioned") or any(folder.glob("*.json")):
        return None
    result = provision(root)
    write_json(marker, {"provisioned": datetime.now(timezone.utc).isoformat(timespec="seconds"), **result})
    return result


def listing(root: Path) -> list[dict]:
    """Every Bot, from its file: its record (`bots/<slug>`), name and the fields code reads."""
    rows = []
    for path in sorted((Path(root) / "bots").glob("*.json")):
        bot = json.loads(path.read_text(encoding="utf-8"))
        rows.append({"record": f"bots/{bot['slug']}", "slug": bot["slug"], "name": bot["name"], "title": bot.get("title", ""),
                     "role": bot.get("role", ""), "status": bot.get("status", "active"), "icon": bot.get("avatar", "bot"),
                     **{k: bot[k] for k in ("shape", "expression", "color") if k in bot},
                     "skills": bot.get("skills", []), "automations": bot.get("automations", []),
                     "memory": bot.get("memory", []), "instructions": bot.get("instructions", ""),
                     **{key: value for key, value in bot.get("runtime", {}).items() if value}})
    order = lambda row: ROLE_ORDER.index(row["role"]) if row.get("role") in ROLE_ORDER else len(ROLE_ORDER)
    return sorted(rows, key=lambda row: (order(row), row["record"]))


def _state(task: dict, bot: str) -> str:
    """Where a task stands for its Bot, in Orca's order: needs you, in progress, planned, done."""
    from .task_records import CLOSED
    if task["status"] in CLOSED:
        return "done"
    if task.get("asking"):
        return "needs_you"
    acted = any(line.get("who", "").startswith(bot.removesuffix(".md")) for line in task.get("history", []))
    return "in_progress" if acted else "planned"


def bot_work(root: Path) -> dict:
    """{bots/<slug>: [{id, title, state, at}]} for every task handed to a Bot, newest first; done ones capped."""
    from .task_records import listing as tasks
    work = {}
    for task in tasks(root):
        bot = task.get("bot")
        if not bot:
            continue
        record = bot.removesuffix(".md")
        history = task.get("history", [])
        work.setdefault(record, []).append({"id": task["id"], "title": task["title"], "state": _state(task, record),
                                            "at": history[-1]["at"] if history else ""})
    for record, rows in work.items():
        rows.sort(key=lambda row: row["at"], reverse=True)
        done = [row for row in rows if row["state"] == "done"][DONE_SHOWN:]
        work[record] = [row for row in rows if row not in done]
    return work


def active(root):
    return [{**row, "record": row["record"].removesuffix(".md"), "name": row["name"].split(" · ")[0]}
            for row in listing(root) if row.get("status", "active") == "active"]


def runtime(root, bot):
    from .tasks import AGENTS
    card = next((row for row in active(root) if row["record"] == bot), None)
    if card is None:
        raise RemError("Choose an active Bot.")
    check_device(card.get("device"))
    harness = card.get("harness", "codex")
    if harness == "claude-code":
        harness = "claude"
    if harness not in AGENTS:
        raise RemError("This Bot's runtime is unavailable.")
    return harness


ROLE_WORDS = (
    ("code", r"(?<![a-z])(?:code|repo(?:sitory)?|pr|merge|ci|handoff|deploy(?:ment)?|bug|github|pull request)(?![a-z])|#\d+|源码|代码|合并|仓库"),
    ("correspondence", r"\b(reply|replies|respond|answer|confirm(?:ation)?|availability|available|email|meeting|schedule)\b|问|想知道|告知|回复|确认|约|邮件|会议"),
    ("research", r"\b(research|investigate|compare|comparison)\b|调研|调查|对比|比较"),
    ("product", r"\b(spec|specification|design)\b|产品决策|设计"),
)


def recommend(row, cards):
    if not cards:
        return None
    by_role = {card.get("role"): card["record"] for card in reversed(cards)}
    if preferred := by_role.get(row.get("role") or ""):
        return preferred
    signals = [str(row.get("outcome", {}).get("kind", "")), str(row.get("kind", ""))]
    if row.get("outcome", {}).get("kind") == "prepared" or row.get("reply", {}).get("state") == "queued":
        signals.append("reply")
    if row.get("repository") or row.get("repo"):
        signals.append("repo")
    signals.extend([row.get("headline", ""), row.get("text", ""), " ".join(row.get("tags", []))])
    role = next((role for signal in signals for role, words in ROLE_WORDS if re.search(words, signal, re.I)), "")
    return by_role.get(role) or by_role.get("context_manager") or cards[0]["record"]


def preview(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    # Keep the privacy label when the cut lands halfway through a marked line.
    from .store_build import PRIVATE
    line_start = text.rfind("\n", 0, limit) + 1
    label = PRIVATE.search(text[line_start:].partition("\n")[0])
    return text[:limit] + "…" + (" " + label[0] if label else "")


def owner_profile(root, bot, edit=None, *, routes=None):
    """Owner-only settings. Never expose the session, credentials or arbitrary Bot fields."""
    import hashlib
    if not isinstance(bot, str) or not bot.startswith("bots/") or not SLUG.fullmatch(bot[5:]):
        raise RemError("Invalid Bot")
    slug_ = bot[5:]

    def engine_lock():
        restricted = (routes or {}).get("bot_engine_restricted")
        if restricted is True or (callable(restricted) and restricted()):
            return "restricted"
        if routes and (registry := routes.get("bot_registry")) is not None:
            active = registry.get("bot-" + slug_)
            if active and active.status == "running":
                return "busy"
        return None

    def view(row):
        if not row:
            raise RemError("No such Bot")
        values = {k: row.get(k) for k in ("name", "role", "shape", "expression", "color", "instructions", "memory", "skills", "automations")}
        values["engine"] = row.get("runtime", {}).get("harness") or "codex"
        values["revision"] = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        if reason := engine_lock():
            values["engine_lock"] = reason
        return values

    if edit is None:
        return view(read_bot(root, slug_))
    if not isinstance(edit, str) or len(edit.encode()) > 48000:
        raise RemError("Invalid settings")
    changes = json.loads(edit)
    creating = isinstance(changes, dict) and changes.get("create") is True
    if creating:
        if not re.fullmatch(r"custom-[0-9a-f]{32}", slug_) or set(changes) - {"color"} != {
            "create", "name", "instructions", "shape", "expression"
        }:
            raise RemError("Invalid specialist")
    elif not isinstance(changes, dict) or set(changes) - {"name", "shape", "instructions", "revision", "remember", "expression", "color", "engine"}:
        raise RemError("Invalid fields")

    def apply(current):
        if creating:
            if current is not None:
                raise RemError("Bot already exists")
            current = new_bot({"role": slug_, "version": 1, "name": "", "title": "",
                               "icon": "bot", "body": "", "skills": [], "harness": "codex"})
        elif view(current)["revision"] != changes.get("revision"):
            raise RemError("stale")
        updated = dict(current)
        if "engine" in changes:
            engine = changes["engine"]
            if engine not in ("codex", "antigravity"):
                raise RemError("Choose Codex or Antigravity.")
            runtime = current.get("runtime", {})
            previous = runtime.get("harness") or "codex"
            if previous != engine:
                # A live Codex turn accepts steering via the same session ID.
                if reason := engine_lock():
                    raise RemError(reason)
                presets = dict(current.get("engine_presets", {}))
                presets[previous] = {k: runtime.get(k, "") for k in ("provider", "model")}
                preset = presets.get(engine, {})
                updated["engine_presets"] = presets
                updated["runtime"] = {**runtime, "harness": engine, "provider": preset.get("provider", ""),
                                      "model": preset.get("model", "")}
        if current.get("role") == "context_manager" and ("name" in changes or "shape" in changes or "expression" in changes or "color" in changes):
            raise RemError("Fixed identity")
        for key, limit in (("name", 24), ("instructions", 24000), ("remember", 500)):
            if key not in changes:
                continue
            value = changes[key]
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise RemError("Invalid field")
            if key == "remember":
                from datetime import datetime, timezone
                new = dict(kind="rule", text=value.strip(), at=datetime.now(timezone.utc).isoformat())
                updated["memory"] = [*current.get("memory", []), new]
            else:
                if key == "name" and len(value.splitlines()) != 1:
                    raise RemError("Invalid name")
                updated[key] = value.strip()
        if "color" in changes:
            if changes["color"] not in (
                "Black", "Brown", "Red", "Orange", "Amber", "Yellow",
                "Green", "Teal", "Blue", "Purple", "Pink", "Grey",
            ):
                raise RemError("Invalid onion color")
            updated["color"] = changes["color"]
        if "expression" in changes:
            mood = changes["expression"]
            if type(mood) is not int or not 0 <= mood < 16:
                raise RemError("Invalid expression")
            updated["expression"] = mood
        if "shape" in changes:
            shape = changes["shape"]
            if type(shape) is not int or not 1 <= shape <= 50:
                raise RemError("Invalid shape")
            updated["shape"] = shape
        return updated
    return view(update_bot(root, slug_, apply))
