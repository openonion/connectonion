"""The owner answers an agent's question from a paired phone (#3856, #1358).

A yes is signed by a key that the phone only uses after the owner's face, and it
covers one question. These tests hold the Host to that: everything a phone could
send that isn't that yes must change nothing.
"""

import asyncio
import json
import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from connectonion import address
from connectonion.network.host import phones as phones_module
from connectonion.network.host.phones import PhoneError, Phones, answer_message, check_code, pair_message
from connectonion.network.host.session.active import ActiveSessionRegistry
from connectonion.network.io import WebSocketIO
from connectonion.rem.pairing import mint

OWNER, CONTACT = "0x" + "a" * 64, "0x" + "b" * 64


class Trust:
    def is_admin(self, who):
        return who == OWNER


class Phone:
    """What the app does, with a software key in place of the security chip."""

    def __init__(self, host):
        self.host, self.address = host, address.generate()["address"]
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.approval_key = self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint).hex()

    def sign(self, message):
        return self.key.sign(message, ec.ECDSA(SHA256())).hex()

    def pairing(self, code, name="Test phone"):
        return {"code": code, "name": name, "approval_key": self.approval_key,
                "signature": self.sign(pair_message(self.host, self.address, code, self.approval_key))}

    def answer(self, question, answer):
        return {"question": question["id"], "answer": answer,
                "signature": self.sign(answer_message(self.host, self.address, question["id"], question["body"], answer))}


@pytest.fixture
def host(tmp_path):
    identity = address.generate()
    registry = ActiveSessionRegistry()
    board = Phones(tmp_path, registry, Trust(), identity["address"], "studio")
    board.identity = identity
    return board


@pytest.fixture
def phone(host):
    phone = Phone(host.address)
    host.pair(phone.address, phone.pairing(mint(phones_module.pairing_root(host.co_dir))))
    return phone


def ask(host, event, owner=OWNER, session="s1"):
    io = WebSocketIO()
    host.registry.register(session, io, threading.current_thread(), owner=owner)
    io.on_question = lambda: host.asked(session)
    io.send(dict(event))
    return io


APPROVAL = {"type": "approval_needed", "tool": "send_email", "arguments": {"to": "sam@example.com"},
            "description": "Send the agenda"}
CHOICE = {"type": "ask_user", "question": "Which day?", "options": ["Monday", "周二"], "multi_select": False}


class TestPairing:

    def test_a_code_pairs_one_phone_once(self, host):
        code = mint(phones_module.pairing_root(host.co_dir))
        first, second = Phone(host.address), Phone(host.address)
        result = host.pair(first.address, first.pairing(code))
        assert result == {"host": host.address, "name": "studio", "check": check_code(first.approval_key)}
        with pytest.raises(PhoneError) as refused:
            host.pair(second.address, second.pairing(code))
        assert refused.value.code == "code"
        assert list(phones_module.load(host.co_dir)) == [first.address]

    def test_a_face_that_did_not_match_leaves_the_code_usable(self, host):
        code = mint(phones_module.pairing_root(host.co_dir))
        phone = Phone(host.address)
        with pytest.raises(PhoneError) as refused:
            host.pair(phone.address, {**phone.pairing(code), "signature": "00"})
        assert refused.value.code == "signature"
        host.pair(phone.address, phone.pairing(code))

    def test_a_pairing_signed_for_another_host_is_refused(self, host):
        code = mint(phones_module.pairing_root(host.co_dir))
        phone = Phone("0x" + "c" * 64)
        with pytest.raises(PhoneError):
            host.pair(phone.address, phone.pairing(code))

    def test_the_file_is_the_owners_and_holds_no_code(self, host, phone):
        path = host.co_dir / "phones.json"
        assert path.stat().st_mode & 0o077 == 0
        assert set(json.loads(path.read_text())[phone.address]) == {"name", "approval_key", "paired_at"}


