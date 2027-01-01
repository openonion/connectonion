"""
Purpose: Bridge synchronous hosted Agents to the async WebSocket transport
LLM-Note:
  Dependencies: imports from [network.io, session.mode]
  Data flow: INPUT → Agent thread → WebSocketIO → async forwarder → OUTPUT/ERROR
  State/Effects: spawns Agent threads/tasks; updates the active-session registry
  Integration: start_agent(), resume_forwarding(), forward_agent_msgs_to_client()
  Performance: thread-per-INPUT (worker isolation) | one forward_task per WS connection
  Errors: owned failures stay public; unexpected failures log and become -32603
"""
import asyncio
import logging
import threading
import time
import uuid

from rich.console import Console

from ...io import WebSocketIO
from ..session.mode import ModeTransactionError

console = Console()
logger = logging.getLogger(__name__)


def _final_agent_event(result, session, chat_items):
    """Return a terminal answer with transport-neutral persisted identity."""
    if (
        not isinstance(result, str)
        or not result
        or not isinstance(session, dict)
    ):
        return None
    final_message = next(
        (
            message for message in reversed(session.get("messages", []))
            if message.get("role") == "assistant" and message.get("content")
        ),
        None,
    )
    if (
        final_message is None
        or final_message.get("content") != result
        or not isinstance(final_message.get("id"), str)
        or not final_message["id"]
    ):
        return None
    final_agent = next(
        (
            item for item in reversed(chat_items)
            if item.get("type") == "agent"
            and item.get("id") == final_message["id"]
            and item.get("content") == result
        ),
        None,
    )
    if final_agent is None:
        return None
    return {
        "type": "assistant",
        "id": final_message["id"],
        "content": result,
    }


async def _send_output(
    send_msg,
    *,
    result,
    session_id,
    duration_ms,
    session,
):
    """Send the authoritative OIP terminal output."""
    from ..session import session_to_chat_items

    chat_items = session_to_chat_items(session or {})
    await send_msg({
        "type": "OUTPUT",
        "result": result,
        "session_id": session_id,
        "duration_ms": duration_ms,
        "session": session,
        "chat_items": chat_items,
    })


def _agent_thread_body(route_handlers, storage, prompt, io, session, images, files, registry, session_id, result_holder, requester_address=None):
    """Thread target: run agent and store result. Calls io.mark_agent_done() when done."""
    try:
        result_holder[0] = route_handlers["ws_input"](storage, prompt, io, session, images, files,
                                                      requester_address=requester_address)
    except ModeTransactionError as exc:
        result_holder[0] = exc
    except Exception as exc:
        logger.exception(
            "Hosted Agent execution failed for session %s", session_id
        )
        # Keep the original exception for in-process diagnostics and legacy
        # callers. The WebSocket boundary below owns disclosure and maps every
        # unexpected exception to one fixed -32603 response.
        result_holder[0] = exc
    finally:
        revision = getattr(io, "draft_revision", None)
        if revision and not (isinstance(result_holder[0], dict) and result_holder[0].get("status") == "done"):
            try:
                revision.failed(connection_failed=io.connecting_to_engine is True)
            except Exception:
                logger.exception("Failed to record draft status")
        # A failed run is finished too. Leaving it marked "running" routes the
        # next INPUT into a dead IO queue and creates another false ACK.
        registry.mark_session_connected(session_id)
        if isinstance(io, BotApprovalIO) and io.internal_reply is not None:
            io.finish_consultation(result_holder[0])
        io.mark_agent_done()
        if session_id and session_id.startswith("bot-") and route_handlers.get("rem_root"):
            from ....rem.work_supervisor import after_turn
            after_turn(route_handlers, session_id)


