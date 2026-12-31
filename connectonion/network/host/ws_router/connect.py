"""
Purpose: Authenticate CONNECT, bind session ownership, initialize durable Host mode policy, advertise capabilities, and optionally reattach running work
LLM-Note:
  Dependencies: imports from [..session (merge_sessions, session_to_chat_items via lazy local import), ...trust.ws_admin (get_onboard_requirements), .agent_io (resume_forwarding), uuid, rich.console] | imported by [.session as part of CONNECT dispatch]
  Data flow: verify identity/trust → bind/replace session ID by owner → merge conversation → ensure durable Safe/current policy → derive identity-bounded SessionModeState → CONNECTED → optional running-agent rewind/resume | equivalent authenticated relay CONNECT → reverify → republish CONNECTED without another forwarder
  State/Effects: mutates authenticated connection state; may append initial/normalized durable session; refreshes registry ping when reattaching
  Integration: handle_connect(...) handles the first CONNECT; handle_authenticated_reconnect(...) handles a matching fresh relay reload; establish_connection(..., resume_running=False) republishes authority without a second forwarder
  Performance: one ownership read plus one atomic mode-state initialization and registry checks per CONNECT
  Errors: auth/policy/storage initialization failures surface as bounded ERROR frames; private storage exceptions are not sent
"""
import asyncio
import logging
import uuid

from rich.console import Console

from ...trust.ws_admin import get_onboard_requirements
from ..protocol import (
    oip_compatibility_record,
    oip_descriptor,
    requests_session_sync,
    requests_session_sync_only,
    supports_oip,
)
from ..revocation import current_trust_level, is_reader
from .agent_io import resume_forwarding

console = Console()
logger = logging.getLogger(__name__)


def _record_oip_compatibility(data, conn):
    record = oip_compatibility_record(
        data.get("protocol"), conn.get("transport", "unknown")
    )
    # Debug, not the host terminal: printed on every CONNECT, it was the first
    # thing an operator saw when a stranger arrived, and it said nothing they
    # could act on. `logging.getLogger("connectonion").setLevel(logging.DEBUG)`
    # brings it back.
    logger.debug(
        "OIP_COMPAT transport=%s peer=%s outcome=%s",
        record['transport'], record['peer'], record['outcome'],
    )


def replay_check_for(conn, route_handlers):
    """The one-use signature guard this connection's frames are held to.

    Inside a seal nobody but the sealed peer can put a frame on the socket
    and the CONNECT is bound to that peer below, so the ledger is not
    consulted; that is what lets a sealed host keep no shared state. A bare
    socket keeps the host's injected ledger.
    """
    from ..auth import sealed_channel_replay_check, signature_already_used

    if conn.get("sealed_by"):
        return sealed_channel_replay_check
    return route_handlers.get("replay", signature_already_used)


def _is_the_standard_verifier(verifier):
    """Whether the host wired auth.authenticate_connect with a bound ledger.

    server.py binds the ledger with functools.partial; a deployment's own
    verifier keeps whatever replay semantics it has and is never overridden.
    """
    import functools

    from ..auth import authenticate_connect

    return isinstance(verifier, functools.partial) and verifier.func is authenticate_connect


def _not_the_sealed_peer(data, conn):
    """A CONNECT inside a seal must be signed by the identity that sealed it.

    Without this a stranger could open its own seal and feed a CONNECT
    captured from someone else into it: the replay the ledger existed to
    stop, now inside a channel the stranger controls.
    """
    sealed_by = (conn or {}).get("sealed_by")
    return bool(sealed_by) and data.get("from") != sealed_by


def authenticate_connect_frame(data, route_handlers, trust, blacklist, whitelist, conn=None):
    """Authenticate one CONNECT with the Host's configured verifier."""
    from ..auth import authenticate_connect

    conn = conn or {}
    if _not_the_sealed_peer(data, conn):
        return None, data.get("from"), False, "unauthorized: CONNECT is not signed by the sealed peer"
    replay_check = replay_check_for(conn, route_handlers)

    metadata = route_handlers.get("agent_metadata") or {}
    auth_kwargs = {"blacklist": blacklist, "whitelist": whitelist}
    if metadata.get("address"):
        auth_kwargs["recipient_address"] = metadata["address"]
    connect_auth = route_handlers.get("connect_auth")
    if connect_auth is None:
        return authenticate_connect(data, trust, replay_check=replay_check, **auth_kwargs)
    if conn.get("sealed_by") and _is_the_standard_verifier(connect_auth):
        return connect_auth(data, trust, replay_check=replay_check, **auth_kwargs)
    return connect_auth(data, trust, **auth_kwargs)


