"""Owner-only co rem snapshot and store queries over the existing authenticated OIP session."""

import asyncio
import json

from .connect import replay_check_for

# A bound, so a runaway notebook cannot become an unbounded frame -- but not below what real
# notebooks reach: the owner's remote page was 17 MiB when 16 refused it (#3699). The
# Host-relay budget is MAX_WEBSOCKET_MESSAGE_BYTES (256 MiB); O Chat names this number.
MAX_WIKI_BYTES = 64 * 1024 * 1024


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
        if not trust or not trust.is_admin(conn.get("agent_address")):
            response["error"] = "co rem is available only to the Host owner"
        elif root is None or not root.is_dir():
            response["error"] = "co rem is not available on this Host"
        elif data.get("op") == "reader":
            from ....rem.reader_api import APIError, read

            try:
                if type(data.get("version")) is not int or data["version"] != 1:
                    raise APIError(400, "version", "Expected REM API version 1.")
                result = await asyncio.to_thread(read, root, data.get("resource"), data.get("params", {}), remote=True)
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