async def forward_agent_msgs_to_client(send_msg, io, session_id, *, result_holder=None, conn=None, storage=None, start=None):
    """Forward agent events to client. Send OUTPUT (or ERROR) when agent finishes.

    `start` makes this an independent reader of the turn's log (see
    WebSocketIO.read_msgs_from_agent) — what every viewer but the first needs.
    """
    reader = io.read_msgs_from_agent() if start is None else io.read_msgs_from_agent(start=start)
    async for event in reader:
        if session_id:
            event["session_id"] = session_id
        await send_msg(event)

    if result_holder and isinstance(result_holder[0], Exception):
        error = result_holder[0]
        if isinstance(error, ModeTransactionError):
            message = {
                "type": "ERROR",
                "code": error.code,
                "message": error.message,
            }
            if error.data:
                message.update(error.data)
        else:
            message = {
                "type": "ERROR",
                "code": -32603,
                "message": "Unable to run agent",
            }
        console.print(f"[red]✗ agent error:[/red] {message['message']}")
        await send_msg(message)
    elif result_holder and result_holder[0]:
        result = result_holder[0]
        session_data = result.get('session', {})
        if conn:
            conn["session"] = session_data
        await _send_output(
            send_msg,
            result=result["result"],
            session_id=session_id,
            duration_ms=result["duration_ms"],
            session=session_data,
        )
    elif storage:
        stored = storage.get(session_id)
        if stored and stored.status == "done":
            await _send_output(
                send_msg,
                result=stored.result,
                session_id=session_id,
                duration_ms=stored.duration_ms,
                session=stored.session,
            )
    else:
        await send_msg({"type": "ERROR", "message": "Agent completed without result"})

    # Control Center delivery is connection state: CONNECT sends the initial snapshot
    # and records its stamp, then a completed run may replace it. Callers without
    # a connection are forwarding only the OIP agent stream and must not acquire
    # an unrelated Home frame from process-global page state.
    if conn is not None:
        from .control_center import send_control_center_page
        await send_control_center_page(send_msg, session_id, conn)


def resume_forwarding(send_msg, active, registry, session_id, storage, conn=None, last_msg_id=None):
    """Restart the forward task on an existing running session's io. Returns (io, forward_task).

    Called when a client reconnects to a session whose agent thread is still
    alive — or when a second device opens it mid-turn. The io stayed live in
    ActiveSession; we spawn a task that reads it from this client's own
    position, so a device joining cannot move where another one is reading.
    """
    console.print("  [dim]↻ resuming forwarding to running agent[/dim]")
    io = active.io
    registry.update_ping(session_id)
    task = asyncio.create_task(
        forward_agent_msgs_to_client(
            send_msg, io, session_id, storage=storage, conn=conn,
            start=io.position_after(last_msg_id),
        )
    )
    return io, task


async def _watch_turn(viewer, io, session_id, prompt, result_holder):
    """Stream a turn another device started to this viewer, prompt first.

    The prompt goes out as `user_message` because the viewer never typed it:
    without it the other device shows an answer to a question it cannot see.
    A client that predates the event ignores it and still gets the stream.
    """
    await viewer.send_msg({"type": "user_message", "content": prompt, "session_id": session_id})
    await forward_agent_msgs_to_client(
        viewer.send_msg, io, session_id,
        result_holder=result_holder, conn=viewer.conn, start=0,
    )


def fan_out_turn(viewers, session_id, io, result_holder, prompt, *, origin_conn, owner):
    """Show a turn started on one connection to every other one that has the session open.

    Only viewers signed in as the session's owner: the same rule that keeps a
    stranger naming this session id from reading a turn in progress (#696).
    Each viewer also adopts the turn's io, so it can approve or stop it.
    """
    if viewers is None or not session_id:
        return
    for viewer in viewers.of(session_id):
        if viewer.conn is origin_conn:
            viewer.io = io
            continue
        if not owner or viewer.conn.get("agent_address") != owner:
            continue
        viewer.io = io
        task = asyncio.create_task(_watch_turn(viewer, io, session_id, prompt, result_holder))
        viewer.tasks.add(task)
        task.add_done_callback(viewer.tasks.discard)


def verified_prompt(data: dict, route_handlers) -> tuple:
    """(prompt, error) -- the signed prompt when the frame carries a signature.

    The client signs the prompt into `payload`:

        payload = {"prompt": prompt, "timestamp": ...}
        input_msg["payload"] = payload
        input_msg["signature"] = ...

    and this read `data.get("prompt")`, the unsigned top-level field, checking
    only that the connection had authenticated. Measured against a live agent
    with the two saying different things:

        POST /input            signed: SIGNED   top-level: UNSIGNED  -> ran SIGNED
        INPUT over WebSocket   signed: SIGNED   top-level: UNSIGNED  -> ran UNSIGNED

    Same protocol, same client, two different guarantees -- and the client signs
    on both paths, which is what made this one look authenticated while the
    signature decided nothing. Reading the signed field is not enough on its own:
    an unverified payload can say anything. So the frame goes through the same
    verifier the HTTP path uses, which is also the one the admin messages use a
    few lines away in session.py.

    `"open"` here is about authentication, not authorisation: who may act was
    settled at CONNECT. This only establishes that the signature covers the
    prompt about to run.

    A frame with no signature keeps using the top-level field -- a client built
    without keys sends none, and its connection was authenticated by its CONNECT.
    Whether a signature should be *required* is the decision in #649, not this.
    """
    if not (data.get("signature") and isinstance(data.get("payload"), dict)):
        return data.get("prompt"), None

    prompt, _, sig_valid, err = route_handlers["auth"](data, "open")
    if not sig_valid:
        return None, err or "invalid signature"
    return prompt, None


