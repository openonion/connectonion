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
    if task["status"] != "open" or not ask or ask["from"] != LOCAL or not ask["options"]:
        return None
    line = next(event["text"] for event in reversed(task["history"])
                if event["verb"] == "ask" and dict(event["keys"]).get("q") == ask["q"])
    return {"task": task["id"], "title": task["title"], "question": ask["text"],
            "options": ask["options"], "revision": hashlib.sha256(line.encode("utf-8")).hexdigest()}


def pending(root):
    def order(task):
        return next((source.removeprefix("today-order:") for source in task["source"]
                     if source.startswith("today-order:")), task["history"][0]["at"] if task["history"] else "")

    tasks = sorted(task_records.listing(root), key=order)
    return [card for task in tasks if (card := _card(task))]


def answer(root, task_id, revision, option):
    """Accept the exact displayed local question and finish it in one write."""
    with maintenance_lock(root):
        task = task_records.read(root, task_id)
        card = _card(task)
        if card is None or card["revision"] != revision:
            raise RemError("This question has changed or already been answered. Refresh Today.")
        if option not in card["options"]:
            raise RemError("Choose one of the options shown on this question.")
        latest = datetime.fromisoformat(task["history"][-1]["at"])
        at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
        at = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        task["history"].append(task_records._history_line(
            at, "owner", "answer", {"q": task["asking"]["q"], "value": option}))
        if not task_records._summary(task["history"])["asking"]:
            task["history"].append(task_records._history_line(at, "owner", "done", {}))
        task_records._save(root, task)
        updated = task_records.read(root, task_id)
    return {"task": task_id, "status": updated["status"], "question": _card(updated)}
