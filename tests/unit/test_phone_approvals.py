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

    def test_decline_is_neither_a_selected_option_nor_a_written_answer(self, host, phone):
        io = ask(host, CHOICE)
        [question] = host.questions()
        host.decline_choice(phone.address, question["id"])
        assert io.receive()["declined"] is True
        assert not host.questions()
        assert json.loads((host.co_dir / "approvals.jsonl").read_text())["decision"] == "declined"
        with pytest.raises(PhoneError):
            host.decline_choice(phone.address, question["id"])

    def test_declining_a_choice_cannot_resolve_a_tool_approval(self, host, phone):
        ask(host, APPROVAL)
        [question] = host.questions()
        with pytest.raises(PhoneError):
            host.decline_choice(phone.address, question["id"])
        assert host.questions() == [question]

    def test_the_word_deny_is_still_a_valid_written_answer(self, host, phone):
        io = ask(host, CHOICE)
        [question] = host.questions()
        host.answer(phone.address, phone.answer(question, "deny"))
        assert io.receive()["answer"] == "deny"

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
            "phone", "Test phone", "done", "send_email")

    @pytest.mark.parametrize("question, answer, kept", [
        ("May I send Mira the slides?", "No", "answered: No"),
        ("Which password shall I use?", "hunter2", "answered: (not kept)")])
    def test_a_picked_answer_is_recorded_as_the_answer_and_not_as_an_approval(self, host, phone, question, answer, kept):
        ask(host, {**CHOICE, "question": question, "options": ["Yes", answer]})
        [open_question] = host.questions()
        host.answer(phone.address, phone.answer(open_question, answer))
        entry = json.loads((host.co_dir / "approvals.jsonl").read_text())
        assert (entry["decision"], entry["reason"]) == ("done", kept)
        assert "approved" not in json.dumps(entry) and "hunter2" not in json.dumps(entry)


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


def body_of(host):
    return json.loads(host.questions()[0]["body"])


class TestAYesIsForOneQuestionOnly:
    """The agent can leave a question without an answer: a message typed into the
    Work Room or a Stop wakes it as well. A yes given to it then must go nowhere."""

    def test_a_question_the_agent_has_left_is_not_open(self, host, phone):
        io = ask(host, APPROVAL)
        left = host.questions()[0]
        io.send_to_agent({"type": "PROVIDER_INPUT", "text": "wait"})
        assert io.receive()["type"] == "PROVIDER_INPUT"
        assert host.questions() == []
        with pytest.raises(PhoneError) as refused:
            host.answer(phone.address, phone.answer(left, "approve"))
        assert refused.value.code == "stale"

    def test_a_yes_that_came_too_late_does_not_allow_the_next_one(self, host, phone):
        io = ask(host, APPROVAL)
        io.send_to_agent({"type": "PROVIDER_INPUT", "text": "wait"})
        host.answer(phone.address, phone.answer(host.questions()[0], "approve"))
        assert io.receive()["type"] == "PROVIDER_INPUT"
        io.send({"type": "approval_needed", "tool": "bash", "arguments": {"command": "rm -rf ~/work"}})
        assert io.receive_all() == []
        assert len(host.questions()) == 1


class TestTheTextIsWhatItLooksLike:

    def test_hidden_letters_are_written_out(self, host):
        ask(host, {**APPROVAL, "arguments": {"to": "sam@example.com\u202emoc.live", "a\u200bb": "x\x1b[2K"}})
        assert body_of(host)["arguments"] == {"to": "sam@example.com⟨U+202E⟩moc.live", "a⟨U+200B⟩b": "x⟨U+001B⟩[2K"}

    def test_an_amount_reaches_the_phone_digit_for_digit(self, host):
        """Phones read numbers as 64-bit floats: 19.99 became 19.989999999999998 on an iPhone."""
        ask(host, {**APPROVAL, "arguments": {"amount": 19.99, "wei": 10 ** 20 + 1, "count": 3, "urgent": True}})
        assert body_of(host)["arguments"] == {
            "amount": "19.99", "wei": "100000000000000000001", "count": 3, "urgent": True}

    def test_ordinary_text_stays_as_it_is(self, host):
        text = "Hi Sam,\n\n\t周二见 👩\u200d💻 می\u200cخواهم"
        ask(host, {**APPROVAL, "arguments": {"body": text.replace("\n", "\r\n")}})
        assert body_of(host)["arguments"] == {"body": text}

    @pytest.mark.parametrize("arguments, kind", [
        ({"text": "\ud83d"}, "approval"), ({"n": float("nan")}, "approval"), ({1: "a", "b": 2}, "elsewhere"),
        (["rm", "-rf"], "approval")])
    def test_an_odd_question_hides_no_other(self, host, arguments, kind):
        ask(host, {**APPROVAL, "arguments": arguments})
        ask(host, CHOICE, session="s2")
        assert [json.loads(q["body"])["kind"] for q in host.questions()] == [kind, "choice"]

    def test_a_list_of_arguments_is_shown(self, host):
        ask(host, {**APPROVAL, "arguments": ["rm", "-rf"]})
        assert body_of(host)["arguments"] == {"arguments": ["rm", "-rf"]}

    def test_the_files_a_coding_agent_wants_to_change_are_shown(self, host):
        shown = {"action": "Make workspace file changes", "allowOnce": True, "files": ["notes.md"]}
        ask(host, {**APPROVAL, "arguments": {"action": shown["action"]}, "providerApproval": shown})
        assert body_of(host)["arguments"]["files"] == ["notes.md"]

    def test_no_yes_is_offered_where_the_host_would_refuse_it(self, host):
        ask(host, {**APPROVAL, "providerApproval": {"action": "Expand", "allowOnce": False}})
        assert body_of(host)["kind"] == "elsewhere"


