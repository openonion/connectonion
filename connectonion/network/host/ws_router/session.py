"""
Purpose: Run one client session — read loop, per-type dispatch, lifecycle of forward + ping tasks
LLM-Note:
  Dependencies: imports from [.connect, .agent_io, .exec, .mode, .ping, ...trust.ws_admin, asyncio, uuid, rich.console] | imported by [.__init__ as the only public symbol]
  Data flow: recv → verify every v2 application command → first CONNECT auth or equivalent authenticated relay reattach → dispatch INPUT/EXEC/mode_change/INTERRUPT/admin/runtime/PROXY_ATTACH/PROXY_STREAM frames → bounded response → cancel spawned tasks on close
  State/Effects: per-call local state — conn dict, active_io, forward_task, ping_task, proxy_channel | mutates conn via handle_connect | spawns asyncio Tasks (forward + ping) cancelled in finally | an attached laptop share is registered on PROXY_ATTACH and detached in finally
  Integration: OIP mode_change uses .mode durable authority; interrupt requires registered active IO; signed-command clients execute only verified payload copies
  Performance: single-reader of recv_msg | O(1) per-message dispatch | bounded local state
  Errors: recv_msg returning None → exit loop normally | other exceptions propagate out (transport-level errors, programmer bugs)
"""
import asyncio
import uuid

from rich.console import Console

from ...trust.ws_admin import handle_admin_message, handle_onboard_submit
from ..provider_permissions import ProviderPermissionError, commit_provider_permission
from .agent_io import start_agent, start_provider_workroom_turn
from ..revocation import REVOKED, lost_access
from .connect import (
    establish_connection,
    handle_authenticated_reconnect,
    handle_connect,
    replay_check_for,
)
from .exec import run_exec
from .mode import handle_mode_change
from .phone import FRAMES as PHONE_FRAMES, handle_phone
from .ping import ping_loop
from .proxy import attach_proxy, detach_proxy
from ..file_inbox import receive_file
from .remote_browser import run_remote_browser

console = Console()

# All a paired reader may send once connected. ONBOARD_SUBMIT stays: a new code
# from the owner may give the same device more.
READER_FRAMES = {"WIKI_READ", "PONG", "ONBOARD_SUBMIT"}


def _access_revoked(conn, trust_agent, blacklist):
    """Check local trust files on each frame without repeating onboarding/LLM."""
    address = conn["agent_address"]
    if blacklist and address in blacklist:
        return True, "blocked"
    if "trust_level" not in conn:
        return False, None
    # Reconnect after any downgrade to establish the reduced authorization
    # context; cached admin flags must never outlive an admin grant.
    return lost_access(trust_agent, address, conn["trust_level"])


# How long a removed or blocked person can keep an idle connection.
REVOKE_CHECK_SECONDS = 1
_ACCESS_CHANGED = {"type": None}


def _trust_stamp(trust_agent):
    """Changes when a trust list does, whoever wrote it: this Host or `co trust`."""
    from ...trust.tools import list_file

    co_dir = getattr(trust_agent, "_co_dir", None)
    stamp = []
    for name in ("blocklist", "contacts", "whitelist", "admins", "readers"):
        try:
            stat = list_file(name, co_dir).stat()
            stamp.append((stat.st_mtime_ns, stat.st_size, stat.st_ino))
        except OSError:
            stamp.append(None)
    return stamp


class _Frames:
    """The client's frames, interrupted by _ACCESS_CHANGED when a trust list changes.

    Access is checked on every frame, but someone who only listens sends none: a
    blocked person went on receiving the answer to a running turn until their next
    heartbeat, up to 30 seconds later (#3269). Between frames, look at the lists.
    """

    def __init__(self, recv_msg, conn, trust_agent):
        self._recv, self._conn, self._trust = recv_msg, conn, trust_agent
        self._lists = None
        self._reader = None

    async def next(self):
        # One read stays open across list changes: cancelling it could drop a
        # frame that is arriving at that moment.
        if self._reader is None:
            self._reader = asyncio.ensure_future(self._recv())
        while True:
            done, _ = await asyncio.wait({self._reader}, timeout=REVOKE_CHECK_SECONDS)
            if done:
                reader, self._reader = self._reader, None
                return reader.result()
            if self._trust is None or not self._conn.get("authenticated"):
                continue
            lists = _trust_stamp(self._trust)
            if lists != self._lists:
                self._lists = lists
                return _ACCESS_CHANGED

    async def close(self):
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)


def _stop_requester_turns(registry, address):
    """Stop this requester's work across sessions, including other sockets."""
    for sid in registry.list_active():
        active = registry.get(sid)
        if active and active.owner == address:
            active.io.request_interrupt()


