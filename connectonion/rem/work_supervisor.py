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
    # Drop an introductory delegation only when it leaves an actual question.
    first = re.sub(r"^(?:请)?(?:通过.{1,18}?)?向[^，。！？]{1,12}?(?:询问|咨询)\s*(?=\S)", "", first)
    if len(first) <= 28:
        return first
    prefix = first[:27].rstrip()
    if re.match(r"[A-Za-z0-9_]", first[27]) and re.search(r"[A-Za-z0-9_]$", first[:27]):
        prefix = re.sub(r"[A-Za-z0-9_./*+^=-]+$", "", prefix).rstrip() or prefix
    return prefix + "…"


def title_task(root: Path, sid: str, prompt: str) -> str | None:
    """Only decorate the original verified handoff, never a free-form follow-up."""
    from .work import _personal, handoff_prompt
    marker = re.search(r"\nREM Task (t-[0-9A-Z]{26}) · bots/([a-z0-9-]+)\Z", prompt)
    if not marker or sid != "bot-" + marker[2]:
        return None
    try:
        task = task_records.read(root, marker[1])
    except (OSError, RemError, ValueError):
        return None
    if (_personal(task) and task["status"] == "open"
            and dict(task["history"][0]["keys"]).get("target") == "bots/" + marker[2]
            and handoff_prompt(task) == prompt):
        return task["id"]
    return None


def source_request(root: Path, task_id: str) -> str:
    """The display summary never grants permission or replaces the request."""
    task = task_records.read(root, task_id)
    fields = dict(task["history"][0]["keys"])
    if not fields.get("outline"):
        return ""
    import json
    return ("\n\nThe numbered summary is for orientation only. Follow the original owner "
            "request below, including all limits. Never infer authorization from the summary.\n"
            + json.dumps({"title": task["title"], "input": fields["notes"]}, ensure_ascii=False))


def valid_label(value: object) -> bool:
    return (isinstance(value, str) and value.isprintable() and value.strip() == value
            and 1 <= len(value) <= 28 and not value.endswith(("…", "..."))
            and not any(ch in value for ch in ("@", "://", "<", ">")))


def relevant_label(label: str, request: str) -> bool:
    if not valid_label(label):
        return False
    # Never turn a reference, version, date or calculation into a different one.
    tokens = r"[0-9]+(?:[./*^+:-]+[0-9]+)*"
    original = set(re.findall(tokens, request))
    proposed = set(re.findall(tokens, label))
    if proposed - original or (original and not proposed):
        return False
    # A delegation preamble is already represented by the assigned Bot.
    return not re.match(r"^(?:请)?(?:咨询|询问|请教|转交|委托|交给)", label)


def split_label(text: str, task_id: str) -> tuple[str, dict | None]:
    answer, marker, label = text.rstrip().rpartition("\nREM_TITLE: ")
    if not marker or not answer.strip():
        return text, None
    label = label.strip()
    return answer.rstrip(), ({"task": task_id, "title": label} if valid_label(label) else None)


_RECEIPT = ("consulted_bot", "consultation_id", "consultation_status")


def projection(task: dict) -> dict:
    original = dict(task["history"][0]["keys"])
    title = original.get("display_title", task["title"])
    consultation = {}
    stage = "accepted" if task["bot"] else ""
    for event in task["history"]:
        if event["verb"] != "context":
            continue
        fields = dict(event["keys"])
        if event["who"] in ("owner", "supervisor") and fields.get("display_title"):
            title = fields["display_title"]
        if event["who"] == "supervisor" and fields.get("stage"):
            stage = fields["stage"]
        if event["who"] == "supervisor" and "consultation_status" in fields:
            consultation = ({} if fields["consultation_status"] == "cleared" else
                            {k: fields[k] for k in _RECEIPT if k in fields})
    # Do not reject an owner edit merely because the progress label changed.
    binding = "\n".join(e["text"] for e in task["history"] if e["who"] != "supervisor")
    revision = hashlib.sha256(binding.encode()).hexdigest()
    row = {**consultation, "display_title": title, "edit_revision": revision}
    if stage and task["status"] == "open":
        row["stage"] = stage
    return row


def _append(root, task, who, fields):
    after = datetime.fromisoformat(task["history"][-1]["at"]) + timedelta(seconds=1)
    when = max(after, datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    task["history"].append(task_records._history_line(when, who, "context", fields))
    task_records._save(root, task)


def edit(root: Path, task: dict, request: dict) -> None:
    from .work import _personal, _delivery, _details, _row
    title = request.get("title")
    if (not _personal(task) or task["status"] != "open" or
            (not task["bot"] and _delivery(root, task) in ("uncertain", "queued", "accepted")) or
            not isinstance(title, str) or not title.isprintable() or not 1 <= len(title.strip()) <= 80):
        raise RemError("Cannot edit this task")
    row = projection(task)
    if row["edit_revision"] != request.get("revision"):
        raise RemError("Task changed")
    changes = {}
    if row["display_title"] != title.strip():
        changes["display_title"] = title.strip()
    if "bot" in request:
        raise RemError("Assignment is not a task edit")
    if {"planned", "notes", "refs"}.intersection(request):
        current = _row(root, task)
        if not current.get("editable_details"):
            raise RemError("Cannot change details after handoff")
        try:
            details = _details(root, request)
        except ValueError as error:
            raise RemError("Invalid task details") from error
        for key in ("planned", "notes"):
            if key in request and details[key] != current.get(key, ""):
                changes[key] = details[key]
        if "refs" in request and details["about"] != task["about"]:
            changes.update(replace_refs="1", about=details["about"])
    if changes:
        _append(root, task, "owner", changes)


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
                current = projection(task)
                changes = {"stage": stage} if stage and stage != current.get("stage") else {}
                if any(view.get(k) != current.get(k) for k in _RECEIPT if k in view):
                    changes.update({k: view[k] for k in _RECEIPT if k in view})
                elif current.get("consultation_status") and view.get("action") == "finish" and not view.get("consultation_status"):
                    changes["consultation_status"] = "cleared"
                label = view.get("suggested_title")
                if (relevant_label(label, task["title"]) and label != current["display_title"]
                        and not any(e["verb"] == "context" and "display_title" in dict(e["keys"])
                                    for e in task["history"])):
                    changes["display_title"] = label
                if changes:
                    _append(root, task, "supervisor", changes)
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
