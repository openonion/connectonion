"""Owner-only REM actions shared by the loopback and signed transports."""
import base64
import hashlib
import logging
import json
import re
import secrets
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import task_records as tasks
from .files import Notebook, RemError, maintenance_lock, read_json, state_path, write_json

PREFIX = "rem-personal:"
MARK = "\n\n[REM attached files] "


def _personal(task):
    return (len(task["source"]) == 1 and task["source"][0].startswith(PREFIX)
            and not task["asking"] and task["status"] in ("open", "done"))


def _receipt(root, task_id):
    return state_path(root, f"initial-delivery/{task_id}.json")


def _binding(task):
    return hashlib.sha256(task["history"][0]["text"].encode()).hexdigest()


def _intent(root, task):
    try:
        receipt = read_json(_receipt(root, task["id"]), {})
    except (RemError, OSError):
        return {}
    if (isinstance(receipt, dict) and receipt.get("creation") == _binding(task)
            and receipt.get("state") in ("queued", "accepted", "uncertain")
            and all(isinstance(receipt.get(k), str) for k in ("host", "requester", "instance"))
            and receipt["instance"]):
        return receipt
    return {}


def _delivery(root, task):
    state = _intent(root, task).get("state")
    if state == "queued" and any(e["verb"] in ("done", "ignore") for e in task["history"]):
        return "cancelled"
    return state


def _row(root, task):
    fields = dict(task["history"][0]["keys"])
    row = dict(id=task["id"], title=task["title"], done=task["status"] == "done")
    if _personal(task):
        from .work_supervisor import projection
        row.update(projection(task))
        request_key = task["source"][0].removeprefix(PREFIX)
        if re.fullmatch("[0-9a-f]{32}", request_key):
            row["request_key"] = request_key
    if _personal(task) and not row["done"] and not task["bot"] and not fields.get("target"):
        row["editable_details"] = True
    for event in task["history"][1:]:
        if event["who"] == "owner" and event["verb"] == "context":
            fields.update((k, v) for k, v in event["keys"] if k in ("planned", "notes"))
    for key in ("planned", "notes"):
        if fields.get(key):
            row[key] = fields[key]
    if fields.get("outline"):
        row.update(outlined=True, notes=fields["outline"])
    if task["about"]:
        row["refs"] = task["about"]
    if fields.get("target"):
        delivery = "accepted" if task["bot"] == fields["target"] else _delivery(root, task)
        row.update(bot=fields["target"], sent=delivery == "accepted", delivery=delivery or "uncertain")
        if delivery == "accepted" and any(e["verb"] == "hand" and dict(e["keys"]).get("instance") for e in task["history"]):
            row["reviewable"] = True
    return row


def rows(root: Path) -> list[dict]:
    return [_row(root, t) for t in reversed(tasks.listing(root, source_prefix=PREFIX)) if _personal(t)]


