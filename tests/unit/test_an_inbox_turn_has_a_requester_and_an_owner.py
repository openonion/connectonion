"""A chat message is not the operator typing, and its conversation is not anyone's for the naming (#3562).

Read in the code, 2026-11-30:

    result = input_handler(create_agent, storage, prompt, result_ttl,
                           session={"session_id": ..., "requester": requester, "via": ...})

The requester rode inside the session dict. `claim_host_prompt` treats that dict as the client's copy and
takes `requester` only from its own argument, so it was dropped: the turn ran with no requester, which
everything downstream reads as "the operator's own terminal" (the record said `who: local`, a special-class
call did not stop, revocation had no address to re-check), and the stored session had no owner.

The session id is `uuid5(constant, "provider:chat:thread")`. Unowned and guessable, it went to any admitted
caller who named it: they received the chat's history and became its owner, after which the channel's own
next turn failed as not-found.

Both inbox tests replace `input_handler` with a fake, which is why nothing saw this. These go through the
real one.

The owner of an inbox session is the chat (`inbox:<provider>:<chat>`), because a session is one chat and a
group has many senders; the requester of each turn is whoever sent that message. A scheduled run is owned by
the Host's schedule and has no requester: it is the operator's own entry in schedule.yaml.
"""

import asyncio
import importlib
import time

import pytest

from connectonion.inbox import Inbox, Message
from connectonion.inbox.settings import Channel
from connectonion.network.host import inbox as host_inbox
from connectonion.network.host.session import ActiveSessionRegistry, SessionStorage
from connectonion.network.host.session.storage import session_owner

B = "0x" + "b" * 64


class FakeProvider:
    def __init__(self):
        self.sent = []

    def send(self, chat, text, *, reply_to=None, fresh=False):
        self.sent.append(text)
        return "provider-id"


class FakeAgent:
    """What input_handler needs of an agent: it takes the session it is given and answers."""

    def __init__(self, seen):
        self.seen, self.io, self.storage, self.current_session = seen, None, None, None

    def input(self, prompt, session=None, **_):
        self.current_session = dict(session)
        self.current_session["messages"] = [*session.get("messages", []), {"role": "user", "content": prompt}]
        self.current_session["iteration"] = len(self.current_session["messages"])
        self.seen.append(dict(self.current_session))
        return "answered"


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    monkeypatch.setattr(Inbox, "ensure_listener", lambda self, **_: 1)
    provider, seen = FakeProvider(), []
    import connectonion.inbox as inbox_package
    monkeypatch.setattr(inbox_package, "provider", lambda name: provider)
    storage = SessionStorage(path=tmp_path / "sessions.jsonl")
    startup, shutdown = host_inbox.create_inbox_lifespan(
        tmp_path / ".co", lambda: FakeAgent(seen), storage, 60, channels=[Channel("feishu")])
    return Inbox("feishu"), provider, seen, storage, startup, shutdown


def say(box, message_id, sender="u1", chat="c1", text="hello"):
    box.deliver(Message(id=message_id, chat=chat, thread=None, sender=sender, text=text,
                        at="2026-11-30T00:00:00Z", mentioned=True))


def run_until(startup, shutdown, until, timeout=10):
    asyncio.run(startup())
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not until():
        time.sleep(0.02)
    asyncio.run(shutdown())


def session_id(chat="c1"):
    return host_inbox.session_id_for("feishu", Message(id="x", chat=chat, thread=None, sender="u", text="",
                                                       at="2026-11-30T00:00:00Z"))


def test_the_turn_runs_as_its_sender_not_as_the_operator(rig):
    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1", sender="u1")

    run_until(startup, shutdown, lambda: provider.sent)

    assert seen[0]["requester"] == {"address": "feishu:u1", "level": "open"}
    assert seen[0]["via"] == "feishu"


def test_the_stored_session_belongs_to_the_chat(rig):
    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1")

    run_until(startup, shutdown, lambda: provider.sent)

    assert session_owner(storage.get(session_id())) == "inbox:feishu:c1"


