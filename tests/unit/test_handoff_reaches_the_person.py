"""A question, and the result, reach the person who sent the handoff: once, by mail (#2470, #2477)."""

import json
import os
import threading
import time
from pathlib import Path

import pytest
import requests

from connectonion.handoff import replies, transport, watch
from tests.unit.test_handoff_accept import RECIPIENT, SENDER, _answers, _code, _invoke, _send, _send_from_session, world  # noqa: F401

ALICE = "alice@personal.example"


@pytest.fixture
def alice(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr("connectonion.cli.commands.handoff_commands._my_email", lambda: ALICE)
    world["told"] = lambda: [m["subject"] for m in world["mails"] if m["to"] == ALICE]
    return world


def _accepted(world, code, *asks, done=None):  # noqa: F811
    world["be"](RECIPIENT)
    _invoke("handoff", "accept", code)
    for ask in asks:
        _invoke("handoff", "ask", code, ask)
    if done:
        _invoke("handoff", "done", code, done)
    world["be"](SENDER)


def _record() -> dict:
    return json.loads((Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "sent" / "ho-1a2b3c4d.json").read_text())


def test_a_question_about_a_handoff_with_no_session_is_mailed_to_the_person_once(alice):
    # --from-file has no session to answer from, and nobody was told: status was the only place it showed.
    _accepted(alice, _code(_send(alice)), "7 days or 30?")
    watch.check()
    watch.check()
    status = _invoke("handoff", "status", "ho-1a2b3c4d")
    assert alice["told"]() == ["[co handoff] Waiting on you on ho-1a2b3c4d: 7 days or 30?"]
    assert "No session went with this handoff, so only you can answer" in alice["mails"][-1]["message"]
    assert _answers(alice) == []
    assert "Waiting on you: no session went with it." in status.output


def test_the_done_mail_is_named_by_the_senders_title_not_by_a_path_on_the_other_machine(alice):
    path = "/home/bob/ho-fresh/work/repo/slugify.py"
    _accepted(alice, _code(_send(alice)), done=f"Fixed it in {path}. 6 tests pass.")
    watch.check()
    assert alice["told"]() == ["[co handoff] Done: Store the login token"]
    assert path in alice["mails"][-1]["message"]


def test_the_watcher_and_status_at_once_mail_the_result_and_the_question_once(alice, monkeypatch):
    _accepted(alice, _code(_send(alice)), "7 days or 30?", done="Merged as #12")
    send = transport._send_mail
    monkeypatch.setattr(transport, "_send_mail", lambda *a: time.sleep(0.3) or send(*a))
    watcher = threading.Thread(target=watch.check)
    watcher.start()
    _invoke("handoff", "status", "ho-1a2b3c4d")
    watcher.join()
    assert sorted(alice["told"]()) == ["[co handoff] Done: Store the login token",
                                       "[co handoff] Waiting on you on ho-1a2b3c4d: 7 days or 30?"]


def test_an_answer_typed_while_the_watcher_mails_does_not_make_it_mail_again(alice, monkeypatch):
    _accepted(alice, _code(_send(alice)), "7 days or 30?")
    settle = replies.settle

    def settle_while_the_watcher_runs(record, mails=None):   # `answer` has read the record; the watcher finishes a pass
        monkeypatch.setattr(replies, "settle", settle)
        watch.check()
        return settle(record, mails)

    monkeypatch.setattr(replies, "settle", settle_while_the_watcher_runs)
    assert _invoke("handoff", "answer", "ho-1a2b3c4d", "30").exit_code == 0
    watch.check()
    assert len(alice["told"]()) == 1
    assert _record()["mine"][0]["text"] == "30"


def test_a_mail_that_did_not_go_is_tried_again_and_the_recipient_is_not_answered_twice(alice, tmp_path, monkeypatch):
    _accepted(alice, _send_from_session(alice, tmp_path), "7 days or 30?", done="Merged as #12")
    send = transport._send_mail
    monkeypatch.setattr(transport, "_send_mail", lambda *a: {"success": False, "error": "502"})
    watch.check()
    assert alice["told"]() == []
    monkeypatch.setattr(transport, "_send_mail", send)
    watch.check()
    watch.check()
    assert len(alice["told"]()) == 2 and len(_answers(alice)) == 1


def test_a_connection_that_drops_at_the_second_question_does_not_answer_the_first_twice(alice, tmp_path, monkeypatch):
    _accepted(alice, _send_from_session(alice, tmp_path), "q1?", "q2?")
    post, calls = transport._post_message, []

    def drops_on_the_second(agent, body):
        calls.append(agent)
        if len(calls) == 2:
            raise requests.ConnectionError("dropped")
        return post(agent, body)

    monkeypatch.setattr(transport, "_post_message", drops_on_the_second)
    with pytest.raises(requests.ConnectionError):
        watch.check()
    watch.check()
    assert len(_answers(alice)) == 2 and len(alice["told"]()) == 2


def test_an_older_record_does_not_mail_its_answered_questions_again(alice, tmp_path):
    _accepted(alice, _send_from_session(alice, tmp_path), "q1?")
    watch.check()
    path = Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "sent" / "ho-1a2b3c4d.json"
    path.write_text(json.dumps({k: v for k, v in _record().items() if k != "told"}))
    watch.check()
    assert len(alice["told"]()) == 1


def test_a_refused_gmail_falls_back_to_the_agents_mailbox(alice, monkeypatch, capsys):
    _accepted(alice, _code(_send(alice)), "7 days or 30?")

    class SignedOut:
        def send(self, *args, **options):
            raise RuntimeError("invalid_grant")

    monkeypatch.setattr(transport, "own_mailboxes", lambda: {"gmail": ALICE})
    monkeypatch.setattr(transport, "_own_tool", lambda channel: SignedOut())
    watch.check()
    assert len(alice["told"]()) == 1
    assert "gmail would not send, using the agent's mailbox: invalid_grant" in capsys.readouterr().out


def test_the_watcher_outlives_an_outage(monkeypatch, capsys):
    seen, looks = threading.Event(), []

    def check():
        looks.append(1)
        if len(looks) < 3:
            raise requests.HTTPError("502 Bad Gateway")
        seen.set()
        return ["[handoff] ho-1a2b3c4d done: ok"] if len(looks) == 3 else []

    monkeypatch.setattr(watch, "check", check)
    stop = watch.start(interval=0.01)
    assert seen.wait(5)
    time.sleep(0.05)
    stop.set()
    for thread in [t for t in threading.enumerate() if t.name == "handoff-watch"]:
        thread.join(5)
    said = capsys.readouterr().out
    assert said.count("could not check for replies") == 1 and "done: ok" in said
