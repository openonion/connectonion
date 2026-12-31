"""A direct endpoint that stops answering must not take the agent with it.

#643 made `resolve_endpoint` work for the first time, so clients now reach an
agent on its own address — localhost, LAN, then public — instead of always
going through the relay. The endpoint is resolved once and cached for the life
of the RemoteAgent:

    if self._endpoint_resolved:
        return
    self._endpoint_resolved = True
    self._resolved_endpoint = await resolve_endpoint(...)

and then used with no way back:

    if self._resolved_endpoint:
        ws_url = self._resolved_endpoint
        is_direct = True
    else:
        ws_url = f"{self._relay_url}/ws/input"

So if the agent restarts on another port, or the caller moves off that network,
every later call on that RemoteAgent fails — over a path that worked before
#643, because before #643 resolution never succeeded and everything went
through the relay. That is the regression the change brought with it.

The relay is still there and still reaches the agent. Falling back to it costs
one failed connection; not falling back costs the conversation.

The cached endpoint is forgotten at the same time, so the next call resolves
again rather than retrying a corpse every turn.
"""

import asyncio
import json

import pytest

from connectonion.network.connect import RemoteAgent


AGENT = "0x" + "e" * 64
DEAD = "ws://10.0.0.99:9999/ws"
RELAY = "wss://relay.test"


class FakeWebSocket:
    def __init__(self, script):
        self.script = list(script)
        self.sent = []
        self._outbox = []

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        for trigger, replies in self.script:
            if message.get("type") == trigger:
                for reply in replies:
                    reply = dict(reply)
                    if reply.get("type") == "EXEC_RESULT" and "exec_id" in message:
                        reply["exec_id"] = message["exec_id"]
                    if reply.get("type") == "OUTPUT" and "input_id" in message:
                        reply["input_id"] = message["input_id"]
                    self._outbox.append(reply)

    async def recv(self):
        if not self._outbox:
            raise AssertionError(
                f"waited for a frame nobody sent; sent so far: "
                f"{[m.get('type') for m in self.sent]}")
        return json.dumps(self._outbox.pop(0))

    def __await__(self):
        """`websockets.connect(url)` is awaitable and returns the protocol; the
        code now awaits it before entering, so the stand-in must be too."""
        async def _self():
            return self
        return _self().__await__()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


EXEC_OK = [
    ("CONNECT", [{"type": "CONNECTED", "session_id": "s1"}]),
    ("EXEC", [{"type": "EXEC_RESULT", "status": "success", "result": "FROM-RELAY"}]),
]

INPUT_OK = [
    ("CONNECT", [{"type": "CONNECTED", "session_id": "s1"}]),
    ("INPUT", [{"type": "OUTPUT", "result": "FROM-RELAY", "session": {}}]),
]


def _agent_whose_direct_endpoint_is_dead(monkeypatch, script):
    """Connecting to DEAD refuses; the relay answers."""
    import websockets

    relay_socket = FakeWebSocket(script)
    attempts = []

    def connect(url, *a, **k):
        attempts.append(url)
        if url == DEAD:
            raise ConnectionRefusedError("nothing is listening there any more")
        return relay_socket

    monkeypatch.setattr(websockets, "connect", connect)

    agent = RemoteAgent(AGENT, keys=None, relay_url=RELAY)
    agent._endpoint_resolved = True          # already resolved, as after one call
    agent._resolved_endpoint = DEAD
    return agent, attempts, relay_socket


class TestCallFallsBack:

    def test_it_still_returns_a_result(self, monkeypatch):
        agent, _, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

        assert agent.call("bash", command="pwd").ok

    def test_the_result_came_from_the_relay(self, monkeypatch):
        agent, attempts, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

        result = agent.call("bash", command="pwd")

        assert "FROM-RELAY" in result.text
        assert attempts == [DEAD, f"{RELAY}/ws/input"], attempts

    def test_the_dead_endpoint_is_forgotten(self, monkeypatch):
        """Otherwise every later call pays for the same refusal first."""
        agent, _, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

        agent.call("bash", command="pwd")

        assert agent._resolved_endpoint is None


class TestInputFallsBackToo:

    def test_it_still_answers(self, monkeypatch):
        agent, _, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, INPUT_OK)

        assert "FROM-RELAY" in agent.input("hello").text

    def test_it_tried_direct_first(self, monkeypatch):
        agent, attempts, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, INPUT_OK)

        agent.input("hello")

        assert attempts[0] == DEAD


class TestTheConnectMessageMatchesThePathItIsSentOn:
    """`_build_connect_message(is_direct)` differs between the two. A fallback
    that reused the direct message would be signed for the wrong recipient."""

    def test_the_relay_gets_a_relay_shaped_connect(self, monkeypatch):
        agent, _, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

        agent.call("bash", command="pwd")

        sent = [m for m in socket.sent if m.get("type") == "CONNECT"][0]
        expected = agent._build_connect_message(False)
        assert set(sent) == set(expected)


