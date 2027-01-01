"""Owner-only questions whose answer stays in the notebook's Task history."""

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from time import time_ns
from uuid import uuid4

from . import task_records
from .files import WRITE_WAIT_SECONDS, RemError, maintenance_lock, read_json, state_path, write_json

LOCAL = "local:today"


def new_task(title, question, options, *, who, source, about=(), at=None, from_=LOCAL, request=None):
    """Build one local decision Task so its create and ask can commit together."""
    at = at or task_records._at()
    return {"id": task_records._new_id(), "context": [], "history": [
        task_records._history_line(at, who, "create", {"title": title, "source": source, "about": about}),
        task_records._history_line(at, who, "ask", {"q": "q1", "from": from_, "text": question, "request": request,
                                                    "options": json.dumps(list(options), ensure_ascii=False)}),
    ]}


def _card(task):
    ask = task["asking"]
    if task["status"] in task_records.CLOSED or not ask:
        return None
    event = next(event for event in reversed(task["history"])
                if event["verb"] == "ask" and dict(event["keys"]).get("q") == ask["q"])
    session = ask["from"] if ask["from"].startswith("bot-") else None
    bot = "bots/" + session[4:] if session else event["who"].removesuffix(".md")
    if not bot.startswith("bots/") and (ask["from"] != LOCAL or not ask["options"]):
        return None
    line = event["text"]
    fields = dict(event["keys"])
    request = fields.get("request")
    draft = {"kind": "email", "id": fields["draft_id"], "version": fields["version"]} if fields.get("draft_id") else None
    return {**({"draft": draft} if draft else {}), **({"request": request} if request else {}),
            "session": session, "bot": bot if bot.startswith("bots/") else None, "q": ask["q"], "task": task["id"],
            "title": task["title"], "question": ask["text"], "options": ask["options"],
            "revision": hashlib.sha256(line.encode("utf-8")).hexdigest()}


def pending(root):
    return [card for task in task_records.listing(root) if (card := _card(task))]


def is_bot_choice(card):
    """Only plain Bot choices can cross the owner decision bridge."""
    from .tags import privacy_marks
    if not card or not card["bot"] or not card["options"] or card.get("draft") or card.get("request"):
        return False
    return not any(privacy_marks(text) for text in
                   (card["title"], card["question"], card["bot"], *card["options"]))


def bot_choices(root):
    from .task_clarification import references

    keys = ("task", "revision", "bot", "title", "question", "options")
    result = []
    for task in task_records.listing(root):
        card = _card(task)
        if not is_bot_choice(card):
            continue
        if not card["session"]:
            try:
                _asking_receipt(root, {"bot": card["bot"], "answer_q": card["q"]}, task["history"])
            except RemError:
                # A local question without a resumable Bot cannot take a remote reply.
                continue
        row = {"can_clarify": bool(card["session"]), "can_reply": bool(card["session"]),
               "id": f"{card['task']}#{card['q']}", **{key: card[key] for key in keys}}
        if card["session"] and (refs := references(root, task, card)):
            row["message_refs"] = refs
        result.append(row)
    return result


def answer_choice(root, choice, *, bot_turn, ensure_owner):
    allowed = ({"task", "revision", "option"}, {"task", "revision", "reply"},
               {"task", "revision", "reply", "files"},
               {"task", "revision", "message", "client_message_id"},
               {"task", "revision", "message", "client_message_id", "files"})
    if not isinstance(choice, dict) or set(choice) not in allowed:
        raise RemError("Expected one reply to one task revision.")
    for key, value in choice.items():
        limit = 4_020_000 if key == "files" else 4096
        if not isinstance(value, str) or not 0 < len(value.encode()) <= limit:
            raise RemError("Invalid answer.")
    if "message" in choice:
        from .task_clarification import send
        return send(root, choice, bot_turn, ensure_owner)
    custom = "reply" in choice
    result = answer(root, choice["task"], choice["revision"], choice["reply" if custom else "option"],
                    bot_turn=bot_turn, ensure_owner=ensure_owner, choice_only=True,
                    custom=custom, files=choice.get("files"))
    return {"accepted": True, "task": result["task"], "revision": choice["revision"]}


