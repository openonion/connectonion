"""co gmail send --at: this computer holds the message and sends it once (#934, #814).

Gmail's API has no scheduled send, so a scheduled email is a file here until it
is due. These tests use a fake Gmail and a fake clock.
"""

import base64
import json
import os
import time

import httplib2
import pytest
from googleapiclient.errors import HttpError

from connectonion.useful_tools import gmail_scheduled as gs


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))


def _answer(status):
    return HttpError(httplib2.Response({"status": status}), b"{}")


class FakeGmail:
    def __init__(self, account="me@example.com", fail=0):
        self.account, self.fail, self.sent = account, fail, []
        self.offline, self.lost_answer = False, None

    def get_account_email(self):
        if self.offline:
            raise OSError("network is unreachable")
        return self.account

    def compose_raw(self, to, subject, body, cc=None, bcc=None, attachments=None):
        return base64.urlsafe_b64encode(f"To: {to}\nSubject: {subject}\n\n{body}".encode()).decode()

    def send_raw(self, raw, thread_id=None):
        if self.fail:
            self.fail -= 1
            raise _answer(429)
        self.sent.append(raw)
        if self.lost_answer:
            raise self.lost_answer
        return f"msg{len(self.sent)}"


def _due(seconds_from_now, now):
    return gs._iso(now + seconds_from_now)


def test_a_scheduled_email_waits_until_it_is_due_then_is_sent_once():
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(3600, now))
    assert gs.send_due(gmail, now=now) == [] and gmail.sent == []
    [result] = gs.send_due(gmail, now=now + 3601)
    assert result["state"] == "sent" and len(gmail.sent) == 1
    assert gs.send_due(gmail, now=now + 7200) == [] and len(gmail.sent) == 1
    [record] = gs.jobs()
    assert record["state"] == "sent" and record["id"] == job["id"] and record["message_id"] == "msg1"


def test_the_message_is_kept_until_sent_and_dropped_after():
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    assert "raw" in json.loads((gs.directory() / f"{job['id']}.json").read_text())
    gs.send_due(gmail, now=now + 61)
    assert "raw" not in json.loads((gs.directory() / f"{job['id']}.sent.json").read_text())


def test_a_late_send_says_how_late():
    now = time.time()
    gmail = FakeGmail()
    gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    [result] = gs.send_due(gmail, now=now + 60 + 7200)
    assert result["late_seconds"] >= 7200


def test_a_cancelled_email_is_never_sent():
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    gs.cancel(job["id"])
    assert gs.send_due(gmail, now=now + 61) == [] and gmail.sent == []
    assert gs.jobs()[0]["state"] == "cancelled"


def test_cancel_after_the_sender_claimed_it_is_refused():
    now = time.time()
    job = gs.schedule(FakeGmail(), "alice@example.com", "Quote", "Attached.", _due(60, now))
    (gs.directory() / f"{job['id']}.json").rename(gs.directory() / f"{job['id']}.sending")
    with pytest.raises(RuntimeError, match="already being sent"):
        gs.cancel(job["id"])
    with pytest.raises(LookupError):
        gs.cancel("nosuchjob")


def test_two_senders_send_one_job_once():
    now = time.time()
    first, second = FakeGmail(), FakeGmail()
    gs.schedule(first, "alice@example.com", "Quote", "Attached.", _due(60, now))
    gs.send_due(first, now=now + 61)
    gs.send_due(second, now=now + 61)
    assert len(first.sent) + len(second.sent) == 1


def test_a_job_for_another_account_is_not_sent_from_this_one():
    now = time.time()
    gs.schedule(FakeGmail("me@example.com"), "alice@example.com", "Quote", "Attached.", _due(60, now))
    other = FakeGmail("someone-else@example.com")
    [result] = gs.send_due(other, now=now + 61)
    assert result["state"] == "failed" and other.sent == []
    assert "someone-else@example.com" in gs.jobs()[0]["error"]


def test_a_failed_send_is_retried_then_given_up():
    now = time.time()
    gmail = FakeGmail(fail=1)
    gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    [first] = gs.send_due(gmail, now=now + 61)
    assert first["state"] == "pending" and "429" in gs.jobs()[0]["error"]
    assert gs.send_due(gmail, now=now + 62) == []          # waiting for its retry time
    [second] = gs.send_due(gmail, now=now + 61 + 61)
    assert second["state"] == "sent" and len(gmail.sent) == 1

    broken = FakeGmail(fail=99)
    gs.schedule(broken, "bob@example.com", "Hi", "x", _due(60, now))
    moment = now + 61
    for _ in range(gs.MAX_TRIES):
        gs.send_due(broken, now=moment)
        moment += 3600
    assert [job["state"] for job in gs.jobs() if job["to"] == "bob@example.com"] == ["failed"]


