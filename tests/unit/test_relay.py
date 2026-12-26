"""
LLM-Note: Tests for relay

What it tests:
- Relay functionality

Components under test:
- Module: relay
"""
#!/usr/bin/env python3
"""
Unit tests for relay.py - WebSocket relay client functionality.

Tests cover:
- WebSocket connection establishment
- ANNOUNCE message sending
- INPUT message receiving (with/without timeout)
- OUTPUT message sending
- Serve loop with heartbeat mechanism
- Error handling (ConnectionClosed, TimeoutError, malformed JSON)

All tests use mocked WebSocket connections to avoid network dependencies.
"""

import pytest
import json
import asyncio
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from connectonion.network import relay
import websockets
import websockets.exceptions  # not re-exported by the package since websockets 14


class TestRelayConnection:
    """Test relay connection establishment."""

    @pytest.mark.asyncio
    async def test_connect_default_url(self, monkeypatch):
        """An omitted relay follows the same runtime backend selection."""
        monkeypatch.setenv("CONNECTONION_BACKEND_URL", "http://127.0.0.1:9000/")
        with patch('websockets.connect', new_callable=AsyncMock) as mock_connect:
            mock_ws = AsyncMock()
            mock_connect.return_value = mock_ws

            result = await relay.connect()

            # A transport ping detects silent peers independently of ANNOUNCE.
            mock_connect.assert_called_once_with(
                "ws://127.0.0.1:9000/ws/announce", ping_interval=20, ping_timeout=20, max_size=256 * 1024 * 1024
            )
            assert result == mock_ws

    @pytest.mark.asyncio
    async def test_connect_custom_url(self):
        """Test connecting to custom relay URL."""
        with patch('websockets.connect', new_callable=AsyncMock) as mock_connect:
            mock_ws = AsyncMock()
            mock_connect.return_value = mock_ws
            custom_url = "ws://localhost:8000"

            result = await relay.connect(custom_url)

            # Base URL should have /ws/announce appended.
            mock_connect.assert_called_once_with(
                "ws://localhost:8000/ws/announce", ping_interval=20, ping_timeout=20, max_size=256 * 1024 * 1024
            )
            assert result == mock_ws

    @pytest.mark.asyncio
    async def test_connect_handles_connection_error(self):
        """Test connection error handling."""
        with patch('websockets.connect', new_callable=AsyncMock) as mock_connect:
            mock_connect.side_effect = websockets.exceptions.WebSocketException("Connection failed")

            with pytest.raises(websockets.exceptions.WebSocketException):
                await relay.connect()


class TestAnnounceMessage:
    """Test ANNOUNCE message sending."""

    @pytest.mark.asyncio
    async def test_send_announce_success(self):
        """Test successfully sending ANNOUNCE message."""
        mock_ws = AsyncMock()
        announce_msg = {
            "type": "ANNOUNCE",
            "address": "0x1234567890abcdef",
            "short_address": "co1234",
            "description": "Test agent",
            "capabilities": ["math", "search"],
            "timestamp": 1234567890,
            "signature": "0xsignature..."
        }

        await relay.send_announce(mock_ws, announce_msg)

        # Verify message was sent as JSON
        mock_ws.send.assert_called_once()
        sent_data = mock_ws.send.call_args[0][0]
        assert json.loads(sent_data) == announce_msg

    @pytest.mark.asyncio
    async def test_send_announce_serializes_correctly(self):
        """Test that ANNOUNCE message is properly JSON serialized."""
        mock_ws = AsyncMock()
        announce_msg = {
            "type": "ANNOUNCE",
            "address": "0xtest",
            "timestamp": 12345
        }

        await relay.send_announce(mock_ws, announce_msg)

        sent_data = mock_ws.send.call_args[0][0]
        # Should be valid JSON string
        parsed = json.loads(sent_data)
        assert parsed["type"] == "ANNOUNCE"
        assert parsed["address"] == "0xtest"
        assert parsed["timestamp"] == 12345


