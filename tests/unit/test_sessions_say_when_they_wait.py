"""GET /sessions says when a session waits for its owner (#4298), and ?live=1 says it without any conversation."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from connectonion import address
from connectonion.network.host.auth import sign_http_request
from connectonion.network.host.http_router import handle_http, sessions_handler
from connectonion.network.host.session import SessionStorage
from connectonion.network.host.session.active import ActiveSessionRegistry
from connectonion.network.host.session.storage import Session

HOST = "0x" + "a" * 64


@pytest.fixture
def host(tmp_path):
    """An agent with one admin, that admin's phone, a visitor, and one session of each."""
    people = {name: address.generate() for name in ("admin", "phone", "visitor")}
    admins = {people["admin"]["address"], people["phone"]["address"]}
    storage, registry = SessionStorage(path=tmp_path / "s.jsonl"), ActiveSessionRegistry()
    questions = {}
    for name, keys in people.items():
        storage.save(Session(session_id=f"of-{name}", status="running", prompt="a private prompt", session={
            "messages": [], "requester": {"address": keys["address"], "level": "contact"}}))
        questions[name] = None
        registry.register(f"of-{name}", SimpleNamespace(waiting_for=lambda name=name: questions[name]), None,
                          owner=keys["address"])
    trust = SimpleNamespace(is_admin=lambda who: who in admins, get_level=lambda who: "contact")
    routes = {"sessions": sessions_handler, "registry": registry, "trust_agent": trust, "agent_metadata": {"address": HOST}}

    def get(name, query=""):
        sent = []
        headers = sign_http_request(people[name], "GET", "/sessions", recipient_address=HOST, query=query)
        scope = {"method": "GET", "path": "/sessions", "query_string": query.encode(),
                 "headers": [(key.encode(), value.encode()) for key, value in headers.items()]}

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b""}

        asyncio.run(handle_http(scope, receive, send, route_handlers=routes, storage=storage, trust="careful", start_time=0))
        assert sent[0]["status"] == 200
        return json.loads(sent[1]["body"])

    return SimpleNamespace(get=get, questions=questions, registry=registry)


def test_a_session_waits_while_its_question_is_open_and_no_longer(host):
    def waiting():
        return [one["waiting"] for one in host.get("admin")["sessions"]]

    assert waiting() == [False]
    host.questions["admin"] = {"type": "ask_user", "question": "Send it?"}
    assert waiting() == [True]
    host.questions["admin"] = None
    assert waiting() == [False]


def test_a_finished_turn_does_not_wait(host):
    host.questions["admin"] = {"type": "ask_user"}
    host.registry.mark_session_connected("of-admin")
    assert host.get("admin", "live=1")["sessions"][0] == {"session_id": "of-admin", "status": "connected", "waiting": False}


def test_live_covers_every_admins_turns_and_hides_what_the_caller_may_not_read(host):
    host.questions["phone"] = {"type": "ask_user", "question": "a private question"}
    answer = host.get("admin", "live=1")
    assert answer["admin"] is True
    assert sorted(answer["sessions"], key=lambda one: one["waiting"]) == [
        {"session_id": "of-admin", "status": "running", "waiting": False},
        {"session_id": None, "status": "running", "waiting": True},
    ]
    assert "private" not in json.dumps(answer)


def test_live_gives_a_visitor_only_their_own(host):
    assert host.get("visitor", "live=1") == {
        "admin": False, "sessions": [{"session_id": "of-visitor", "status": "running", "waiting": False}]}


def test_live_is_empty_when_nothing_is_open_though_the_history_is_not(host):
    host.registry._sessions.clear()
    assert host.get("admin", "live=1")["sessions"] == []
    assert len(host.get("admin")["sessions"]) == 1