class TestAnswers:

    def test_a_signed_yes_reaches_the_waiting_turn(self, host, phone):
        io = ask(host, APPROVAL)
        [question] = host.questions()
        assert json.loads(question["body"])["arguments"] == {"to": "sam@example.com"}
        host.answer(phone.address, phone.answer(question, "approve"))
        assert io.receive() == {"approved": True, "scope": "once"}
        assert host.questions() == []

    def test_a_no_needs_no_face(self, host, phone):
        io = ask(host, APPROVAL)
        [question] = host.questions()
        host.answer(phone.address, {"question": question["id"], "answer": "deny"})
        assert io.receive()["approved"] is False

    def test_a_choice_arrives_as_the_words_chosen(self, host, phone):
        io = ask(host, CHOICE)
        [question] = host.questions()
        host.answer(phone.address, phone.answer(question, "周二"))
        assert io.receive()["answer"] == "周二"

    def test_the_record_names_the_phone_and_the_answer(self, host, phone):
        ask(host, APPROVAL)
        [question] = host.questions()
        host.answer(phone.address, phone.answer(question, "approve"))
        [line] = (host.co_dir / "approvals.jsonl").read_text().splitlines()
        entry = json.loads(line)
        assert (entry["path"], entry["via"], entry["decision"], entry["tool"]) == (
            "phone", "Test phone", "approved", "send_email")


class TestWhatIsNotAYes:

    def refused(self, host, phone, data, code):
        io = ask(host, APPROVAL) if not host.questions() else None
        with pytest.raises(PhoneError) as refused:
            host.answer(phone.address, data(host.questions()[0]))
        assert refused.value.code == code
        assert len(host.questions()) == 1
        return io

    def test_without_a_signature(self, host, phone):
        self.refused(host, phone, lambda q: {"question": q["id"], "answer": "approve"}, "signature")

    def test_signed_by_another_key(self, host, phone):
        other = Phone(host.address)
        other.address = phone.address
        self.refused(host, phone, lambda q: other.answer(q, "approve"), "signature")

    def test_signed_for_a_text_that_is_not_the_one_asked(self, host, phone):
        self.refused(host, phone, lambda q: phone.answer({**q, "body": q["body"].replace("sam", "eve")}, "approve"),
                     "signature")

    def test_a_no_turned_into_a_yes_on_the_way(self, host, phone):
        self.refused(host, phone, lambda q: {**phone.answer(q, "deny"), "answer": "approve"}, "signature")

    def test_yesterdays_yes_for_todays_question(self, host, phone):
        ask(host, APPROVAL)
        [first] = host.questions()
        yes = phone.answer(first, "approve")
        host.answer(phone.address, yes)
        with pytest.raises(PhoneError) as again:
            host.answer(phone.address, yes)
        assert again.value.code == "stale"
        self.refused(host, phone, lambda q: {**yes, "question": q["id"]}, "signature")

    def test_an_answer_that_is_neither_yes_nor_no(self, host, phone):
        self.refused(host, phone, lambda q: phone.answer(q, "approve for the session"), "invalid")

    def test_from_a_removed_phone(self, host, phone):
        ask(host, APPROVAL)
        [question] = host.questions()
        phones_module.remove(host.co_dir, phone.address)
        with pytest.raises(PhoneError) as refused:
            host.answer(phone.address, phone.answer(question, "approve"))
        assert refused.value.code == "unpaired"


class TestWhatThePhoneSees:

    def test_nothing_from_a_contacts_session(self, host, phone):
        ask(host, APPROVAL, owner=CONTACT)
        assert host.questions() == []

    def test_a_password_form_is_answered_where_it_was_asked(self, host, phone):
        ask(host, {**CHOICE, "fields": [{"name": "password", "type": "password"}]})
        [question] = host.questions()
        assert json.loads(question["body"])["kind"] == "elsewhere"
        with pytest.raises(PhoneError):
            host.answer(phone.address, phone.answer(question, "hunter2"))

    def test_a_question_too_long_to_show_is_not_signed_unseen(self, host, phone):
        ask(host, {**APPROVAL, "arguments": {"content": "x" * 70_000}})
        [question] = host.questions()
        assert json.loads(question["body"])["kind"] == "elsewhere"

    def test_a_stopped_turn_no_longer_asks(self, host, phone):
        io = ask(host, APPROVAL)
        io.request_interrupt()
        assert host.questions() == []


