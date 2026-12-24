"""Send a question-scoped chat message without recording an answer."""
import hashlib
import json
import re
from pathlib import Path
from threading import Lock

from .files import RemError, maintenance_lock, read_json, state_path, write_json

# Serialize duplicate taps without holding the notebook lock across Bot admission.
_locks = [Lock() for _ in range(32)]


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
                # Reuse the same attachment paths for a retry after an uncertain receipt.
                write_json(path, dict(**binding, prompt=prompt))

        def verify(_host, _admin):
            # Admission runs on the Host loop. Never wait there for a writer.
            with maintenance_lock(root, wait=0):
                current = task_questions._card(task_records.read(root, packet["task"]))
                return (task_questions.is_bot_choice(current) and current["revision"] == card["revision"]
                        and current["session"] == sid and ensure_owner(sid) == owner)

        if not turn(sid, prompt, verify=verify, message_id=mid):
            raise RemError("Bot did not accept the message")
        write_json(path, dict(**binding, sent=True))
        return receipt