def _details(root, request):
    from . import bots
    target, notes, planned, raw = [request.get(k, default) for k, default in
                                   (("bot", ""), ("notes", ""), ("planned", ""), ("refs", "[]"))]
    if not all(isinstance(v, str) for v in (target, notes, planned, raw)) or len(raw) > 8192:
        raise RemError("Invalid task details")
    if target and (not target.startswith("bots/") or not bots.SLUG.fullmatch(target[5:])
                   or not bots.read_bot(root, target[5:])):
        raise RemError("Unknown Bot")
    if len(notes) > 2000 or (planned and not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", planned)):
        raise RemError("Invalid task notes or time")
    if planned:
        datetime.strptime(planned, "%Y-%m-%dT%H:%M")
    refs = json.loads(raw)
    if not isinstance(refs, list) or len(refs) > 10:
        raise RemError("Invalid references")
    book = Notebook(root)
    for path in refs:
        if (not isinstance(path, str) or not path.isprintable() or not path.endswith(".md")
                or not book.exists(path)):
            raise RemError("Missing memory")
    return dict(target=target, notes="\n".join(" ".join(line.split()) for line in notes.splitlines() if line.strip()), planned=planned, about=list(dict.fromkeys(refs)))


def _queue(root, task, target, host, requester):
    from . import bots

    # Bot IDs are derived from names and survive deletion and recreation.
    def identify(bot):
        if not bot or bot.get("status", "active") != "active":
            raise RemError("Bot unavailable")
        return bot if bot.get("delivery_instance") else dict(bot, delivery_instance=secrets.token_hex(16))

    bot = bots.update_bot(root, target[5:], identify)
    write_json(_receipt(root, task["id"]), dict(creation=_binding(task), state="queued",
               instance=bot["delivery_instance"], host=host, requester=requester))


def _record(root, task, intent, state):
    write_json(_receipt(root, task["id"]), dict(intent, state=state))


def _project_acceptance(root, task, target):
    # The receiver already accepted this task. A busy notebook can delay the
    # history entry, but must never cause a second delivery.
    try:
        with maintenance_lock(root):
            current = tasks.read(root, task["id"])
            if _binding(current) != _binding(task) or _delivery(root, current) != "accepted":
                return
            if current["bot"] and current["bot"] != target:
                return
            if not current["bot"]:
                receipt = _intent(root, current)
                current["history"].append(tasks._history_line(None, "owner", "hand", {
                    "bot": target, "instance": receipt["instance"], "host": receipt["host"]}))
                tasks._save(root, current)
            _receipt(root, task["id"]).unlink(missing_ok=True)
            # The hand event changes the edit revision before compose returns.
            return _row(root, tasks.read(root, task["id"]))
    except (RemError, OSError):
        logging.getLogger(__name__).debug("Initial Bot handoff projection pending")


@dataclass(frozen=True)
class InitialSender:
    """Host bridge that rechecks delivery on its event loop before enqueuing."""
    submit: Callable


def _eligible(root, target, intent, host, authorized):
    from . import bots
    if intent["host"] != host:
        return False
    if intent["requester"] and (not authorized or not authorized(intent["requester"])):
        return False
    bot = bots.read_bot(root, target[5:])
    return (bot and bot.get("status", "active") == "active"
            and bot.get("delivery_instance") == intent["instance"])


def handoff_prompt(task):
    fields = dict(task["history"][0]["keys"])
    title = fields["display_title"] if fields.get("outline") else task["title"]
    return "\n".join(filter(None, [title, fields.get("outline") or fields.get("notes"), fields.get("planned"),
        *["#" + path for path in task["about"]], f"REM Task {task['id']} · {fields['target']}"]))


def _dispatch(root, task, send, *, host="", authorized=None):
    row = _row(root, task)
    if not row.get("bot"):
        return row
    target = row["bot"]
    intent = _intent(root, task)
    if intent.get("host") != host:
        return row
    if row["delivery"] == "accepted":
        return _project_acceptance(root, task, target) or row
    if row["delivery"] != "queued" or intent["state"] != "queued":
        return row
    if not _eligible(root, target, intent, host, authorized):
        return row
    prompt = handoff_prompt(task)
    try:
        with maintenance_lock(root):
            current = tasks.read(root, task["id"])
            if (_binding(current) != _binding(task) or _intent(root, current) != intent
                    or current["bot"] or current["status"] != "open" or current["asking"]
                    or len(current["history"]) != 1):
                return _row(root, current)
            # Claim locally before crossing the process boundary. A crash
            # during submit has an unknown outcome, even after a restart.
            _record(root, current, intent, "uncertain")
    except RemError:
        return row
    sid = "bot-" + target[5:]

    def verify(current_host, check):
        return _eligible(root, target, intent, current_host, check)

    acknowledged = False

    def acknowledge():
        nonlocal acknowledged
        _record(root, task, intent, "accepted")
        acknowledged = True

    try:
        if isinstance(send, InitialSender):
            accepted = send.submit(sid, prompt, verify, acknowledge)
        else:
            accepted = send(sid, prompt)
            if accepted:
                acknowledge()
    except (RemError, OSError, RuntimeError):
        accepted = None
    if acknowledged:
        return _project_acceptance(root, task, target) or dict(row, sent=True, delivery="accepted", stage="accepted")
    if accepted is False:
        _record(root, task, intent, "queued")
        return row
    return dict(row, delivery="uncertain")


def retry_initial(root: Path, send: Callable | InitialSender, *, host: str = "", authorized: Callable | None = None) -> None:
    """Only the originating Host has these private receipts."""
    for path in state_path(root, "initial-delivery").glob("t-*.json"):
        try:
            task = tasks.read(root, path.stem)
            if (task["id"] == path.stem and len(task["source"]) == 1
                    and task["source"][0].startswith(PREFIX)):
                _dispatch(root, task, send, host=host, authorized=authorized)
        except (RemError, OSError, ValueError):
            logging.getLogger(__name__).warning("Could not reconcile a personal task")


def command(root: Path, request: dict, send: Callable | InitialSender | None = None, *,
            host: str = "", requester: str = "", storage=None, registry=None) -> dict:
    action = request.get("action")
    if action == "mail_status":
        from .mail_decisions import live_progress, revision_status
        revision, attempt = request.get("revision"), request.get("attempt")
        if (not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{64}", revision)
                or not isinstance(attempt, str) or not re.fullmatch("[a-f0-9]{32}", attempt)):
            raise RemError("Invalid revision receipt")
        active = revision_status(root, revision)
        running = active.get("attempt") == attempt and active.get("status") == "running"
        if not running:
            return {"status": "refresh"}
        result = {"status": "running"}
        if progress := live_progress(root, registry, active):
            result["progress"] = progress
        return result
    if action == "revise_mail":
        from .mail_decisions import request_revision
        return request_revision(root, request, send, requester, host)
    if action == "mark":
        from .task_questions import mark
        state = request.get("state")
        if state not in ("done", "ignored", "open"):
            raise RemError("Expected done, ignored or open")
        return mark(root, request.get("task"), request.get("revision"), state,
                    device="REM", with_receipt=True, draft_revision=request.get("draft_revision"))
    if action == "followup":
        from .work_review import followup
        return followup(root, request, send, storage, registry, host, requester)
    if action == "outline_task":
        from .task_dictation import edit
        return edit(root, requester, request)
    if action == "transcribe":
        from ..audio_asr import asr
        audio = _decode(request.get("audio"))
        if audio[4:8] != b"ftyp":
            raise RemError("Expected an M4A recording")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.m4a"
            path.write_bytes(audio)
            result = asr(path)
        if request.get("purpose") == "task" and result.get("text", "").strip():
            if request.get("split") == "1":
                from .task_dictation import recognize
                return {**result, "outlineTicket": recognize(root, requester, result["text"])}
            from .task_outline import outline
            return {**result, **outline(result["text"], root=root)}
        return result
    # Wait out a short write without replaying a Bot dispatch.
    with maintenance_lock(root, wait=3.0):
        if action in ("create", "compose"):
            key, title = request.get("key"), request.get("title")
            if (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)
                    or not isinstance(title, str) or not 1 <= len(title.strip()) <= 300 or not title.isprintable()):
                raise RemError("Invalid task")
            details = _details(root, request)
            if details["target"] and send is None:
                raise RemError("Bot unavailable")
            source = PREFIX + key
            for task in tasks.listing(root, source_prefix=source):
                if task["source"] == [source]:
                    fields = dict(task["history"][0]["keys"])
                    # A replay compares the original request, never later edits.
                    original_refs = [v for k, v in task["history"][0]["keys"] if k == "about"]
                    if (task["title"] != title.strip() or original_refs != details["about"]
                            or any(fields.get(k, "") != details[k] for k in ("target", "planned", "notes"))):
                        raise RemError("Task already exists")
                    return _row(root, task)
            if details["target"]:
                from .work_supervisor import intake
                from .task_outline import format_intake
                details["display_title"] = intake(title.strip())
                details.update(format_intake(title.strip(), details["notes"], root=root))
            line = tasks._history_line(None, "owner", "create", {"title": title.strip(), "source": [source], **details})
            task = dict(id=tasks._new_id(), history=[line], context=[])
            if details["target"]:
                # An intent can only be claimed with its committed creation event.
                _queue(root, task, details["target"], host, requester)
        elif action == "edit_task" and isinstance(request.get("task"), str):
            from .work_supervisor import edit
            task = tasks.read(root, request["task"])
            edit(root, task, request)
            return _row(root, tasks.read(root, task["id"]))
        elif action in ("review", "finish", "reopen") and isinstance(request.get("task"), str):
            task = tasks.read(root, request["task"])
            if action == "review" or task["bot"]:
                from . import work_review
                if action == "review":
                    return work_review.inspect(root, task, storage, registry, host)
                if work_review.transition(root, task, request, storage, registry, host):
                    tasks._save(root, task)
                return _row(root, tasks.read(root, task["id"]))
            if not _personal(task) or _delivery(root, task) in ("uncertain", "accepted"):
                raise RemError("Task needs its own decision")
            if (task["status"] == "done") == (action == "finish"):
                return _row(root, task)
            task["history"].append(tasks._history_line(None, "owner", "done" if action == "finish" else "reopen", {}))
        else:
            raise RemError("Invalid action")
        tasks._save(root, task)
        saved = tasks.read(root, task["id"])
    if action in ("create", "compose"):
        return _dispatch(root, saved, send, host=host, authorized=lambda owner: owner == requester)
    return _row(root, saved)


