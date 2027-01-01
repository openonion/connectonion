"""The owner's other browsers and phones reach the remote co rem (#3699).

A browser the Host has never seen is refused at CONNECT. Before this, the refusal
was "forbidden: Denied by fast rules" with nobody named, nothing in the Host's
log, and O Chat told the owner to check that co ai was running. Now the refusal
names the browser and the reason, the Host logs it, and a one-time code from
`co rem open --live --pair` lets that browser become an administrator, once.
"""

import json
import os
import stat
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from connectonion.network.asgi import handle_websocket
from connectonion.network.host.session import ActiveSessionRegistry
from connectonion.network.trust.ws_admin import handle_onboard_submit
from connectonion.rem import pairing

STRANGER = "0x" + "ab" * 32


def _connect_once(handlers):
    frames, sent = [{"type": "CONNECT", "payload": {"timestamp": 1}, "from": STRANGER, "signature": "0xsig"}], []

    async def receive():
        if frames:
            return {"type": "websocket.receive", "text": json.dumps(frames.pop())}
        return {"type": "websocket.disconnect"}

    async def send(message):
        sent.append(message)

    return receive, send, sent


async def _refused(handlers):
    receive, send, sent = _connect_once(handlers)
    await handle_websocket({"path": "/ws", "type": "websocket"}, receive, send, route_handlers=handlers,
                           storage=Mock(), registry=ActiveSessionRegistry(), trust="strict")
    return [json.loads(m["text"]) for m in sent if m.get("type") == "websocket.send"]


def _strict_handlers(rem_root=None):
    refuse = lambda data, trust, **kw: (None, STRANGER, True, "forbidden: Denied by fast rules")
    return {"auth": refuse, "connect_auth": refuse, "ws_input": Mock(), "rem_root": rem_root,
            "trust_agent": SimpleNamespace(config={}, get_self_address=lambda: "0xhost")}


# ---------------------------------------------------------------- the code itself

def test_a_pairing_code_opens_once_and_only_for_ten_minutes(tmp_path):
    code = pairing.mint(tmp_path, now=1000)
    assert pairing.pending(tmp_path, now=1000)
    assert not pairing.redeem(tmp_path, "not-the-code", now=1001)
    assert pairing.redeem(tmp_path, code, now=1001)
    assert not pairing.redeem(tmp_path, code, now=1002), "a code is spent by its first use"
    assert not pairing.pending(tmp_path, now=1002)

    late = pairing.mint(tmp_path, now=2000)
    assert not pairing.redeem(tmp_path, late, now=2000 + pairing.PAIR_TTL + 1)
    assert not pairing.pending(tmp_path, now=2000 + pairing.PAIR_TTL + 1)


def test_the_code_is_never_stored_only_its_hash_and_only_the_owner_can_read_it(tmp_path):
    code = pairing.mint(tmp_path, now=1000)
    saved = pairing.pair_path(tmp_path)
    assert code not in saved.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(saved.stat().st_mode) == 0o600


# ---------------------------------------------------------------- CONNECT

@pytest.mark.asyncio
async def test_a_refused_browser_is_named_in_the_error_and_in_the_host_log(tmp_path, capsys):
    events = await _refused(_strict_handlers(tmp_path))
    error = next(e for e in events if e["type"] == "ERROR")
    assert error["code"] == "not_allowed"
    assert error["identity"] == STRANGER
    assert "Denied by fast rules" in error["message"]
    logged = capsys.readouterr().out
    assert STRANGER in logged and "Denied by fast rules" in logged, "the owner must see who was refused"


@pytest.mark.asyncio
async def test_while_a_pairing_code_is_open_a_refused_browser_is_asked_for_it(tmp_path):
    pairing.mint(tmp_path)
    events = await _refused(_strict_handlers(tmp_path))
    gate = next(e for e in events if e["type"] == "ONBOARD_REQUIRED")
    assert gate["methods"] == ["pair"]
    assert gate["identity"] == STRANGER


@pytest.mark.asyncio
async def test_no_open_code_means_no_door(tmp_path):
    events = await _refused(_strict_handlers(tmp_path))
    assert not [e for e in events if e["type"] == "ONBOARD_REQUIRED"]


# ---------------------------------------------------------------- ONBOARD_SUBMIT

def _submit_handlers(tmp_path, blocked=False):
    trust_agent = Mock()
    trust_agent.is_blocked.return_value = blocked
    trust_agent.verify_invite.return_value = False
    trust_agent.add_admin.return_value = f"{STRANGER} added as admin."
    return {"auth": lambda data, trust: (None, STRANGER, True, None), "trust_agent": trust_agent,
            "rem_root": tmp_path}