class TestAwayFromTheComputer:

    def test_a_turn_that_waits_for_its_owner_is_not_cleaned_up(self, host, phone):
        io = ask(host, APPROVAL)
        host.registry.get("s1").last_ping -= 5 * 3600
        host.registry.cleanup_expired()
        assert len(host.questions()) == 1
        io.receive_all()
        host.answer(phone.address, phone.answer(host.questions()[0], "approve"))
        host.registry.cleanup_expired()
        assert host.registry.get("s1") is None

    def test_a_removed_phone_does_not_come_back(self, host, phone):
        """`co trust phone remove` is another process than the Host that saves push addresses."""
        import subprocess
        import sys

        other = Phone(host.address)
        host.pair(other.address, other.pairing(mint(phones_module.pairing_root(host.co_dir))))
        stop = threading.Event()

        def keep_saving():
            count = 0
            while not stop.is_set():
                count += 1
                host.set_push(phone.address, "apns", f"token-{count}")
                host.set_push(other.address, "apns", f"token-{count}")

        saving = threading.Thread(target=keep_saving)
        saving.start()
        subprocess.run([sys.executable, "-c", "import sys; from connectonion.network.host.phones import remove; "
                        "assert remove(sys.argv[1], sys.argv[2])", str(host.co_dir), phone.address], check=True)
        time.sleep(0.2)
        stop.set()
        saving.join()
        assert list(phones_module.load(host.co_dir)) == [other.address]


class TestWakingThePhone:

    def test_a_phone_without_the_app_keeps_no_other_asleep(self, host, phone, monkeypatch):
        import httpx

        from connectonion.network.host import push
        woken = []

        def answer(request):
            if request.url.path.endswith("/auth"):
                return httpx.Response(200, json={"token": "t"})
            token = json.loads(request.content)["token"]
            woken.append(token)
            return httpx.Response(410 if token == "old" else 204)

        client = httpx.Client
        monkeypatch.setattr(httpx, "Client", lambda **k: client(**k, transport=httpx.MockTransport(answer)))
        other = Phone(host.address)
        host.pair(other.address, other.pairing(mint(phones_module.pairing_root(host.co_dir))))
        host.set_push(phone.address, "apns", "old")
        host.set_push(other.address, "fcm", "new")
        host._push = lambda targets: push.wake(host.identity, targets)
        phones_module._wake(host.co_dir, host._push, [entry["push"] for entry in phones_module.load(host.co_dir).values()])
        assert woken == ["old", "new"]
        assert ["push" in entry for entry in phones_module.load(host.co_dir).values()] == [False, True]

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
                await wire.inbox.put({"type": "PHONE_WATCH", "probe": True, "request_id": "probe"})
                assert (await wire.until(lambda m: m.get("request_id") == "probe"))["ok"]
                choice = ask(host, CHOICE, session="day")
                waiting = await wire.until(lambda m: m["type"] == "PHONE_QUESTIONS" and m["questions"])
                await wire.inbox.put({"type": "PHONE_ANSWER", "decline_choice": True, "request_id": "no",
                                      "question": waiting["questions"][0]["id"]})
                assert (await wire.until(lambda m: m.get("request_id") == "no"))["ok"]
                assert choice.receive()["declined"]
                io = ask(host, APPROVAL)
                shown = await wire.until(lambda m: m["type"] == "PHONE_QUESTIONS" and m["questions"] and m != waiting)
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
