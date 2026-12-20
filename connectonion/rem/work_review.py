"""Explicit owner review of a personal handoff. Never submit a Bot turn here."""
import hashlib
import json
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


def inspect(root, task, storage, registry, host):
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
        return _blocked("decision")
    # A decision may already be answered while its continuation is still
    # queued for delivery to a busy Bot.
    uncertain = []
    for path in state_path(root, "tasks").glob("do-*/receipt.json"):
        run = read_json(path, {})
        if run.get("decision_task") == task["id"] and run.get("answer_instance") and run.get("result") != "handed":
            if run.get("result") != "uncertain" or run["answer_instance"] != receipt["instance"]:
                return _blocked("busy" if run.get("result") == "queued" else "unverified")
            from .tasks import _answer_prompt
            try:
                uncertain.append(_answer_prompt(root, run))
            except RemError:
                return _blocked("unverified")
        if (run.get("bot_session") == sid or run.get("decision_task") == task["id"]) and (
                run.get("result") in ("queued", "starting", "running")):
            return _blocked("busy")
    record = storage.get(sid)
    if not record or record.status != "done":
        return _blocked("busy" if record and record.status == "running" else "unverified")
    messages = [m for m in (record.session or {}).get("messages", [])
                if not m.get("internal") and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str) and m["content"].strip()]
    prompt = handoff_prompt(task)
    starts = [i for i, m in enumerate(messages) if m["role"] == "user" and m["content"] == prompt]
    if len(starts) != 1 or messages[-1]["role"] != "assistant":
        return _blocked("unverified")
    # Lost acknowledgements are recoverable only from a unique completed
    # exchange in this exact Bot session. Never enqueue a second turn.
    for expected in uncertain:
        matches = [i for i, m in enumerate(messages) if i > starts[0]
                   and m["role"] == "user" and m["content"] == expected]
        if len(matches) != 1:
            return _blocked("unverified")
        reply = next((m for m in messages[matches[0]+1:] if not m.get("tool_calls")), None)
        if not reply or reply["role"] != "assistant":
            return _blocked("unverified")
    # Only an explicitly bound exchange belongs to this task. A later free-form
    # chat with the same Bot could concern an entirely different assignment.
    answer = None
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
            if conversation:
                conversation.append({"role": "assistant", "text": text[:1200]})
            else:
                answer = text
    if conversation and conversation[-1]["role"] == "user":
        return _blocked("unverified")
    if not answer:
        return _blocked("unverified")
    active = registry.get(sid)
    if active is not None:
        if getattr(getattr(active, "io", None), "approval", None):
            return _blocked("decision")
        if active.status != "connected":
            return _blocked("busy")
    identity = [task["id"], receipt["instance"], [event["text"] for event in task["history"]],
                [(m["role"], m["content"]) for m in messages]]
    revision = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    if read_json(state_path(root, "task-followups/" + task["id"] + ".json"), {}).get("revision") == revision:
        return _blocked("busy")
    return {"action": "reopen" if task["status"] == "done" else "finish",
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
        return view.get("action") == "finish" and view.get("revision") == revision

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
