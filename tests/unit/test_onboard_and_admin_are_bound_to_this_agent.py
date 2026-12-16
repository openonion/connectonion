"""A signed onboard or admin message is no good at another agent, and an onboard works once (#3565).

Admin requests and ONBOARD_SUBMIT were verified with no recipient, so the
envelope's `to` was never compared with this agent. An HTTP admin request is
one-use only inside one host's ledger, so the same signed request was accepted
by a second agent where the signer is also an admin. ONBOARD_SUBMIT had no
replay check at all: a captured submit could be sent again for its five-minute
window.

A payload that names no recipient is still accepted, because the TypeScript SDK
and older clients do not sign one yet; the Python client signs `to` from now on.
"""

import json
import time

import pytest

from connectonion.network.host import auth
from connectonion.network.trust import http_admin
from connectonion.network.trust.ws_admin import handle_onboard_submit

HERE = "0x" + "1" * 64
ELSEWHERE = "0x" + "2" * 64
ADMIN = "0x" + "a" * 64


@pytest.fixture(autouse=True)
def clean_replay_cache():
    auth._seen_signatures.clear()
    yield
    auth._seen_signatures.clear()


class _TrustAgent:
    def __init__(self):
        self.invited = []

    def is_blocked(self, address):
        return False

    def verify_invite(self, address, code):
        self.invited.append(address)
        return code == "BETA"

    def get_level(self, address):
        return "contact"

    def is_admin(self, address):
        return address == ADMIN

    def is_super_admin(self, address):
        return address == ADMIN


def _handlers(trust_agent):
    return {
        "auth": lambda data, mode: (None, data.get("from"), True, None),
        "trust_agent": trust_agent,
        "agent_metadata": {"address": HERE},
    }


def _submit(to=None, signature="sig-onboard"):
    payload = {"timestamp": int(time.time()), "invite_code": "BETA"}
    if to is not None:
        payload["to"] = to
    return {"type": "ONBOARD_SUBMIT", "payload": payload, "from": "0xstranger", "signature": signature}


async def _onboard(data, handlers):
    sent = []

    async def send(message):
        sent.append(message)

    who = await handle_onboard_submit(data, send, handlers)
    return who, sent


@pytest.mark.asyncio
class TestOnboardSubmit:

    async def test_a_submit_for_this_agent_onboards(self):
        who, sent = await _onboard(_submit(to=HERE), _handlers(_TrustAgent()))

        assert who == "0xstranger"
        assert sent[0]["type"] == "ONBOARD_SUCCESS"

    async def test_a_submit_signed_for_another_agent_is_refused(self):
        trust_agent = _TrustAgent()
        who, sent = await _onboard(_submit(to=ELSEWHERE), _handlers(trust_agent))

        assert who is None
        assert sent == [{"type": "ERROR", "message": "unauthorized: wrong recipient"}]
        assert trust_agent.invited == []

    async def test_a_replayed_submit_is_refused(self):
        trust_agent = _TrustAgent()
        handlers = _handlers(trust_agent)
        await _onboard(_submit(to=HERE), handlers)

        who, sent = await _onboard(_submit(to=HERE), handlers)

        assert who is None
        assert sent == [{"type": "ERROR", "message": "unauthorized: signature already used"}]
        assert trust_agent.invited == ["0xstranger"]

    async def test_a_submit_that_names_no_recipient_still_onboards(self):
        who, sent = await _onboard(_submit(), _handlers(_TrustAgent()))

        assert who == "0xstranger"


@pytest.mark.asyncio
class TestHttpAdmin:

    async def _block(self, to, signature="sig-admin"):
        sent = {}

        async def send_json(body, status=200):
            sent.update(body=body, status=status)

        async def send_text(text, status=200):
            sent.update(body=text, status=status)

        payload = {"method": "POST", "path": "/admin/trust/block", "timestamp": int(time.time()),
                   "client_id": "0xspammer"}
        if to is not None:
            payload["to"] = to
        body = json.dumps({"payload": payload, "from": ADMIN, "signature": signature}).encode()

        async def read_body(receive):
            return body

        blocked = []
        handlers = {**_handlers(_TrustAgent()),
                    "admin_trust_block": lambda client_id, reason: blocked.append(client_id) or {"ok": True}}
        await http_admin.handle_admin_routes(
            "POST", "/admin/trust/block", {"headers": []}, None, handlers,
            send_json=send_json, send_text=send_text, read_body=read_body,
        )
        return sent, blocked

    async def test_a_request_for_this_agent_is_answered(self):
        sent, blocked = await self._block(HERE)

        assert sent["status"] == 200 and blocked == ["0xspammer"]

    async def test_a_request_signed_for_another_agent_is_refused(self):
        sent, blocked = await self._block(ELSEWHERE)

        assert sent["status"] == 401 and "wrong recipient" in str(sent["body"])
        assert blocked == []

    async def test_a_refused_request_does_not_spend_its_signature(self):
        await self._block(ELSEWHERE, signature="sig-shared")

        sent, blocked = await self._block(None, signature="sig-shared")

        assert sent["status"] == 200 and blocked == ["0xspammer"]


def test_the_python_client_signs_the_recipient():
    from connectonion.network.connect import RemoteAgent

    remote = RemoteAgent(HERE, keys=False)

    assert remote._build_onboard_submit({"invite_code": "BETA"})["payload"]["to"] == HERE