def _decode(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 4_000_000:
        raise RemError("Invalid upload")
    return base64.b64decode(raw, validate=True)


def _attachments(raw: str) -> dict[str, bytes]:
    if not isinstance(raw, str) or len(raw.encode()) > 4_020_000:
        raise RemError("Invalid files")
    files = json.loads(raw)
    if not isinstance(files, list) or not 1 <= len(files) <= 5:
        raise RemError("Invalid files")
    blobs = {}
    names = set()
    remaining = 3_000_000
    for item in files:
        name = item.get("name") if isinstance(item, dict) else None
        if (not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.encode()) <= 180
                or name.startswith(".") or "/" in name or "\\" in name):
            raise RemError("Invalid file name")
        canonical = unicodedata.normalize("NFC", name).lower()
        if canonical in names:
            raise RemError("Duplicate file name")
        names.add(canonical)
        data = _decode(item.get("data"))
        remaining -= len(data)
        if remaining < 0:
            raise RemError("Files exceed 3 MB")
        blobs[name] = data
    return blobs


def with_files(root: Path, text: str, raw: str | None) -> str:
    if raw is None:
        return text
    blobs = _attachments(raw)
    folder = state_path(root, "chat-files")
    if folder.is_symlink():
        raise RemError("Invalid file store")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(dir=folder))
    try:
        for name, data in blobs.items():
            with (dest / name).open("xb") as out:
                out.write(data)
    except OSError:
        shutil.rmtree(dest)
        raise
    return text + MARK + json.dumps([str(dest / name) for name in blobs], ensure_ascii=False)