async def start_agent(data, send_msg, conn, route_handlers, storage, registry):
    """Validate INPUT, spawn agent thread + forward task. Returns (io, forward_task) or None on error."""
    if not conn["authenticated"]:
        console.print("[red]✗ INPUT rejected:[/red] not authenticated (send CONNECT first)")
        await send_msg({"type": "ERROR", "message": "authenticate first (send CONNECT)"})
        return None

    prompt, sig_error = verified_prompt(data, route_handlers)
    if sig_error:
        console.print(f"[red]✗ INPUT rejected:[/red] {sig_error}")
        # extract_and_authenticate already prefixes its own errors; adding
        # another produced "unauthorized: unauthorized: invalid signature".
        await send_msg({"type": "ERROR", "message": sig_error})
        return None
    if not prompt:
        await send_msg({"type": "ERROR", "message": "prompt required"})
        return None

    session_id = conn["session_id"]
    existing = registry.get(session_id)
    # Defense in depth: dispatch already routes INPUT-during-running to runtime
    # input. If any future caller bypasses that, refuse to spawn a 2nd agent.
    if existing and existing.status == "running":
        await send_msg({"type": "ERROR", "message": "session already has a running agent", "session_id": session_id})
        return None

    agent_address = conn["agent_address"]
    console.print(f"[green]✓ INPUT[/green] agent_address={agent_address[:16] if agent_address else '?'}... session={session_id[:8] if session_id else '?'}... prompt={prompt[:50]}...")

    session = conn["session"] or data.get("session") or {}
    session["session_id"] = session_id
    images = data.get("images")
    files = data.get("files")
    attachments = []
    if images:
        attachments.append(f"{len(images)} images")
    if files:
        attachments.append(f"{len(files)} files")
    if attachments:
        console.print(f"  [dim]↑ {', '.join(attachments)}[/dim]")

    io, result_holder = launch_session_turn(route_handlers, storage, registry, session, prompt, agent_address,
                                            images=images, files=files, origin=conn)
    task = asyncio.create_task(
        forward_agent_msgs_to_client(send_msg, io, session_id, result_holder=result_holder, conn=conn)
    )
    return io, task


class BotApprovalIO(WebSocketIO):
    """Mirror a background Bot's live approval in the owner's To-do."""
    def __init__(self, root, session_id):
        super().__init__()
        self.root, self.session_id = root, session_id
        self.accepted_message = None
        self.internal_reply = self.mail = self.consulting = None
        self.approval = None
        self.last_approval_id = None
        self._started = time.monotonic()
        self.turn_id = uuid.uuid4().hex
        # Registration precedes agent creation. Only the provider can attribute
        # a failure to connecting, even though the UI already shows setup.
        self._phase = None

    def take_interrupt(self, on_interrupt=None) -> bool:
        if not super().take_interrupt(on_interrupt):
            return False
        self.bot_interrupt_consumed = True
        return True

    def start_bot_input(self, *, codex: bool) -> None:
        # Codex publishes working after discovery. Never replace a provider phase.
        if self._phase is None and not codex:
            self._phase = "working"

    def finish_consultation(self, result):
        reply = self.internal_reply

        def deliver():
            if not reply.done():
                reply.set_result(result)

        try:
            reply.get_loop().call_soon_threadsafe(deliver)
        except RuntimeError:
            # A late answer can outlive the Host loop. Still finish the session.
            if not reply.get_loop().is_closed():
                raise

    def push_runtime_input(self, msg):
        if self.internal_reply is not None:
            return False
        return super().push_runtime_input(msg)

    def set_bot_phase(self, phase: str) -> None:
        if phase in ("connecting", "reconnecting", "working", "tool"):
            self._phase = phase

    @property
    def connecting_to_engine(self) -> bool:
        return self._phase in ("connecting", "reconnecting") and not self._interrupt_requested and not self.approval

    def bot_progress(self) -> dict:
        # The roster needs a stage, never a command, provider text or approval body.
        phase = "approval" if self.approval else (self._phase or "connecting")
        progress = {"turn_id": self.turn_id, "phase": "stopping" if self._interrupt_requested else phase,
                    "elapsed_seconds": int(time.monotonic() - self._started)}
        if not self._interrupt_requested and not self.approval and (consulting := self.consulting):
            progress.update(phase=consulting[0], target=consulting[1])
        return progress

    def send(self, event):
        if event.get("type") == "approval_needed":
            from ....rem.task_questions import runtime_ask
            self.last_approval_id = event.setdefault("id", str(uuid.uuid4()))
            self.approval = runtime_ask(self.root, self.session_id, event)
        super().send(event)

    def decide(self, card, option):
        if self.approval != card or option not in ("Approve once", "Deny"):
            return False
        delivered = super().answer_request({"type": "APPROVAL_RESPONSE", "request_id": card["request"],
                                             "approved": option == "Approve once"}) is None
        if delivered and self.approval == card:
            self.approval = None
        return delivered

    def answer_request(self, response, **kwargs):
        card = self.approval
        refused = super().answer_request(response, **kwargs)
        if not refused and card and response.get("type") == "APPROVAL_RESPONSE":
            from ....rem.task_questions import record_chat_answer
            if self.approval == card:
                self.approval = None
            approved = self._normalized_legacy_permission(response)["approved"]
            record_chat_answer(self.root, card, "Approve once" if approved else "Deny")
        return refused


