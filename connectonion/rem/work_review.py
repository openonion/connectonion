"""Explicit owner review of a personal handoff. Never submit a Bot turn here."""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from . import approvals, bots, task_questions
from .files import RemError, read_json, state_path


def _blocked(reason):
    return {"blocked": reason}


def _pending(root, task, bot, sid):
    if task["asking"] or task.get("draft"):
        return True
    if any(card["session"] == sid or card["bot"] == bot for card in task_questions.pending(root)):
        return True
    identifiers = {task["id"], bot, sid, *task["source"]}
    for item in approvals.pending(root):
        if any(item.get(field) in identifiers for field in
               ("task", "task_id", "bot", "session", "session_id", "key", "id")):
            return True
        if identifiers.intersection(item.get("keys", [])):
            return True
    return False


def _latest_belongs_to(task, messages):
    """Session status belongs only to the last explicitly bound user turn."""
    from .work import decision_reference, followup_reference, handoff_prompt

    inputs = [m["content"] for m in messages if m["role"] == "user"]
    prompt = handoff_prompt(task)
    if inputs.count(prompt) != 1:
        return False
    latest = inputs[-1]
    return (latest == prompt or followup_reference(latest) == (task["id"], task["bot"])
            or (decision_reference(latest) or "").startswith(task["id"] + "#"))


def _consultation(storage, sid, record, receipt):
    from ..network.host.session.storage import session_owner

    if not isinstance(receipt, dict):
        return {"consultation_status": "unverified"}
    target, key, status = (receipt.get(field) for field in ("to", "id", "status"))
    if (not isinstance(target, str) or not bots.SLUG.fullmatch(target) or len(target) > 128
            or "bot-" + target == sid or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key)):
        return {"consultation_status": "unverified"}
    fields = {"consulted_bot": "bots/" + target, "consultation_id": key}
    if status in ("answered", "accepted", "unknown"):
        other = storage.get("bot-" + target)
        owner = session_owner(record)
        turns = (other.session.get("messages", []) if owner and session_owner(other) == owner else [])
        pending = False
        for turn in turns:
            if turn.get("role") == "user":
                note = turn.get("rem_consultation")
                pending = isinstance(note, dict) and note.get("id") == key and note.get("from") == sid
            elif (pending and turn.get("role") == "assistant" and not turn.get("internal")
                  and not turn.get("tool_calls") and isinstance(turn.get("content"), str)
                  and turn["content"].strip()):
                if status != "answered":
                    return dict(fields, consultation_status="late", specialist_reply=turn["content"][:4000])
                return dict(fields, consultation_status="answered", specialist_reply=turn["content"][:4000])
    if status not in ("accepted", "unknown", "failed", "busy", "unavailable", "invalid", "limit"):
        status = "unverified"
    return dict(fields, consultation_status=status)