class TestWaitForTask:
    """Test INPUT message receiving with timeout handling."""

    @pytest.mark.asyncio
    async def test_recv_relay_msg_receives_input(self):
        """Test receiving INPUT message successfully."""
        mock_ws = AsyncMock()
        input_msg = {
            "type": "INPUT",
            "input_id": "abc123",
            "prompt": "Calculate 2+2",
            "from_address": "0xsender"
        }
        mock_ws.recv.return_value = json.dumps(input_msg)

        result = await relay.recv_relay_msg(mock_ws)

        assert result == input_msg
        assert result["type"] == "INPUT"
        assert result["prompt"] == "Calculate 2+2"

    @pytest.mark.asyncio
    async def test_recv_relay_msg_with_timeout_success(self):
        """Test receiving INPUT message within timeout."""
        mock_ws = AsyncMock()
        input_msg = {"type": "INPUT", "input_id": "123", "prompt": "test"}
        mock_ws.recv.return_value = json.dumps(input_msg)

        result = await relay.recv_relay_msg(mock_ws, timeout=5.0)

        assert result == input_msg
        mock_ws.recv.assert_called_once()

    @pytest.mark.asyncio
    async def test_recv_relay_msg_timeout_expires(self):
        """Test timeout raises asyncio.TimeoutError."""
        mock_ws = AsyncMock()
        # Simulate slow response
        async def slow_recv():
            await asyncio.sleep(10)
            return json.dumps({"type": "INPUT"})

        mock_ws.recv = slow_recv

        with pytest.raises(asyncio.TimeoutError):
            await relay.recv_relay_msg(mock_ws, timeout=0.1)

    @pytest.mark.asyncio
    async def test_recv_relay_msg_no_timeout(self):
        """Test waiting indefinitely when no timeout specified."""
        mock_ws = AsyncMock()
        input_msg = {"type": "INPUT", "input_id": "xyz", "prompt": "wait forever"}
        mock_ws.recv.return_value = json.dumps(input_msg)

        result = await relay.recv_relay_msg(mock_ws, timeout=None)

        assert result == input_msg
        # recv should be called without timeout wrapper
        mock_ws.recv.assert_called_once()

    @pytest.mark.asyncio
    async def test_recv_relay_msg_handles_malformed_json(self):
        """Test error handling for malformed JSON."""
        mock_ws = AsyncMock()
        mock_ws.recv.return_value = "not valid json{"

        with pytest.raises(json.JSONDecodeError):
            await relay.recv_relay_msg(mock_ws)

    @pytest.mark.asyncio
    async def test_recv_relay_msg_handles_connection_closed(self):
        """Test error handling when connection closes."""
        mock_ws = AsyncMock()
        mock_ws.recv.side_effect = websockets.exceptions.ConnectionClosed(None, None)

        with pytest.raises(websockets.exceptions.ConnectionClosed):
            await relay.recv_relay_msg(mock_ws)


class TestSendResponse:
    """Test OUTPUT message sending."""

    @pytest.mark.asyncio
    async def test_send_response_success(self):
        """Test sending successful OUTPUT message."""
        mock_ws = AsyncMock()

        await relay.send_response(mock_ws, "input123", "Result: 42", success=True)

        mock_ws.send.assert_called_once()
        sent_data = mock_ws.send.call_args[0][0]
        output_msg = json.loads(sent_data)

        assert output_msg["type"] == "OUTPUT"
        assert output_msg["input_id"] == "input123"
        assert output_msg["result"] == "Result: 42"
        assert output_msg["success"] is True

    @pytest.mark.asyncio
    async def test_send_response_failure(self):
        """Test sending failed OUTPUT message."""
        mock_ws = AsyncMock()

        await relay.send_response(mock_ws, "input456", "Error: failed", success=False)

        sent_data = mock_ws.send.call_args[0][0]
        output_msg = json.loads(sent_data)

        assert output_msg["success"] is False
        assert output_msg["result"] == "Error: failed"

    @pytest.mark.asyncio
    async def test_send_response_default_success(self):
        """Test that success defaults to True."""
        mock_ws = AsyncMock()

        await relay.send_response(mock_ws, "id789", "Done")

        sent_data = mock_ws.send.call_args[0][0]
        output_msg = json.loads(sent_data)

        assert output_msg["success"] is True


