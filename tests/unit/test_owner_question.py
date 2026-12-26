"""A co command asks on the owner's phone: only that phone's signed yes counts, once, and nothing is asked here."""

import json
import sqlite3
import threading
import time

import pytest

from connectonion import address
from connectonion.network.host import owner_question, phones as phones_module, push
from connectonion.network.host.phones import PhoneError
from connectonion.network.host.phones import Phones
from connectonion.network.host.session.active import ActiveSessionRegistry
from connectonion.rem.pairing import mint
from tests.unit.test_phone_approvals import Phone, Trust

SIGN_IN = {"site": "app.acme.example", "account": "mira", "agent": "billing-agent"}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    address.save(address.generate(), tmp_path)
    monkeypatch.setattr(push, "wake", lambda *a, **k: pytest.fail("no push address is saved"))
    monkeypatch.setattr(owner_question, "LOOK", 0.01)
    return tmp_path


@pytest.fixture
def host(folder):
    """The running Host: another process than the one that asks, joined by the folder only."""
    return Phones(folder, ActiveSessionRegistry(), Trust(), address.load(folder)["address"], "Mira's Mac")


@pytest.fixture
def phone(host, folder):
    phone = Phone(host.address)
    host.pair(phone.address, phone.pairing(mint(phones_module.pairing_root(folder))))
    return phone


def ask(folder, wait=0, **changed):
    return owner_question.ask(folder, "sign_in", {**SIGN_IN, **changed}, wait)


def test_a_yes_on_the_phone_reaches_the_command_that_waits(folder, host, phone):
    got = []
    asking = threading.Thread(target=lambda: got.append(ask(folder, wait=10)))
    asking.start()
    while not (questions := host.questions()):
        time.sleep(0.01)
    shown = json.loads(questions[0]["body"])
    assert shown["kind"] == "approval" and shown["tool"] == "sign_in" and shown["arguments"] == SIGN_IN
    assert shown["agent"] == "Mira's Mac"
    host.answer(phone.address, phone.answer(questions[0], "approve"))
    asking.join(10)
    assert got == ["yes"] and host.questions() == []
    line = json.loads((folder / "approvals.jsonl").read_text().splitlines()[-1])
    assert line["path"] == "phone" and line["decision"] == "approved" and line["tool"] == "sign_in"


def test_a_late_yes_is_found_by_the_same_command_and_used_once(folder, host, phone):
    assert ask(folder) == owner_question.NOT_SHOWN
    (question,) = host.questions()
    assert ask(folder) == owner_question.NO_ANSWER          # the same question, not a second one
    assert [q["id"] for q in host.questions()] == [question["id"]]
    host.answer(phone.address, phone.answer(question, "approve"))
    assert ask(folder, site="bank.example") == owner_question.NOT_SHOWN   # a yes for one site only
    assert ask(folder) == owner_question.YES
    assert ask(folder) == owner_question.NOT_SHOWN          # used: this is a new question
    with pytest.raises(PhoneError):
        host.answer(phone.address, phone.answer(question, "approve"))


def test_a_no_is_a_no(folder, host, phone):
    ask(folder)
    host.answer(phone.address, {"question": host.questions()[0]["id"], "answer": "deny"})
    assert ask(folder) == owner_question.NO


def test_nobody_is_asked_without_a_paired_phone(folder, host):
    assert ask(folder) == owner_question.NO_PHONE
    assert host.questions() == [] and not (folder / owner_question.FILE).exists()


def test_after_ten_minutes_the_question_and_an_unused_yes_are_gone(folder, host, phone, monkeypatch):
    ask(folder)
    (question,) = host.questions()
    host.answer(phone.address, phone.answer(question, "approve"))
    now = time.time()
    monkeypatch.setattr(owner_question.time, "time", lambda: now + owner_question.OPEN_FOR + 1)
    assert ask(folder) == owner_question.NOT_SHOWN
    assert host.questions()[0]["id"] != question["id"]


