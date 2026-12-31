"""A paired device can be given reading rights only.

The owner's pairing code may carry the grant "reader". The device that redeems it
reads co rem over signed WIKI_READ frames, and the Host refuses everything else.
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from connectonion.network.host import auth
from connectonion.network.host.revocation import current_trust_level, lost_access
from connectonion.network.host.session import ActiveSessionRegistry
from connectonion.network.host.ws_router.session import run_ws_session
from connectonion.network.trust import tools
from connectonion.network.trust.trust_agent import TrustAgent
from connectonion.rem import pairing

PHONE = "0x" + "ab" * 32


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A strict Host with real trust lists. Signatures have their own tests; here they are taken as good."""
    co_dir = tmp_path / ".co"
    root = co_dir / "rem"
    root.mkdir(parents=True)
    trust = TrustAgent("strict", co_dir=co_dir)

    def connect(data, policy, **kw):
        admitted = trust.is_admin(data["from"])
        return None, data["from"], True, None if admitted else "forbidden: Denied by fast rules"

    monkeypatch.setattr(auth, "authenticated_command_payload", lambda data, *a, **k: (data, None))
    read = Mock(return_value={"generation": "g"})
    monkeypatch.setattr("connectonion.rem.reader_api.read", read)
    routes = {"auth": lambda data, policy: (None, data["from"], True, None), "connect_auth": connect,
              "trust_agent": trust, "rem_root": root, "ws_input": Mock(), "replay": lambda data: False,
              "agent_metadata": {}}
    return SimpleNamespace(co_dir=co_dir, root=root, trust=trust, routes=routes, read=read)


async def talk(host, *frames):
    """Send the frames on one socket; a callable runs between them. Returns what the Host answered."""
    waiting, sent = list(frames), []

    async def recv():
        while waiting:
            frame = waiting.pop(0)
            if callable(frame):
                frame()
                continue
            return {"from": PHONE, "signature": "0x", **frame}
        return None

    async def send(message):
        sent.append(message)

    storage = Mock()
    storage.get.return_value = None
    await run_ws_session(send, recv, route_handlers=host.routes, storage=storage,
                         registry=ActiveSessionRegistry(), trust="strict", enable_ping=False)
    return sent


CONNECT = {"type": "CONNECT", "payload": {"signed_commands": 1},
           "protocol": {"name": "oip", "version": "0.1", "min_version": "0.1", "max_version": "0.1"}}


def submit(code):
    return {"type": "ONBOARD_SUBMIT", "payload": {"invite_code": code}}


def ask(resource="people", **extra):
    return {"type": "WIKI_READ", "request_id": "r", "op": "reader", "resource": resource, "version": 1, **extra}


@pytest.mark.asyncio
async def test_a_reader_code_pairs_a_device_that_reads_and_does_nothing_else(host):
    code = pairing.mint(host.root, grant="reader")
    writes = [{"type": kind, "request_id": "w"} for kind in (
        "INPUT", "EXEC", "ADMIN_ADD", "REM_WORK", "REM_BOT_SAY", "REM_DRAFT_APPROVE", "mode_change",
        "SESSION_SYNC", "FILE_CHUNK", "PROXY_ATTACH")]
    sent = await talk(host, CONNECT, submit(code), ask(), *writes)

    assert [m["type"] for m in sent[:4]] == ["ONBOARD_REQUIRED", "ONBOARD_SUCCESS", "CONNECTED", "WIKI_RESULT"]
    assert sent[1]["level"] == "reader" and sent[2]["status"] == "reader"
    assert sent[3]["ok"] is True
    assert [m.get("code") for m in sent[4:]] == ["read_only"] * len(writes)
    host.routes["ws_input"].assert_not_called()
    assert not host.trust.is_admin(PHONE) and tools.is_reader(PHONE, host.co_dir)
    assert host.trust.get_level(PHONE) == "stranger", "reading rights are not a contact entry"


@pytest.mark.asyncio
async def test_a_paired_reader_comes_back_without_a_code(host):
    host.trust.add_reader(PHONE)
    sent = await talk(host, CONNECT, ask())
    assert [m["type"] for m in sent] == ["CONNECTED", "WIKI_RESULT"] and sent[1]["ok"]