async def _watch_provider_station(station, send_msg):
    """Deliver the terminal's durable provider events to its paired Work Room."""
    offset = 0
    while True:
        events, offset = await asyncio.to_thread(station.events_since, offset)
        for event in events:
            if event.get("type") in {
                "provider_invocation", "provider_activity", "provider_message",
                "provider_artifact",
            }:
                await send_msg({**event, "session_id": station.session_id})
        for event in events:
            if event.get("type") == "provider_session":
                await send_msg({**event, "session_id": station.session_id})
        await asyncio.sleep(0.3)


async def _send_provider_interrupt_ack(
    send_msg,
    *,
    request_id: str,
    invocation_id: str | None,
    accepted: bool,
    state_revision: int | None = None,
    reason: str | None = None,
):
    """Reply to one modern scoped Stop without exposing provider internals."""
    frame = {
        "type": "PROVIDER_INTERRUPT_ACK",
        "requestId": request_id,
        "invocationId": invocation_id,
        "accepted": accepted,
    }
    if (
        not isinstance(state_revision, bool)
        and isinstance(state_revision, int)
        and state_revision > 0
    ):
        frame["stateRevision"] = state_revision
    if reason:
        frame["reason"] = reason
    await send_msg(frame)


async def _send_provider_input_ack(
    send_msg,
    *,
    request_id: str,
    invocation_id: str | None,
    accepted: bool,
    state_revision: int | None = None,
    reason: str | None = None,
):
    """Reply to one direct Codex Work Room message without exposing internals."""
    frame = {
        "type": "PROVIDER_INPUT_ACK",
        "requestId": request_id,
        "invocationId": invocation_id,
        "accepted": accepted,
    }
    if (
        not isinstance(state_revision, bool)
        and isinstance(state_revision, int)
        and state_revision > 0
    ):
        frame["stateRevision"] = state_revision
    if reason:
        frame["reason"] = reason
    await send_msg(frame)


async def _send_provider_permission_ack(
    send_msg,
    *,
    request_id: str,
    invocation_id: str | None,
    accepted: bool,
    state_revision: int | None = None,
    provider_permission: dict | None = None,
    reason: str | None = None,
):
    """Settle one revision-bound Work Room provider-profile request."""
    frame = {
        "type": "PROVIDER_PERMISSION_ACK",
        "requestId": request_id,
        "invocationId": invocation_id,
        "accepted": accepted,
    }
    if (
        not isinstance(state_revision, bool)
        and isinstance(state_revision, int)
        and state_revision > 0
    ):
        frame["stateRevision"] = state_revision
    if provider_permission is not None:
        frame["providerPermission"] = provider_permission
    if reason:
        frame["reason"] = reason
    await send_msg(frame)


