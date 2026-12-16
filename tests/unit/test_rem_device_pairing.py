from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import socket

from nacl.signing import SigningKey
import pytest

from connectonion.network.trust import nodes, record
from connectonion.rem import device_discovery as discovery, task_questions
from connectonion.rem.files import RemError


def key():
    signing = SigningKey.generate()
    return {"address": "0x" + signing.verify_key.encode().hex(), "signing_key": signing}


class Box:
    def __init__(self):
        self.drafts = {}

    def account_id(self):
        return "google:12345"

    def cards(self):
        return self.drafts.items()

    def save_card(self, draft_id, body):
        self.drafts[draft_id or str(len(self.drafts))] = body


def test_approval_on_one_device_propagates_only_with_a_pin_then_revocation_wins(tmp_path):
    from connectonion.rem import device_ownership as ownership

    a, b, box = key(), key(), Box()
    first, second = tmp_path / "first", tmp_path / "second"
    discovery.scan(first, box, a, "A")
    discovery.scan(second, box, b, "B")
    discovery.scan(first, box, a, "A")
    question, = task_questions.pending(first)
    task_questions.answer(first, question["task"], question["revision"], "是我的")
    assert ownership.is_mine(first, a["address"], b["address"])
    discovery.scan(first, box, a, "A")
    accepted = dict(box.drafts)
    discovery.scan(second, box, b, "B")
    assert not ownership.is_mine(second, b["address"], a["address"])
    ownership.decide(second, b["address"], a["address"], "pin")
    discovery.scan(second, box, b, "B")
    assert ownership.is_mine(second, b["address"], a["address"])
    assert not task_questions.pending(second)
    assert [row["flow"] for row in record.rows(first)] == ["trust"]
    assert nodes.resolve(nodes.compile(second), a["address"])[1]
    ownership.decide(first, a["address"], b["address"], "not-mine")
    discovery.scan(first, box, a, "A")
    discovery.scan(second, box, b, "B")
    assert not ownership.is_mine(second, b["address"], a["address"])
    box.drafts = accepted
    discovery.scan(second, box, b, "B")
    assert not ownership.is_mine(second, b["address"], a["address"])
    assert not task_questions.pending(second)


def test_invite_never_sends_bearer_and_cannot_be_reused(tmp_path, monkeypatch):
    from connectonion.rem import device_invite as invites, device_ownership as ownership

    a, b = key(), key()
    first, second = tmp_path / "first", tmp_path / "second"
    monkeypatch.setattr(invites, "cache", lambda: tmp_path / "private")
    code = invites.issue(first, a)["code"]
    assert not any(code.split(".")[2] in file.read_text() for file in tmp_path.rglob("*.json"))
    def serve(sock):
        with sock, sock.makefile("r") as reader, sock.makefile("w") as writer:
            invites.accept(first, a, reader, writer)
    def join():
        client, server = socket.socketpair()
        client.settimeout(5)
        server.settimeout(5)
        with ThreadPoolExecutor(1) as pool, client, client.makefile("r") as reader, client.makefile("w") as writer:
            future = pool.submit(serve, server)
            invites.redeem(second, b, code, reader, writer)
            future.result()
    join()
    assert ownership.is_mine(first, a["address"], b["address"])
    assert ownership.is_mine(second, b["address"], a["address"])
    with pytest.raises(RemError):
        join()
    assert {card["title"] for card in task_questions.pending(first)} == {
        "Device paired by invitation", "Device invitation reused"}


def test_outlook_cards_recipient_and_pagination(tmp_path):
    from connectonion.rem.outlook_device_cards import OutlookDeviceCards

    class Graph:
        GRAPH_API_URL = "https://graph.microsoft.com/v1.0"
        def _require_scope(self, scope):
            assert scope == "Mail.ReadWrite"
        def _request(self, method, path, **kwargs):
            if path.startswith("/me?"):
                return {"id": "stable-id"}
            if method == "POST":
                assert path == "/me/messages"
                assert set(kwargs["json"]) == {"body", "subject"}
                return {"id": "first"}
            assert method == "GET" and path.startswith("/me/mailFolders/drafts/messages")
            card = {"subject": "ConnectOnion REM device card (do not send)", "isDraft": True,
                    "body": {"contentType": "text", "content": "card"}, "id": "a",
                    "toRecipients": [], "ccRecipients": [], "bccRecipients": []}
            if "nextpage" in path:
                return {"value": [card]}
            return {"value": [{**card, "id": "b", "bccRecipients": [{}]}],
                    "@odata.nextLink": self.GRAPH_API_URL + "/me/mailFolders/drafts/messages?nextpage"}
    mailbox = OutlookDeviceCards(Graph())
    assert mailbox.account_id() == "microsoft:stable-id"
    assert list(mailbox.cards()) == [("b", None), ("a", "card")]
    mailbox.save_card(None, "card")


