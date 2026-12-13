"""An owner can place a Bot's next native turn on a second, verified Host."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from connectonion import address
from connectonion.cli.co_ai.native_host import host_agent_factory
from connectonion.plugins import coding_agents
from connectonion.rem import bots, remote_bot
from connectonion.rem.files import RemError


@pytest.fixture
def pair(tmp_path, monkeypatch):
    left, right = tmp_path / "mac" / "rem", tmp_path / "desk" / "rem"
    keys, peer = address.generate(), address.generate()
    for root, identity in [(left, keys), (right, peer)]:
        root.mkdir(parents=True)
        bots.provision(root, ["code"], defaults=False)
        address.save(identity, root.parent)
    chosen = {left: keys["address"], right: peer["address"]}
    monkeypatch.setattr(bots, 'host_binding', lambda root: {"address": chosen[root], "directory": str(root.parent)})
    mine = {left: [chosen[right]], right: [chosen[left]]}
    monkeypatch.setattr(remote_bot, 'peers', lambda root, local: mine[root] if chosen[root] == local else [])
    routes = dict(rem_root=right, identity=peer, trust_agent=SimpleNamespace(is_admin=lambda a: a == chosen[left]),
                  bot_agent=host_agent_factory(right.parent, right.parent, "codex"))
    conn = dict(authenticated=True, agent_address=chosen[left], sealed_by=chosen[left],
                signed_commands=True, recipient_address=chosen[right])
    return left, right, chosen, mine, routes, conn


def test_select_and_resume_on_verified_host_only(pair, monkeypatch):
    left, right, chosen, mine, routes, conn = pair
    calls = []

    def native(**kw):
        calls.append(kw)
        return json.dumps({"session_id": "remote-thread", "last_message": "Done on desk"})

    def exchange(root, keys, peer, request):
        assert keys['address'] == chosen[left] and peer == chosen[right]
        return remote_bot.run(request, conn, routes)

    monkeypatch.setattr(coding_agents, "_run_codex", native)
    monkeypatch.setattr(remote_bot, "exchange", exchange)
    bots.remember(left, "code", "Always show the evidence.")
    bots.configure(left, "bots/code", "codex", "", "", chosen[right])
    factory = host_agent_factory(left.parent, left.parent, "codex")
    for text in ["Review", "Again"]:
        agent = factory("bot-code")
        assert agent.input(text) == "Done on desk"
        assert agent.current_session["messages"][-1]["content"] == "Done on desk"
    assert len(calls) == 2
    assert "Always show the evidence." in calls[0]["prompt"]
    assert calls[1]["session_id"] == "remote-thread"
    assert not bots.read_bot(right, "code")["session"]["messages"]
    mine[left].clear()
    with pytest.raises(RemError, match="Host"):
        factory("bot-code")
    assert len(calls) == 2


@pytest.mark.parametrize("change", [{"authenticated": False}, {"signed_commands": False},
                                    {"sealed_by": None}, {"session_sync_only": True},
                                    {"agent_address": "visitor"}, {"recipient_address": "elsewhere"}])
def test_require_sealed_admin_and_matching_destination(pair, change):
    _, _, _, _, routes, conn = pair
    with pytest.raises(RemError, match="owner"):
        remote_bot.run({}, {**conn, **change}, routes)


def test_check_remote_runtime_and_revoke(pair):
    left, right, chosen, mine, routes, conn = pair
    req = {"bot": "bot-code", "runtime": {"harness": "codex", "model": "", "provider": ""}}
    assert remote_bot.run(req, conn, routes) is True
    bots.configure(right, "bots/code", "claude-code", "", "")
    with pytest.raises(RemError, match="runtime"):
        remote_bot.run(req, conn, routes)
    mine[right].clear()
    with pytest.raises(RemError, match="owner"):
        remote_bot.run(req, conn, routes)


@pytest.mark.asyncio
async def test_sealed_turn_through_owner_hosts(pair, monkeypatch):
    from connectonion.network import sealed
    from connectonion.network.host.session import ActiveSessionRegistry, SessionStorage
    from connectonion.network.host.ws_router.session import run_ws_session
    from unittest.mock import AsyncMock
    import websockets

    left, right, chosen, _, routes, _ = pair
    routes["agent_metadata"] = {"address": chosen[right]}
    routes['trust_agent'].get_level = lambda _: "admin"
    routes['trust_agent'].config = {}
    monkeypatch.setattr(remote_bot.RemoteAgent, "_try_resolve_endpoint", AsyncMock())
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            await incoming.put(None)

        async def send(self, raw):
            frame = json.loads(raw)
            assert frame["type"] in ("SEAL", "SEALED")
            await incoming.put(frame)

        async def recv(self):
            return json.dumps(await outgoing.get())

    async def host():
        send, receive, signer = await sealed.host_seal_or_pass(outgoing.put, incoming.get, routes["identity"])
        await run_ws_session(send, receive, route_handlers=routes, sealed_by=signer,
                             storage=SessionStorage(right.parent / "sessions.jsonl"),
                             registry=ActiveSessionRegistry(), trust="open", enable_ping=False)

    monkeypatch.setattr(websockets, "connect", AsyncMock(return_value=Socket()))
    monkeypatch.setattr(coding_agents, "_run_codex", lambda **kw: json.dumps(
        {"session_id": "signed-thread", "last_message": "Remote answer"}))
    request = {"bot": "bot-code", "runtime": {"harness": "codex", "model": "", "provider": ""},
               "prompt": "private turn", "card": "My instructions"}
    response, _ = await asyncio.wait_for(asyncio.gather(
        remote_bot._exchange(left, address.load(left.parent), chosen[right], request), host()), timeout=5)
    assert response == "Remote answer"


def test_no_runtime_change_after_failed_probe(pair, monkeypatch):
    left, right, chosen, _, routes, conn = pair
    monkeypatch.setattr(remote_bot, "exchange", lambda *args: remote_bot.run(args[-1], conn, routes))
    bots.configure(left, "bots/code", "codex", "", "", chosen[right])
    with pytest.raises(RemError, match="runtime"):
        bots.configure(left, "bots/code", "claude-code", "", "", chosen[right])
    assert bots.read_bot(left, "code")["runtime"]["harness"] == "codex"


def test_real_paired_selector_keeps_peer_out_of_shared_data(tmp_path, monkeypatch):
    from connectonion.rem import reader, device_ownership
    local, peer = "0x" + "1" * 64, "0x" + "2" * 64
    root = tmp_path / "rem"
    root.mkdir()
    bots.provision(root)
    monkeypatch.setattr(bots, "host_binding", lambda root: {"address": local})
    device_ownership.decide(root, local, peer, "mine")
    assert reader._bot_data(root, [], public=False)["bot_peers"] == [peer]
    assert reader._bot_data(root, [], public=True)["bot_peers"] == []
