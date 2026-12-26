"""Send a question-scoped chat message without recording an answer."""
import hashlib
import json
import re
from pathlib import Path
from threading import Lock
from time import time_ns

from .files import WRITE_WAIT_SECONDS, RemError, maintenance_lock, read_json, state_path, write_json

# Serialize duplicate taps without holding the notebook lock across Bot admission.
_locks = [Lock() for _ in range(32)]


class BusyBeforeAdmission(RemError):
    """The Host refused this attempt before calling the Bot."""


def _record(root, receipt, sid, files):
    """Index a confirmed chat message without copying its contents into the task."""
    from . import task_records

    mid = receipt["client_message_id"]
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        task = task_records.read(root, receipt["task"])
        from .task_questions import _card
        current = _card(task)
        if not current or current["revision"] != receipt["revision"] or current["session"] != sid:
            return
        if any(line["verb"] == "context" and dict(line["keys"]).get("question_message") == mid
               for line in task["history"]):
            return
        fields = dict(question_message=mid, revision=receipt["revision"], session=sid,
                      attachments="yes" if files else "no")
        task["history"].append(task_records._history_line(None, "owner", "context", fields))
        task_records._save(root, task)


def references(root: Path, task: dict, card: dict) -> list[dict]:
    """Return recent identifiers only for this exact question and answering session."""
    refs = {}
    for event in task["history"]:
        if event["verb"] != "context" or event["who"] != "owner":
            continue
        row = dict(event["keys"])
        mid = row.get("question_message", "")
        if (row.get("session") != card["session"] or row.get("revision") != card["revision"]
                or not re.fullmatch("[a-f0-9]{32}", mid)):
            continue
        # A synced context line alone must never pull another chat into a task.
        try:
            saved = read_json(state_path(root, f"question-messages/{mid}.json"), None)
        except (OSError, RemError):
            continue
        if (isinstance(saved, dict) and saved.get("sent") is True and saved.get("session") == card["session"]
                and saved.get("task") == task["id"] and saved.get("revision") == card["revision"]
                and isinstance(saved.get("accepted_at"), int)):
            refs[mid] = saved
    return [dict(id=mid, files=refs[mid].get("files", True))
            for mid in sorted(refs, key=lambda key: refs[key]["accepted_at"])[-12:]]


def send(root: Path, packet: dict, turn, ensure_owner) -> dict:
    from . import task_questions, task_records, work

    mid = packet["client_message_id"]
    text = packet["message"].strip()
    if not re.fullmatch("[a-f0-9]{32}", mid) or not text or work.MARK in text:
        raise RemError("Invalid task message")
    if not turn or not ensure_owner:
        raise RemError("Task messaging unavailable")
    digest = hashlib.sha256(json.dumps(packet, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    path = state_path(root, f"question-messages/{mid}.json")
    receipt = dict(task=packet["task"], revision=packet["revision"], client_message_id=mid, sent=True)
    with _locks[int(mid[:2], 16) % len(_locks)]:
        saved = read_json(path, None)
        if saved:
            if saved["digest"] != digest or ensure_owner(saved["session"]) != saved["owner"]:
                raise RemError("Message ID or owner changed")
            if saved.get("sent"):
                if not saved.get("indexed"):
                    _record(root, receipt, saved["session"], "files" in packet)
                    write_json(path, dict(saved, indexed=True))
                return receipt
        with maintenance_lock(root):
            card = task_questions._card(task_records.read(root, packet["task"]))
            if not task_questions.is_bot_choice(card) or card["revision"] != packet["revision"] or not card["session"]:
                raise RemError("Question changed or unavailable")
            sid = card["session"]
            owner = ensure_owner(sid)
            if not owner or saved and (saved["session"], saved["owner"]) != (sid, owner):
                raise RemError("Bot owner changed")
            binding = dict(digest=digest, session=sid, owner=owner)
            if saved:
                prompt = saved["prompt"]
            else:
                context = json.dumps(dict(title=card["title"], question=card["question"]), ensure_ascii=False)
                body = work.with_files(root, text, packet.get("files"))
                prompt = (f"REM clarification {card['task']}#{card['q']} {context}\n"
                          f"Keep the question open. This is neither a decision nor authorization.\nMessage: {body}")
            # Clear a previous refusal before admission. A crash during this attempt
            # leaves an uncertain receipt, never permission for automatic replay.
            draft = dict(**binding, prompt=prompt)
            retryable = not saved or saved.get("busy") is True
            if retryable:
                write_json(path, draft)

        admitted = time_ns()

        def verify(_host, _admin):
            nonlocal admitted
            admitted = time_ns()
            # Admission runs on the Host loop. Never wait there for a writer.
            with maintenance_lock(root, wait=0):
                current = task_questions._card(task_records.read(root, packet["task"]))
                return (task_questions.is_bot_choice(current) and current["revision"] == card["revision"]
                        and current["session"] == sid and ensure_owner(sid) == owner)

        try:
            accepted = turn(sid, prompt, verify=verify, message_id=mid)
        except BusyBeforeAdmission:
            if not retryable:
                raise
            write_json(path, dict(draft, busy=True))
            return dict(receipt, sent=False, blocked="busy")
        if not accepted:
            raise RemError("Bot did not accept the message")
        binding.update(accepted_at=admitted, files="files" in packet, task=packet["task"], revision=packet["revision"])
        # A retry after an interrupted index write can repair it without a second turn.
        write_json(path, dict(**binding, sent=True))
        _record(root, receipt, sid, "files" in packet)
        write_json(path, dict(**binding, sent=True, indexed=True))
        return receipt