def chat_question(root, session_id):
    questions = [q for q in pending(root) if q["session"] == session_id and not q.get("request") and not q.get("draft")]
    return questions[0] if len(questions) == 1 else None


def sent_draft(root, saved):
    """The mail lock is held. A held message is not delivered until the provider accepts it."""
    if saved.get("channel", "mail") != "mail":
        return
    for card in pending(root):
        if card.get("draft") != {"kind": "email", "id": saved["id"], "version": saved["version"]}:
            continue
        task = task_records.read(root, card["task"])
        task["history"].append(task_records._history_line(None, "owner", "answer",
                              {"q": card["q"], "value": "sent", "draft": saved["id"]}))
        if not task_records.remaining_question(root, task["history"]):
            task["history"].append(task_records._history_line(None, "owner", "done", {"draft": saved["id"]}))
        task_records._save(root, task)
    from .todo import close_sent
    close_sent(root, saved)


def session_questions(root, session_id):
    return [q for q in pending(root) if q["session"] == session_id]


def say(root, session_id, text, send, task=None, revision=None):
    # An explicit answer goes through the same durable outbox as To-do.
    if task or revision:
        card = next((q for q in session_questions(root, session_id)
                     if q["task"] == task and q["revision"] == revision and not q.get("request")), None)
        if not card:
            raise RemError("This question has changed. Refresh the conversation.")
        answer(root, task, revision, text, bot_turn=send)
        return {"sent": True, "answered": task}
    return {"sent": send(session_id, text) is not False}


def answer_input(root, session_id, prompt):
    if card := chat_question(root, session_id):
        record_chat_answer(root, card, prompt)


def record_chat_answer(root, card, prompt):
    from .files import MAINTENANCE_BUSY
    try:
        answer(root, card["task"], card["revision"], prompt, chat=True, wait=0)
    except RemError as error:
        if str(error) != MAINTENANCE_BUSY:
            logging.getLogger(__name__).warning("Could not record Bot answer: %s", error)
            return
        path = state_path(root, f"bot-answers/{time_ns()}-{uuid4().hex}.json")
        write_json(path, [card["task"], card["revision"], prompt])


def retry_chat_answers(root):
    for path in sorted(state_path(root, "bot-answers").glob("*.json")):
        answer(root, *read_json(path, []), chat=True, wait=0)
        path.unlink(missing_ok=True)


def expire_runtime_asks(root, registry):
    with maintenance_lock(root):
        for card in pending(root):
            if not card.get("request"):
                continue
            live = registry.get(card["session"])
            if live and live.status == "running" and getattr(live.io, "last_approval_id", None) == card["request"]:
                continue
            task = task_records.read(root, card["task"])
            task["history"].append(task_records._history_line(None, "host", "ignore",
                                   {"reason": "Runtime request is no longer waiting"}))
            task_records._save(root, task)


def runtime_ask(root, session_id, event):
    options = ["Approve once", "Deny"]
    tool = event.get("tool", "tool")
    details = {k: event[k] for k in ("arguments", "providerApproval", "batch_remaining") if k in event}
    question = f"Allow {tool} once? " + json.dumps(details, ensure_ascii=False)
    task = new_task(f"Approve {tool} for {session_id}?", question, options, who="bots/" + session_id[4:],
                    source=["runtime-approval"], from_=session_id, request=event["id"])
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        task_records._save(root, task)
        return _card(task_records.read(root, task["id"]))


