"""Project verified Bot turns onto the same task without executing a second turn."""
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import task_records, work_review
from .files import RemError, maintenance_lock


def intake(title: str) -> str:
    """Keep the exact request in the creation event and the session prompt."""
    if len(title) <= 28:
        return title
    first = re.split(r"[。！？；]|[.!?;]\s", title, maxsplit=1)[0]
    first = re.sub(r"^(?:麻烦你|请你|请)?帮我\s*", "", first).strip() or title
    return first if len(first) <= 28 else first[:27].rstrip() + "…"


def projection(task: dict) -> dict:
    original = dict(task["history"][0]["keys"])
    title = original.get("display_title", task["title"])
    stage = "accepted" if task["bot"] else ""
    for event in task["history"]:
        if event["verb"] != "context":
            continue
        fields = dict(event["keys"])
        if event["who"] == "owner" and fields.get("display_title"):
            title = fields["display_title"]
        if event["who"] == "supervisor" and fields.get("stage"):
            stage = fields["stage"]
    # Do not reject an owner edit merely because the progress label changed.
    binding = "\n".join(e["text"] for e in task["history"] if e["who"] != "supervisor")
    revision = hashlib.sha256(binding.encode()).hexdigest()
    row = {"display_title": title, "edit_revision": revision}
    if stage and task["status"] == "open":
        row["stage"] = stage
    return row


def _append(root, task, who, fields):
    after = datetime.fromisoformat(task["history"][-1]["at"]) + timedelta(seconds=1)
    when = max(after, datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    task["history"].append(task_records._history_line(when, who, "context", fields))
    task_records._save(root, task)


def edit(root: Path, task: dict, request: dict) -> None:
    from .work import _personal, _delivery
    title = request.get("title")
    if (not _personal(task) or task["status"] != "open" or
            (not task["bot"] and _delivery(root, task) in ("uncertain", "queued", "accepted")) or
            not isinstance(title, str) or not title.isprintable() or not 1 <= len(title.strip()) <= 80):
        raise RemError("Cannot edit this task")
    row = projection(task)
    if row["edit_revision"] != request.get("revision"):
        raise RemError("Task changed")
    if row["display_title"] != title.strip():
        _append(root, task, "owner", {"display_title": title.strip()})


def reconcile(root: Path, storage, registry, host: str, sid: str = "") -> bool:
    """A completion callback and a recovery tick can race. Recheck under lock."""
    from .work import PREFIX, _personal
    if storage is None or registry is None:
        return False
    changed = False
    for candidate in task_records.listing(root, source_prefix=PREFIX):
        bot = candidate["bot"]
        if not bot or (sid and sid != "bot-" + bot[5:]) or candidate["status"] != "open":
            continue
        try:
            with maintenance_lock(root):
                task = task_records.read(root, candidate["id"])
                if not _personal(task) or task["bot"] != bot or task["status"] != "open":
                    continue
                view = work_review.inspect(root, task, storage, registry, host, progress=True)
                stage = "review" if view.get("action") == "finish" else {
                    "decision": "decision", "busy": "working", "interrupted": "interrupted"}.get(view.get("blocked"))
                if stage and stage != projection(task).get("stage"):
                    _append(root, task, "supervisor", {"stage": stage})
                    changed = True
        except (RemError, OSError, ValueError):
            logging.getLogger(__name__).debug("Task reconciliation deferred")
    return changed


def after_turn(routes: dict, sid: str = "") -> None:
    if not routes.get("rem_root") or (sid and not sid.startswith("bot-")):
        return
    try:
        if reconcile(routes["rem_root"], routes.get("bot_storage"), routes.get("bot_registry"),
                     routes.get("initial_delivery_host", ""), sid):
            from .reader import owner_changed
            owner_changed(routes["rem_root"], builds=("live",))
    except Exception:
        logging.getLogger(__name__).exception("Deferred task reconciliation")
