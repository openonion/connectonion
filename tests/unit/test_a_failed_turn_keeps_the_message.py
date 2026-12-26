"""A hosted turn that fails keeps what the person wrote, for them and for the next turn.

`input_handler` saved the session as it was before the turn. The words stayed
only in the record's `prompt`, and the next turn wrote over that.
"""

import pytest

from connectonion import Agent
from connectonion.network.host.session import SessionStorage, merge_sessions, session_to_chat_items
from connectonion.network.host.session.turn import input_handler
from tests.utils.mock_helpers import LLMResponseBuilder, MockLLM

pytestmark = pytest.mark.usefixtures("own_project")


class Host:
    def __init__(self, tmp_path):
        self.storage = SessionStorage(tmp_path / "sessions.jsonl")
        self.sent = []

    def say(self, text, *, fails=False, session=None, **kwargs):
        llm = MockLLM(responses=[LLMResponseBuilder.text_response(f"re: {text}")])
        complete = llm.complete

        def answer(messages, *args, **options):
            self.sent = [m["content"] for m in messages if m["role"] == "user"]
            if fails:
                raise RuntimeError("provider is down")
            return complete(messages, *args, **options)

        llm.complete = answer
        input_handler(lambda: Agent("probe", llm=llm, quiet=True), self.storage, text, 60,
                      session={"session_id": "s1", **(session or {})}, **kwargs)

    def fail(self, text, **kwargs):
        with pytest.raises(RuntimeError, match="provider is down"):
            self.say(text, fails=True, **kwargs)

    @property
    def session(self):
        return self.storage.get("s1").session

    def chat(self):
        return [item["content"] for item in session_to_chat_items(self.session) if item["type"] in ("user", "agent")]


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_the_next_turn_still_has_the_message_that_failed(host):
    host.say("FIRST")
    host.fail("SECOND")
    assert host.chat() == ["FIRST", "re: FIRST", "SECOND"]
    host.say("THIRD")
    assert host.sent == ["FIRST", "SECOND", "THIRD"]
    assert host.chat() == ["FIRST", "re: FIRST", "SECOND", "THIRD", "re: THIRD"]


def test_a_first_message_that_failed_is_kept_too(host):
    host.fail("FIRST")
    host.say("again")
    assert host.chat() == ["FIRST", "again", "re: again"]
    assert [m["role"] for m in host.session["messages"]][:2] == ["system", "user"]


def test_a_client_holding_the_last_good_session_does_not_erase_it(host):
    host.say("FIRST")
    held = host.session
    host.fail("SECOND", session=held)
    host.say("THIRD", session=held)
    assert host.chat() == ["FIRST", "re: FIRST", "SECOND", "THIRD", "re: THIRD"]


def test_a_client_that_followed_the_failed_turn_keeps_its_fuller_copy(host):
    """The turn's own session_sync carries the message and any work done before it failed."""
    host.say("FIRST")
    synced = []

    class Connection:
        def send(self, event):
            if event["type"] == "session_sync":
                synced.append({**event["session"], "messages": list(event["session"]["messages"])})

    host.fail("SECOND", connection=Connection())
    assert merge_sessions(synced[-1], host.session) == (synced[-1], False)
    assert [m["content"] for m in synced[-1]["messages"]].count("SECOND") == 1


def test_each_turns_steps_stay_beside_its_own_message(host):
    host.fail("FIRST")
    host.say("SECOND")
    session = host.session
    session["trace"].append({"type": "tool_result", "name": "look", "status": "success", "turn": 2})
    assert [item["type"] for item in session_to_chat_items(session)] == ["user", "user", "tool_call", "agent"]


def test_a_failed_image_is_not_sent_again_with_every_later_turn(host):
    """An image the provider refuses would otherwise fail the whole conversation for good."""
    host.fail("what is this?", images=["data:image/png;base64,AAAA"])
    host.say("never mind")
    assert host.sent == ["what is this?", "never mind"]


def test_a_failed_watch_observation_does_not_become_the_persons_words(host):
    host.say("FIRST")
    host.fail("task finished", watch_event={"event_id": "e1", "watch_id": "w1", "kind": "task"})
    assert host.chat() == ["FIRST", "re: FIRST"]


def test_why_a_turn_failed_is_kept_for_the_host_and_not_sent_to_the_caller(host):
    from connectonion.network.host.http_router import session_handler, sessions_handler
    caller = "0x" + "b" * 64
    host.fail("FIRST", session={"requester": {"address": caller}})
    assert host.storage.get("s1").error == "RuntimeError: provider is down"
    assert "error" not in session_handler(host.storage, "s1", caller, is_admin=True)
    listed = sessions_handler(host.storage, caller, is_admin=True)["sessions"]
    assert listed and "error" not in listed[0]
    host.say("SECOND")
    assert host.storage.get("s1").error is None