def answer(root, task_id, revision, option, *, bot_turn=None, chat=False, ensure_owner=None, approval_io=None, device=None, choice_only=False, custom=False, files=None, wait=WRITE_WAIT_SECONDS):
    """Save one answer. A Bot keeps its Task while it continues working."""
    with maintenance_lock(root, wait=wait):
        task = task_records.read(root, task_id)
        card = _card(task)
        if card is None or card["revision"] != revision:
            if chat:
                return None
            raise RemError("This question has changed or already been answered. Refresh Today.")
        if choice_only and (not is_bot_choice(card) or (card["session"] and not ensure_owner)):
            raise RemError("Open this question on the Host.")
        if custom and (not choice_only or not card["session"]):
            raise RemError("This question requires an offered option.")
        if choice_only and not card["session"]:
            _asking_receipt(root, {"bot": card["bot"], "answer_q": card["q"]}, task["history"])
        if card.get("draft"):
            raise RemError("Review and send this email from the draft.")
        if not option.strip() or not chat and not custom and card["options"] and option not in card["options"]:
            raise RemError("Choose one of the options shown on this question.")
        latest = datetime.fromisoformat(task["history"][-1]["at"])
        at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
        at = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fields = {"q": card["q"], "value": option, "device": device}
        runtime = bool(card.get("request"))
        if runtime and not chat:
            io = approval_io(card["session"]) if approval_io else None
            if not io or not io.decide(card, option):
                raise RemError("This runtime approval is no longer pending.")
        if not runtime and card["session"] and not chat and (bot_turn is None or (ensure_owner and not ensure_owner(card["session"]))):
            raise RemError("Open this question on the Host to deliver the answer.")
        if card["bot"] and not chat and not runtime:
            from . import tasks
            if custom:
                from .work import MARK, display, with_files
                if MARK in option:
                    raise RemError("Invalid attachment marker.")
                if files is not None:
                    delivery = with_files(root, option, files)
                    fields["value"] = option = display(delivery)
            key = f"answer:{task_id}#{card['q']}"
            work = {"key": key, "keys": [key], "text": option, "title": task["title"],
                    "task": {"prompt": f"{card['question']}\n{option}"},
                    "continuation": {"decision_task": task_id, "answer_q": card["q"], "answered_at": at}}
            if card["session"]:
                work["task"]["prompt"] = delivery if custom and files is not None else option
                work["continuation"]["bot_session"] = card["session"]
            run = tasks.reserve(root, work, bot=card["bot"])
            fields["receipt"] = run["id"]
        task["history"].append(task_records._history_line(at, "owner", "answer", fields))
        if (runtime or not card["bot"]) and not task_records.remaining_question(root, task["history"]):
            task["history"].append(task_records._history_line(at, "owner", "done", {}))
        task_records._save(root, task)
        updated = task_records.read(root, task_id)
    if card["bot"] and not chat and not runtime:
        deliver(root, run["id"], bot_turn=bot_turn)
    return {"task": task_id, "bot": card["bot"], "at": at, "status": updated["status"], "question": _card(updated)}


def _asking_receipt(root, run, history):
    """Use the explicit run origin, with hand history for older questions."""
    from . import tasks
    receipt_id, attempt, origin = None, 0, ""
    for event in history:
        fields = dict(event["keys"])
        if event["verb"] == "hand":
            receipt_id = fields.get("receipt") if fields.get("bot", "").removesuffix(".md") == run["bot"] else None
            attempt = int(fields.get("attempt", 0))
        if event["verb"] == "ask" and fields.get("q") == run["answer_q"]:
            origin = fields.get("from", "")
            break
    if origin.startswith("run:"):
        receipt_id = origin.split(":")[1]
    folder = state_path(root, "tasks")
    pattern = tasks.directory(root, receipt_id).name if receipt_id else "do-*"
    for path in (*folder.glob(pattern + "/receipt.json"), *(folder / "history").glob(pattern + "-*/receipt.json")):
        saved = read_json(path, {})
        if saved.get("bot") != run["bot"]:
            continue
        session = saved.get("session_id")
        if origin.startswith("run:") and origin == tasks.run_origin(saved):
            return path
        if session and (
                origin in (session, f"session:{session}") or origin.endswith("/" + session)):
            return path
        if receipt_id and origin in ("", LOCAL, run["bot"]) and saved.get("attempt", 0) == attempt:
            return path
    raise RemError("No matching session for this Bot question.")