class TestWhatMustNotChange:

    def test_a_working_direct_endpoint_is_not_second_guessed(self, monkeypatch):
        import websockets

        socket = FakeWebSocket(EXEC_OK)
        attempts = []
        monkeypatch.setattr(websockets, "connect",
                            lambda url, *a, **k: (attempts.append(url), socket)[1])

        agent = RemoteAgent(AGENT, keys=None, relay_url=RELAY)
        agent._endpoint_resolved = True
        agent._resolved_endpoint = "ws://10.0.0.5:8797/ws"

        assert agent.call("bash", command="pwd").ok
        assert attempts == ["ws://10.0.0.5:8797/ws"]
        assert agent._resolved_endpoint == "ws://10.0.0.5:8797/ws"

    def test_a_relay_only_agent_is_untouched(self, monkeypatch):
        import websockets

        socket = FakeWebSocket(EXEC_OK)
        attempts = []
        monkeypatch.setattr(websockets, "connect",
                            lambda url, *a, **k: (attempts.append(url), socket)[1])

        agent = RemoteAgent(AGENT, keys=None, relay_url=RELAY)
        agent._endpoint_resolved = True
        agent._resolved_endpoint = None

        assert agent.call("bash", command="pwd").ok
        assert attempts == [f"{RELAY}/ws/input"]

    def test_a_relay_that_also_refuses_still_raises(self, monkeypatch):
        """Falling back is not the same as pretending it worked."""
        import websockets

        def refuse(url, *a, **k):
            raise ConnectionRefusedError(url)

        monkeypatch.setattr(websockets, "connect", refuse)

        agent = RemoteAgent(AGENT, keys=None, relay_url=RELAY)
        agent._endpoint_resolved = True
        agent._resolved_endpoint = DEAD

        with pytest.raises(Exception):
            agent.call("bash", command="pwd")


def test_keepalives_do_not_extend_a_call_or_repeat_execution(monkeypatch):
    script = [EXEC_OK[0], ("EXEC", [{"type": "PING"}] * 12 + EXEC_OK[1][1])]
    agent, _, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, script)
    recv = socket.recv

    async def paced():
        if socket.sent[-1]["type"] != "CONNECT":
            await asyncio.sleep(0.02)
        return await recv()

    monkeypatch.setattr(socket, "recv", paced)
    result = agent.call("bash", command="co --version", timeout=0.12)
    assert not result.ok and "timed out" in result.error
    assert "before retrying" in result.error
    assert [m["type"] for m in socket.sent].count("EXEC") == 1


def test_a_timeout_during_discovery_never_sends_the_command(monkeypatch):
    agent, attempts, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

    async def slow_resolution():
        await asyncio.sleep(0.15)

    monkeypatch.setattr(agent, "_try_resolve_endpoint", slow_resolution)
    result = agent.call("bash", command="co --version", timeout=0.03)
    assert not result.ok and "timed out" in result.error
    assert "co host --status" in result.error
    assert not attempts and not socket.sent


def test_call_closes_a_socket_if_the_handshake_times_out(monkeypatch):
    from unittest.mock import AsyncMock

    agent, _, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)
    socket.close = AsyncMock()
    agent._keys = {"address": AGENT}  # A signed relay call negotiates a sealed channel.

    async def stall(ws):
        await asyncio.sleep(1)

    monkeypatch.setattr(agent, "_negotiate_seal", stall)
    result = agent.call("bash", command="co --version", timeout=0.04)
    assert not result.ok and "co host --status" in result.error
    socket.close.assert_awaited_once()
    assert not socket.sent


def test_discovery_can_resume_after_a_timeout(monkeypatch):
    from importlib import import_module
    module = import_module("connectonion.network.connect")
    agent, _, _ = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)
    agent._forget_direct_endpoint()
    resolutions = []

    async def resolve(*args):
        resolutions.append(True)
        if len(resolutions) == 1:
            await asyncio.sleep(1)
        return None

    monkeypatch.setattr(module, "resolve_endpoint", resolve)
    assert not agent.call("bash", timeout=0.05, command="co --version").ok
    assert agent.call("bash", timeout=1, command="co --version").ok
    assert len(resolutions) == 2


def test_slow_socket_cleanup_cannot_erase_a_confirmed_result(monkeypatch):
    agent, _, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)
    closed = []

    async def slow_exit(self, *exc):
        try:
            await asyncio.sleep(1)
        finally:
            closed.append(True)

    monkeypatch.setattr(type(socket), "__aexit__", slow_exit)
    result = agent.call("bash", command="co --version", timeout=0.1)
    assert result.ok and result.text == "FROM-RELAY"
    assert closed == [True]
    assert [m["type"] for m in socket.sent].count("EXEC") == 1


def test_an_earlier_handshake_timeout_does_not_claim_the_whole_budget(monkeypatch):
    agent, _, socket = _agent_whose_direct_endpoint_is_dead(monkeypatch, EXEC_OK)

    async def no_response():
        raise TimeoutError

    monkeypatch.setattr(socket, "recv", no_response)
    result = agent.call("bash", command="co --version", timeout=60)
    assert not result.ok and "timed out" in result.error and "60" not in result.error
    assert [m["type"] for m in socket.sent] == ["CONNECT"]
