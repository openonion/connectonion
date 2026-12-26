"""WebSocket admin and onboard message handlers.

Purpose: Verify signed websocket frames for ONBOARD_SUBMIT and ADMIN_* actions, then mutate trust state (verify invite/payment, promote/demote/block/unblock, super-admin add/remove) and stream back ONBOARD_SUCCESS / ADMIN_RESULT / ERROR responses. handle_onboard_submit returns the verified agent_address so the session loop can finish the trust-gated CONNECT.
LLM-Note:
  Dependencies: imports from [rich.console, .fast_rules (_resolve_codes, lazily)] | imported by [network/host/ws_router/session.py (handle_admin_message, handle_onboard_submit), network/host/ws_router/connect.py (get_onboard_requirements during CONNECT), network/host/http_router.py (doors_that_open for /info)] | tested by [tests/unit/test_an_agent_only_offers_a_door_that_opens.py]
  Data flow:
    • doors_that_open(onboard, self_address) — the single rule: an invite code counts only if _resolve_codes yields one (an unset $CO_INVITE_CODE yields nothing, #561), a payment counts only if there is an address to send it to → {methods, payment_amount, payment_address} or None
    • get_onboard_requirements(trust_agent) — read trust_agent.config.onboard → doors_that_open(…, trust_agent.get_self_address()) or None
    • handle_onboard_submit(data, send_msg, route_handlers) — auth via route_handlers["auth"](data, "open") → check trust_agent.is_blocked → verify_invite or verify_payment → reply ONBOARD_SUCCESS with new level or ERROR
    • handle_admin_message(data, send_msg, route_handlers, conn) — authenticated socket + signed type/recipient/nonce/one-use (authenticated_command_payload) + is_admin gate → ADMIN_PROMOTE/DEMOTE/BLOCK/UNBLOCK/GET_LEVEL routed to route_handlers admin_trust_* callbacks → ADMIN_ADD/REMOVE additionally gated on is_super_admin → reply ADMIN_RESULT
  State/Effects: mutates trust agent state via trust_agent.verify_invite/verify_payment and admin_trust_* / admin_admins_* callbacks | prints colored audit lines to stdout via rich.Console (✓/✗ with truncated agent_address) | sends frames to client via injected send_msg
  Integration: exposes get_onboard_requirements(trust_agent), async handle_onboard_submit(data, send_msg, route_handlers), async handle_admin_message(data, send_msg, route_handlers, conn) | route_handlers dict must contain auth, replay (optional), trust_agent, admin_trust_promote/demote/block/unblock/level, admin_admins_add/remove
  Errors: returns ERROR frames (never raises) for: invalid signature, blocked agent_address, missing client_id/admin_id, bad invite code, insufficient payment, non-admin, non-super-admin, unknown admin action
  Security: ⚠️ all state-changing operations require valid signature + admin/super-admin level | invite/payment verification delegated to TrustAgent | invite values are never printed
"""

from rich.console import Console

console = Console()


def doors_that_open(onboard: dict, self_address, co_dir=None) -> dict | None:
    """Which onboarding methods a stranger could actually complete, or None.

    One rule, so that every place which tells a stranger how to get in reaches
    the same verdict. Deciding it twice is how the agent came to publish an
    invite code that no value opens: the raw policy holds the unexpanded
    `$CO_INVITE_CODE`, so `"invite_code" in onboard` is true on an agent with
    none set, while verify_invite -- which resolves it -- lets nobody in.
    #561 fixed two such places; the advertiser and /info were the third and
    fourth.
    """
    from .fast_rules import _resolve_codes, _resolve_payment
    from .invites import any_open

    result = {"methods": []}
    if _resolve_codes(onboard.get("invite_code", [])) or any_open(co_dir):
        result["methods"].append("invite_code")

    # A payment with nowhere to send it is not a way in: the client would be
    # told to pay and not told where, and verify_payment refuses without an
    # address anyway. Nor is one with no price: `"payment" in onboard` was true
    # for the unresolved `$CO_PAYMENT` the default now ships, which is the same
    # mistake this function exists to stop making about invite codes.
    price = _resolve_payment(onboard.get("payment"))
    if price and self_address:
        result["methods"].append("payment")
        result["payment_amount"] = price
        result["payment_address"] = self_address

    return result if result["methods"] else None