class TestServeLoop:
    """Test main serving loop with heartbeat and task handling."""

    @pytest.mark.asyncio
    async def test_serve_loop_sends_initial_announce(self):
        """Test that serve_loop sends initial ANNOUNCE on startup."""
        mock_ws = AsyncMock()
        announce_msg = {
            "type": "ANNOUNCE",
            "address": "0xtest",
            "timestamp": 12345
        }

        # Make recv_relay_msg raise ConnectionClosed immediately to exit loop
        mock_ws.recv.side_effect = websockets.exceptions.ConnectionClosed(None, None)

        with patch('rich.console.Console.print'):
            await relay.serve_loop(mock_ws, announce_msg, session_handler=AsyncMock())

        # Should have sent initial ANNOUNCE
        assert mock_ws.send.call_count >= 1
        first_call = mock_ws.send.call_args_list[0][0][0]
        sent_msg = json.loads(first_call)
        assert sent_msg["type"] == "ANNOUNCE"

    @pytest.mark.asyncio
    async def test_serve_loop_crashes_on_missing_session_id(self):
        """Messages without session_id (and not ERROR type) crash with KeyError."""
        mock_ws = AsyncMock()
        announce_msg = {"type": "ANNOUNCE", "address": "0xtest", "timestamp": 1}

        # Message without session_id — should crash, not silently fall through
        bad_msg = {"type": "CONNECT", "to": "0xtest"}
        mock_ws.recv.side_effect = [json.dumps(bad_msg)]

        with patch('rich.console.Console.print'):
            with pytest.raises(KeyError):
                await relay.serve_loop(mock_ws, announce_msg, session_handler=AsyncMock())

    @pytest.mark.asyncio
    async def test_serve_loop_handles_error_message(self):
        """Test that ERROR messages from relay are handled gracefully."""
        mock_ws = AsyncMock()
        announce_msg = {"type": "ANNOUNCE", "address": "0xtest", "timestamp": 1}

        error_msg = {
            "type": "ERROR",
            "error": "Invalid signature"
        }

        mock_ws.recv.side_effect = [
            json.dumps(error_msg),
            websockets.exceptions.ConnectionClosed(None, None)
        ]

        # Should print error but not crash
        with patch('rich.console.Console.print') as mock_print:
            await relay.serve_loop(mock_ws, announce_msg, session_handler=AsyncMock())

            print_calls = [str(call) for call in mock_print.call_args_list]
            error_printed = any("Relay error" in str(call) for call in print_calls)
            assert error_printed

    @pytest.mark.asyncio
    async def test_serve_loop_heartbeat_without_a_key_sends_nothing(self):
        """Without addr_data there is no private key in this process, so the
        heartbeat cannot produce a signed frame.

        This used to re-stamp the original ANNOUNCE and send it, which the relay
        rejects every time — the signature covers every field. The test asserted
        that send, treating the bug as the contract. openonion/connectonion#429
        """
        mock_ws = AsyncMock()
        announce_msg = {
            "type": "ANNOUNCE",
            "address": "0xtest",
            "timestamp": 12345
        }

        # First recv: timeout (for heartbeat), second recv: ConnectionClosed to exit
        async def recv_with_timeout_then_close():
            if not hasattr(recv_with_timeout_then_close, 'called'):
                recv_with_timeout_then_close.called = True
                raise asyncio.TimeoutError()
            raise websockets.exceptions.ConnectionClosed(None, None)

        mock_ws.recv.side_effect = recv_with_timeout_then_close

        with patch('rich.console.Console.print'):
            with patch('asyncio.get_event_loop') as mock_loop:
                mock_loop.return_value.time.return_value = 99999
                await relay.serve_loop(mock_ws, announce_msg, heartbeat_interval=1, session_handler=AsyncMock())

        # The initial ANNOUNCE, and nothing from the heartbeat: a frame that
        # cannot be signed is a frame the relay is certain to refuse.
        announce_count = sum(
            1 for call in mock_ws.send.call_args_list
            if json.loads(call[0][0]).get("type") == "ANNOUNCE"
        )
        assert announce_count == 1, (
            f"sent {announce_count} ANNOUNCEs; the heartbeat should send none "
            f"without a signing key")

    @pytest.mark.asyncio
    async def test_signed_heartbeat_republishes_updated_profile(self):
        mock_ws = AsyncMock()
        profile = {"alias": "agent", "balance_usd": 4.99}
        announce_msg = {
            "type": "ANNOUNCE",
            "address": "0xtest",
            "timestamp": 1,
            "profile": profile,
        }
        mock_ws.recv.side_effect = [
            asyncio.TimeoutError(),
            websockets.exceptions.ConnectionClosed(None, None),
        ]

        def fresh_announce(_addr, _summary, **kwargs):
            return {"type": "ANNOUNCE", "profile": kwargs["profile"], "signature": "sig"}

        # The balance refresher mutates the shared profile before the next
        # heartbeat; that heartbeat must carry it instead of dropping profile.
        profile["balance_usd"] = 0.0005
        with patch('rich.console.Console.print'), patch(
            'connectonion.network.announce.create_announce_message',
            side_effect=fresh_announce,
        ) as create:
            await relay.serve_loop(
                mock_ws,
                announce_msg,
                heartbeat_interval=1,
                addr_data={"private": "present"},
                session_handler=AsyncMock(),
            )

        assert create.call_args.kwargs["profile"]["balance_usd"] == 0.0005
        heartbeat = json.loads(mock_ws.send.call_args_list[1].args[0])
        assert heartbeat["profile"]["balance_usd"] == 0.0005

    @pytest.mark.asyncio
    async def test_serve_loop_exits_on_connection_closed(self):
        """Test that serve_loop exits gracefully when connection closes."""
        mock_ws = AsyncMock()
        announce_msg = {"type": "ANNOUNCE", "address": "0xtest", "timestamp": 1}

        mock_ws.recv.side_effect = websockets.exceptions.ConnectionClosed(None, None)

        with patch('rich.console.Console.print') as mock_print:
            await relay.serve_loop(mock_ws, announce_msg, session_handler=AsyncMock())

            print_calls = [str(call) for call in mock_print.call_args_list]
            closed_printed = any("disconnected" in str(call).lower() for call in print_calls)
            assert closed_printed

    @pytest.mark.asyncio
    async def test_serve_loop_custom_heartbeat_interval(self):
        """Test that serve_loop accepts custom heartbeat interval without errors."""
        mock_ws = AsyncMock()
        announce_msg = {"type": "ANNOUNCE", "address": "0xtest", "timestamp": 1}

        call_count = 0

        async def recv_with_custom_interval():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise asyncio.TimeoutError()
            else:
                raise websockets.exceptions.ConnectionClosed(None, None)

        mock_ws.recv.side_effect = recv_with_custom_interval

        with patch('rich.console.Console.print'):
            with patch('asyncio.get_event_loop') as mock_loop:
                mock_loop.return_value.time.return_value = 99999
                await relay.serve_loop(mock_ws, announce_msg, heartbeat_interval=120, session_handler=AsyncMock())

        assert call_count >= 2, "Should have handled timeout and then connection close"


