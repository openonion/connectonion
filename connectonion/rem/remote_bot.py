"""A sealed native turn on a second Host. The Bot file stays at the origin."""

import asyncio
import hashlib
import json
from uuid import uuid4

from ..network import sealed
from ..network.connect import RemoteAgent
from . import bots
from .files import RemError, read_json, state_path, write_json
from .policy_own import this_device


def peers(root, local):
    if not isinstance(local, str) or not bots.ADDRESS.fullmatch(local):
        return []
    from .device_ownership import owned_peers
    return owned_peers(root, local)


def check(root, device):
    if not device or device == this_device():
        return False
    local = bots.host_binding(root).get("address")
    if not isinstance(device, str) or not bots.ADDRESS.fullmatch(device) or device not in peers(root, local):
        raise RemError("This device has no verified execution Host. Check pairing or select this computer.")
    return True


def runtime(fields):
    return {key: fields.get(key, "") for key in ("harness", "provider", "model")}


async def _request(client, socket, direct, body):
    request_id = uuid4().hex
    frame = client._build_command_message({"type": "REM_BOT", "request_id": request_id, **body}, direct)
    await socket.send(json.dumps(frame))
    while True:
        reply = json.loads(await socket.recv())
        if reply.get("type") == "PING":
            await socket.send(json.dumps({"type": "PONG"}))
        elif reply.get("type") == "ERROR":
            raise RemError("Remote Host rejected the Bot request.")
        elif reply.get("type") == "REM_BOT_RESULT" and reply.get("request_id") == request_id:
            if not reply.get("ok"):
                raise RemError(reply.get("error") or "Remote Bot unavailable.")
            return reply["result"]


async def _exchange(root, keys, peer, request):
    import websockets

    client = RemoteAgent(peer, keys=keys)
    await client._try_resolve_endpoint()
    connection, direct = await client._open_best_connection(websockets)
    async with connection as socket:
        if not isinstance(socket, sealed.SealedSocket):
            raise RemError("Remote Bot needs a sealed Host connection.")
        await socket.send(json.dumps(client._build_connect_message(direct)))
        if await client._wait_for_direct_command_connected(socket):
            raise RemError("The other Host did not accept this device.")
        # Prove support before sharing a single word of the Bot's assignment.
        probe = {key: request[key] for key in ("bot", "runtime")}
        if await asyncio.wait_for(_request(client, socket, direct, probe), 12) is not True:
            raise RemError("Remote Bot runtime unavailable.")
        check(root, peer)
        if "prompt" not in request:
            return True
        return await _request(client, socket, direct, request)


def exchange(root, keys, peer, request):
    from websockets.exceptions import WebSocketException
    try:
        timeout = 900 if "prompt" in request else 25
        return asyncio.run(asyncio.wait_for(_exchange(root, keys, peer, request), timeout))
    except (OSError, WebSocketException, sealed.SealError, sealed.SealRefused) as error:
        raise RemError("Remote Host unavailable. Check the other computer before retrying.") from error


def dispatch(root, co_dir, session_id, fields, **turn):
    from ..project import project_identity
    peer = fields["device"]
    keys = project_identity(co_dir)
    if not check(root, peer) or not keys or keys["address"] != bots.host_binding(root).get("address"):
        raise RemError("The originating Host changed. Check device pairing.")
    return exchange(root, keys, peer, {"bot": session_id, "runtime": runtime(fields), **turn})


def _target(request, conn, routes):
    root, owner = routes.get("rem_root"), conn.get("agent_address")
    local = routes.get("identity", {}).get("address")
    trust = routes.get("trust_agent")
    if not (root and local and owner and conn.get("authenticated") and conn.get("signed_commands")
            and conn.get("sealed_by") == owner and conn.get("recipient_address") == local
            and not conn.get("session_sync_only") and trust and trust.is_admin(owner)
            and owner in peers(root, local) and routes.get("bot_agent")):
        raise RemError("Remote Bot requires a paired owner and Host admin.")
    name = request.get("bot")
    if not isinstance(name, str) or not name.startswith("bot-") or len(name) > 128:
        raise RemError("Invalid Bot name.")
    bot = bots.read_bot(root, name[4:])
    fields = (bot or {}).get("runtime", {})
    if (not bot or bot.get("status") != "active" or fields.get("device") not in (None, "", this_device())
            or runtime(fields) != request.get("runtime")):
        raise RemError("Choose the same active Bot and local runtime on the receiving Host.")
    return root, owner, name


def run(request, conn, routes):
    root, owner, name = _target(request, conn, routes)
    if "prompt" not in request:
        return True
    prompt, card = request["prompt"], request.get("card")
    if not all(isinstance(x, str) and 0 < len(x) <= 131072 for x in (prompt, card)):
        raise RemError("Invalid or oversized remote Bot turn.")
    scope = [owner, name, request["runtime"]]
    key = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    folder = state_path(root, "bot-runtime/" + key)
    from .tasks import _lock
    with _lock(folder):
        _target(request, conn, routes)
        agent = routes["bot_agent"](name)
        from ..cli.co_ai.native_host import _NativeHostAgent
        if not isinstance(agent, _NativeHostAgent):
            raise RemError("This Host cannot run that native Bot.")
        # The remote Bot supplies a local capability, never its conversation or private memory.
        del agent.bot_card
        return _turn(agent, folder / "resume.json", owner, prompt, card, request.get("mode"))


def _turn(agent, path, owner, prompt, card, mode):
    from ..core.mode import AUTO, READ_ONLY
    previous = read_json(path, {})
    digest = hashlib.sha256(card.encode()).hexdigest()
    session = {"session_id": path.parent.name, "requester": {"address": owner, "level": "admin"},
               "mode": AUTO if mode == AUTO else READ_ONLY, "trace": previous.get("trace", [])}
    if not session["trace"] or previous.get("digest") != digest:
        prompt = f"{card}\n\nReturn your answer here. The controlling notebook is on another computer.\n\n{prompt}"
    result = agent.input(prompt, session=session)
    thread = agent._native_thread()
    trace = [{"type": "provider_invocation", "provider": agent.provider, "status": "completed",
              "sessionId": thread}] if thread else []
    write_json(path, {"digest": digest, "trace": trace})
    return result


async def handle(request, send, conn, routes):
    reply = {"type": "REM_BOT_RESULT", "request_id": request.get("request_id"), "ok": False}
    try:
        reply.update(result=await asyncio.to_thread(run, request, conn, routes), ok=True)
    except RemError as error:
        reply["error"] = str(error)
    except (OSError, RuntimeError, ValueError):
        reply["error"] = "Remote Bot failed. Check the runtime on the other computer."
    await send(reply)
