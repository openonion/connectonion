"""Selected Mac pairing can spend eight seconds checking read-only availability."""

import asyncio
import importlib
from unittest.mock import AsyncMock

import pytest

from connectonion.rem import reader

connect = importlib.import_module("connectonion.network.connect")
ADDRESS = "0x" + "a" * 64


@pytest.fixture
def reads(monkeypatch):
    monkeypatch.setattr(reader, "_PRESENCE_DELAY", 0.02, raising=False)
    presence = AsyncMock(return_value=True)
    direct = AsyncMock(return_value=None)
    monkeypatch.setattr(connect, "relay_presence", presence)
    monkeypatch.setattr(connect, "resolve_endpoint", direct)
    return presence, direct


def test_normal_answer_does_not_duplicate_traffic(reads):
    presence, direct = reads
    assert reader.host_online(ADDRESS, timeout=8)
    presence.assert_awaited_once()
    direct.assert_not_awaited()


@pytest.mark.parametrize("winner", [1, 2])
def test_slow_original_or_second_read_can_win(reads, winner):
    presence, direct = reads
    started, stopped = [], []
    both_started = asyncio.Event()

    async def reply(address, relay, timeout):
        assert address == ADDRESS
        n = len(started) + 1
        started.append(n)
        try:
            if n == 2:
                both_started.set()
            if n == winner:
                await both_started.wait()
                return True
            await asyncio.sleep(10)
        finally:
            stopped.append(n)

    presence.side_effect = reply
    assert reader.host_online(ADDRESS, timeout=0.3)
    assert started == [1, 2]
    assert sorted(stopped) == started
    direct.assert_not_awaited()


# Both relay reads and direct discovery must start before the deadline.
# A loaded CI worker can pause for longer than 120 ms between wakeups.
MULTI_READ_TIMEOUT = 1.0


@pytest.mark.parametrize("timeout, attempts", [(0.01, 1), (MULTI_READ_TIMEOUT, 2)])
def test_never_extend_the_deadline_or_leave_a_read_running(reads, timeout, attempts):
    presence, direct = reads
    stopped = []

    async def stall(*args):
        try:
            await asyncio.sleep(10)
        finally:
            stopped.append(True)

    presence.side_effect = stall
    assert not reader.host_online(ADDRESS, timeout=timeout)
    assert len(stopped) == presence.await_count == attempts
    assert direct.await_count == attempts - 1


@pytest.mark.parametrize("endpoint", [None, "ws://localhost/ws"])
def test_immediate_miss_keeps_existing_direct_lookup(reads, endpoint):
    presence, direct = reads
    presence.return_value = False
    direct.return_value = endpoint
    assert reader.host_online(ADDRESS, timeout=8) is bool(endpoint)
    presence.assert_awaited_once()
    direct.assert_awaited_once()


@pytest.mark.parametrize("valid", [True, False])
def test_bad_reply_does_not_cancel_other_read(reads, valid):
    presence, direct = reads
    replies = iter([True, False])

    async def reply(*args):
        if next(replies):
            await asyncio.sleep(0.04)
            raise ValueError("invalid relay timestamp")
        await asyncio.sleep(0.04)
        return valid

    presence.side_effect = reply
    assert reader.host_online(ADDRESS, timeout=0.3) is valid
    direct.assert_awaited_once()


def test_if_both_reads_stall_a_verified_endpoint_can_still_win(reads):
    presence, direct = reads

    async def stall(*args):
        await asyncio.sleep(10)

    presence.side_effect = stall
    direct.return_value = "ws://localhost/ws"
    assert reader.host_online(ADDRESS, timeout=0.3)
    assert presence.await_count == 2
    direct.assert_awaited_once()

def test_simultaneous_invalid_and_valid_reply(reads):
    presence, direct = reads
    started = asyncio.Event()

    async def reply(*args):
        if presence.await_count == 1:
            await started.wait()
            raise ValueError("invalid JSON")
        started.set()
        return True

    presence.side_effect = reply
    assert reader.host_online(ADDRESS, timeout=0.3)
    assert presence.await_count == 2
    direct.assert_not_awaited()


def test_direct_network_error_does_not_lose_a_late_online_answer(reads):
    presence, direct = reads
    attempted = asyncio.Event()

    async def slow(*args):
        await attempted.wait()
        await asyncio.sleep(0.01)
        return True

    async def unavailable(*args):
        attempted.set()
        raise ConnectionError("network changed")

    presence.side_effect = slow
    direct.side_effect = unavailable
    assert reader.host_online(ADDRESS, timeout=0.3)
    direct.assert_awaited_once()


def test_deadline_cancels_direct_and_both_presence_reads(reads):
    presence, direct = reads
    stopped = []

    async def stall(*args):
        try:
            await asyncio.sleep(10)
        finally:
            stopped.append(True)

    presence.side_effect = direct.side_effect = stall
    assert not reader.host_online(ADDRESS, timeout=MULTI_READ_TIMEOUT)
    assert len(stopped) == 3
    assert presence.await_count == 2
    direct.assert_awaited_once()