def decision_reference(text: str) -> str | None:
    header, sep, _ = text.partition("\nReply: ")
    match = sep and re.fullmatch(r'REM decision (t-[0-9A-Z]{26}#q[0-9]+) \{.*\}', header)
    return match[1] if match else None


def followup_reference(text: str) -> tuple[str, str] | None:
    """A task detail reply in the existing owner-only chat transport."""
    header, sep, body = text.partition("\nReply: ")
    match = sep and re.fullmatch(r"REM followup (t-[0-9A-Z]{26}) · (bots/[a-z0-9]+(?:-[a-z0-9]+)*)", header)
    return (match[1], match[2]) if match and body.strip() else None


def clarification_message(text: str) -> str | None:
    header, sep, message = text.partition("\nMessage: ")
    pattern = (r"REM clarification t-[0-9A-Z]{26}#q[0-9]+ \{.*\}\n"
               r"Keep the question open\. This is neither a decision nor authorization\.")
    return message if sep and re.fullmatch(pattern, header) else None


def display(text: str) -> str:
    if message := clarification_message(text):
        text = message
    elif followup_reference(text):
        text = text.partition("\nReply: ")[2]
    elif decision_reference(text):
        text = text.partition("\nReply: ")[2]
    body, sep, tail = text.rpartition("\nREM Task ")
    if body and sep and re.fullmatch(r"t-[0-9A-Z]{26} · bots/[a-z0-9]+(?:-[a-z0-9]+)*", tail):
        return body
    body, sep, tail = text.rpartition(MARK)
    if sep:
        try:
            paths = json.loads(tail)
            if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
                return body + "".join("\n📎 " + Path(p).name for p in paths)
        except ValueError:
            pass
    return text