def authenticate_reattach_frame(data, route_handlers, trust, blacklist, whitelist, conn=None):
    """Re-authenticate an equivalent live connection without repeating policy."""
    from ..auth import authenticate_connect_identity

    conn = conn or {}
    if _not_the_sealed_peer(data, conn):
        return None, data.get("from"), False, "unauthorized: CONNECT is not signed by the sealed peer"
    replay_check = replay_check_for(conn, route_handlers)

    metadata = route_handlers.get("agent_metadata") or {}
    auth_kwargs = {"blacklist": blacklist}
    if metadata.get("address"):
        auth_kwargs["recipient_address"] = metadata["address"]

    # A custom connection verifier may carry authentication semantics that the
    # standard Ed25519 verifier cannot reproduce. Let deployments provide the
    # narrow reattach half explicitly; otherwise preserve their existing gate.
    reattach_auth = route_handlers.get("reattach_auth")
    if reattach_auth is not None:
        return reattach_auth(data, trust, whitelist=whitelist, **auth_kwargs)
    connect_auth = route_handlers.get("connect_auth")
    if connect_auth is not None:
        if conn.get("sealed_by") and _is_the_standard_verifier(connect_auth):
            return connect_auth(data, trust, whitelist=whitelist, replay_check=replay_check, **auth_kwargs)
        return connect_auth(data, trust, whitelist=whitelist, **auth_kwargs)

    return authenticate_connect_identity(data, replay_check=replay_check, **auth_kwargs)


def _with_pairing(onboard_info, rem_root):
    """Add the co rem pairing door while the owner holds a code (#3699); never otherwise."""
    from ....rem.pairing import pending

    if not pending(rem_root):
        return onboard_info
    info = dict(onboard_info or {"methods": []})
    info["methods"] = [*info.get("methods", []), "pair"]
    return info


async def handle_connect(data, send_msg, conn, route_handlers, storage, registry, trust, blacklist, whitelist,
                         on_authenticated=None):
    """Handle CONNECT message: auth + merge + optional running reattach.

    ``on_authenticated`` is passed through to establish_connection.
    """
    _, agent_address, sig_valid, err = authenticate_connect_frame(
        data, route_handlers, trust, blacklist, whitelist, conn=conn
    )

    if (err and sig_valid and agent_address not in (blacklist or ()) and err.lower().startswith("forbidden")
            and is_reader(route_handlers.get("trust_agent"), agent_address)
            and current_trust_level(route_handlers["trust_agent"], agent_address) == "reader"):
        # The policy admits people who may talk to the agent. A paired reader may
        # not, and gets the read-only socket in establish_connection instead.
        err = None

    if err and "forbidden" in err.lower():
        trust_agent = route_handlers["trust_agent"]
        onboard_info = _with_pairing(get_onboard_requirements(trust_agent), route_handlers.get("rem_root"))
        if onboard_info:
            # Stash the raw CONNECT frame on the connection state. WHY it exists:
            # the trust gate interrupts CONNECT right here — auth returned
            # "forbidden, must onboard" BEFORE conn was authenticated — so the
            # session_id / session payload the client sent would otherwise be lost.
            # We can't just ask for a second CONNECT either: its signature could age
            # past the 5-minute window while a human types an invite code or pays.
            #
            # Data flow: stashed here at ONBOARD_REQUIRED → popped in session.py on a
            # successful ONBOARD_SUBMIT → replayed through establish_connection() with
            # the onboard-verified agent_address → CONNECTED → the client's queued
            # INPUT resumes. Cleared on pop; a failed onboard leaves it for a retry.
            conn["pending_connect"] = data
            await send_msg({"type": "ONBOARD_REQUIRED", "identity": agent_address, **onboard_info})
            return

    if err:
        # Who, in full, and why: the owner's next move is to paste the address into
        # `co trust admin add`, and a refusal with nobody named was invisible (#3699).
        console.print(f"[red]✗ CONNECT refused[/red] {agent_address or 'unsigned'}: {err}")
        refusal = {"type": "ERROR", "message": err}
        if err.lower().startswith("forbidden") and agent_address:
            refusal.update(code="not_allowed", identity=agent_address)
        await send_msg(refusal)
        return

    return await establish_connection(
        data, agent_address, send_msg, conn, storage, registry, route_handlers,
        on_authenticated=on_authenticated,
    )