async def run_ws_session(send_msg, recv_msg, *, route_handlers, storage, registry, trust, blacklist=None, whitelist=None, enable_ping=True, transport="unknown", sealed_by=None):
    """Run one client session from connect to disconnect.

    Reads frames, dispatches by type, cleans up on close. Used by both the
    direct ASGI WebSocket path and the relay-routed path, each providing its
    own send_msg/recv_msg adapters.

    ``sealed_by`` is the address that opened the seal this session runs
    inside, or None on a bare socket. Inside a seal the CONNECT must be signed
    by that same address and the replay ledger is not consulted: nobody else
    can put a frame on this socket, so there is nothing for it to catch.
    """
    conn = {"authenticated": False, "agent_address": None, "session_id": None,
            "session": None, "signed_commands": False, "recipient_address": None,
            "transport": transport, "sealed_by": sealed_by}
    active_io = None
    forward_task = None
    session_watch_task = None
    station_watch_task = None
    phone_task = None
    exec_tasks = set()
    # The laptop share attached on this socket, if any. It lives exactly as
    # long as the socket: registered on PROXY_ATTACH, detached in finally.
    proxy_channel = None
    # Files arriving on this socket (`co send`); the staging file closes with it.
    file_receiver = None
    ping_task = asyncio.create_task(ping_loop(send_msg)) if enable_ping else None
    control_task = None
    if route_handlers.get('control_center') is not None:
        from .control_center import watch_control_center
        control_task = asyncio.create_task(watch_control_center(
            send_msg, conn, route_handlers['control_center']))

    # This connection as one viewer of its session (#1606). Registered under
    # whichever session it is authenticated to, so a turn started from another
    # device streams here too; None when the Host was built without a table.
    viewers = route_handlers.get("viewers")
    viewer = None
    if viewers is not None:
        from ..session import Viewer
        viewer = Viewer(send_msg=send_msg, conn=conn)
    watching = None
    # The io this connection last took from `viewer.io`. Adopt a turn another
    # device started once, when it is handed over, not on every frame: the
    # viewer also keeps the io of a turn that has since ended, and adopting it
    # again replaced a Work Room turn this connection started afterwards, so
    # Stop, steer and approvals went to a turn that was already over.
    adopted_io = None

    def track_viewer():
        nonlocal watching
        if viewer is None:
            return
        sid = conn.get("session_id") if conn.get("authenticated") else None
        if sid == watching:
            return
        if watching:
            viewers.discard(watching, viewer)
        if sid:
            viewers.add(sid, viewer)
        watching = sid

    frames = _Frames(recv_msg, conn, route_handlers.get("trust_agent"))
    try:
        while True:
            data = await frames.next()
            if data is None:
                # recv_msg returns None on client close or relay-side timeout.
                break

            track_viewer()
            # A turn another device started hands this viewer its io, so an
            # approval, answer or stop sent from here reaches that turn.
            if viewer is not None and viewer.io is not adopted_io:
                adopted_io = viewer.io
                if adopted_io is not None:
                    active_io = adopted_io

            msg_type = data.get("type")
            revoked = False
            if conn.get("authenticated"):
                revoked, level = _access_revoked(conn, route_handlers.get("trust_agent"), blacklist)
                if level is not None:
                    conn["trust_level"] = level
            if revoked:
                _stop_requester_turns(registry, conn["agent_address"])
                conn["authenticated"] = False
                await send_msg({
                    "type": "ERROR",
                    "code": "ACCESS_REVOKED",
                    "message": REVOKED,
                })
                return "ACCESS_REVOKED"
            if data is _ACCESS_CHANGED:
                continue   # another person's entry, or this one gained access

            # CONNECT establishes the identity and protocol capabilities for
            # this socket. Letting a second CONNECT overwrite that state makes
            # it possible to downgrade an authenticated v2 connection to v1
            # and then inject unsigned commands. Reauthentication belongs on a
            # fresh transport, with fresh per-connection state.
            if msg_type == "CONNECT" and conn.get("authenticated"):
                await handle_authenticated_reconnect(
                    data, send_msg, conn, route_handlers, storage, registry,
                    trust, blacklist, whitelist,
                )
                track_viewer()
                continue

            if conn.get("rem_only") and msg_type not in READER_FRAMES:
                await send_msg({"type": "ERROR", "code": "read_only",
                                "message": "forbidden: this device can only read co rem",
                                "request_id": data.get("request_id"), "retryable": False})
                continue

            # A v2 CONNECT signs the capability that enables this gate. Keep the
            # few transport/authentication frames outside it; every application
            # command, including approval and ask-user responses forwarded below,
            # must be signed and is replaced with the verified payload before use.
            exempt = {"CONNECT", "PONG", "SESSION_STATUS", "ONBOARD_SUBMIT"}
            if (conn.get("authenticated") and conn.get("signed_commands")
                    and msg_type not in exempt):
                from ..auth import authenticated_command_payload

                signed_frame = data
                verified, command_error = authenticated_command_payload(
                    data, conn["agent_address"], conn.get("recipient_address"),
                    replay_check_for(conn, route_handlers),
                )
                if command_error:
                    await send_msg({"type": "ERROR", "message": command_error})
                    continue
                # ADMIN handlers independently authenticate their frame. Preserve
                # that envelope while replacing every actionable top-level field
                # with its verified copy. Other handlers only need the payload.
                if (msg_type or "").startswith("ADMIN_"):
                    data = {
                        **verified,
                        "payload": verified,
                        "from": signed_frame.get("from"),
                        "signature": signed_frame.get("signature"),
                    }
                elif msg_type == "FILE_CHUNK":
                    # The signature covers the chunk's sha256, not its megabyte
                    # of base64: signing and verifying the bytes themselves cost
                    # more than sealing them. file_inbox checks the digest.
                    data = {**verified, "data": signed_frame.get("data")}
                else:
                    data = verified
                msg_type = data.get("type")
            if msg_type not in ("CONNECT", "INPUT", "SESSION_STATUS", "PONG", "FILE_CHUNK"):
                console.print(f"[dim]← recv: {msg_type}[/dim]")

            if msg_type == "PONG":
                # Client heartbeat — refresh registry's last-active timestamp.
                if conn.get("session_id"):
                    registry.update_ping(conn["session_id"])

            elif msg_type == "SESSION_STATUS":
                # A live connection already has a verified identity. A temporary
                # status-only socket must independently sign the query as a v2
                # command. In either case, a caller only sees its own active
                # session; every other case has the same not_found answer so the
                # endpoint is not an existence oracle (#766).
                requester = conn.get("agent_address") if conn.get("authenticated") else None
                sid = (data.get("session") or {}).get("session_id")
                if requester is None:
                    from ..auth import authenticated_command_payload

                    metadata = route_handlers.get("agent_metadata") or {}
                    verified, status_error = authenticated_command_payload(
                        data, data.get("from"), metadata.get("address"),
                        route_handlers.get("replay"),
                    )
                    if (status_error or "").startswith("misconfigured:"):
                        await send_msg({"type": "ERROR", "message": status_error})
                        continue
                    if status_error is None:
                        requester = data.get("from")
                        sid = verified.get("session_id")

                active = registry.get(sid) if requester and sid else None
                owner = getattr(active, "owner", None) if active else None
                status = active.status if active and owner == requester else "not_found"
                await send_msg({"type": "SESSION_STATUS", "session_id": sid, "status": status})

            elif msg_type == "PROVIDER_STATION_ATTACH":
                station = route_handlers.get("provider_station")
                request_id = data.get("request_id") or data.get("requestId")
                pairing_code = data.get("pairingCode")
                accepted = (
                    conn.get("authenticated")
                    and station is not None
                    and isinstance(request_id, str) and 0 < len(request_id) <= 128
                    and isinstance(pairing_code, str) and 0 < len(pairing_code) <= 128
                )
                result = (
                    await asyncio.to_thread(station.attach, conn["agent_address"], pairing_code)
                    if accepted else {"accepted": False, "reason": "invalid_request"}
                )
                await send_msg({
                    "type": "PROVIDER_STATION_ATTACH_ACK",
                    "requestId": request_id if isinstance(request_id, str) else "",
                    "request_id": request_id if isinstance(request_id, str) else "",
                    **result,
                })

            elif msg_type == "PROVIDER_CONTROL":
                station = route_handlers.get("provider_station")
                request_id = data.get("request_id") or data.get("requestId")
                revision = data.get("stateRevision")
                action = data.get("action")
                valid = (
                    conn.get("authenticated") and station is not None
                    and isinstance(request_id, str) and 0 < len(request_id) <= 128
                    and data.get("sessionId") == conn.get("session_id") == station.session_id
                    and isinstance(revision, int) and not isinstance(revision, bool)
                    and revision > 0
                    and action in {"take", "release"}
                )
                result = {"accepted": False, "reason": "invalid_request"}
                if valid:
                    method = station.take_control if action == "take" else station.release_control
                    result = await asyncio.to_thread(method, conn["agent_address"], revision)
                await send_msg({
                    "type": "PROVIDER_CONTROL_ACK",
                    "requestId": request_id if isinstance(request_id, str) else "",
                    "request_id": request_id if isinstance(request_id, str) else "",
                    "action": action if action in {"take", "release"} else "",
                    **result,
                })

            elif msg_type in {
                "SESSION_SYNC", "SESSION_GET", "SESSION_WATCH", "SESSION_UPDATE"
            }:
                if not conn.get("authenticated") or not conn.get("session_sync"):
                    await send_msg({
                        "type": "ERROR",
                        "code": "unsupported_extension",
                        "message": "session-sync/0.1 was not negotiated",
                        "request_id": data.get("request_id"),
                        "retryable": False,
                    })
                    continue

                # Compatibility clients may negotiate only session-sync/0.1
                # while leaving legacy application frames unsigned. Session
                # Sync still carries owner-visible history, so authenticate
                # every extension command independently before dispatch.
                if not conn.get("signed_commands"):
                    from ..auth import authenticated_command_payload

                    data, command_error = authenticated_command_payload(
                        data, conn["agent_address"], conn.get("recipient_address"),
                        route_handlers.get("replay"),
                    )
                    if command_error:
                        await send_msg({
                            "type": "ERROR",
                            "code": "unauthorized",
                            "message": command_error,
                            "request_id": (
                                data.get("request_id")
                                if isinstance(data, dict)
                                else None
                            ),
                            "retryable": False,
                        })
                        continue
                    msg_type = data.get("type")
                from .session_sync import (
                    handle_session_get,
                    handle_session_sync,
                    handle_session_update,
                    start_session_watch,
                )

                if msg_type == "SESSION_SYNC":
                    await handle_session_sync(
                        data, send_msg, storage, conn["agent_address"]
                    )
                elif msg_type == "SESSION_GET":
                    await handle_session_get(
                        data, send_msg, storage, conn["agent_address"]
                    )
                elif msg_type == "SESSION_UPDATE":
                    await handle_session_update(
                        data, send_msg, storage, conn["agent_address"]
                    )
                else:
                    if session_watch_task and not session_watch_task.done():
                        session_watch_task.cancel()
                        try:
                            await session_watch_task
                        except asyncio.CancelledError:
                            pass
                    session_watch_task = await start_session_watch(
                        data, send_msg, storage, conn["agent_address"]
                    )

            elif msg_type == "ONBOARD_SUBMIT":
                if conn.get("sealed_by") and data.get("from") != conn["sealed_by"]:
                    # Inside a seal the ledger is not consulted, so a captured
                    # ONBOARD_SUBMIT from another identity must be refused on
                    # the peer's name alone: a successful onboard would finish
                    # the stashed CONNECT as that other identity.
                    await send_msg({"type": "ERROR", "message": "unauthorized: ONBOARD_SUBMIT is not signed by the sealed peer"})
                    continue
                agent_address = await handle_onboard_submit(data, send_msg, route_handlers, conn)
                # Pop the stashed CONNECT only on a successful onboard: a failed one
                # (e.g. wrong invite code) keeps it so a retry on the same socket can
                # still complete the interrupted CONNECT.
                if agent_address:
                    # The onboard verified a fresh signature and promoted the caller, but
                    # the host blacklist is an absolute deny, not a trust LEVEL, and onboarding
                    # must not bypass it — a blacklisted client could otherwise pass the trust
                    # gate by submitting a valid invite/payment (handle_onboard_submit checks
                    # trust_agent.is_blocked, a different list from the host blacklist param).
                    # Re-apply it (the signature is already verified) before finishing CONNECT.
                    # whitelist is an allow-bypass (auth.py grants an instant allow on a match
                    # but never denies non-members), so it is correctly absent here: a non-
                    # whitelisted client that onboarded to "contact" should be admitted.
                    if blacklist and agent_address in blacklist:
                        await send_msg({"type": "ERROR", "message": "forbidden: blacklisted"})
                    else:
                        pending_connect = conn.pop("pending_connect", None)
                        if pending_connect:
                            # Finish the CONNECT the trust gate interrupted: the client
                            # is a contact now and resumes its input once CONNECTED lands.
                            result = await establish_connection(
                                pending_connect, agent_address, send_msg, conn, storage, registry,
                                route_handlers, on_authenticated=track_viewer,
                            )
                            if result:
                                active_io, forward_task = result
                            track_viewer()
            elif msg_type and msg_type.startswith("ADMIN_"):
                await handle_admin_message(data, send_msg, route_handlers, conn)

            elif msg_type == 'CONTROL_CENTER_COMMAND':
                from .control_center import handle_control_center
                await handle_control_center(data, send_msg, conn, route_handlers)

            elif msg_type in ("REM_TASK_ANSWER", "REM_BOT_SAY", "REM_BOT_STOP", "REM_BOT_PROFILE", "REM_WORK"):
                from .rem import handle_rem_answer
                await handle_rem_answer(data, send_msg, conn, route_handlers)

            elif msg_type in ("REM_DRAFT_APPROVE", "REM_DRAFT_UNDO", "REM_DRAFT_EDIT"):
                from .rem import handle_rem_draft
                await handle_rem_draft(data, send_msg, conn, route_handlers)

            elif msg_type in PHONE_FRAMES:
                watching_phone = await handle_phone(data, send_msg, conn, route_handlers)
                if watching_phone is not None:
                    if phone_task is not None:
                        phone_task.cancel()
                    phone_task = watching_phone

            elif msg_type == "WIKI_READ":
                from .rem import handle_rem_read
                await handle_rem_read(data, send_msg, conn, route_handlers)

            elif msg_type == "CONNECT":
                # First message: auth + session merge + maybe reattach to a running agent.
                # Joins the session's viewers as soon as the identity is
                # verified, not after the Home snapshot: see establish_connection.
                result = await handle_connect(data, send_msg, conn, route_handlers, storage, registry, trust, blacklist, whitelist,
                                              on_authenticated=track_viewer)
                if result:
                    active_io, forward_task = result
                station = route_handlers.get("provider_station")
                if (station is not None and conn.get("authenticated")
                        and conn.get("session_id") == station.session_id
                        and station_watch_task is None):
                    station_watch_task = asyncio.create_task(
                        _watch_provider_station(station, send_msg)
                    )
                # Now, not at the next frame: a turn started on another device
                # in between would otherwise never reach this one.
                track_viewer()

            elif msg_type == "INPUT":
                if route_handlers.get("provider_station") is not None:
                    await send_msg({"type": "ERROR", "code": "provider_station_only", "message": "Use the Claude Work Room"})
                    continue
                # If a running agent already owns this session, route INPUT as
                # mid-execution runtime input. Otherwise spawn a fresh agent.
                sid = conn.get("session_id")
                existing = registry.get(sid) if conn.get("authenticated") and sid else None
                bot_input = sid and sid.startswith("bot-") and conn.get("authenticated") and route_handlers.get("bot_turn")
                if bot_input:
                    from .agent_io import verified_prompt
                    from ..session.storage import session_owner
                    from ....rem.task_questions import chat_question, record_chat_answer
                    from ....rem.files import RemError
                    trust_agent = route_handlers.get("trust_agent")
                    owner = conn.get("agent_address")
                    if not owner or not trust_agent or not trust_agent.is_admin(owner) or session_owner(storage.get(sid)) != owner:
                        await send_msg({"type": "ERROR", "message": "Bot session requires its owner"})
                        continue
                    prompt, error = verified_prompt(data, route_handlers)
                    if error or not isinstance(prompt, str) or not prompt.strip():
                        await send_msg({"type": "ERROR", "message": error or "prompt required"})
                        continue
                    try:
                        question = await asyncio.to_thread(chat_question, route_handlers["rem_root"], sid)
                    except RemError as error:
                        console.print(f"Could not read Bot question: {error}")
                        question = None
                    data = {"prompt": prompt, "images": data.get("images"), "files": data.get("files")}
                if existing and existing.status == "running":
                    prompt = data.get("prompt")
                    if not prompt:
                        await send_msg({"type": "ERROR", "message": "prompt required"})
                    else:
                        rid = str(uuid.uuid4())
                        accepted = existing.io.push_runtime_input({
                            "type": "RUNTIME_INPUT", "id": rid, "prompt": prompt,
                        })
                        if accepted is not False:
                            console.print(f"[yellow]↳ RUNTIME_INPUT[/yellow] session={sid[:8]}... prompt={prompt[:50]}...")
                            await send_msg({"type": "RUNTIME_INPUT_ACK", "session_id": sid, "id": rid})
                            if bot_input and question:
                                await asyncio.to_thread(record_chat_answer, route_handlers["rem_root"], question, prompt)
                        else:
                            await send_msg({
                                "type": "ERROR",
                                "code": "RUNTIME_INPUT_REJECTED",
                                "message": "running turn is not accepting runtime input; retry after OUTPUT",
                                "session_id": sid,
                                "retryable": True,
                            })
                else:
                    result = await start_agent(data, send_msg, conn, route_handlers, storage, registry)
                    if result:
                        active_io, forward_task = result
                        if bot_input and question:
                            await asyncio.to_thread(record_chat_answer, route_handlers["rem_root"], question, prompt)

            elif msg_type == "EXEC":
                if route_handlers.get("provider_station") is not None:
                    await send_msg({"type": "ERROR", "code": "provider_station_only", "message": "Use the Claude Work Room"})
                    continue
                # Direct tool execution — no LLM, no session. Auth is the same
                # gate as INPUT; each EXEC runs as its own task so a slow tool
                # (long shell command) never blocks this read loop or other EXECs.
                if not conn["authenticated"]:
                    await send_msg({"type": "ERROR", "message": "authenticate first (send CONNECT)"})
                else:
                    # conn has held the caller's address since CONNECT. Nothing
                    # asked it, so any authenticated connection could run any
                    # whitelisted tool (#653).
                    task = asyncio.create_task(
                        run_exec(data, send_msg, route_handlers, conn["agent_address"]))
                    exec_tasks.add(task)
                    task.add_done_callback(exec_tasks.discard)

            elif msg_type == "PROXY_ATTACH":
                if proxy_channel is not None:
                    await send_msg({
                        "type": "ERROR",
                        "message": "a share is already attached on this connection",
                    })
                else:
                    proxy_channel = await attach_proxy(data, send_msg, conn, route_handlers)

            elif msg_type == "PROXY_STREAM":
                if proxy_channel is None:
                    await send_msg({
                        "type": "ERROR",
                        "message": "no share attached (send PROXY_ATTACH first)",
                    })
                else:
                    await proxy_channel.receive(data)

            elif msg_type in ("FILE_OFFER", "FILE_CHUNK"):
                file_receiver = await receive_file(data, send_msg, conn, route_handlers, file_receiver)

            elif msg_type == "REMOTE_BROWSER":
                if not conn["authenticated"]:
                    await send_msg({
                        "type": "ERROR",
                        "message": "authenticate first (send CONNECT)",
                    })
                else:
                    task = asyncio.create_task(
                        run_remote_browser(
                            data,
                            send_msg,
                            route_handlers,
                            requester_address=conn["agent_address"],
                            transport=conn["transport"],
                        )
                    )
                    exec_tasks.add(task)
                    task.add_done_callback(exec_tasks.discard)

            elif msg_type == "mode_change":
                await handle_mode_change(
                    data, send_msg, conn, route_handlers, storage, registry
                )

            elif msg_type == "INTERRUPT":
                sid = conn.get("session_id")
                registered = registry.get(sid) if sid else None
                if (
                    not active_io
                    or not registered
                    or registered.status != "running"
                    or registered.io is not active_io
                ):
                    await send_msg({
                        "type": "ERROR",
                        "message": "interrupt requires an active turn",
                    })
                    continue
                request_interrupt = getattr(active_io, "request_interrupt", None)
                if request_interrupt is None:
                    active_io.send_to_agent(data)
                else:
                    request_interrupt()

            elif msg_type == "PROVIDER_INTERRUPT":
                invocation_id = data.get("invocationId")
                request_id = data.get("requestId")
                state_revision = data.get("stateRevision")
                # Older browser clients used the unacknowledged frame. Keep
                # their existing behavior during a rolling upgrade, but require
                # a bounded correlation id before claiming an acknowledgement.
                legacy_request = request_id is None
                if not legacy_request and (
                    not isinstance(request_id, str)
                    or not request_id
                    or len(request_id) > 128
                ):
                    await _send_provider_interrupt_ack(
                        send_msg,
                        request_id="",
                        invocation_id=invocation_id if isinstance(invocation_id, str) else None,
                        accepted=False,
                        reason="invalid_request",
                    )
                    continue
                if state_revision is not None and (
                    isinstance(state_revision, bool)
                    or not isinstance(state_revision, int)
                    or state_revision < 1
                ):
                    if not legacy_request:
                        await _send_provider_interrupt_ack(
                            send_msg,
                            request_id=request_id,
                            invocation_id=(
                                invocation_id
                                if isinstance(invocation_id, str)
                                else None
                            ),
                            accepted=False,
                            reason="invalid_revision",
                        )
                    else:
                        await send_msg({
                            "type": "ERROR",
                            "message": "provider stop requires a valid state revision",
                        })
                    continue
                sid = conn.get("session_id")
                registered = registry.get(sid) if sid else None
                if (
                    not isinstance(invocation_id, str)
                    or not invocation_id
                    or len(invocation_id) > 512
                    or not active_io
                    or not registered
                    or registered.status != "running"
                    or registered.io is not active_io
                ):
                    if legacy_request:
                        await send_msg({
                            "type": "ERROR",
                            "message": "provider stop requires the exact active provider run",
                        })
                    else:
                        await _send_provider_interrupt_ack(
                            send_msg,
                            request_id=request_id,
                            invocation_id=invocation_id if isinstance(invocation_id, str) else None,
                            accepted=False,
                            reason="not_active",
                        )
                    continue
                request_provider_interrupt = getattr(
                    active_io, "request_provider_interrupt", None,
                )
                result = (
                    request_provider_interrupt(invocation_id, state_revision)
                    if callable(request_provider_interrupt)
                    else False
                )
                accepted = bool(result)
                acknowledged_revision = getattr(result, "state_revision", None)
                reason = getattr(result, "reason", None)
                if legacy_request:
                    if not accepted:
                        await send_msg({
                            "type": "ERROR",
                            "message": "provider stop requires the exact active provider run",
                        })
                    continue
                await _send_provider_interrupt_ack(
                    send_msg,
                    request_id=request_id,
                    invocation_id=invocation_id,
                    accepted=accepted,
                    state_revision=acknowledged_revision,
                    reason=None if accepted else (reason or "not_active"),
                )

            elif msg_type == "PROVIDER_INPUT":
                station = route_handlers.get("provider_station")
                if station is not None and not station.can_continue(conn.get("agent_address"), conn.get("session_id")):
                    await _send_provider_input_ack(
                        send_msg,
                        request_id=data.get("requestId") if isinstance(data.get("requestId"), str) else "",
                        invocation_id=data.get("invocationId") if isinstance(data.get("invocationId"), str) else None,
                        accepted=False,
                        reason="terminal_owns_session",
                    )
                    continue
                invocation_id = data.get("invocationId")
                request_id = data.get("requestId")
                state_revision = data.get("stateRevision")
                text = data.get("text")
                if (
                    not isinstance(request_id, str)
                    or not request_id
                    or len(request_id) > 128
                    or not isinstance(invocation_id, str)
                    or not invocation_id
                    or len(invocation_id) > 512
                    or not isinstance(text, str)
                    or not text.strip()
                    or len(text) > 12_000
                    or isinstance(state_revision, bool)
                    or not isinstance(state_revision, int)
                    or state_revision < 1
                ):
                    await _send_provider_input_ack(
                        send_msg,
                        request_id=request_id if isinstance(request_id, str) else "",
                        invocation_id=invocation_id if isinstance(invocation_id, str) else None,
                        accepted=False,
                        reason="invalid_request",
                    )
                    continue
                sid = conn.get("session_id")
                registered = registry.get(sid) if sid else None
                request_provider_input = getattr(active_io, "request_provider_input", None)
                if (
                    active_io
                    and registered
                    and registered.status == "running"
                    and registered.io is active_io
                    and callable(request_provider_input)
                ):
                    result = request_provider_input(
                        invocation_id,
                        state_revision,
                        text,
                        request_id,
                    )
                    if not result:
                        await _send_provider_input_ack(
                            send_msg,
                            request_id=request_id,
                            invocation_id=invocation_id,
                            accepted=False,
                            state_revision=getattr(result, "state_revision", None),
                            reason=getattr(result, "reason", "not_active"),
                        )
                    # A queued mailbox item is not an accepted Codex turn.
                    # The native adapter emits the positive ACK only after its
                    # matching ``turn/steer`` succeeds, so the browser retains
                    # its draft if a terminal race prevents delivery.
                    continue

                started, reason = await start_provider_workroom_turn(
                    data,
                    send_msg,
                    conn,
                    route_handlers,
                    storage,
                    registry,
                )
                if started is None:
                    await _send_provider_input_ack(
                        send_msg,
                        request_id=request_id,
                        invocation_id=invocation_id,
                        accepted=False,
                        reason=reason or "not_active",
                    )
                    continue
                active_io, forward_task, _state_revision = started
                # A terminal continuation is similarly acknowledged by the
                # native adapter only after ``thread/resume`` + ``turn/start``
                # succeed. Starting a Host worker is deliberately not enough
                # to let the composer clear its unsent text.

            elif msg_type == "PROVIDER_PERMISSION_CHANGE":
                request_id = data.get("requestId")
                invocation_id = data.get("invocationId")
                try:
                    committed = await asyncio.to_thread(
                        commit_provider_permission,
                        storage,
                        conn.get("session_id"),
                        conn.get("agent_address"),
                        invocation_id,
                        data.get("stateRevision"),
                        data.get("optionId"),
                        request_id=request_id,
                        confirm_risk=data.get("confirmRisk") is True,
                    )
                except ProviderPermissionError as exc:
                    await _send_provider_permission_ack(
                        send_msg,
                        request_id=request_id if isinstance(request_id, str) else "",
                        invocation_id=invocation_id if isinstance(invocation_id, str) else None,
                        accepted=False,
                        reason=exc.code,
                    )
                    continue
                except Exception:
                    await _send_provider_permission_ack(
                        send_msg,
                        request_id=request_id if isinstance(request_id, str) else "",
                        invocation_id=invocation_id if isinstance(invocation_id, str) else None,
                        accepted=False,
                        reason="unavailable",
                    )
                    continue
                await _send_provider_permission_ack(
                    send_msg,
                    request_id=request_id,
                    invocation_id=invocation_id,
                    accepted=True,
                    state_revision=committed["stateRevision"],
                    provider_permission=committed["providerPermission"],
                )
                # Other readers and a same-tab reconnect consume the same
                # canonical lifecycle event. The requesting React client has
                # already committed the ACK and idempotently ignores this equal
                # revision when it arrives immediately afterwards.
                await send_msg(committed["event"])

            elif msg_type in ("APPROVAL_RESPONSE", "ASK_USER_RESPONSE") and active_io:
                answer_request = getattr(active_io, "answer_request", None)
                if answer_request is None:
                    active_io.send_to_agent(data)
                    continue
                sid = conn.get("session_id")
                # Devices signed in as this caller that could also have
                # answered. Only they matter: a stranger never gets the io.
                answerers = [
                    v for v in (viewers.of(sid) if viewers is not None and sid else [])
                    if v.conn.get("agent_address") == conn.get("agent_address")
                ]
                refused = answer_request(data, sole_viewer=len(answerers) <= 1)
                if refused:
                    console.print(f"[yellow]⚠ dropped {msg_type}:[/yellow] {refused}")
                    await send_msg({
                        "type": "ERROR",
                        "code": "STALE_ANSWER",
                        "reason": refused,
                        "request_id": data.get("request_id"),
                        "session_id": sid,
                        "message": (
                            "this answer names no request; with the session open on "
                            "more than one device it must carry the request's id as request_id"
                            if refused == "request_id_required"
                            else "that request is no longer waiting for an answer"
                        ),
                    })

            elif active_io:
                # Anything else (mode_change, ...) → forward to the running
                # agent's input mailbox. Answers are matched above instead.
                active_io.send_to_agent(data)

            else:
                # No handler and no agent to forward to. This used to fall off
                # the end of the chain: no reply, no log, nothing — and a client
                # waiting for an answer waited until its own timeout, then
                # reported something unrelated to the cause. Silence is the
                # answer #434 was about, and every other branch here sends an
                # ERROR frame.
                #
                # It matters most for a long-term release: an agent from this
                # version will meet clients of many versions, and the first
                # symptom of version skew should be "I do not know that
                # message", not a connection that looks fine and never answers.
                await send_msg({
                    "type": "ERROR",
                    "message": f"unknown message type: {msg_type!r}",
                })
    finally:
        await frames.close()

        if batch := conn.pop("rem_upload", None):
            batch[1].cancel()
        if viewer is not None:
            if watching:
                viewers.discard(watching, viewer)
            for task in list(viewer.tasks):
                task.cancel()
        if proxy_channel is not None:
            await detach_proxy(proxy_channel, route_handlers)
        if file_receiver is not None:
            file_receiver.close()
        # asyncio cancel idiom: cancel() only signals; await ensures the task
        # actually unwinds before we return. The CancelledError surfaced by
        # that await is the expected exit signal — not a bug, swallow it.
        for task in (forward_task, session_watch_task, station_watch_task, phone_task, ping_task, control_task, *exec_tasks):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