@pytest.mark.parametrize("forge", ["no signature", "another phone's", "another question's", "another text"])
def test_a_yes_that_the_phone_did_not_sign_is_worth_nothing(folder, host, phone, forge):
    """Written straight into the file, past the Host."""
    ask(folder)
    (question,) = host.questions()
    good = phone.answer(question, "approve")
    given = {"phone": phone.address, "body": question["body"], "answer": "approve", "signature": good["signature"]}
    if forge == "no signature":
        given["signature"] = None
    elif forge == "another phone's":
        given["signature"] = Phone(host.address).answer(question, "approve")["signature"]
    elif forge == "another question's":
        given["signature"] = phone.answer({**question, "id": "earlier"}, "approve")["signature"]
    else:
        body = question["body"].replace("app.acme.example", "bank.example")
        given = {**given, "body": body, "signature": phone.answer({**question, "body": body}, "approve")["signature"]}
    assert owner_question.Asked(folder, question["id"]).take_signed(given)
    assert ask(folder) == owner_question.NO


def test_a_removed_phone_s_yes_no_longer_counts(folder, host, phone):
    ask(folder)
    host.answer(phone.address, phone.answer(host.questions()[0], "approve"))
    other = Phone(host.address)
    host.pair(other.address, other.pairing(mint(phones_module.pairing_root(folder))))
    phones_module.remove(folder, phone.address)
    assert ask(folder) == owner_question.NO


def test_a_new_question_wakes_the_phone_once_and_says_nothing(folder, host, phone, monkeypatch):
    woken = threading.Event()
    sent = []
    monkeypatch.setattr(push, "wake", lambda identity, targets, tell: (sent.append(targets), woken.set(), [])[2])
    host.set_push(phone.address, "apns", "token-1")
    ask(folder)
    assert woken.wait(5)
    ask(folder)
    assert sent == [[{"platform": "apns", "token": "token-1"}]]


@pytest.fixture
def server_that_wakes_nobody():
    """Signs the computer in, and knows no address to wake a phone at."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            signing_in = self.path.endswith("/auth")
            self.send_response(200 if signing_in else 404)
            self.end_headers()
            self.wfile.write(b'{"token": "t"}' if signing_in else b"")
            if not signing_in:
                server.refused.set()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    server.refused = threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_a_phone_that_can_t_be_woken_puts_nothing_before_the_answer(folder, host, phone, server_that_wakes_nobody):
    """In a process of its own, because the agent's shell joins what a command prints and what it complains about."""
    import os
    import subprocess
    import sys

    host.set_push(phone.address, "apns", "token-1")
    command = ("import sys; from connectonion.network.host import owner_question; "
               "print(owner_question.ask(sys.argv[1], 'sign_in', {'site': 'app.acme.example'}, 3))")
    done = subprocess.run([sys.executable, "-c", command, str(folder)], text=True, timeout=60,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={
                              **os.environ, "NO_PROXY": "127.0.0.1",
                              "CONNECTONION_BACKEND_URL": f"http://127.0.0.1:{server_that_wakes_nobody.server_port}"})
    assert server_that_wakes_nobody.refused.is_set()
    assert done.stdout.strip() == owner_question.NOT_SHOWN


def test_the_file_is_the_owner_s_only(folder, host, phone):
    ask(folder)
    assert (folder / owner_question.FILE).stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("trouble", ["busy", "broken"])
def test_a_file_in_trouble_hides_no_other_question_and_holds_nobody_up(folder, host, phone, trouble):
    from tests.unit.test_phone_approvals import ask as a_turn_asks
    a_turn_asks(host, {"type": "ask_user", "question": "Which day?", "options": ["Tuesday"]})
    ask(folder)
    if trouble == "busy":
        lock = sqlite3.connect(folder / owner_question.FILE)
        lock.execute("begin exclusive")
    else:
        lock = None
        (folder / owner_question.FILE).write_bytes(b"not a database" * 100)
    began = time.monotonic()
    shown = [json.loads(q["body"])["question"] for q in host.questions()]
    assert shown == ["Which day?"] and time.monotonic() - began < 2
    if lock:
        lock.close()