@pytest.mark.asyncio
async def test_a_reader_gets_no_bot_conversation_and_no_connections(host, monkeypatch):
    host.trust.add_reader(PHONE)
    owner_only = Mock(side_effect=AssertionError("owner only"))
    monkeypatch.setattr("connectonion.rem.connections.owner_inventory", owner_only)
    monkeypatch.setattr("connectonion.rem.policy_own.owner_devices", owner_only)
    sent = await talk(host, CONNECT, ask("settings"), ask(op="bot_session", bot="bots/x"),
                      ask(op="task_choices"), ask(op="records"), ask(op=None))
    assert [m["ok"] for m in sent[1:]] == [True, False, False, False, False]
    owner_only.assert_not_called()


@pytest.mark.asyncio
async def test_taking_the_right_away_ends_the_open_connection(host):
    host.trust.add_reader(PHONE)
    sent = await talk(host, CONNECT, ask(), lambda: tools.remove_reader(PHONE, host.co_dir), ask())
    assert [m.get("code") for m in sent] == [None, None, "ACCESS_REVOKED"]
    assert host.read.call_count == 1


@pytest.mark.asyncio
async def test_a_blocked_reader_is_refused(host):
    host.trust.add_reader(PHONE)
    tools.block(PHONE, co_dir=host.co_dir)
    sent = await talk(host, CONNECT, ask())
    assert sent[0]["code"] == "not_allowed" and not host.read.called


@pytest.mark.asyncio
async def test_an_administrator_is_lowered_by_a_reader_code(host):
    """How a phone paired before this change becomes read-only without being removed first."""
    host.trust.add_admin(PHONE)
    code = pairing.mint(host.root, grant="reader")
    sent = await talk(host, submit(code), CONNECT, ask(), {"type": "REM_WORK", "request_id": "w"})
    assert sent[0]["level"] == "reader" and sent[1]["status"] == "reader"
    assert sent[2]["ok"] and sent[3]["code"] == "read_only"
    assert not host.trust.is_admin(PHONE)


@pytest.mark.asyncio
async def test_the_default_code_still_makes_an_administrator(host):
    code = pairing.mint(host.root)
    sent = await talk(host, CONNECT, submit(code))
    assert sent[1]["level"] == "admin" and host.trust.is_admin(PHONE)


def test_a_code_saved_before_grants_existed_keeps_its_meaning(tmp_path):
    import json

    code = pairing.mint(tmp_path)
    path = pairing.pair_path(tmp_path)
    saved = json.loads(path.read_text())
    del saved["grant"]
    path.write_text(json.dumps(saved))
    assert pairing.redeem(tmp_path, code) == "admin"
    with pytest.raises(ValueError):
        pairing.mint(tmp_path, grant="owner")


def test_the_agent_itself_is_never_lowered_and_an_old_trust_agent_has_no_readers(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "is_super_admin", lambda who, co_dir=None: who == PHONE)
    assert "nothing changed" in tools.add_reader(PHONE, tmp_path)
    old = SimpleNamespace(get_level=lambda a: "stranger", is_admin=lambda a: False)
    assert current_trust_level(old, PHONE) == "stranger"
    assert lost_access(old, PHONE, "reader") == (True, "stranger")


def test_old_admin_only_redeemer_cannot_match_a_reader_code(tmp_path):
    import hashlib
    import json
    code = pairing.mint(tmp_path, grant="reader")
    record = json.loads(pairing.pair_path(tmp_path).read_text())
    assert code.startswith("r1_")
    assert record["sha256"] != hashlib.sha256(code.encode()).hexdigest()
    assert pairing.redeem(tmp_path, code) == "reader"


@pytest.mark.asyncio
async def test_reader_cannot_load_work_or_connection_inventory(host):
    host.trust.add_reader(PHONE)
    host.read.return_value = {"generation": "g", "connections": ["private"], "today_queue": ["task"]}
    sent = await talk(host, CONNECT, ask("inbox"), ask("settings"), ask("todo"), ask("bot_list"))
    assert all("connections" not in item["result"] for item in sent[1:3])
    assert not sent[1]["result"].get("today_queue")
    assert not any(item["ok"] for item in sent[3:])


@pytest.mark.asyncio
async def test_background_polls_do_not_revoke_reader_on_reconnect(host):
    code = pairing.mint(host.root, grant="reader")
    sent = await talk(host, CONNECT, submit(code), ask(), ask(op="task_choices"),
                      ask(op="bot_session"), ask("directory"))
    assert sent[3]["ok"] and sent[6]["ok"]
    for refused in sent[4:6]:
        assert not refused["ok"] and refused.get("code") == "read_only"
        assert "result" not in refused
    again = await talk(host, CONNECT, ask())
    assert again[0]["status"] == "reader" and again[1]["ok"]
