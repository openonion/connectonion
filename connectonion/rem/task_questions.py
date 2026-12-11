"""Owner-only questions whose answer stays in the notebook's Task history."""

from datetime import datetime, timedelta, timezone
import hashlib
import json

from . import task_records
from .files import RemError, maintenance_lock

LOCAL = "local:today"


def new_task(title, question, options, *, who, source, about=(), at=None):
    """Build one local decision Task so its create and ask can commit together."""
    at = at or task_records._at()
    return {"id": task_records._new_id(), "context": [], "history": [
        task_records._history_line(at, who, "create", {"title": title, "source": source, "about": about}),
        task_records._history_line(at, who, "ask", {"q": "q1", "from": LOCAL, "text": question,
                                                    "options": json.dumps(list(options), ensure_ascii=False)}),
    ]}


def _card(task):
    ask = task["asking"]
    if task["status"] != "open" or not ask:
        return None
    event = next(event for event in reversed(task["history"])
                if event["verb"] == "ask" and dict(event["keys"]).get("q") == ask["q"])
    bot = event["who"].removesuffix(".md")
    if not bot.startswith("bots/") and (ask["from"] != LOCAL or not ask["options"]):
        return None
    line = event["text"]
    return {"bot": bot if bot.startswith("bots/") else None, "q": ask["q"], "task": task["id"],
            "title": task["title"], "question": ask["text"], "options": ask["options"],
            "revision": hashlib.sha256(line.encode("utf-8")).hexdigest()}


def pending(root):
    return [card for task in task_records.listing(root) if (card := _card(task))]


def answer(root, task_id, revision, option):
    """Save one answer. A Bot keeps its Task while it continues working."""
    with maintenance_lock(root):
        task = task_records.read(root, task_id)
        card = _card(task)
        if card is None or card["revision"] != revision:
            raise RemError("This question has changed or already been answered. Refresh Today.")
        if not option.strip() or card["options"] and option not in card["options"]:
            raise RemError("Choose one of the options shown on this question.")
        latest = datetime.fromisoformat(task["history"][-1]["at"])
        at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
        at = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        task["history"].append(task_records._history_line(
            at, "owner", "answer", {"q": task["asking"]["q"], "value": option}))
        if not card["bot"] and not task_records._summary(task["history"])["asking"]:
            task["history"].append(task_records._history_line(at, "owner", "done", {}))
        task_records._save(root, task)
        updated = task_records.read(root, task_id)
    if card["bot"]:
        _continue_answer(root, updated, card, option)
    return {"task": task_id, "bot": card["bot"], "at": at, "status": updated["status"], "question": _card(updated)}


def _continue_answer(root, task, card, option):
    """Resume only the receipt that owned this question when it was asked."""
    from . import tasks
    from .files import read_json, state_path
    receipt_id = None
    for event in task["history"]:
        fields = dict(event["keys"])
        if event["verb"] == "hand":
            receipt_id = fields.get("receipt") if fields.get("bot", "").removesuffix(".md") == card["bot"] else None
            attempt = int(fields.get("attempt", 0))
        if event["verb"] == "ask" and fields.get("q") == card["q"]:
            origin = fields.get("from", "")
            break
    if receipt_id:
        folder = tasks.directory(root, receipt_id)
        paths = [folder / "receipt.json", *(folder.parent / "history").glob(folder.name + "-*/receipt.json")]
    elif origin:
        paths = state_path(root, "tasks").glob("do-*/receipt.json")
    else:
        return
    for path in paths:
        saved = read_json(path, {})
        session = saved.get("session_id")
        if not session or saved.get("bot") != card["bot"] or not saved.get("cwd"):
            continue
        if origin in (session, f"session:{session}") or origin.endswith("/" + session):
            break
        if receipt_id and origin in ("", LOCAL, card["bot"]) and saved.get("attempt", 0) == attempt:
            break
    else:
        return
    key = f"answer:{task['id']}#{card['q']}"
    prompt = f"{card['question']}\n{option}"
    work = {"key": key, "keys": [key], "text": option, "title": task["title"], "task": {"prompt": prompt},
            "continuation": {"decision_task": task["id"], "resume_session": saved["session_id"], "resume_cwd": saved["cwd"]}}
    run = tasks.reserve(root, work, agent=saved["agent"], bot=card["bot"])
    tasks.start(root, run["id"])