async def _submit(handlers, code):
    sent = []

    async def send(message):
        sent.append(message)

    who = await handle_onboard_submit({"type": "ONBOARD_SUBMIT", "payload": {"invite_code": code}}, send, handlers)
    return who, sent


@pytest.mark.asyncio
async def test_the_code_makes_this_browser_an_administrator_once(tmp_path, capsys):
    code = pairing.mint(tmp_path)
    handlers = _submit_handlers(tmp_path)

    who, sent = await _submit(handlers, code)
    assert who == STRANGER
    assert sent[0]["type"] == "ONBOARD_SUCCESS" and sent[0]["level"] == "admin"
    handlers["trust_agent"].add_admin.assert_called_once_with(STRANGER)
    logged = capsys.readouterr().out
    assert STRANGER in logged and code not in logged

    again, sent = await _submit(handlers, code)
    assert again is None and sent[0]["type"] == "ERROR"
    assert handlers["trust_agent"].add_admin.call_count == 1


@pytest.mark.asyncio
async def test_the_code_from_co_ai_makes_this_browser_the_owners_without_a_notebook(tmp_path):
    code = pairing.mint(pairing.own_browser(tmp_path))
    handlers = {**_submit_handlers(None), "own_browser": pairing.own_browser(tmp_path)}

    who, sent = await _submit(handlers, code)

    assert who == STRANGER and sent[0]["level"] == "admin"
    handlers["trust_agent"].add_admin.assert_called_once_with(STRANGER)
    assert (await _submit(handlers, code))[0] is None, "the code is spent"


@pytest.mark.asyncio
async def test_a_blocked_browser_cannot_pair(tmp_path):
    code = pairing.mint(tmp_path)
    handlers = _submit_handlers(tmp_path, blocked=True)
    who, sent = await _submit(handlers, code)
    assert who is None and sent[0]["message"] == "forbidden: blocked"
    handlers["trust_agent"].add_admin.assert_not_called()
    assert pairing.pending(tmp_path), "a refused attempt does not spend the owner's code"


# ---------------------------------------------------------------- co rem open --live --pair

def test_the_pair_link_carries_a_code_the_host_will_accept_and_opens_nothing_here(tmp_path, monkeypatch, capsys):
    from connectonion.rem import live_host, reader

    monkeypatch.setattr(reader, "host_online", lambda address, timeout=3.0: True)
    monkeypatch.setattr(live_host, "outdated", lambda address: False)
    monkeypatch.setattr(live_host, "recorded_gone", lambda address: False)
    opened = []
    monkeypatch.setattr(reader.webbrowser, "open", opened.append)

    result = reader.live_or_snapshot(tmp_path, "owner", live=True, launch=True, pair=True)
    base, code = result["link"].split("#pair=")
    assert base == reader.LIVE_REM_URL.format(address="owner")
    assert opened == [] and result["launched"] is False
    assert "once" in result["pair"] and "10 minutes" in result["pair"]
    assert capsys.readouterr().err.strip(), "the QR code goes to stderr, never into the JSON"
    assert pairing.redeem(tmp_path, code)


@pytest.mark.parametrize("reachable", [True, False])
def test_the_code_is_on_screen_before_the_connection_is_checked(tmp_path, monkeypatch, capsys, reachable):
    """#4022: one stalled online check used up the whole wait, and no code was ever shown."""
    from connectonion.rem import live_host, reader

    shown_before_check, said = [], []

    def online(address, timeout=3.0):
        shown_before_check.append((bool(capsys.readouterr().err.strip()), pairing.pending(tmp_path), list(said)))
        assert timeout == reader.PAIR_CHECK_SECONDS
        return reachable

    monkeypatch.setattr(reader, "host_online", online)
    monkeypatch.setattr(live_host, "outdated", lambda address: False)
    monkeypatch.setattr(live_host, "recorded_gone", lambda address: False)
    monkeypatch.setattr(live_host, "ensure_online", lambda address: "co ai did not become reachable within 20s")
    monkeypatch.setattr(reader, "open_snapshot", lambda *a, **k: pytest.fail("pairing opens nothing here"))

    result = reader.live_or_snapshot(tmp_path, "owner", live=True, launch=False, pair=True, say=said.append)
    assert shown_before_check == [(True, True, ["Connecting this computer, so that the phone can reach it…"])]
    code = result["link"].split("#pair=")[1]
    if reachable:
        assert said[-1] == "Ready: scan the code now." and "live" not in result
    else:
        assert said[-1] == "This computer is not reachable yet." and result["live_startup_failed"] is True
        assert "did not become reachable within 20s" in result["live"]
    assert pairing.redeem(tmp_path, code), "the code still works once the Host answers"