def get_onboard_requirements(trust_agent) -> dict | None:
    """The ways in that can actually be taken, or None if there are none.

    Not what the policy mentions — what a stranger can complete. An agent with
    no way in says so, rather than offering a menu whose every item fails.
    """
    from .invites import any_open

    onboard, co_dir = trust_agent.config.get("onboard") or {}, getattr(trust_agent, "_co_dir", None)
    if not onboard and not any_open(co_dir):
        return None
    return doors_that_open(onboard, trust_agent.get_self_address(), co_dir)


def wrong_recipient(data, route_handlers) -> bool:
    """True when a signed payload names a recipient that is not this host.

    A payload that names none is still accepted: the Python client signs `to`
    from this release on, and the TypeScript SDK and older clients do not yet,
    so refusing a missing `to` would lock them out. A payload that does name
    one cannot have it removed without breaking the signature, so for every
    client that signs it a captured message is no good at another agent (#3565).
    """
    to = (data.get("payload") or {}).get("to")
    if to is None:
        return False
    # This agent's own address, as CONNECT checks it. (trust_agent's
    # get_self_address is the owner's, not this agent's.)
    here = (route_handlers.get("agent_metadata") or {}).get("address")
    return bool(here) and to != here


async def handle_onboard_submit(data, send_msg, route_handlers, conn=None):
    """Handle ONBOARD_SUBMIT message from client. Returns the verified agent_address on success."""
    trust_agent = route_handlers["trust_agent"]

    _, agent_address, sig_valid, err = route_handlers["auth"](data, "open")
    if err or not sig_valid:
        await send_msg({"type": "ERROR", "message": err or "invalid signature"})
        return

    if wrong_recipient(data, route_handlers):
        await send_msg({"type": "ERROR", "message": "unauthorized: wrong recipient"})
        return

    # One signature, one onboard, as for CONNECT and the admin routes. Without
    # this a captured submit could be sent again for its five-minute window,
    # and an invite that grants a level made each replay worth more (#3565).
    from ..host.replay import ReplayProtectionError
    from ..host.ws_router.connect import replay_check_for

    try:
        already_used = replay_check_for(conn or {}, route_handlers)(data)
    except ReplayProtectionError:
        await send_msg({"type": "ERROR", "message": "misconfigured: replay protection unavailable"})
        return
    if already_used:
        await send_msg({"type": "ERROR", "message": "unauthorized: signature already used"})
        return

    if trust_agent.is_blocked(agent_address):
        await send_msg({"type": "ERROR", "message": "forbidden: blocked"})
        return

    payload = data.get("payload", {})
    invite_code = payload.get("invite_code")
    payment = payload.get("payment", 0)

    # The owner's one-time codes, from co rem (#3699) or from co ai's start (#2506), are tried before
    # invite codes: they make this browser an administrator, which no invite does, and are spent by this use.
    from ...rem.pairing import redeem

    own = redeem(route_handlers.get("own_browser"), invite_code)
    if own or redeem(route_handlers.get("rem_root"), invite_code):
        trust_agent.add_admin(agent_address)
        console.print(f"[green]✓[/green] {agent_address} is now known as the owner's own browser. "
                      f"Not yours? co trust admin remove {agent_address}", soft_wrap=True)
        await send_msg({"type": "ONBOARD_SUCCESS", "identity": agent_address, "level": "admin",
                        "message": "This agent now knows this browser as its owner's." if own
                                   else "This browser can now open co rem."})
        return agent_address

    if invite_code:
        if trust_agent.verify_invite(agent_address, invite_code):
            actual_level = trust_agent.get_level(agent_address)
            console.print(
                f"[green]✓[/green] Verified [bold]{agent_address[:16]}...[/bold] "
                f"with invite code → {actual_level}"
            )
            await send_msg({
                "type": "ONBOARD_SUCCESS",
                "identity": agent_address,
                "level": actual_level,
                "message": f"Invite code verified. You are now a {actual_level}."
            })
            return agent_address
        else:
            console.print(
                f"[red]✗[/red] Invalid invite code from "
                f"{agent_address[:16]}..."
            )
            await send_msg({"type": "ERROR", "message": "Invalid invite code"})
            return

    if payment > 0:
        if trust_agent.verify_payment(agent_address, payment):
            actual_level = trust_agent.get_level(agent_address)
            console.print(f"[green]✓[/green] Verified [bold]{agent_address[:16]}...[/bold] with payment [cyan]${payment}[/cyan] → {actual_level}")
            await send_msg({
                "type": "ONBOARD_SUCCESS",
                "identity": agent_address,
                "level": actual_level,
                "message": f"Payment verified. You are now a {actual_level}."
            })
            return agent_address
        else:
            console.print(f"[red]✗[/red] Insufficient payment [cyan]${payment}[/cyan] from {agent_address[:16]}...")
            await send_msg({"type": "ERROR", "message": "Insufficient payment"})
            return

    await send_msg({"type": "ERROR", "message": "invite_code or payment required"})