class TestRelayIntegration:
    """Integration tests combining multiple relay functions."""

    @pytest.mark.asyncio
    async def test_full_message_flow(self):
        """Test complete flow: connect → announce → receive INPUT → send OUTPUT."""
        mock_ws = AsyncMock()

        with patch('websockets.connect', new_callable=AsyncMock, return_value=mock_ws):
            # Connect
            ws = await relay.connect("ws://test")
            assert ws == mock_ws

            # Send ANNOUNCE
            announce_msg = {"type": "ANNOUNCE", "address": "0xtest"}
            await relay.send_announce(ws, announce_msg)

            # Receive INPUT
            input_msg = {"type": "INPUT", "input_id": "123", "prompt": "test"}
            mock_ws.recv.return_value = json.dumps(input_msg)
            msg = await relay.recv_relay_msg(ws)
            assert msg["input_id"] == "123"

            # Send OUTPUT
            await relay.send_response(ws, "123", "result")

            # Verify all messages were sent
            assert mock_ws.send.call_count == 2  # ANNOUNCE + OUTPUT


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestRelaySupervisorResilience:
    """The relay supervisor (server._create_relay_lifespan) must keep reconnecting
    across ANY transient failure, not die on the first non-ConnectionClosed error."""

    @pytest.mark.asyncio
    async def test_supervisor_reconnects_after_non_connectionclosed_error(self, monkeypatch):
        # Regression: the old relay_loop had no try/except around connect()/serve_loop(),
        # so a network blip surfacing as OSError escaped the loop and silently killed
        # relay_task — the agent stopped announcing and went stale on the relay until
        # restart. The supervisor must instead log, back off, and reconnect.
        import asyncio
        from connectonion.network import relay as relay_module
        from connectonion.network.host import server as server_module
        from connectonion.network.host.server import _create_relay_lifespan

        calls = {"connect": 0}
        second_attempt = asyncio.Event()

        async def boom(*args, **kwargs):
            calls["connect"] += 1
            if calls["connect"] == 2:
                second_attempt.set()
            raise OSError("simulated network blip")

        monkeypatch.setattr(relay_module, "connect", boom)
        monkeypatch.setattr(server_module.announce, "get_endpoints", lambda port: [])

        addr_data = {"address": "0x" + "a" * 64}
        on_startup, on_shutdown = _create_relay_lifespan(
            "wss://relay.test", addr_data, "summary", 8000, lambda *a, **k: None,
        )

        await on_startup()
        try:
            await asyncio.wait_for(second_attempt.wait(), timeout=5)
        finally:
            await on_shutdown()

        assert calls["connect"] >= 2, (
            "supervisor died after the first error instead of reconnecting"
        )