def test_a_send_interrupted_midway_is_reported_not_repeated():
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    claimed = gs.directory() / f"{job['id']}.sending"
    (gs.directory() / f"{job['id']}.json").rename(claimed)
    old = time.time() - gs.STUCK_SECONDS - 5
    os.utime(claimed, (old, old))
    assert gs.jobs()[0]["state"] == "stuck"
    assert gs.send_due(gmail, now=now + 61) == [] and gmail.sent == []


def test_mail_due_while_offline_waits_and_goes_out_when_the_network_is_back():
    now = time.time()
    gmail = FakeGmail()
    gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    gs.schedule(gmail, "bob@example.com", "Hi", "x", _due(60, now))
    gmail.offline = True
    moment = now + 61
    for _ in range(gs.MAX_TRIES * 2):  # offline is not a failed try: no number of them gives up
        assert [result["state"] for result in gs.send_due(gmail, now=moment)] == ["pending", "pending"]
        moment += 61
    assert "unreachable" in gs.jobs()[0]["error"]

    gmail.offline = False
    assert [result["state"] for result in gs.send_due(gmail, now=moment)] == ["sent", "sent"]
    assert len(gmail.sent) == 2


@pytest.mark.parametrize("lost", [TimeoutError("read timed out"), ConnectionResetError("reset"), _answer(503)])
def test_a_send_whose_answer_was_lost_is_reported_not_repeated(lost):
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    gs.schedule(gmail, "bob@example.com", "Hi", "x", _due(90, now))
    gmail.lost_answer = lost
    assert gs.send_due(gmail, now=now + 91)[0]["state"] == "stuck"
    assert [listed["state"] for listed in gs.jobs()] == ["stuck", "pending"]
    with pytest.raises(RuntimeError, match="was sent"):
        gs.cancel(job["id"])

    gmail.lost_answer = None
    [other] = gs.send_due(gmail, now=now + 7200)  # the next mail still goes, the first is not repeated
    assert (other["to"], other["state"], len(gmail.sent)) == ("bob@example.com", "sent", 2)


def test_the_sender_exits_when_nothing_is_left():
    now = time.time()
    gmail = FakeGmail()
    gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", gs._iso(now - 1))
    gs.run_sender(lambda: gmail, sleep=lambda s: None)
    assert len(gmail.sent) == 1 and gs.pending() == []


def test_a_scheduled_reply_goes_out_in_its_thread():
    # The real Gmail tool on a fake service: Gmail puts mail in a thread only when the request names it.
    from unittest.mock import MagicMock
    from connectonion.useful_tools.gmail import Gmail

    now = time.time()
    service = MagicMock()
    service.users().messages().get().execute.return_value = {"threadId": "T1", "payload": {"headers": [
        {"name": "From", "value": "Alice <alice@example.com>"}, {"name": "Subject", "value": "Quote"},
        {"name": "Message-ID", "value": "<q1@example.com>"}]}}
    service.users().messages().send().execute.return_value = {"id": "S1"}
    service.users().messages().send.reset_mock()
    gmail = Gmail.__new__(Gmail)
    gmail._get_service = lambda: service
    gmail.my_addresses = lambda: {"me@example.com"}
    gmail.get_account_email = lambda: "me@example.com"

    gs.schedule_reply(gmail, "M1", "On it", _due(60, now), cc="bob@example.com")
    service.users().messages().send.assert_not_called()
    [waiting] = gs.jobs()
    assert (waiting["to"], waiting["subject"]) == ("Alice <alice@example.com>", "Re: Quote")

    [result] = gs.send_due(gmail, now=now + 61)
    assert result["state"] == "sent"
    body = service.users().messages().send.call_args.kwargs["body"]
    message = base64.urlsafe_b64decode(body["raw"]).decode()
    assert body["threadId"] == "T1"
    assert "In-Reply-To: <q1@example.com>" in message and "Cc: bob@example.com" in message


def test_an_email_scheduled_before_replies_could_be_is_still_sent():
    now = time.time()
    gmail = FakeGmail()
    job = gs.schedule(gmail, "alice@example.com", "Quote", "Attached.", _due(60, now))
    path = gs.directory() / f"{job['id']}.json"
    path.write_text(json.dumps({key: value for key, value in json.loads(path.read_text()).items() if key != "thread_id"}))
    assert [result["state"] for result in gs.send_due(gmail, now=now + 61)] == ["sent"]