def inspect(root, task, storage, registry, host, *, progress=False):
    """Read under the same notebook lock as the eventual owner transition."""
    from .work import _personal, handoff_prompt, display, decision_reference, followup_reference

    bot = task["bot"]
    fields = dict(task["history"][0]["keys"])
    if not bot or not _personal(task) or fields.get("target") != bot:
        return _blocked("decision")
    sid = "bot-" + bot[5:]
    receipt = next((dict(e["keys"]) for e in reversed(task["history"]) if e["verb"] == "hand"), {})
    if (receipt.get("bot") != bot or not receipt.get("instance") or receipt.get("host", "") != host
            or storage is None or registry is None):
        return _blocked("unverified")
    current = bots.read_bot(root, bot[5:])
    if (not current or current.get("status", "active") != "active"
            or current.get("delivery_instance") != receipt["instance"]):
        return _blocked("unverified")
    if _pending(root, task, bot, sid):
        # A session-wide safety hold still blocks completion. Only a matching
        # task or request may change the corresponding task's progress label.
        if progress and not (task["asking"] or task.get("draft") or any(
                task["id"] in (item.get("task"), item.get("task_id"))
                for item in approvals.pending(root))):
            return _blocked("unverified")
        return _blocked("decision")
    # A decision may already be answered while its continuation is still
    # queued for delivery to a busy Bot.
    for path in state_path(root, "tasks").glob("do-*/receipt.json"):
        run = read_json(path, {})
        if (run.get("bot_session") == sid or run.get("decision_task") == task["id"]) and (
                run.get("result") in ("queued", "starting", "running")):
            if progress and run.get("decision_task") != task["id"]:
                return _blocked("unverified")
            return _blocked("busy")
    record = storage.get(sid)
    if not record:
        return _blocked("unverified")
    messages = [m for m in (record.session or {}).get("messages", [])
                if not m.get("internal") and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str) and m["content"].strip()]
    if record.status != "done":
        if not _latest_belongs_to(task, messages):
            return _blocked("unverified")
        if record.status in ("failed", "interrupted"):
            return _blocked("interrupted")
        return _blocked("busy" if record.status == "running" else "unverified")
    prompt = handoff_prompt(task)
    starts = [i for i, m in enumerate(messages) if m["role"] == "user" and m["content"] == prompt]
    if len(starts) != 1 or messages[-1]["role"] != "assistant":
        return _blocked("unverified")
    # Only an explicitly bound exchange belongs to this task. A later free-form
    # chat with the same Bot could concern an entirely different assignment.
    consultation = {}
    answer = suggestion = None
    conversation = []
    bound = True
    for message in messages[starts[0]+1:]:
        if message.get("tool_calls"):
            continue
        text = message["content"]
        if message["role"] == "user":
            if not answer:
                return _blocked("unverified")
            reference = decision_reference(text)
            bound = (followup_reference(text) == (task["id"], bot)
                     or bool(reference and reference.startswith(task["id"] + "#")))
            if bound:
                conversation.append({"role": "user", "text": display(text)[:1200]})
        elif bound:
            consultation = (_consultation(storage, sid, record, message["rem_receipt"])
                            if "rem_receipt" in message else {})
            if conversation:
                conversation.append({"role": "assistant", "text": text[:1200]})
            else:
                answer = text
                candidate = message.get("rem_task_label")
                if progress and isinstance(candidate, dict) and candidate.get("task") == task["id"]:
                    suggestion = candidate.get("title")
    if conversation and conversation[-1]["role"] == "user":
        return _blocked("unverified")
    if not answer:
        return _blocked("unverified")
    active = registry.get(sid)
    if active is not None:
        if progress and not _latest_belongs_to(task, messages) and (
                active.status != "connected" or getattr(getattr(active, "io", None), "approval", None)):
            return _blocked("unverified")
        if getattr(getattr(active, "io", None), "approval", None):
            return _blocked("decision")
        if active.status != "connected":
            return _blocked("busy")
    # Display-only progress and title edits must not invalidate a pending
    # follow-up receipt, or it could be delivered twice.
    history = [event["text"] for event in task["history"]
               if not (event["verb"] == "context" and
                       (event["who"] == "supervisor" or "display_title" in dict(event["keys"])))]
    identity = [task["id"], receipt["instance"], history,
                [(m["role"], m["content"]) for m in messages]]
    revision = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    if read_json(state_path(root, "task-followups/" + task["id"] + ".json"), {}).get("revision") == revision:
        return _blocked("busy")
    if task["status"] == "open" and consultation and consultation["consultation_status"] not in ("answered", "late"):
        pending = consultation["consultation_status"] in ("accepted", "unknown")
        return {"blocked": "busy" if pending else "interrupted", **consultation,
                "revision": revision, "response": answer[:4000], "conversation": conversation[-6:],
                "can_reply": not pending}
    return {"action": "reopen" if task["status"] == "done" else "finish",
            **consultation,
            **({"suggested_title": suggestion} if suggestion else {}),
            "revision": revision, "response": answer[:4000], "conversation": conversation[-6:],
            "truncated": len(answer) > 4000 or len(conversation) > 6 or
                         any(len(m["text"]) == 1200 for m in conversation[-6:])}


def transition(root, task, request, storage, registry, host):
    from . import task_records

    revision = request.get("revision")
    if not isinstance(revision, str) or not revision:
        raise RemError("Review the handoff first")
    action = request["action"]
    last = task["history"][-1]
    verb = "done" if action == "finish" else "reopen"
    if last["verb"] == verb and last["who"] == "owner" and dict(last["keys"]).get("review") == revision:
        return False
    check = inspect(root, task, storage, registry, host)
    if check.get("action") != action or check.get("revision") != revision:
        raise RemError("This handoff changed. Review it again.")
    when = max(datetime.now(timezone.utc), datetime.fromisoformat(last["at"]) + timedelta(seconds=1))
    task["history"].append(task_records._history_line(
        when.strftime("%Y-%m-%dT%H:%M:%SZ"), "owner", verb, {"review": revision}))
    return True


def followup(root, request, send, storage, registry, host, requester):
    """Bind the message to a live reviewed handoff, including at receiver admission."""
    from . import task_records
    from .files import maintenance_lock, write_json
    from .work import InitialSender

    text = request.get("text")
    revision = request.get("revision")
    if (not isinstance(send, InitialSender) or not isinstance(text, str) or not text.strip()
            or len(text.encode()) > 12000 or not isinstance(request.get("task"), str)):
        raise RemError("Expected a task reply")

    def valid(task):
        view = inspect(root, task, storage, registry, host)
        return (view.get("action") == "finish" or view.get("can_reply")) and view.get("revision") == revision

    with maintenance_lock(root, wait=3.0):
        task = task_records.read(root, request["task"])
        if not valid(task):
            raise RemError("Refresh this task before sending")
    bot = task["bot"]
    claim = state_path(root, "task-followups/" + task["id"] + ".json")
    claimed = False

    def verify(current_host, authorized):
        nonlocal claimed
        if current_host != host or (requester and (not authorized or not authorized(requester))):
            return False
        # Fail closed on lock contention. Never wait on the Host loop for a writer.
        with maintenance_lock(root, wait=0):
            current = task_records.read(root, task["id"])
            if current["bot"] != bot or not valid(current):
                return False
            write_json(claim, {"revision": revision})
            claimed = True
        return True

    prompt = f"REM followup {task['id']} · {bot}\nReply: {text.strip()}"
    accepted = send.submit("bot-" + bot[5:], prompt, verify, None)
    if not accepted or not claimed:
        if claimed and accepted is False:
            with maintenance_lock(root):
                if read_json(claim, {}).get("revision") == revision:
                    claim.unlink(missing_ok=True)
        raise RemError("Task reply not confirmed")
    return {"sent": True}