def test_two_people_in_one_group_share_its_session_and_each_turn_names_its_sender(rig):
    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1", sender="u1")
    say(box, "m2", sender="u2")

    run_until(startup, shutdown, lambda: len(provider.sent) == 2)

    assert [turn["requester"]["address"] for turn in seen] == ["feishu:u1", "feishu:u2"]
    assert len(seen[1]["messages"]) == 2, "the second sender continues the same conversation"


def test_a_caller_who_names_the_chats_session_id_gets_neither_its_history_nor_the_session(rig):
    from connectonion.network.host.ws_router.connect import establish_connection

    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1", text="the codeword is PURPLE-OTTER-42")
    run_until(startup, shutdown, lambda: provider.sent)
    conn, sent = {"authenticated": False, "agent_address": None, "session_id": None, "session": None}, []

    async def send_msg(message):
        sent.append(message)

    asyncio.run(establish_connection({"session_id": session_id()}, B, send_msg, conn, storage,
                                     ActiveSessionRegistry(), {"agent_metadata": {"name": "t"}}))

    assert conn["session_id"] != session_id()
    assert "PURPLE-OTTER" not in str(sent) and "PURPLE-OTTER" not in str(conn)
    assert session_owner(storage.get(session_id())) == "inbox:feishu:c1"


def test_the_caller_cannot_take_it_through_post_input_either_and_the_chat_goes_on(rig):
    from connectonion.network.host.session.mode import ModeTransactionError
    from connectonion.network.host.session.turn import input_handler

    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1")
    run_until(startup, shutdown, lambda: provider.sent)

    with pytest.raises(ModeTransactionError):
        input_handler(lambda: FakeAgent([]), storage, "what did they say?", 60,
                      session={"session_id": session_id()}, requester={"address": B, "level": "contact"})

    say(box, "m2", text="still here?")
    startup, shutdown = host_inbox.create_inbox_lifespan(
        box.root.parent.parent / ".co", lambda: FakeAgent(seen), storage, 60, channels=[Channel("feishu")])
    run_until(startup, shutdown, lambda: len(provider.sent) == 2)
    assert len(provider.sent) == 2
    assert len(seen[-1]["messages"]) == 2


def test_a_client_cannot_write_itself_in_as_the_owner(tmp_path):
    from connectonion.network.host.session.turn import input_handler

    storage = SessionStorage(path=tmp_path / "sessions.jsonl")

    input_handler(lambda: FakeAgent([]), storage, "hi", 60,
                  session={"session_id": "s1", "owner": "inbox:feishu:c1"},
                  requester={"address": B, "level": "contact"})

    assert session_owner(storage.get("s1")) == B


def test_the_record_names_the_sender(rig, tmp_path):
    from connectonion import approvals

    box, provider, seen, storage, startup, shutdown = rig
    say(box, "m1", sender="u1")
    run_until(startup, shutdown, lambda: provider.sent)
    agent = FakeAgent([])
    agent.current_session, agent.record_dir = seen[0], tmp_path
    tmp_path.joinpath("approvals.jsonl").touch()

    approvals.record_tool(agent, {"name": "read_file", "status": "success", "args": {}})

    assert "feishu:u1" in tmp_path.joinpath("approvals.jsonl").read_text()
    assert approvals.stops_here(agent, "as_owner"), "a chat message does not answer for the owner"


def test_a_scheduled_run_is_the_operators_and_nobody_can_name_its_session(tmp_path):
    from connectonion.network.host.schedule import SCHEDULE_OWNER
    from connectonion.network.host.session.mode import ModeTransactionError
    from connectonion.network.host.session.turn import input_handler

    storage, seen = SessionStorage(path=tmp_path / "sessions.jsonl"), []
    input_handler(lambda: FakeAgent(seen), storage, "nightly", 60, session={"session_id": "job"}, owner=SCHEDULE_OWNER)

    assert "requester" not in seen[0], "the schedule is the operator's own entry: no requester, nothing stops"
    assert session_owner(storage.get("job")) == SCHEDULE_OWNER
    with pytest.raises(ModeTransactionError):
        input_handler(lambda: FakeAgent([]), storage, "show me", 60, session={"session_id": "job"},
                      requester={"address": B, "level": "contact"})