async def handle_authenticated_reconnect(data, send_msg, conn, route_handlers,
                                         storage, registry, trust, blacklist,
                                         whitelist):
    """Accept only an equivalent, freshly authenticated relay reattach.

    The relay multiplexes by application session id. A browser reload can put a
    new CONNECT into the old logical queue before its close frame is observed.
    Treat that narrow case as idempotent without allowing an authenticated
    socket to change caller, recipient, capability level, or session.
    """
    _record_oip_compatibility(data, conn)
    payload = data.get("payload") or {}
    equivalent = (
        data.get("session_id") == conn.get("session_id")
        and (payload.get("signed_commands") == 1) == bool(conn.get("signed_commands"))
        and requests_session_sync(data) == bool(conn.get("session_sync"))
        and requests_session_sync_only(data) == bool(conn.get("session_sync_only"))
        and payload.get("to") == conn.get("recipient_address")
        and supports_oip(data.get("protocol"))
    )
    if not equivalent:
        await send_msg({
            "type": "ERROR",
            "message": "already authenticated: open a new connection",
        })
        return

    _, agent_address, _, err = authenticate_reattach_frame(
        data, route_handlers, trust, blacklist, whitelist, conn=conn
    )

    if err:
        await send_msg({"type": "ERROR", "message": err})
        return
    if agent_address != conn.get("agent_address"):
        await send_msg({
            "type": "ERROR",
            "message": "already authenticated: open a new connection",
        })
        return

    await republish_authenticated_connection(
        data, send_msg, conn, storage, registry, route_handlers
    )


async def republish_authenticated_connection(data, send_msg, conn, storage,
                                             registry, route_handlers):
    """Republish an unchanged live connection without reopening its policy gate."""
    if conn.get("rem_only"):
        await send_msg({"type": "CONNECTED", "status": "reader", "protocol": oip_descriptor()})
        return
    if conn.get("session_sync_only"):
        await send_msg({
            "type": "CONNECTED",
            "status": "index",
            "protocol": oip_descriptor(session_sync=True),
        })
        return
    session_id = conn["session_id"]
    status = _connection_status(registry, session_id, storage.get(session_id))
    server_newer = _merge_reattach_session(data, conn, storage)
    connected_msg = _reattach_connected_frame(
        conn, status, route_handlers, server_newer
    )
    await send_msg(connected_msg)
    await _send_agent_profile(send_msg, route_handlers, session_id)

    # The physical browser socket is new even though the logical relay
    # connection is not. Force the current Home snapshot onto that socket.
    from .control_center import send_control_center_page
    await send_control_center_page(send_msg, session_id, conn, force=True)
    console.print(
        f"[green]↻ REATTACH[/green] agent_address={conn['agent_address'][:16]}... "
        f"session={session_id[:8]}... status={status}"
    )


def _connection_status(registry, session_id, stored=None):
    active = registry.get(session_id)
    if active and active.status == "running":
        return "running"
    if active and active.status == "connected":
        registry.update_ping(session_id)
        return "connected"
    if stored and stored.session and stored.session.get("messages"):
        return "connected"   # history on disk, nothing live: see establish_connection
    return "new"


def _merge_reattach_session(data, conn, storage):
    stored = storage.get(conn["session_id"])
    if not stored or not stored.session:
        return False
    from ..session import merge_sessions
    conn["session"], server_newer = merge_sessions(
        client_session=data.get("session") or {},
        server_session=stored.session,
    )
    return server_newer