def test_wrong_proof_burns_invite_and_an_expired_code_fails_before_connect(tmp_path, monkeypatch):
    from connectonion.rem import device_invite as invites
    from connectonion.rem.files import read_json
    from connectonion.network import sealed

    a, b = key(), key()
    monkeypatch.setattr(invites, "cache", lambda: tmp_path / "private")
    invite = invites.issue(tmp_path, a)
    _, derived = invites.parse(invite["link"])
    hello, _ = sealed.client_hello(b, a["address"])
    reply, _ = sealed.host_accept(hello, a)
    other, _ = sealed.client_hello(b, a["address"])
    other_reply, _ = sealed.host_accept(other, a)
    copied = {"id": invites._id(derived), "proof": invites._proof(derived, other, other_reply)}
    for _ in range(5):
        assert not invites._consume(tmp_path, hello, reply, copied)
    assert "key" not in read_json(invites._path(tmp_path, a["address"]), {})
    copied["proof"] = invites._proof(derived, hello, reply)
    assert not invites._consume(tmp_path, hello, reply, copied)
    monkeypatch.setattr(invites.time, "time", lambda: invite["expires"])
    with pytest.raises(RemError, match="Expired"):
        invites.parse(invite["code"])


def test_cli_peer_decisions_reject_a_revoked_key_and_skip_the_network(tmp_path, monkeypatch):
    import json
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    from connectonion.rem import device_ownership as ownership

    a, b = key(), key()
    monkeypatch.setattr("connectonion.project.project_identity", lambda: a)
    args = ["rem", "--root", str(tmp_path), "--json", "devices"]
    runner = CliRunner()
    for action in ("pin", "mine", "not-mine"):
        reply = runner.invoke(app, args + [action, b["address"]])
        assert reply.exit_code == 0, (reply.output, reply.exception)
        assert json.loads(reply.stdout)["data"]["decision"] == action
        assert ownership.owned_peers(tmp_path, a["address"]) == ([b["address"]] if action == "mine" else [])
    for cmd in (["mine", b["address"]], ["verify", b["address"], "--ssh", "test", "--ssh-only"]):
        reply = runner.invoke(app, args + cmd)
        assert reply.exit_code == 1 and "revoked" in reply.stdout


def test_owner_decline_suppresses_new_asks_even_after_scan(tmp_path):
    a, b, box = key(), key(), Box()
    box.drafts["other"] = discovery.encode_card(b, "B", box.account_id(), datetime.now(timezone.utc))
    discovery.scan(tmp_path, box, a, "A")
    card, = task_questions.pending(tmp_path)
    task_questions.answer(tmp_path, card["task"], card["revision"], "不是")
    assert discovery.scan(tmp_path, box, a, "A")["devices"][0]["status"] == "revoked"
    assert not task_questions.pending(tmp_path)


@pytest.mark.parametrize("reverse", [False, True])
def test_revocation_beats_pin_and_silences_a_revoked_source(tmp_path, reverse):
    from connectonion.rem import device_ownership as ownership

    me, trusted, revoked, survivor, pinned, pending = [key() for _ in range(6)]
    box = Box()
    now = datetime.now(timezone.utc)
    box.drafts["pending"] = discovery.encode_card(pending, "Pending", box.account_id(), now)
    discovery.scan(tmp_path, box, me, "me", at=now)
    for peer in (trusted, revoked, survivor):
        ownership.decide(tmp_path, me["address"], peer["address"], "mine")
    ownership.decide(tmp_path, me["address"], pinned["address"], "pin")
    box.drafts["trusted"] = discovery.encode_card(
        trusted, "Trusted", box.account_id(), now, not_mine=[d["address"] for d in (revoked, pinned, pending)])
    box.drafts["revoked"] = discovery.encode_card(
        revoked, "Revoked", box.account_id(), now, not_mine=[survivor["address"]])
    box.drafts["pinned"] = discovery.encode_card(pinned, "Pinned", box.account_id(), now, mine=[me["address"]])
    if reverse:
        box.drafts = dict(reversed(box.drafts.items()))
    discovery.scan(tmp_path, box, me, "me", at=now)
    data = ownership.state(tmp_path, me["address"])
    assert set(data["not_mine"]) == {peer["address"] for peer in (revoked, pinned, pending)}
    assert ownership.is_mine(tmp_path, me["address"], survivor["address"])
    assert not task_questions.pending(tmp_path)