class TestWakingThePhone:

    def test_the_wake_carries_nothing_about_the_question(self, host, phone):
        sent = []
        host._push = lambda targets: sent.extend(targets)
        host.set_push(phone.address, "apns", "token-1")
        ask(host, APPROVAL)
        for _ in range(100):
            if sent:
                break
            time.sleep(0.01)
        assert sent == [{"platform": "apns", "token": "token-1"}]

    def test_a_contacts_question_wakes_nobody(self, host, phone):
        sent = []
        host._push = lambda targets: sent.extend(targets)
        host.set_push(phone.address, "apns", "token-1")
        ask(host, APPROVAL, owner=CONTACT)
        time.sleep(0.05)
        assert sent == []


class Wire:
    """One client socket of the real session loop."""

    def __init__(self, host, sealed_by):
        self.out, self.inbox, self.host, self.sealed_by = [], asyncio.Queue(), host, sealed_by
        self.news = asyncio.Event()

    async def send(self, message):
        self.out.append(message)
        self.news.set()

    async def until(self, wanted):
        while True:
            for message in self.out:
                if wanted(message):
                    return message
            self.news.clear()
            await asyncio.wait_for(self.news.wait(), 5)

    async def __aenter__(self):
        from connectonion.network.host.ws_router import run_ws_session
        self.task = asyncio.create_task(run_ws_session(
            self.send, self.inbox.get, route_handlers={"phones": self.host, "trust_agent": None},
            storage=None, registry=self.host.registry, trust=None, enable_ping=False, sealed_by=self.sealed_by))
        return self

    async def __aexit__(self, *_):
        await self.inbox.put(None)
        await asyncio.wait_for(self.task, 5)


class TestOnTheWire:

    def test_a_phone_pairs_watches_and_answers_without_a_chat_session(self, host):
        async def story():
            phone = Phone(host.address)
            async with Wire(host, phone.address) as wire:
                await wire.inbox.put({"type": "PHONE_WATCH", "request_id": "0"})
                assert (await wire.until(lambda m: m.get("request_id") == "0"))["code"] == "unpaired"
                code = mint(phones_module.pairing_root(host.co_dir))
                await wire.inbox.put({"type": "PHONE_PAIR", "request_id": "1", **phone.pairing(code)})
                assert (await wire.until(lambda m: m.get("request_id") == "1"))["ok"]
                await wire.inbox.put({"type": "PHONE_WATCH", "request_id": "2"})
                await wire.until(lambda m: m["type"] == "PHONE_QUESTIONS" and m["questions"] == [])
                io = ask(host, APPROVAL)
                shown = await wire.until(lambda m: m["type"] == "PHONE_QUESTIONS" and m["questions"])
                await wire.inbox.put({"type": "PHONE_ANSWER", "request_id": "3",
                                      **phone.answer(shown["questions"][0], "approve")})
                assert (await wire.until(lambda m: m.get("request_id") == "3"))["ok"]
                assert io.receive()["approved"] is True
                phones_module.remove(host.co_dir, phone.address)
                await wire.until(lambda m: m.get("code") == "unpaired" and m.get("request_id") != "0")
        asyncio.run(story())

    def test_an_unsealed_socket_gets_nothing(self, host, phone):
        async def story():
            ask(host, APPROVAL)
            async with Wire(host, None) as wire:
                await wire.inbox.put({"type": "PHONE_WATCH", "request_id": "1"})
                assert (await wire.until(lambda m: m.get("request_id") == "1"))["code"] == "unsealed"
            assert not [m for m in wire.out if m["type"] == "PHONE_QUESTIONS"]
        asyncio.run(story())


class TestTheCommand:

    def test_pair_list_and_remove(self, tmp_path):
        from typer.testing import CliRunner

        from connectonion.cli.main import app
        co_dir = tmp_path / ".co"
        co_dir.mkdir()
        address.save(address.generate(), co_dir)
        run = lambda *args: CliRunner().invoke(app, ["trust", "phone", *args, "--co-dir", str(co_dir)])
        shown = run("--no-wait")
        assert shown.exit_code == 0 and "openonion-auth://pair/0x" in shown.output.replace("\n", "")
        host_address = address.load(co_dir)["address"]
        phone = Phone(host_address)
        code = shown.output.replace("\n", "").split("#")[-1][:22]
        Phones(co_dir, None, None, host_address, "studio").pair(phone.address, phone.pairing(code, "Mira's iPhone"))
        assert "Mira's iPhone" in run("list").output
        assert run("remove", "1").exit_code == 0
        assert "No phone is paired" in run("list").output