def launch_session_turn(route_handlers, storage, registry, session, prompt, agent_address, *,
                        images=None, files=None, origin=None, internal_reply=None, consultation=None,
                        client_message_id=None):
    session_id = session["session_id"]
    existing = registry.get(session_id)
    io = (BotApprovalIO(route_handlers["rem_root"], session_id)
          if origin is None and session_id.startswith("bot-") and route_handlers.get("rem_root") else WebSocketIO())
    from ....rem.mail_decisions import RevisionTurn
    if isinstance(prompt, RevisionTurn):
        if not isinstance(io, BotApprovalIO):
            raise ValueError("Draft revisions require a Bot session")
        io.draft_revision = prompt
        prompt = prompt.message
    if isinstance(io, BotApprovalIO):
        def may_reconnect():
            from ..session.storage import session_owner
            trust = route_handlers.get("trust_agent")
            active = registry.get(session_id)
            if (not active or active.io is not io or active.status != "running"
                    or io._interrupt_requested or not trust or not trust.is_admin(agent_address)
                    or session_owner(storage.get(session_id)) != agent_address):
                return False
            draft = getattr(io, "draft_revision", None)
            return draft is None or draft.renew()
        io.may_reconnect = may_reconnect
        io.internal_reply = internal_reply
        io.consultation = consultation
        io.client_message_id = client_message_id
        if client_message_id and internal_reply is None:
            from ....rem.work import display
            io.accepted_message = {"role": "user", "text": display(prompt),
                                   "client_message_id": client_message_id}
        if not getattr(io, "draft_revision", None) and internal_reply is None and route_handlers.get("trust_agent"):
            from .bot_mail import BotMail
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                pass  # Standalone synchronous callers have no Host dispatcher.
            else:
                io.mail = BotMail(loop, route_handlers, storage, registry, session_id, agent_address)
    result_holder = [None]
    phones = route_handlers.get("phones")
    if phones is not None:
        io.on_question = lambda: phones.asked(session_id)

    agent_thread = threading.Thread(
        target=_agent_thread_body,
        args=(route_handlers, storage, prompt, io, session, images, files, registry, session_id, result_holder,
              agent_address),
        daemon=True,
    )
    # Register BEFORE start: thread may complete before .start() returns control,
    # and _agent_thread_body calls registry.mark_session_connected() on completion.
    # If register runs after, mark_session_connected is a no-op and we end up
    # with a 'running' entry for an already-finished agent.
    if existing:
        registry.mark_session_running(session_id, io, agent_thread)
    else:
        registry.register(session_id, io, agent_thread, owner=agent_address)
    agent_thread.start()

    fan_out_turn(
        route_handlers.get("viewers"), session_id, io, result_holder, prompt,
        origin_conn=origin, owner=agent_address,
    )
    return io, result_holder


