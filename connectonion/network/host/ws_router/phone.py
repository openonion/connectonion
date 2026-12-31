"""
Purpose: The frames between this Host and the owner's paired phone (OpenOnion Auth)
LLM-Note:
  Dependencies: imports from [..phones] | imported by [.session] | tested by [tests/unit/test_phone_approvals.py]
  Data flow: sealed socket → PHONE_PAIR | PHONE_WATCH | PHONE_ANSWER | PHONE_PUSH | PHONE_LEAVE → PHONE_RESULT, and PHONE_QUESTIONS whenever the open questions change
  Integration: no CONNECT: the seal already proves which phone it is (conn["sealed_by"]), and a phone gets no session, no chat and no admin rights
  Errors: every refusal is a PHONE_RESULT with a code the app knows
"""

import asyncio
import logging

from ..phones import PhoneError

FRAMES = ("PHONE_PAIR", "PHONE_WATCH", "PHONE_ANSWER", "PHONE_PUSH", "PHONE_LEAVE")
LOOK_SECONDS = 0.5

logger = logging.getLogger(__name__)


async def _watch(phones, phone, send_msg):
    """Send the open questions now, and again each time they change."""
    shown = None
    while True:
        # A phone that says "connected" must also be told what is asked, so a look
        # that fails is tried again and never ends the watch.
        try:
            paired, questions = phones.paired(phone) is not None, phones.questions()
        except Exception:
            logger.exception("Could not read the open questions for a phone")
            await asyncio.sleep(LOOK_SECONDS)
            continue
        if not paired:
            await send_msg({"type": "PHONE_RESULT", "ok": False, "code": "unpaired",
                            "error": "This phone is not paired with this computer."})
            return
        ids = [question["id"] for question in questions]
        if ids != shown:
            shown = ids
            await send_msg({"type": "PHONE_QUESTIONS", "questions": questions, "name": phones.name})
        await asyncio.sleep(LOOK_SECONDS)


async def handle_phone(data, send_msg, conn, route_handlers):
    """Answer one frame. Returns the watching task when the phone starts to watch."""
    request, phone, phones = data.get("request_id"), conn.get("sealed_by"), route_handlers.get("phones")
    reply = {"type": "PHONE_RESULT", "request_id": request if isinstance(request, str) else None}

    async def refuse(code, message):
        await send_msg({**reply, "ok": False, "code": code, "error": message})

    if phones is None:
        return await refuse("unavailable", "This Host doesn't take answers from a phone.")
    if not phone:
        return await refuse("unsealed", "Open a sealed connection first.")
    kind = data["type"]
    try:
        if kind == "PHONE_PAIR":
            result = await asyncio.to_thread(phones.pair, phone, data)
            return await send_msg({**reply, "ok": True, "result": result})
        if phones.paired(phone) is None:
            raise PhoneError("unpaired", "This phone is not paired with this computer.")
        if kind == "PHONE_WATCH":
            await send_msg({**reply, "ok": True})
            if data.get("probe") is True:
                return
            return asyncio.create_task(_watch(phones, phone, send_msg))
        if kind == "PHONE_ANSWER":
            if data.get("decline_choice") is True and "answer" not in data:
                await asyncio.to_thread(phones.decline_choice, phone, data.get("question"))
            else:
                await asyncio.to_thread(phones.answer, phone, data)
        elif kind == "PHONE_PUSH":
            await asyncio.to_thread(phones.set_push, phone, data.get("platform"), data.get("token"))
        else:
            await asyncio.to_thread(phones.leave, phone)
        await send_msg({**reply, "ok": True})
    except PhoneError as error:
        await refuse(error.code, str(error))