def _answer_runs(root, history):
    from . import tasks
    for event in history:
        if event["verb"] == "answer" and (receipt := dict(event["keys"]).get("receipt")):
            path = tasks.directory(root, receipt) / "receipt.json"
            if run := read_json(path, {}):
                yield path, run


def _wait_for(path, run, blocker):
    """Register before checking again so a concurrent worker exit cannot miss this answer."""
    run["waiting_for"] = blocker.parent.name
    write_json(path, run)
    return read_json(blocker, {}).get("result") in ("queued", "starting", "running")


def _claim(root, path, run):
    """Under the Task's delivery lock, claim the asking session or join its queue."""
    from . import tasks
    history = task_records.read(root, run["decision_task"])["history"]
    parent_path = _asking_receipt(root, run, history)
    if _wait_for(path, run, parent_path):
        return False
    parent = read_json(parent_path, {})
    session = parent.get("session_id")
    if not session or not parent.get("cwd"):
        raise RemError("The asking Bot run finished without a session to resume.")
    for other_path, other in _answer_runs(root, history):
        if other_path != path and other.get("resume_session") == session and not other.get("waiting_for"):
            if other["result"] in (*tasks.ACTIVE, "queued") and _wait_for(path, run, other_path):
                return False
    run.update(agent=parent["agent"], resume_session=session, resume_cwd=parent["cwd"])
    run.pop("waiting_for")
    write_json(path, run)
    return True


def deliver(root, task_id, *, retry=False, bot_turn=None):
    """The answer is saved. A launch failure belongs to its receipt, where the owner can retry."""
    from . import tasks
    folder = tasks.directory(root, task_id)
    path = folder / "receipt.json"
    run = read_json(path, {})
    if run.get("bot_session"):
        return tasks.deliver_bot(root, task_id, bot_turn)
    try:
        with tasks._lock(folder.parent, run["decision_task"] + ".delivery.lock"):
            run = read_json(path, {})
            if retry and run["result"] in tasks.FAILED:
                run["result"] = "queued"
                for field in ("finished_at", "reason", "resume_session"):
                    run.pop(field, None)
            if run["result"] != "queued" or run.get("resume_session") and not run.get("waiting_for"):
                return tasks._project(run)
            if not _claim(root, path, run):
                return tasks._project(run)
        return tasks.start(root, task_id)
    except Exception as error:
        # Answer submission has committed. Surface delivery errors separately in its Task.
        failed_at = max(tasks.now(), datetime.fromisoformat(run["answered_at"]))
        run.update(result="failed", reason=str(error), finished_at=failed_at.isoformat())
        write_json(path, run)
        deliver_waiting(root, run)
        return tasks._project(run)


def deliver_waiting(root, receipt):
    if task_id := receipt.get("decision_task"):
        history = task_records.read(root, task_id)["history"]
        for _, run in _answer_runs(root, history):
            if run["result"] == "queued" and run.get("waiting_for") == "do-" + receipt["id"]:
                deliver(root, run["id"])


def _later(task):
    latest = datetime.fromisoformat(task["history"][-1]["at"].replace("Z", "+00:00"))
    at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _draft_id(task, card=None):
    if card and card.get("draft"):
        return card["draft"]["id"]
    return next((source[6:] for source in task.get("source") or [] if str(source).startswith("draft:")), None)