def _reattach_connected_frame(conn, status, route_handlers, server_newer):
    frame = {
        "type": "CONNECTED",
        "session_id": conn["session_id"],
        "status": status,
        "protocol": oip_descriptor(session_sync=bool(conn.get("session_sync"))),
    }
    mode_policy = route_handlers.get("session_modes")
    if mode_policy is not None and conn.get("session") is not None:
        frame["session_modes"] = mode_policy.state(
            conn["session"], is_admin=bool(conn.get("mode_is_admin"))
        )
    if server_newer:
        from ..session import session_to_chat_items
        frame.update({
            "server_newer": True,
            "session": conn["session"],
            "chat_items": session_to_chat_items(conn["session"]),
        })
    return frame


async def _send_agent_profile(send_msg, route_handlers, session_id):
    controller = route_handlers.get('control_center')
    if controller is not None:
        from .control_center import send_control_center
        await send_control_center(send_msg, session_id, controller)
    metadata = route_handlers.get("agent_metadata")
    if not metadata:
        return
    await send_msg({
        "type": "AGENT_PROFILE",
        "session_id": session_id,
        "name": metadata.get("name"),
        "address": metadata.get("address"),
        "model": metadata.get("model"),
        "tools": metadata.get("tools", []),
        "skills": metadata.get("skills", []),
        **({"provider_station": "claude_code"}
           if route_handlers.get("provider_station") is not None else {}),
        **({"balance_usd": metadata["balance_usd"]}
           if metadata.get("balance_usd") is not None else {}),
    })