@pytest.mark.asyncio
async def test_busy_relay_still_renews_registration(monkeypatch):
    ws = AsyncMock()

    renewed = asyncio.Event()

    def observe_send(*args, **kwargs):
        if ws.send.await_count >= 2:
            renewed.set()

    ws.send.side_effect = observe_send

    async def busy_receive(websocket, timeout):
        await asyncio.sleep(min(timeout / 2, 0.005))
        return {"type": "ANNOUNCE_OK"}

    monkeypatch.setattr(relay, "recv_relay_msg", busy_receive)
    frame = {"type": "ANNOUNCE"}
    with patch("connectonion.network.announce.create_announce_message", return_value=frame):
        task = asyncio.create_task(relay.serve_loop(ws, frame, heartbeat_interval=0.04,
                                                   addr_data={"key": "fixture"}))
        try:
            await asyncio.wait_for(renewed.wait(), timeout=3)
            assert ws.send.await_count >= 2
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_supervisor_republishes_current_endpoints(monkeypatch):
    from connectonion.network.host import server

    endpoints = iter([["ws://192.0.2.1:8000/ws"], ["ws://192.0.2.2:8000/ws"]])
    announcements = []
    connected_again = asyncio.Event()

    async def serve(url, make_announce, **kwargs):
        announcements.append(make_announce()["endpoints"])
        if len(announcements) == 2:
            connected_again.set()
            await asyncio.Future()

    monkeypatch.setattr(server.announce, "get_endpoints", lambda port: next(endpoints))
    monkeypatch.setattr(server.announce, "create_announce_message",
                        lambda addr, summary, **kw: kw)
    monkeypatch.setattr(relay, "serve_once", serve)

    start, stop = server._create_relay_lifespan("ws://relay.test", {}, "fixture", 8000, None)
    await start()
    try:
        await asyncio.wait_for(connected_again.wait(), 5)
        assert announcements == [["ws://192.0.2.1:8000/ws"], ["ws://192.0.2.2:8000/ws"]]
    finally:
        await stop()


@pytest.mark.asyncio
async def test_heartbeat_send_failure_releases_client_reader(monkeypatch):
    started = asyncio.Event()
    closed = asyncio.Event()
    ws = AsyncMock()
    first = {"type": "CONNECT", "session_id": "session"}

    async def session_handler(send_msg, recv_msg):
        assert await recv_msg() == first
        started.set()
        assert await recv_msg() is None
        closed.set()

    frames = iter([first])

    async def receive(websocket, timeout):
        frame = next(frames, None)
        if frame is not None:
            return frame
        await started.wait()
        raise asyncio.TimeoutError

    monkeypatch.setattr(relay, "recv_relay_msg", receive)
    # Use a local transport fixture; no key generation or sealing is needed.
    monkeypatch.setattr("connectonion.network.sealed.host_seal_or_pass",
                        AsyncMock(side_effect=lambda send, recv, *a, **kw: (send, recv, None)))
    monkeypatch.setattr("connectonion.network.announce.create_announce_message", lambda *a, **kw: {})
    ws.send.side_effect = [None, websockets.exceptions.ConnectionClosedError(None, None)]
    await relay.serve_loop(ws, {}, addr_data={"key": "fixture"}, session_handler=session_handler)
    await asyncio.wait_for(closed.wait(), 2)