def _admin_command(data, route_handlers, conn):
    """The verified ADMIN_* command, or an error, held to what CONNECT holds.

    These frames were handled on a socket that had never sent CONNECT, the
    action was read from the unsigned top-level `type`, and nothing checked
    the recipient or remembered the signature: an admin's signed BLOCK was
    replayed as UNBLOCK, and as PROMOTE twice to whitelist a stranger (#1752).

    Now the socket must be authenticated, and the frame must pass
    authenticated_command_payload -- signed by the socket's owner, `type`
    equal to the signed one, addressed to this host, carrying a nonce, used
    once. On a signed-commands socket the session loop has already run
    exactly that check (and spent the signature), so it is not run twice.
    """
    from ..host.auth import authenticated_command_payload
    from ..host.ws_router.connect import replay_check_for

    conn = conn or {}
    if not conn.get("authenticated") or not conn.get("agent_address"):
        return None, "unauthorized: ADMIN commands need an authenticated connection (send CONNECT first)"
    if conn.get("signed_commands"):
        return data, None
    verified, error = authenticated_command_payload(
        data, conn["agent_address"], conn.get("recipient_address"),
        replay_check_for(conn, route_handlers),
    )
    if error:
        return None, error
    return {**verified, "payload": verified, "from": data.get("from"),
            "signature": data.get("signature")}, None


async def handle_admin_message(data, send_msg, route_handlers, conn=None):
    """Handle ADMIN_* messages from an authenticated connection."""
    trust_agent = route_handlers["trust_agent"]
    data, err = _admin_command(data, route_handlers, conn)
    if err:
        await send_msg({"type": "ERROR", "message": err})
        return
    msg_type = data.get("type")

    _, agent_address, sig_valid, err = route_handlers["auth"](data, "open")
    if err or not sig_valid:
        await send_msg({"type": "ERROR", "message": err or "invalid signature"})
        return

    if not trust_agent.is_admin(agent_address):
        await send_msg({"type": "ERROR", "message": "forbidden: admin only"})
        return

    payload = data.get("payload", {})
    client_id = payload.get("client_id")

    if msg_type == "ADMIN_PROMOTE":
        if not client_id:
            await send_msg({"type": "ERROR", "message": "client_id required"})
            return
        result = route_handlers["admin_trust_promote"](client_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "promote", **result})

    elif msg_type == "ADMIN_DEMOTE":
        if not client_id:
            await send_msg({"type": "ERROR", "message": "client_id required"})
            return
        result = route_handlers["admin_trust_demote"](client_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "demote", **result})

    elif msg_type == "ADMIN_BLOCK":
        if not client_id:
            await send_msg({"type": "ERROR", "message": "client_id required"})
            return
        reason = payload.get("reason", "")
        result = route_handlers["admin_trust_block"](client_id, reason)
        await send_msg({"type": "ADMIN_RESULT", "action": "block", **result})

    elif msg_type == "ADMIN_UNBLOCK":
        if not client_id:
            await send_msg({"type": "ERROR", "message": "client_id required"})
            return
        result = route_handlers["admin_trust_unblock"](client_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "unblock", **result})

    elif msg_type == "ADMIN_GET_LEVEL":
        if not client_id:
            await send_msg({"type": "ERROR", "message": "client_id required"})
            return
        result = route_handlers["admin_trust_level"](client_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "get_level", **result})

    elif msg_type == "ADMIN_ADD":
        if not trust_agent.is_super_admin(agent_address):
            await send_msg({"type": "ERROR", "message": "forbidden: super admin only"})
            return
        admin_id = payload.get("admin_id")
        if not admin_id:
            await send_msg({"type": "ERROR", "message": "admin_id required"})
            return
        result = route_handlers["admin_admins_add"](admin_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "add_admin", **result})

    elif msg_type == "ADMIN_REMOVE":
        if not trust_agent.is_super_admin(agent_address):
            await send_msg({"type": "ERROR", "message": "forbidden: super admin only"})
            return
        admin_id = payload.get("admin_id")
        if not admin_id:
            await send_msg({"type": "ERROR", "message": "admin_id required"})
            return
        result = route_handlers["admin_admins_remove"](admin_id)
        await send_msg({"type": "ADMIN_RESULT", "action": "remove_admin", **result})

    else:
        await send_msg({"type": "ERROR", "message": f"Unknown admin action: {msg_type}"})
