"""Bots: the owner's role instances, one card each at bots/<slug>.md (#3636, #3601, #3707).

A Bot is a long-lived session on one of the owner's devices; its card is the part that lives in the notebook. The
card is Markdown with a YAML header that code reads (role, pack version, status, skills, automations, and once bound
the device, model and session id) and a body the Bot reads as its standing context: what it does, and the owner's
notes.

A role pack (bot_packs/<role>.md, shipped with the package) is the template a card is made from. Five are created
on the first pass, as the owner asked (2026-12-01: "we create them, the user doesn't"); the other two wait to be
asked for. A card that exists is never rewritten here: a rename, a note or a retirement is the owner's.

OO Chat opens the ordinary Host session for each card.
`co rem bots` and the night run call `provision`.
"""

import hashlib
import json
import os
import re
import tomllib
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


def card(pack: dict) -> str:
    """A new Bot's card from its pack: the header code reads, then what the Bot reads as its standing context."""
    automations = [{"name": a["name"], "when": a["when"], "on": False} for a in pack.get("automations") or []]
    header = {"role": pack["role"], "pack": pack["version"], "status": "active", "icon": pack["icon"],
              "harness": pack["harness"], "skills": pack["skills"], "automations": automations}
    front = yaml.safe_dump(header, allow_unicode=True, sort_keys=False, default_flow_style=None, width=10_000)
    notes = "## Notes\n\nThe owner's corrections and standing rules for this Bot. It reads them before every task.\n"
    return f"---\n{front}---\n# {pack['name']} · {pack['title']}\n\n{pack['body']}\n\n{notes}"


def session_card(root, session_id):
    slug = session_id.removeprefix("bot-")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise RemError("Invalid Bot session.")
    raw = Notebook(root).read(f"bots/{slug}.md")
    fields, body = parse_card(raw)
    return fields, body, hashlib.sha256(raw.encode()).hexdigest()


def configure(root, bot, harness, provider, model):
    if harness not in ("codex", "claude-code") or not all(isinstance(v, str) for v in (model, provider)):
        raise RemError("Choose a runtime, provider and model.")
    if harness == "codex" and provider not in ("", "openai", "ollama", "lmstudio"):
        config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        if not config.is_file() or provider not in tomllib.loads(config.read_text()).get("model_providers", {}):
            raise RemError("Unknown Codex provider.")
    if harness == "claude-code" and provider not in ("", "anthropic", "bedrock", "vertex", "foundry"):
        raise RemError("Unknown Claude Code provider.")
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        if bot not in [row["record"].removesuffix(".md") for row in listing(root)]:
            raise RemError("Unknown Bot.")
        book = Notebook(root)
        raw = book.read(bot + ".md")
        header, sep, body = raw.removeprefix("---\n").partition("\n---\n")
        fields = yaml.safe_load(header) if raw.startswith("---\n") and sep else None
        if not isinstance(fields, dict):
            fields, body = {}, raw
        fields.update(harness=harness, provider=provider.strip(), model=model.strip())
        book.write(bot + ".md", "---\n" + yaml.safe_dump(fields, allow_unicode=True, sort_keys=False) + "---\n" + body)
    return fields


def _legacy_replies(root, bot, receipt_id):
    from . import tasks
    folder = tasks.directory(root, receipt_id)
    for attempt in [folder, *(folder.parent / "history").glob(folder.name + "-*")]:
        relative = attempt.relative_to(root / ".state")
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
    from ..network.host.session.storage import Session, session_owner
    session = {"session_id": session_id, "requester": {"address": owner, "level": "admin"},
               "messages": [], "trace": []}
    path = state_path(root, "bots/" + session_id[4:] + "/messages.jsonl") if root else None

    def migrate(existing):
        record = existing or Session(session_id=session_id, status="done", prompt="", session=session,
                                     metadata={"bot": True, "title": session_id})
        if path and path.is_file() and session_owner(record) != owner:
            raise RemError("Cannot migrate messages into a session belonging to another owner.")
        if path and path.is_file() and not record.metadata.get("a17_messages"):
            return record.model_copy(update={
                "session": {**record.session, "messages": _legacy_messages(root, path) + record.session.get("messages", [])},
                "metadata": {**record.metadata, "a17_messages": True}})
        return record

    record = storage.atomic_update(session_id, migrate)
    if path and path.is_file() and record.metadata.get("a17_messages"):
        # The session commit survives a crash before rename. Serialize concurrent seeders, too.
        def archive(committed):
            if path.is_file():
                path.replace(path.with_suffix(".migrated"))
            return committed
        storage.atomic_update(session_id, archive)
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