async def establish_connection(data, agent_address, send_msg, conn, storage, registry,
                               route_handlers=None, resume_running=True,
                               on_authenticated=None):
    """Post-auth half of CONNECT: populate conn, merge sessions, send CONNECTED.

    Called by handle_connect and, after a successful onboard, with the stashed
    pending CONNECT — the agent_address is then the one verified on ONBOARD_SUBMIT.

    ``route_handlers`` is optional so a caller that only needs the session half can
    omit it; without it no AGENT_PROFILE is sent.

    ``on_authenticated`` runs as soon as CONNECTED is sent, before the profile
    and the Home snapshot. The socket loop uses it to join the session's
    viewers: it used to join only after this whole function returned, and a
    fresh host's first snapshot can take seconds to render, so a turn another
    device started in that window never reached this one (re-test of 1.8.8b9:
    4 of 4).
    """
    _record_oip_compatibility(data, conn)
    # A second CONNECT on the same socket must not inherit the first identity
    # while durable policy initialization is in flight or after it fails.
    conn["authenticated"] = False
    for key in (
        "agent_address", "signed_commands", "recipient_address", "session_id",
        "session", "mode_is_admin",
        "session_sync",
        "session_sync_only",
        "rem_only",
    ):
        conn.pop(key, None)

    if not supports_oip(data.get("protocol")):
        await send_msg({
            "type": "ERROR",
            "code": -32010,
            "message": "Unsupported OIP protocol",
            "retryable": False,
            "protocol": oip_descriptor(),
        })
        return None

    signed_commands = (
        data.get("payload", {}).get("signed_commands") == 1
    )
    # Session Sync frames are individually signed even for compatibility
    # clients that have not enabled signed commands for every legacy frame.
    # This lets an upgraded browser adopt the extension without changing the
    # delivery timing of INPUT, INTERRUPT, and approval messages in one release.
    session_sync = requests_session_sync(data)
    session_sync_only = requests_session_sync_only(data)
    recipient_address = data.get("payload", {}).get("to")
    trust_agent = route_handlers.get("trust_agent") if route_handlers is not None else None
    if trust_agent is not None:
        # Remember a grant so removing it revokes this live connection, while
        # a stranger admitted by a default-allow policy remains welcome.
        conn["trust_level"] = current_trust_level(trust_agent, agent_address)

    # A paired reader (rem/pairing.py) gets a socket for signed WIKI_READ frames
    # and nothing else: no session, modes, Control Center or profile. The session
    # loop refuses every other frame on it.
    if conn.get("trust_level") == "reader":
        conn.update({
            "authenticated": True,
            "agent_address": agent_address,
            "signed_commands": signed_commands,
            "recipient_address": recipient_address,
            "session_id": None,
            "session": None,
            "session_sync": False,
            "rem_only": True,
        })
        await send_msg({"type": "CONNECTED", "status": "reader", "protocol": oip_descriptor()})
        return None

    # A Recent Chat index must not create a blank conversation merely by
    # looking for existing ones. This authenticated capability socket skips
    # registry, mode initialization, Control Center, and durable session creation;
    # it accepts only the individually signed Session Sync extension frames.
    if session_sync_only:
        # The public relay adds a top-level session_id to route every socket.
        # On an index-only relay connection that value is transport metadata,
        # not a request to resume a durable chat. Direct clients do not have
        # that ambiguity and must continue to reject an attached chat id.
        resumes_chat = (
            data.get("session") is not None
            or (
                data.get("session_id") is not None
                and conn.get("transport") != "relay"
            )
        )
        if resumes_chat:
            await send_msg({
                "type": "ERROR",
                "code": "invalid_request",
                "message": "session_sync_only cannot resume a chat session",
                "retryable": False,
            })
            return None
        conn.update({
            "authenticated": True,
            "agent_address": agent_address,
            "signed_commands": signed_commands,
            "recipient_address": recipient_address,
            "session_id": None,
            "session": None,
            "session_sync": True,
            "session_sync_only": True,
        })
        await send_msg({
            "type": "CONNECTED",
            "status": "index",
            "protocol": oip_descriptor(session_sync=True),
        })
        return None

    session_id = data.get("session_id") or str(uuid.uuid4())
    client_session = data.get("session")
    server_newer = False
    stored = None

    if client_session:
        msg_count = len(client_session.get("messages", []))
        console.print(f"  [dim]↑ client session: {msg_count} messages[/dim]")

    if session_id:
        from ..session import merge_sessions, session_owner
        stored = storage.get(session_id)
        active_for_id = registry.get(session_id)
        # A session belongs to whoever started it. The id arrives on the
        # client's frame and used to be the whole credential, so a second
        # identity that named it was handed the first one's conversation --
        # and `GET /sessions` gives the ids out wholesale (#683, #696).
        #
        # They get a *different* id, not an empty session under this one.
        # Reusing it was the first version of this fix, and it meant the
        # squatter's turn saved a record under the owner's id -- storage is
        # append-only, last entry wins -- so the owner came back to an empty
        # conversation. Measured: "A LOST their conversation". That trades a
        # disclosure for a destruction, which is not a trade.
        #
        # A new id is also the honest answer: it is what CONNECTED reports, so
        # the client knows which session it is actually in.
        owner = session_owner(stored) or (active_for_id and active_for_id.owner)
        reserved_bot = session_id.startswith("bot-") and route_handlers and route_handlers.get("bot_turn")
        # A Bot's session belongs to the Host, so every admin of this Host is its owner (#3726): the browser
        # paired from the remote link has its own address, not the Host's, and must land in the same chat.
        admin = bool(reserved_bot) and route_handlers["trust_agent"].is_admin(agent_address)
        if reserved_bot and admin and owner != agent_address and route_handlers.get("claim_bot_session"):
            owner = route_handlers["claim_bot_session"](session_id, agent_address)
            stored = storage.get(session_id)
        if (owner and owner != agent_address) or (reserved_bot and not owner):
            console.print(f"  [dim]↩ session {session_id[:8]}… belongs to another "
                          f"caller — starting a new one[/dim]")
            stored = None
            session_id = str(uuid.uuid4())
        if stored and stored.session:
            client = client_session or {}
            client_session, server_newer = merge_sessions(
                client_session=client, server_session=stored.session
            )
            if server_newer:
                console.print("  [dim]↕ merged sessions (server newer)[/dim]")

    # The live half, and the worse one: resume_forwarding rewinds and streams
    # the output of a turn already in progress. A caller who does not own it was
    # given a fresh id above, so this lookup finds nothing for them.
    active = registry.get(session_id)
    if active and active.status == 'running':
        status = "running"
    elif active and active.status == 'connected':
        status = "connected"
        registry.update_ping(session_id)
    elif stored and stored.session and stored.session.get("messages"):
        # Nothing live, but the conversation is on disk: the host restarted
        # (the registry is memory) or the idle entry expired. "new" told the
        # client its session was gone while the history was intact, and the
        # next INPUT continued it anyway. "connected" is the documented word
        # for a session that exists and is idle.
        status = "connected"
    else:
        status = "new"

    mode_state = None
    mode_policy = (
        route_handlers.get("session_modes") if route_handlers is not None else None
    )
    mode_is_admin = None
    if mode_policy is not None:
        from ..session.mode import (
            ModeTransactionError,
            ensure_host_mode_session,
            session_with_durable_policy,
        )

        trust_agent = route_handlers["trust_agent"]
        is_admin = trust_agent.is_admin(agent_address)
        level = "admin" if is_admin else trust_agent.get_level(agent_address)
        try:
            mode_record = await asyncio.to_thread(
                ensure_host_mode_session,
                storage,
                session_id,
                requester={"address": agent_address, "level": level},
                result_ttl=route_handlers["result_ttl"],
                policy=mode_policy,
                is_admin=is_admin,
            )
            client_session = session_with_durable_policy(
                client_session, mode_record.session
            )
            mode_state = mode_policy.state(
                mode_record.session, is_admin=is_admin
            )
        except ModeTransactionError as exc:
            logger.warning(
                "Host mode initialization rejected for session %s: %s",
                session_id,
                exc,
            )
            await send_msg({"type": "ERROR", "message": exc.message})
            return None
        except Exception:
            logger.exception(
                "Host mode initialization failed for session %s", session_id
            )
            await send_msg({
                "type": "ERROR",
                "message": "Unable to initialize session mode",
            })
            return None
        mode_is_admin = is_admin

    # Publish the verified identity only after every durable initialization and
    # policy derivation above has succeeded.
    conn.update({
        "authenticated": True,
        "agent_address": agent_address,
        "signed_commands": signed_commands,
        "recipient_address": recipient_address,
        "session_id": session_id,
        "session": client_session,
        "session_sync": session_sync,
        "session_sync_only": False,
    })
    if mode_is_admin is not None:
        conn["mode_is_admin"] = mode_is_admin
    # Home is rendered for this verified identity: its own turns, and the
    # schedule only for an admin (control_center.EVERYONE explains why).
    trust_for_home = route_handlers.get("trust_agent") if route_handlers is not None else None
    conn["is_admin"] = bool(trust_for_home and trust_for_home.is_admin(agent_address))

    console.print(f"[green]✓ CONNECT[/green] agent_address={agent_address[:16]}... session={session_id[:8]}... status={status}{' (server_newer)' if server_newer else ''}")

    connected_msg = {
        "type": "CONNECTED",
        "session_id": session_id,
        "status": status,
        "protocol": oip_descriptor(session_sync=session_sync),
    }
    if mode_state is not None:
        connected_msg["session_modes"] = mode_state
    if server_newer and client_session:
        from ..session import session_to_chat_items
        connected_msg["server_newer"] = True
        connected_msg["session"] = client_session
        connected_msg["chat_items"] = session_to_chat_items(client_session)
    await send_msg(connected_msg)
    # Straight after CONNECTED, so a client never sees a turn's frames before
    # it knows which session it is in, and before the slow half below.
    if on_authenticated is not None:
        on_authenticated()

    # This socket is now past signature verification and the trust gate, so it is the
    # one channel entitled to the agent's full picture. /info and the relay directory
    # are unauthenticated and deliberately carry the published subset; everything the
    # agent actually has — including skills that live only on the operator's machine —
    # goes here and nowhere else.
    if route_handlers is not None:
        await _send_agent_profile(send_msg, route_handlers, session_id)

    # Push the current control_center.html so Home paints immediately, before any input.
    # This connection has seen nothing yet, so it always sends when a file exists.
    from .control_center import send_control_center_page
    await send_control_center_page(send_msg, session_id, conn)

    if status == "running" and resume_running:
        return resume_forwarding(
            send_msg, active, registry, session_id, storage, conn,
            last_msg_id=data.get("last_msg_id"),
        )
