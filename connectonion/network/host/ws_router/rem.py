"""Owner-only co rem snapshot and store queries over the existing authenticated OIP session."""

import asyncio
import base64
import hashlib
import json

from ..revocation import is_reader
from .connect import replay_check_for

# A bound, so a runaway notebook cannot become an unbounded frame -- but not below what real
# notebooks reach: the owner's remote page was 17 MiB when 16 refused it (#3699). The
# Host-relay budget is MAX_WEBSOCKET_MESSAGE_BYTES (256 MiB); O Chat names this number.
MAX_WIKI_BYTES = 64 * 1024 * 1024


def _message_page(messages, end):
    start, remaining = end, 64 * 1024
    while start > max(0, end - 40):
        size = len(json.dumps(messages[start - 1], ensure_ascii=False).encode()) + 1
        if size > remaining and start != end:
            break
        start -= 1
        remaining -= size
    return start, messages[start:end]


def _conversation(routes, bot, cursor, paged=False, before=None):
    from ..rem_http import bot_conversation

    view = bot_conversation(routes, bot)
    if not isinstance(cursor, str):
        return view

    messages = view["messages"]

    def revision(rows):
        visible = json.dumps([bot, rows], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return f"{len(rows)}.{hashlib.sha256(visible.encode()).hexdigest()}"

    if paged is True:
        view["attachment_upload"] = 1

        from .bot_mail import consult_targets
        if not view.get("running"):
            view["consult_targets"] = consult_targets(routes, bot)
        view["client_message_ids"] = True
        view["message_count"] = len(messages)
    current = revision(messages)
    count = cursor.partition(".")[0] if len(cursor) <= 80 else ""
    if count.isascii() and count.isdecimal():
        offset = int(count)
        if cursor == current or (offset < len(messages) and cursor == revision(messages[:offset])):
            if paged is True and offset < len(messages):
                start, recent = _message_page(messages, len(messages))
                if start > offset:
                    return {**view, "message_start": start, "messages": recent, "message_cursor": current}
            if paged is True and type(before) is int and 0 < before <= offset:
                view["message_start"], view["earlier"] = _message_page(messages, before)
            return {**view, "messages": messages[offset:], "after": cursor, "message_cursor": current}
    if paged is True:
        view["message_start"], view["messages"] = _message_page(messages, len(messages))
    return {**view, "message_cursor": current}


MEMORY_RESOURCES = (
    "capabilities", "inbox", "directory", "lookup", "project_list", "memory",
    "records", "search", "people", "projects", "page", "source", "settings", "graph",
)


async def handle_rem_read(data, send_msg, conn, routes):
    request_id = data.get("request_id")
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
        return
    response = {"type": "WIKI_RESULT", "request_id": request_id, "ok": False}
    if not conn.get("authenticated"):
        response["error"] = "Authentication required"
    elif conn.get("session_sync_only"):
        response["error"] = "Session-sync connection cannot read co rem"
    elif not conn.get("signed_commands"):
        from ..auth import authenticated_command_payload

        verified, error = authenticated_command_payload(
            data, conn.get("agent_address"), conn.get("recipient_address"),
            replay_check_for(conn, routes),
        )
        if error:
            response["error"] = "Signed co rem request required"
        else:
            data = verified
    if "error" not in response:
        root = routes.get("rem_root")
        trust = routes.get("trust_agent")
        owner = bool(trust and trust.is_admin(conn.get("agent_address")))
        if not owner and not (trust and is_reader(trust, conn.get("agent_address"))):
            response["error"] = "co rem is available only to the Host owner"
        elif not owner and not (
            data.get("op") == "page"
            or (data.get("op") == "reader" and data.get("resource") in MEMORY_RESOURCES)
        ):
            # A background workspace poll is outside the grant, not a revocation.
            response.update(code="read_only", error="Only memory is available to this device")
        elif root is None or not root.is_dir():
            response["error"] = "co rem is not available on this Host"
        elif data.get("op") == "bot_file":
            from ....rem.files import RemError
            from ..rem_http import bot_file
            try:
                file = await asyncio.to_thread(bot_file, routes, data.get("bot"), data.get("id"))
                response.update(ok=True, result=file)
            except (RemError, ValueError, OSError):
                response["error"] = "File unavailable"
        elif data.get("op") == "bot_session":
            from ....rem.files import RemError
            try:
                view = await asyncio.to_thread(
                    _conversation, routes, data.get("bot"), data.get("message_cursor"),
                    data.get("message_page"), data.get("before"),
                )
                response.update(ok=True, result=view)
            except (RemError, ValueError, OSError):
                response["error"] = "Conversation unavailable"
        elif data.get("op") == "task_choices":
            from ....rem.files import RemError
            from ....rem.task_questions import bot_choices

            try:
                cards = await asyncio.to_thread(bot_choices, root)
                response.update(ok=True, result={"choices": cards})
            except (OSError, RemError, ValueError):
                response["error"] = "Unable to load Bot choices."
        elif data.get("op") == "reader":
            from ....rem.reader_api import APIError, read

            try:
                if type(data.get("version")) is not int or data["version"] != 1:
                    raise APIError(400, "version", "Expected REM API version 1.")
                result = await asyncio.to_thread(read, root, data.get("resource"), data.get("params", {}), remote=True)
                if not owner:
                    if data["resource"] == "capabilities":
                        result = {**result, "resources": list(MEMORY_RESOURCES)}
                    result = {k: v for k, v in result.items() if k not in (
                        "connections", "services", "devices", "tasks", "task_questions",
                        "ignored_senders", "initial_agenda", "today_queue", "queue_more",
                    )}
                    if data["resource"] == "inbox" and not result.get("unchanged"):
                        result.update(today_queue=[], queue_more=False, records=[
                            row for row in result.get("records", []) if row.get("path") == result.get("owner")
                        ])
                if data.get("resource") == "settings" and owner:
                    from ....rem.connections import owner_inventory
                    try:
                        inventory = await asyncio.to_thread(owner_inventory, root)
                    except (OSError, ValueError, RuntimeError):
                        inventory = None
                    result = {**result, "connections": inventory}

                    from ....rem.files import RemError
                    from ....rem.policy_own import owner_devices
                    try:
                        result = {**result, "devices": await asyncio.to_thread(owner_devices, root)}
                    except (OSError, ValueError, RemError):
                        result = {**result, "devices": None}
                if len(json.dumps(result, ensure_ascii=False).encode()) > MAX_WIKI_BYTES:
                    raise APIError(413, "size", "Reader result exceeds the frame limit.")
                response.update(ok=True, result=result)
            except APIError as error:
                response.update(code=error.code, error=str(error))
        elif data.get("op") == "page":
            # One page of the remote reader, opened on another device (#3699).
            from ....rem.files import RemError
            from ....rem.reader import page_record

            try:
                response.update(ok=True, result=await asyncio.to_thread(page_record, root, str(data.get("record") or "")))
            except RemError as error:
                response["error"] = str(error)
        elif data.get("op"):
            from ....rem import store
            from ....rem.files import RemError

            try:
                result = await asyncio.to_thread(store.dispatch_query, root, data, max_privacy="all")
                encoded = json.dumps(result, ensure_ascii=False).encode("utf-8")
                if len(encoded) > MAX_WIKI_BYTES:
                    response["error"] = "co rem query result exceeds the 64 MiB limit"
                else:
                    response.update(ok=True, result=result)
            except (RemError, ValueError, TypeError) as error:
                response["error"] = str(error)
        else:
            from ....rem.reader import REMOTE_PAGE, cached_page

            # Only the owner reads this (is_admin above): his own page, not the redacted share (#3573).
            html, building = await asyncio.to_thread(cached_page, root, REMOTE_PAGE)
            if html is None:
                response["error"] = ("REM is preparing your remote snapshot. Try again shortly." if building
                                     else "The REM remote snapshot is unavailable. Check the Host's reader log.")
            elif len(html.encode("utf-8")) > MAX_WIKI_BYTES:
                response["error"] = "co rem reader exceeds the 64 MiB limit"
            else:
                response.update(ok=True, html=html)
    await send_msg(response)


DRAFT_COMMANDS = ("REM_DRAFT_APPROVE", "REM_DRAFT_UNDO", "REM_DRAFT_EDIT")


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= limit


async def handle_rem_draft(data, send_msg, conn, routes):
    """The owner's yes, or Undo, to a night draft, from any device he paired (#3767).

    Approval is a person's act, so the check is the owner's signature, not the device type. A Bot or any
    other peer is not the owner and is refused. The idempotency key makes a retried frame harmless.
    """
    from ....rem import reader, todo
    from ....rem.files import RemError
    from ..auth import authenticated_command_payload

    request = data.get("request_id")
    if not isinstance(request, str) or not 1 <= len(request) <= 128:
        return
    reply = {"type": "REM_DRAFT_RESULT", "request_id": request, "ok": False}
    owner, trust, root = conn.get("agent_address"), routes.get("trust_agent"), routes.get("rem_root")
    if (not conn.get("authenticated") or conn.get("session_sync_only") or not owner
            or not trust or not trust.is_admin(owner) or not root or not root.is_dir()):
        return await send_msg({**reply, "error": "Owner required"})
    if not conn.get("signed_commands"):
        data, error = authenticated_command_payload(
            data, owner, conn.get("recipient_address"), replay_check_for(conn, routes))
        if error:
            return await send_msg({**reply, "error": "Signature required"})
    kind = data.get("type")
    device = data.get("device") if _text(data.get("device"), 64) else None
    fields = ("card", "idempotency_key") + (("draft_id", "version", "revision") if kind != "REM_DRAFT_UNDO" else ())
    if (kind not in DRAFT_COMMANDS or data.get("request_id") != request
            or not all(_text(data.get(field), 256) for field in fields)):
        return await send_msg({**reply, "error": "Invalid command"})
    try:
        if kind == "REM_DRAFT_EDIT":
            result = await asyncio.to_thread(todo.edit_draft, root, data)
        elif kind == "REM_DRAFT_APPROVE":
            result = await asyncio.to_thread(
                todo.approve_draft, root, data["card"], data["draft_id"], data["version"], data["revision"],
                idempotency_key=data["idempotency_key"], device=device)
        else:
            result = await asyncio.to_thread(
                todo.undo_draft, root, data["card"], idempotency_key=data["idempotency_key"], device=device)
    except (RemError, OSError, ValueError) as error:
        return await send_msg({**reply, "error": "stale" if str(error) == "stale" else str(error)})
    await send_msg({**reply, "ok": True, "result": result})
    await asyncio.to_thread(reader.owner_changed, root)


def _attachment_piece(conn, owner, data):
    """One bounded batch per authenticated socket, discarded on disconnect or expiry."""
    from ....rem import bots

    bot = data.get("bot")
    if not _text(bot, 128) or not bot.startswith("bots/") or not bots.SLUG.fullmatch(bot[5:]):
        raise ValueError
    previous = conn.pop("rem_upload", None)
    saved = None
    if previous:
        (who, target, total, saved), expiry = previous
        expiry.cancel()
        if who != owner or target != bot:
            raise ValueError
    if data["action"] == "bot_commit":
        if not saved or len(saved) != total:
            raise ValueError
        return saved.decode("utf-8")

    offset, size, part = data.get("offset"), data.get("total"), data.get("part")
    if (type(offset) is not int or type(size) is not int or not 0 < size <= 4_020_000
            or not isinstance(part, str) or not 0 < len(part) <= 349528):
        raise ValueError
    if saved is None:
        saved, total = bytearray(), size
    chunk = base64.b64decode(part, validate=True)
    if offset != len(saved) or size != total or not 0 < len(chunk) <= min(262144, total - offset):
        raise ValueError
    saved.extend(chunk)
    expiry = asyncio.get_running_loop().call_later(60, conn.pop, "rem_upload", None)
    conn["rem_upload"] = ((owner, bot, total, saved), expiry)
    return len(saved)


async def handle_rem_answer(data, send_msg, conn, routes):
    """Explicit signed writes only. Never dispatch a write through WIKI_READ."""
    from ....rem import reader, task_questions
    from ....rem.files import RemError
    from ..auth import authenticated_command_payload
    from ..rem_http import local_bot_sender

    request = data.get("request_id")
    if not isinstance(request, str) or not 1 <= len(request) <= 128:
        return
    reply = {"type": "REM_TASK_RESULT", "request_id": request, "ok": False}
    owner, trust, root = conn.get("agent_address"), routes.get("trust_agent"), routes.get("rem_root")
    if (not conn.get("authenticated") or conn.get("session_sync_only") or not owner
            or not trust or not trust.is_admin(owner) or not root or not root.is_dir()):
        return await send_msg({**reply, "error": "Owner required"})
    if not conn.get("signed_commands"):
        data, error = authenticated_command_payload(
            data, owner, conn.get("recipient_address"), replay_check_for(conn, routes))
        if error:
            return await send_msg({**reply, "error": "Signature required"})
    if (data.get("type") == "REM_WORK" and data.get("request_id") == request
            and data.get("action") in ("bot_upload", "bot_commit")):
        try:
            staged = _attachment_piece(conn, owner, data)
        except ValueError:
            return await send_msg({**reply, "error": "Invalid attachment transfer"})
        if isinstance(staged, int):
            return await send_msg({**reply, "ok": True, "result": {"received": staged}})
        # Only the explicit, single-use commit can reach the usual Bot owner and file checks.
        data = {**data, "type": "REM_BOT_SAY", "files": staged}
    if data.get("type") == "REM_WORK" and data.get("request_id") == request:
        from ....rem import work
        try:
            submit = work.InitialSender(local_bot_sender(routes))
            result = await asyncio.to_thread(work.command, root, data, submit, requester=owner,
                                             storage=routes.get("bot_storage"), registry=routes.get("bot_registry"),
                                             host=routes.get("initial_delivery_host", ""))
        except (RemError, OSError, ValueError) as exc:
            if data.get("action") == "transcribe":
                from ....audio_asr import ASRLoginRequired, ASRUnavailable
                # Send only the recovery class, never provider details or recording data.
                code = "asr_invalid"
                if isinstance(exc, ASRUnavailable):
                    code = "asr_unavailable"
                elif isinstance(exc, ASRLoginRequired):
                    code = "asr_login"
                return await send_msg({**reply, "code": code, "error": "Transcription failed"})
            return await send_msg({**reply, "error": "Work command failed"})
        await send_msg({**reply, "ok": True, "result": result})
        if data.get("action") not in ("review", "mail_status", "transcribe", "outline_task"):
            await asyncio.to_thread(reader.owner_changed, root)
        return
    if data.get("type") == "REM_BOT_PROFILE" and data.get("request_id") == request:
        from ....rem.bots import owner_profile
        try:
            result = await asyncio.to_thread(owner_profile, root, data.get("bot"), data.get("edit"), routes=routes)
        except (RemError, OSError, ValueError):
            return await send_msg({**reply, "error": "Reload Bot settings"})
        await send_msg({**reply, "ok": True, "result": result})
        if "edit" in data:
            await asyncio.to_thread(reader.owner_changed, root)
        return
    if data.get("type") == "REM_BOT_STOP" and data.get("request_id") == request:
        from ..rem_http import stop_bot
        try:
            result = stop_bot(routes, data.get("bot"), data.get("turn_id"))
        except RemError:
            return await send_msg({**reply, "error": "Turn unavailable"})
        return await send_msg({**reply, "ok": True, "result": result})
    if data.get("type") == "REM_BOT_SAY" and data.get("request_id") == request:
        from ....rem import bots
        import re
        client_id = data.get("client_message_id")
        if "client_message_id" in data and not (isinstance(client_id, str) and re.fullmatch("[a-f0-9]{32}", client_id)):
            return await send_msg({**reply, "error": "Invalid message ID"})
        bot, text = data.get("bot"), data.get("text")
        if (not _text(bot, 128) or not bot.startswith("bots/") or not bots.SLUG.fullmatch(bot[5:])
                or not _text(text, 16000) or not text.strip() or not routes.get("ensure_bot_owner")):
            return await send_msg({**reply, "error": "Invalid message"})
        sid = "bot-" + bot[5:]
        try:
            if not await asyncio.to_thread(routes["ensure_bot_owner"], sid):
                raise RemError("Unknown Bot")
            from ....rem.work import with_files
            prompt = await asyncio.to_thread(with_files, root, text.strip(), data.get("files"))
            sender = local_bot_sender(routes, client_message_id=client_id,
                                      chat_text=text if not data.get("files") else None)
            result = await asyncio.to_thread(task_questions.say, root, sid, prompt, sender)
        except (RemError, OSError, ValueError):
            return await send_msg({**reply, "error": "Message unavailable"})
        return await send_msg({**reply, "ok": True, "result": result})
    if data.get("type") != "REM_TASK_ANSWER" or data.get("request_id") != request:
        return await send_msg({**reply, "error": "Invalid command"})
    try:
        result = await asyncio.to_thread(
            task_questions.answer_choice, root, data.get("choice"),
            bot_turn=local_bot_sender(routes) if routes.get("bot_turn") else None,
            ensure_owner=routes.get("ensure_bot_owner"))
    except (ValueError, RemError, OSError):
        return await send_msg({**reply, "error": "Refresh this question on the Host."})
    await send_msg({**reply, "ok": True, "result": result})
    await asyncio.to_thread(reader.owner_changed, root)
