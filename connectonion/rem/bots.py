"""Bots: the owner's role instances, one card each at bots/<slug>.md (#3636, #3601, #3707).

A Bot is a long-lived session on one of the owner's devices; its card is the part that lives in the notebook. The
card is Markdown with a YAML header that code reads (role, pack version, status, skills, automations, and once bound
the device, model and session id) and a body the Bot reads as its standing context: what it does, and the owner's
notes.

A role pack (bot_packs/<role>.md, shipped with the package) is the template a card is made from. Five are created
on the first pass, as the owner asked (2026-12-01: "we create them, the user doesn't"); the other two wait to be
asked for. A card that exists is never rewritten here: a rename, a note or a retirement is the owner's.

The reader assembles each conversation from its Tasks, execution receipts and owner messages.
`co rem bots` and the night run call `provision`.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import yaml

from .files import WRITE_WAIT_SECONDS, Notebook, RemError, maintenance_lock, read_json, state_path, write_json

PACKS = Path(__file__).with_name("bot_packs")
FIELDS = ("role", "pack", "status", "icon", "skills", "automations", "device", "model", "harness", "id")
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


def provision(root: Path, roles=(), *, defaults: bool = True) -> dict:
    """Create the cards that are missing: the default packs, plus any role asked for. Idempotent."""
    known = {pack["role"]: pack for pack in packs()}
    unknown = [role for role in roles if role not in known]
    if unknown:
        raise RemError(f"No role pack {unknown[0]!r}; choose from {', '.join(known)}")
    wanted = [role for role, pack in known.items() if defaults and pack["default"] or role in roles]
    notebook, created, kept = Notebook(root), [], []
    for role in wanted:
        record = f"bots/{slug(role)}.md"
        (kept if notebook.path(record).exists() else created).append(record)
        if record in created:
            notebook.write(record, card(known[role]))
    return {"created": created, "kept": kept}


def provision_now(root: Path, roles=(), *, defaults: bool = True) -> dict:
    """`provision` for the owner's command and the reader's button, waiting its turn behind the night's writes."""
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return provision(root, roles, defaults=defaults)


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


def send_message(root, bot, text):
    from . import tasks
    agent = runtime(root, bot)
    if not isinstance(text, str) or not text.strip():
        raise RemError("Write a message first.")
    text = text.strip()
    key = "message:" + uuid4().hex
    work = {"key": key, "keys": [key], "title": text.splitlines()[0], "text": text, "task": {"prompt": text}}
    receipt = tasks.reserve(root, work, agent=agent, bot=bot)
    started = tasks.start_handoff(root, receipt)
    path = state_path(root, bot + "/messages.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"kind": "message", "at": receipt["queued_at"], "text": text,
                              "receipt": receipt["id"]}, ensure_ascii=False) + "\n")
    return started


def _log(path):
    if path.is_file():
        with path.open(encoding="utf-8") as lines:
            for line in lines:
                if line.endswith("\n"):
                    yield json.loads(line)


def _task_messages(task):
    bot = ""
    questions = {}
    for event in task["history"]:
        fields = dict(event["keys"])
        kind = event["verb"]
        if kind == "hand":
            bot = fields.get("bot", bot).removesuffix(".md")
        if kind == "hand" and fields.get("key", "").startswith("message:"):
            continue
        if not bot or kind not in ("hand", "ask", "answer", "done"):
            continue
        if kind == "ask":
            questions[fields["q"]] = bot
        target = questions.get(fields.get("q"), bot)
        text = (fields.get("headline") or task["title"]) if kind == "hand" else fields.get("text") or fields.get("value", "")
        yield target, {"kind": kind, "at": event["at"], "task": task["id"], "text": text,
                       "q": fields.get("q"), "receipt": fields.get("receipt"), "key": fields.get("key")}


def preview(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    # Keep the privacy label when the cut lands halfway through a marked line.
    from .store_build import PRIVATE
    line_start = text.rfind("\n", 0, limit) + 1
    label = PRIVATE.search(text[line_start:].partition("\n")[0])
    return text[:limit] + "…" + (" " + label[0] if label else "")


def _receipt_messages(path, receipt, reports):
    from . import tasks
    if receipt.get("started_at"):
        yield {"kind": "started", "text": "", "at": receipt["started_at"], "receipt": receipt["id"]}
    for step in _log(path.with_name("events.jsonl")):
        if step.get("summary"):
            yield {"kind": "step", "at": step["at"], "text": step["summary"], "receipt": receipt["id"]}
    if receipt.get("finished_at"):
        result = receipt["result"]
        message = {"kind": result, "text": "", "at": receipt["finished_at"], "receipt": receipt["id"]}
        if result in tasks.FAILED and receipt.get("answer_q") and path.parent.parent.name != "history":
            message.update(retry=True, text=receipt.get("reason", ""), task=receipt["decision_task"])
        if result == "completed":
            report = tasks._report(receipt, first_line=not reports)
            title = re.sub(r"^#+\s*", "", report.splitlines()[0]) if report else receipt["text"]
            message["text"] = preview(title, 240)
            if reports:
                message["report"] = report
        yield message


def conversations(root, *, only=None, reports=False):
    from . import task_records
    chats = {}
    for task in task_records.listing(root):
        for bot, message in _task_messages(task):
            if only is None or only == bot:
                chats.setdefault(bot, []).append(message)
    for path in state_path(root, "bots").glob("*/messages.jsonl"):
        bot = "bots/" + path.parent.name
        if only is None or only == bot:
            chats.setdefault(bot, []).extend(_log(state_path(root, bot + "/messages.jsonl")))
    folder = state_path(root, "tasks")
    for pattern in ("do-*/receipt.json", "history/do-*/receipt.json"):
        for path in folder.glob(pattern):
            receipt = read_json(path, {})
            bot = receipt.get("bot")
            if bot and (only is None or only == bot):
                chats.setdefault(bot, []).extend(_receipt_messages(path, receipt, reports))
    for messages in chats.values():
        messages.sort(key=lambda m: datetime.fromisoformat(m["at"].replace("Z", "+00:00")))
    return chats