def bot_turn(routes, storage, registry, session_id, prompt, *, requester=None, local=False, client_message_id=None):
    """Submit to a seeded Bot on the Host event loop."""
    from ....rem.files import RemError
    from ..session.storage import session_owner
    # A worker can finish during the disk read. Keep its accepted request
    # until we have checked the durable history as well.
    running = registry.get(session_id)
    active = running if running and running.status == "running" else None
    record = storage.get(session_id)
    owner = session_owner(record)
    trust = routes.get("trust_agent")
    if not (session_id.startswith("bot-") and owner and trust and trust.is_admin(owner)
            and (local or requester and trust.is_admin(requester))):
        raise RemError("Bot turns require the Host admin who owns the session.")
    tag = {"client_message_id": client_message_id} if client_message_id else {}
    if active and active.owner != owner:
        raise RemError("Bot session owner changed.")
    if client_message_id:
        # The Host loop checks and registers a turn without yielding. A second
        # device can be replaying the same refusal, even after the reply landed.
        accepted = getattr(active.io, "accepted_message", None) if active else None
        if accepted and accepted.get("client_message_id") == client_message_id:
            return accepted["text"] == prompt
        for row in reversed(record.session.get("messages", [])):
            if row.get("role") == "user" and row.get("rem_client_message_id") == client_message_id:
                return row.get("content") == prompt
    if running and running.status == "running":
        from ....rem.mail_decisions import RevisionTurn
        if isinstance(prompt, RevisionTurn) or isinstance(getattr(running.io, "draft_revision", None), RevisionTurn):
            return False
        if running.owner != owner:
            raise RemError("Bot session owner changed.")

        # Only the initial owner prompt can select a specialist. Steering an
        # unrelated turn would both bypass routing and lose the retry identity.
        if client_message_id and prompt.startswith("@bots/"):
            return False
        if isinstance(running.io, BotApprovalIO) and (running.io.approval or running.io.internal_reply is not None):
            return False
        return running.io.push_runtime_input({"type": "RUNTIME_INPUT", "id": str(uuid.uuid4()),
                                              "prompt": prompt, **tag}) is not False
    launch_session_turn(routes, storage, registry, record.session, prompt, owner, **tag)
    return True


async def forward_provider_workroom_msgs_to_client(send_msg, io, session_id):
    """Forward a direct Codex Work Room turn without creating an outer COAI reply."""
    async for event in io.read_msgs_from_agent():
        if session_id:
            event["session_id"] = session_id
        await send_msg(event)


async def start_provider_workroom_turn(
    data,
    send_msg,
    conn,
    route_handlers,
    storage,
    registry,
):
    """Start a direct Codex continuation from a durable, owned Work Room.

    The prepared callable is supplied by Host configuration and invokes the
    native provider tool directly. It never calls ``Agent.input()``, so the
    outer COAI model cannot see, rewrite, or execute the Work Room message.
    """
    prepare = route_handlers.get("prepare_provider_workroom_turn")
    session_id = conn.get("session_id")
    invocation_id = data.get("invocationId")
    text = data.get("text")
    request_id = data.get("requestId")
    if not callable(prepare) or not isinstance(session_id, str):
        return None, "not_active"
    try:
        prepared = await asyncio.to_thread(
            prepare,
            storage,
            session_id,
            invocation_id,
            text,
            request_id,
            conn.get("agent_address"),
        )
    except Exception:
        logger.exception("Unable to prepare direct provider Work Room turn")
        return None, "not_active"
    if not isinstance(prepared, dict) or not callable(prepared.get("run")):
        return None, prepared.get("reason", "not_active") if isinstance(prepared, dict) else "not_active"

    existing = registry.get(session_id)
    if existing and existing.status == "running":
        return None, "not_active"
    io = WebSocketIO()
    phones = route_handlers.get("phones")
    if phones is not None:
        io.on_question = lambda: phones.asked(session_id)

    def worker() -> None:
        try:
            prepared["run"](io)
        except Exception:
            logger.exception("Direct provider Work Room turn failed for session %s", session_id)
        finally:
            registry.mark_session_connected(session_id)
            io.mark_agent_done()

    thread = threading.Thread(
        target=worker,
        name="connectonion-provider-workroom",
        daemon=True,
    )
    if existing:
        registry.mark_session_running(session_id, io, thread)
    else:
        registry.register(session_id, io, thread, owner=conn.get("agent_address"))
    thread.start()
    task = asyncio.create_task(
        forward_provider_workroom_msgs_to_client(send_msg, io, session_id)
    )
    state_revision = prepared.get("stateRevision")
    return (io, task, state_revision), None