def _skip_draft(root, draft_id, state):
    from . import drafts
    if not draft_id:
        return
    saved = read_json(drafts.path(root, draft_id), {})
    if saved.get("status") != "prepared":
        return
    write_json(drafts.path(root, draft_id), {**saved, "status": "skipped",
               "status_before_skip": saved["status"], "skipped_by_todo_mark": state})


def _restore_draft(root, draft_id, version=None):
    from . import drafts
    if not draft_id:
        return
    saved = read_json(drafts.path(root, draft_id), {})
    if version is not None and (saved.get("version") != version or saved.get("status") != "skipped"
                                or not saved.get("skipped_by_todo_mark")):
        raise RemError("The skipped draft has changed.")
    if saved.get("status") != "skipped" or not saved.get("skipped_by_todo_mark"):
        return
    status = saved.pop("status_before_skip", None) or drafts.prepared_status(saved)
    saved.pop("skipped_by_todo_mark", None)
    write_json(drafts.path(root, draft_id), {**saved, "status": status})


def _mark_receipt(task):
    return hashlib.sha256((task["id"] + ":" + task["history"][-1]["text"]).encode()).hexdigest()


def mark(root, task_id, revision, state, *, device=None, with_receipt=False, draft_revision=None):
    """Owner complete or delete on a To Do question, without answering or sending."""
    if (state not in ("done", "ignored", "deleted", "open")
            or not all(isinstance(value, str) and value for value in (task_id, revision, state))):
        raise RemError("Expected task, revision and state done, ignored, deleted or open")
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        task = task_records.read(root, task_id)
        if state == "open":
            if with_receipt:
                last = task["history"][-1]
                if (last["verb"] not in ("done", "ignore") or last["who"] != "owner"
                        or not dict(last["keys"]).get("mark") or revision != _mark_receipt(task)):
                    raise RemError("The task has changed since it was marked.")
            return _reopen_mark(root, task, device)
        card = _card(task)
        if card is None or card["revision"] != revision:
            raise RemError("This question has changed or already been answered. Refresh Today.")
        if with_receipt and card.get("draft"):
            from . import drafts
            saved = read_json(drafts.path(root, card["draft"]["id"]), {})
            if (saved.get("status") != "prepared" or saved.get("version") != card["draft"]["version"]
                    or drafts.mail_revision(saved) != draft_revision):
                raise RemError("The reply draft has changed.")
        _skip_draft(root, _draft_id(task, card), state)
        verb = "done" if state == "done" else "ignore"
        task["history"].append(task_records._history_line(_later(task), "owner", verb,
                               {"q": card["q"], "device": device, "mark": state}))
        task_records._save(root, task)
        from .owner_today import record
        record(root, "task-mark", task=task_id, state=state, title=card["title"])
        updated = task_records.read(root, task_id)
        result = {"task": task_id, "state": state, "status": updated["status"], "question": None}
        if with_receipt:
            result.update(accepted=True, revision=revision, receipt=_mark_receipt(updated))
        return result


def _reopen_mark(root, task, device):
    if task["status"] not in task_records.CLOSED:
        raise RemError("This question is already open.")
    last = next((event for event in reversed(task["history"])
                 if event["verb"] in ("done", "ignore") and event["who"] == "owner"), None)
    if not last:
        raise RemError("This question cannot be reopened.")
    # A Bot can attach a draft to an existing task with no draft source.
    card = _card({**task, "status": "open"})
    if card and card["q"] != dict(last["keys"]).get("q"):
        raise RemError("The question has changed.")
    _restore_draft(root, _draft_id(task, card), (card or {}).get("draft", {}).get("version"))
    task["history"].append(task_records._history_line(_later(task), "owner", "reopen",
                           {"device": device, "mark": "open"}))
    task_records._save(root, task)
    from .owner_today import record
    record(root, "task-mark", task=task["id"], state="open", title=task.get("title") or "")
    updated = task_records.read(root, task["id"])
    return {"task": task["id"], "state": "open", "status": updated["status"], "question": _card(updated)}