def session_view(record, running=False) -> dict:
    """What a Bot's page shows: its session as a chat (#3726 D8). The owner's and the Bot's own words in order,
    each run's steps beside the reply they led to; the system prompt and internal reminders stay out."""
    session = (record.session if record else None) or {}
    messages = [{"role": m["role"], "text": m["content"]} for m in session.get("messages", [])
                if m.get("role") in ("user", "assistant") and not m.get("internal")
                and isinstance(m.get("content"), str) and m["content"].strip()]
    steps = {}
    for event in session.get("trace", []):
        if event.get("type") == "provider_invocation" and event.get("invocationId"):
            steps.setdefault(event["invocationId"], {}).update(
                {key: event[key] for key in ("status", "provider", "currentSummary", "elapsedMs") if key in event})
    return {"messages": messages, "steps": list(steps.values()), "running": bool(running),
            "title": (record.metadata or {}).get("title", "") if record else ""}


def provision(root: Path, roles=(), *, defaults: bool = True, storage=None, owner=None) -> dict:
    """Create the cards that are missing: the default packs, plus any role asked for. Idempotent."""
    known = {pack["role"]: pack for pack in packs()}
    unknown = [role for role in roles if role not in known]
    if unknown:
        raise RemError(f"No role pack {unknown[0]!r}; choose from {', '.join(known)}")
    wanted = [role for role, pack in known.items() if defaults and pack["default"] or role in roles]
    notebook, created, kept = Notebook(root), [], []
    if storage is None:
        from ..network.host.session.storage import SessionStorage
        binding = host_binding(root)
        directory = Path(binding.get("directory", root.parent))
        owner = owner or host_owner(binding.get("trust_directory", root.parent))
        if owner:
            storage = SessionStorage(directory / "session_results.jsonl")
    for role in wanted:
        record = f"bots/{slug(role)}.md"
        (kept if notebook.path(record).exists() else created).append(record)
        if record in created:
            notebook.write(record, card(known[role]))
        if owner and storage is not None:
            seed(storage, "bot-" + slug(role), owner, root)
    return {"created": created, "kept": kept}


def provision_now(root: Path, roles=(), *, defaults: bool = True, **host) -> dict:
    """`provision` for the owner's command and the reader's button, waiting its turn behind the night's writes."""
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return provision(root, roles, defaults=defaults, **host)


def first_pass(root: Path) -> dict | None:
    """The night's step: create the default Bots once, the first time a notebook has none. Never again after that,
    so a Bot the owner deleted stays deleted; `co rem bots provision` still brings one back on request."""
    marker = state_path(root, "bots.json")
    if read_json(marker, {}).get("provisioned") or Notebook(root).list("bots"):
        return None
    result = provision(root)
    write_json(marker, {"provisioned": datetime.now(timezone.utc).isoformat(timespec="seconds"), **result})
    return result


def listing(root: Path) -> list[dict]:
    """Every Bot card: its record, name line, and header fields."""
    notebook = Notebook(root)
    rows = []
    for record in notebook.list("bots"):
        fields, body = parse_card(notebook.read(record))
        name = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), Path(record).stem)
        rows.append({"record": record, "name": name, **fields})
    order = lambda row: ROLE_ORDER.index(row["role"]) if row.get("role") in ROLE_ORDER else len(ROLE_ORDER)
    return sorted(rows, key=lambda row: (order(row), row["record"]))


def _state(task: dict, bot: str) -> str:
    """Where a task stands for its Bot, in Orca's order: needs you, in progress, planned, done."""
    if task["status"] != "open":
        return "done"
    if task.get("asking"):
        return "needs_you"
    acted = any(line.get("who", "").startswith(bot.removesuffix(".md")) for line in task.get("history", []))
    return "in_progress" if acted else "planned"


def bot_work(root: Path) -> dict:
    """{bots/<slug>.md: [{id, title, state, at}]} for every task handed to a Bot, newest first; done ones capped."""
    from .task_records import listing as tasks
    work = {}
    for task in tasks(root):
        bot = task.get("bot")
        if not bot:
            continue
        record = bot if bot.endswith(".md") else bot + ".md"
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
