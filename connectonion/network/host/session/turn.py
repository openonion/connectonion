"""Claim, run and persist one session turn for any ingress."""

import copy
import logging
import time
from typing import Callable

from ....core.mode import AUTO, READ_ONLY, mode_of, set_mode
from .mode import HostPermissionPolicy, ModeTransactionError, claim_host_prompt
from .storage import SessionStorage
from .ui import session_to_chat_items

logger = logging.getLogger(__name__)


def session_agent(factory, session_id):
    return factory(session_id) if getattr(factory, "per_session", False) is True else factory()


def input_handler(create_agent: Callable, storage: SessionStorage, prompt: str, result_ttl: int,
                  session: dict | None = None, connection=None, images: list[str] | None = None,
                  files: list[dict] | None = None, requester: dict | None = None,
                  mode_policy: HostPermissionPolicy | None = None,
                  is_admin: bool = False, watch_event: dict | None = None,
                  owner: str | None = None) -> dict:
    """POST /input (and WebSocket /ws) with session merge and UI conversion."""
    session = session or {}
    session_id = session.get('session_id')
    if not session_id:
        raise ValueError("session_id required in session dict")
    if (getattr(create_agent, "per_session", False) is True and isinstance(session_id, str)
            and session_id.startswith("bot-") and not is_admin):
        raise ModeTransactionError(-32003, "Bot sessions require a Host admin")
    prior_mode = mode_of(session) if watch_event is not None else None

    # Preserve the legacy internal/scheduler order when no Host policy is in
    # play. Network routes always pass a policy and must claim before factory
    # side effects; standalone callers historically construct first.
    agent = session_agent(create_agent, session_id) if mode_policy is None else None
    # Publish a structured task answer at claim time, before provider discovery.
    # Only the Host's typed turn can supply the visible text.
    from ....rem.mail_decisions import RevisionTurn
    revision = getattr(connection, "draft_revision", None)
    visible = revision.message if isinstance(revision, RevisionTurn) else None
    record, server_newer = claim_host_prompt(
        storage,
        session_id,
        prompt,
        result_ttl,
        session,
        requester=requester,
        policy=mode_policy,
        is_admin=is_admin,
        force_read_only=watch_event is not None,
        owner=owner, visible_bot_message=visible,
    )
    # claim_host_prompt() atomically rechecks the verified owner and replaces
    # every SERVER_OWNED_SESSION_KEYS value with the durable server snapshot.
    # This is the OIP successor to the 1.6.11 merge-and-restore guard.
    session = record.session
    if visible is not None:
        # Agent.input appends the current prompt itself. Keep the durable copy
        # intact so a failed provider still leaves the owner's answer visible.
        session = copy.deepcopy(session)
        session["messages"].pop()
    # SessionStorage merges metadata keys. Explicitly clear this turn-local flag.
    if "bot_connection_failed" in record.metadata:
        record.metadata["bot_connection_failed"] = False

    start = time.monotonic()
    # host(agent) shares one object between requests; it runs one turn at a
    # time so two conversations cannot overwrite each other's state. A
    # factory gives each request its own Agent and no lock.
    turn_lock = None
    try:
        if agent is None:
            agent = session_agent(create_agent, session_id)
        turn_lock = getattr(agent, "_host_turn_lock", None)
        if turn_lock is not None:
            turn_lock.acquire()
        agent.io = connection
        agent.storage = storage
        if mode_policy is not None:
            if hasattr(agent, "_full_access_turns"):
                agent._full_access_turns = None
            if hasattr(agent, "_full_access_needs_activation"):
                agent._full_access_needs_activation = False
            agent._host_full_access_turns_ceiling = mode_policy.full_access_turns

        input_options = {"session": session, "images": images, "files": files}
        if watch_event is not None:
            input_options["_watch_event"] = watch_event
        start_bot = getattr(connection, "start_bot_input", None)
        if callable(start_bot):
            start_bot(codex=getattr(agent, "ephemeral_codex", False) is True)
        result = agent.input(prompt, **input_options)
        duration_ms = int((time.monotonic() - start) * 1000)

        if watch_event is not None:
            set_mode(agent.current_session,
                     READ_ONLY if prior_mode == READ_ONLY else AUTO)
        if mode_policy is not None:
            agent.current_session = _normalized_host_result(
                agent.current_session,
                requester=requester,
                mode_policy=mode_policy,
                is_admin=is_admin,
            )

        agent.current_session['updated'] = time.time()

        record.status = "done"
        record.result = result
        record.duration_ms = duration_ms
        record.session = agent.current_session
        _extend_for_watches(record, agent, session_id)
        storage.save(record)
        final_session = agent.current_session
    except Exception:
        # The claim is already durable. Always terminate it so a factory/model
        # exception cannot leave this session busy until Host restarts.
        # An unconsumed stop may have raced an unrelated failure.
        interrupted = getattr(connection, "bot_interrupt_consumed", False) is True
        record.status = "interrupted" if interrupted else "failed"
        if not interrupted and getattr(connection, "connecting_to_engine", False) is True:
            record.metadata["bot_connection_failed"] = True
        record.duration_ms = int((time.monotonic() - start) * 1000)
        if watch_event is None:
            _keep_message(record.session, prompt)
        if mode_policy is not None:
            record.session = _normalized_host_result(
                record.session,
                requester=requester,
                mode_policy=mode_policy,
                is_admin=is_admin,
            )
        _extend_for_watches(record, agent, session_id)
        try:
            storage.save(record)
        except Exception:
            logger.exception(
                "Unable to persist failed Host prompt %s", session_id
            )
        raise
    finally:
        if turn_lock is not None:
            turn_lock.release()

    chat_items = session_to_chat_items(final_session)

    return {
        "session_id": session_id,
        "status": "done",
        "result": result,
        "duration_ms": duration_ms,
        "session": final_session,
        "chat_items": chat_items,
        "server_newer": server_newer,
    }


def _keep_message(session: dict, prompt: str) -> None:
    """Leave a failed turn's words in the conversation, counted as Agent.input() counts a turn.

    Text only: an image the provider refused would fail every later turn too.
    Iteration 0 lets a client that followed the turn keep its fuller copy
    (merge_sessions), while one still on the turn before takes this one.
    """
    session["turn"] += 1
    session["iteration"] = 0
    session["messages"].append({"role": "user", "content": prompt})
    session["trace"].append({"type": "user_input", "content": prompt, "turn": session["turn"], "ts": time.time()})


def _extend_for_watches(record, agent, session_id: str) -> None:
    """Keep a session record alive as long as a watch still targets it."""
    # vars() rather than getattr(): a test double's auto-attributes are not a
    # watch store. A factory that raised leaves no Agent at all.
    watch_store = vars(agent).get("_watch_store") if agent is not None else None
    if watch_store is None:
        return
    expiry = watch_store.latest_expiry(session_id)
    if expiry is not None:
        record.expires = max(record.expires or 0, expiry)


def _normalized_host_result(
    session: dict,
    *,
    requester: dict | None,
    mode_policy: HostPermissionPolicy,
    is_admin: bool,
) -> dict:
    """Restore verified identity and fail invalid Agent mode state to Auto."""
    final_session = copy.deepcopy(session)
    if requester is not None:
        final_session["requester"] = copy.deepcopy(requester)
    else:
        final_session.pop("requester", None)
    try:
        return mode_policy.normalized(final_session, is_admin=is_admin)
    except ModeTransactionError:
        logger.exception(
            "Agent produced invalid Host session mode; resetting to auto"
        )
        return mode_policy.apply(
            final_session, AUTO, is_admin=is_admin
        )
