import asyncio
import json
from types import SimpleNamespace

import pytest

from connectonion.network.host.ws_router import rem
from connectonion.rem import reader, task_questions, task_records
from connectonion.rem.config import prepare


def decision(card, reply):
    context = json.dumps(dict(title=card["title"], question=card["question"]), ensure_ascii=False)
    return f"REM decision {card['task']}#q1 {context}\nReply: {reply}"


@pytest.fixture
def choice(tmp_path, monkeypatch):
    prepare(tmp_path)
    task = task_records.create(tmp_path, "Choose a date")["id"]
    task_records.ask(tmp_path, task, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    monkeypatch.setattr(reader, "owner_changed", lambda root: True)
    return tmp_path, task_questions.pending(tmp_path)[0]


def test_return_to_original_bot_and_ask_again(choice):
    root, card = choice
    calls = []

    def turn(session, text, *, local):
        calls.append((session, text, local))
        task_records.ask(root, card["task"], "bots/code", "Which time?", options=["AM", "PM"], from_=session)

    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == "owner"),
                  ensure_bot_owner=lambda session: "owner", bot_turn=turn)
    conn = dict(authenticated=True, signed_commands=True, agent_address="owner")

    def send(command, **changes):
        replies = []

        async def capture(msg):
            replies.append(msg)

        asyncio.run(rem.handle_rem_answer(command, capture, {**conn, **changes}, routes))
        return replies[0]

    body = dict(task=card["task"], revision=card["revision"], option="Mon")
    frame = dict(type="REM_TASK_ANSWER", request_id="r1", choice=body)
    for state in (dict(authenticated=False), dict(agent_address="other"), dict(session_sync_only=True),
                  dict(signed_commands=False)):
        assert not send(frame, **state)["ok"]
    for extra in (dict(option="Wed"), dict(bot="bots/research"), dict(revision="old")):
        assert not send({**frame, "choice": {**body, **extra}})["ok"]
    assert not calls
    assert send(frame)["ok"]
    assert not send(frame)["ok"]
    assert calls == [("bot-code", decision(card, "Mon"), True)]
    follow, = task_questions.bot_choices(root)
    assert follow["task"] == card["task"] and follow["revision"] != card["revision"]
    assert follow["options"] == ["AM", "PM"]
    assert "session" not in follow


def test_only_ordinary_bot_options_are_exposed(choice):
    root, card = choice
    for who, text, options in [("owner", "Local", ["Yes"]), ("bots/code", "Free", []),
                               ("bots/code", "[sensitive] Hidden", ["Yes"])]:
        task = task_records.create(root, "Other")["id"]
        task_records.ask(root, task, who, text, options=options, from_="local:today")
    assert [c["task"] for c in task_questions.bot_choices(root)] == [card["task"]]
    for key in ["draft", "request"]:
        assert not task_questions.is_bot_choice({**card, key: "protected"})


def test_local_question_without_bot_route_is_not_a_reply_target(choice):
    root, original = choice
    task = task_records.create(root, "Unroutable")["id"]
    task_records.ask(root, task, "bots/code", "When?", options=["Mon"], from_="local:today")
    assert [c["task"] for c in task_questions.bot_choices(root)] == [original["task"]]


@pytest.mark.parametrize("written", [False, True])
def test_loopback_choices_require_owner_cookie_and_answer_same_session(choice, written):
    import json

    from connectonion.network.host.rem_http import handle_rem_http
    from connectonion.rem.live_host import reader_token

    root, card = choice
    calls = []
    routes = dict(rem_root=root, identity_dir=root, ensure_bot_owner=lambda sid: "owner",
                  bot_turn=lambda sid, text, **kw: calls.append((sid, text)))

    def exchange(body=None, owner=True):
        replies = []
        headers = [(b"host", b"127.0.0.1"), (b"content-type", b"application/json")]
        if owner:
            headers.append((b"cookie", f"co_rem={reader_token(root)}".encode()))
        scope = dict(method="POST" if body else "GET", client=("127.0.0.1", 5000),
                     headers=headers, path="/rem/task-choice" if body else "/rem/task-choices")

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode()}

        async def capture(msg):
            replies.append(msg)

        asyncio.run(handle_rem_http(scope, receive, capture, routes))
        return replies[0]["status"], replies[1]["body"]

    body = dict(task=card["task"], revision=card["revision"], option="Tue")
    if written:
        body.pop("option")
        body["reply"] = "界" * 1365 + "!"
    assert exchange(owner=False)[0] == exchange(body, owner=False)[0] == 401
    assert json.loads(exchange()[1])["choices"][0]["task"] == card["task"]
    assert json.loads(exchange(body)[1])["accepted"]
    assert exchange(body)[0] == 409
    expected = decision(card, body['reply'] if written else "Tue")
    assert calls == [("bot-code", expected)]


def test_signed_conversation_post_requires_admin_and_valid_bot(choice):
    root, _ = choice
    calls = []
    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == 'owner'),
                  ensure_bot_owner=lambda sid: sid == 'bot-code',
                  bot_turn=lambda sid, text, **kw: calls.append((sid, text)))

    def send(bot, owner='owner'):
        replies = []
        async def capture(msg):
            replies.append(msg)
        cmd = dict(type='REM_BOT_SAY', request_id='m1', bot=bot, text='Follow up')
        conn = dict(authenticated=True, signed_commands=True, agent_address=owner)
        asyncio.run(rem.handle_rem_answer(cmd, capture, conn, routes))
        return replies[0]
    assert not send('bots/code', 'other')['ok']
    assert not send('bots/../code')['ok']
    assert not send('bots/missing')['ok']
    assert send('bots/code')['result']['sent']
    assert calls == [('bot-code', 'Follow up')]


def test_profile_owner_only_and_revision_bound(choice):
    from connectonion.rem import bots
    import json
    root, _ = choice
    bots.provision(root)
    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == 'owner'))
    def send(edit=None, owner='owner'):
        replies = []
        async def capture(msg):
            replies.append(msg)
        cmd = dict(type='REM_BOT_PROFILE', request_id='p1', bot='bots/correspondence', edit=edit)
        conn = dict(authenticated=True, signed_commands=True, agent_address=owner)
        asyncio.run(rem.handle_rem_answer(cmd, capture, conn, routes))
        return replies[0]
    assert not send(owner='other')['ok']
    view = send()['result']
    assert 'session' not in view
    edit = json.dumps(dict(revision=view['revision'], name='Writer', instructions='Draft only', shape=3))
    assert send(edit)['result']['name'] == 'Writer'
    assert not send(edit)['ok']
    assert send()['result']['instructions'] == 'Draft only'
    switch = json.dumps(dict(revision=send()['result']['revision'], engine='antigravity'))
    routes['bot_registry'] = {'bot-correspondence': SimpleNamespace(status='running')}
    assert send()['result']['engine_lock'] == 'busy'
    assert not send(switch)['ok']
    assert send()['result']['engine'] == 'codex'
    routes['bot_registry'].clear()
    assert send(switch)['result']['engine'] == 'antigravity'


def test_owner_json_round_trip_across_sqlite_cutover(choice):
    """A paired client can read details and answer without ever loading the HTML reader."""
    from test_rem_oip import request
    from connectonion.rem import task_db

    root, original = choice

    def read(resource):
        frame = request(root, op="reader", version=1, resource=resource, params={})
        assert frame["ok"] and "html" not in frame
        return frame["result"]

    before = read("todo")
    card, = before["cards"]
    assert card["question"] == "When?" and card["options"] == ["Mon", "Tue"]
    assert card["task"] == original["task"]
    assert read("history")["items"] == []
    task_db.migrate(root, write=True)
    after = read("todo")
    assert after["cards"] == before["cards"] and after["generation"] == before["generation"]
    assert not request(root, address="visitor", op="reader", version=1, resource="todo")["ok"]

    sent, calls = [], []

    async def capture(reply):
        sent.append(reply)

    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == "owner"),
                  ensure_bot_owner=lambda sid: "owner",
                  bot_turn=lambda sid, text, **kw: calls.append((sid, text)))
    conn = dict(authenticated=True, signed_commands=True, agent_address="owner")
    answer = dict(task=card["task"], revision=card["revision"], option="Tue")
    frame = dict(type="REM_TASK_ANSWER", request_id="r1", choice=answer)
    asyncio.run(rem.handle_rem_answer(frame, capture, conn, routes))
    assert sent[0]["ok"] and calls == [("bot-code", decision(original, "Tue"))]
    assert read("todo")["cards"] == []
    item, = read("history")["items"]
    assert (item["card"], item["answer"]) == (card["id"], "Tue")
    copy = root / "markdown" / "tasks" / (card["task"] + ".md")
    assert task_records.parse(copy.read_text(encoding="utf-8"))["asking"] is None


def test_custom_reply_targets_only_one_revision_even_with_two_open_questions(choice):
    from connectonion.rem.files import RemError

    root, first = choice
    other = task_records.create(root, "Another date")["id"]
    task_records.ask(root, other, "bots/code", "Which week?", options=["Now", "Next"], from_="bot-code")
    cards = {card["task"]: card for card in task_questions.bot_choices(root)}
    target = cards[other]
    calls = []
    routes = dict(bot_turn=lambda sid, text, **kw: calls.append((sid, text)), ensure_owner=lambda sid: sid == "bot-code")
    packet = dict(task=other, revision=target["revision"], reply="下个月，等我确认。")
    for change in ({"revision": "stale"}, {"bot": "bots/research"}, {"reply": " "}, {"reply": "界" * 1400},
                   {"option": "Now"}):
        with pytest.raises(RemError):
            task_questions.answer_choice(root, {**packet, **change}, **routes)
    with pytest.raises(RemError):
        task_questions.answer_choice(root, packet, bot_turn=routes["bot_turn"], ensure_owner=lambda sid: None)
    assert calls == []
    assert task_questions.answer_choice(root, packet, **routes)["accepted"]
    assert target["can_reply"] is True
    with pytest.raises(RemError):
        task_questions.answer_choice(root, packet, **routes)
    assert calls == [("bot-code", decision(target, packet['reply']))]
    pending, = task_questions.bot_choices(root)
    assert pending["task"] == first["task"]
    assert pending["revision"] == first["revision"]


def test_same_session_answers_survive_reverse_order_and_restart(choice):
    from connectonion.rem import tasks, work
    from connectonion.rem.files import RemError

    root, first = choice
    other = task_records.create(root, "Ship release")["id"]
    task_records.ask(root, other, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    second = next(card for card in task_questions.pending(root) if card["task"] == other)
    turns = []
    for card, day in [(second, "Tue"), (first, "Mon")]:
        packet = dict(task=card["task"], revision=card["revision"], option=day)
        task_questions.answer_choice(root, packet, bot_turn=lambda *_: False, ensure_owner=lambda _: True)
        with pytest.raises(RemError):
            task_questions.answer_choice(root, packet, bot_turn=lambda *_: True, ensure_owner=lambda _: True)
    for _ in range(2):
        tasks.retry_bot_queue(root, lambda sid, prompt: turns.append((sid, prompt)))
    assert len(turns) == 2
    by_day = {work.display(prompt): prompt for sid, prompt in turns if sid == "bot-code"}
    assert set(by_day) == {"Mon", "Tue"}
    for card, day in [(second, "Tue"), (first, "Mon")]:
        prompt = by_day[day]
        assert card["task"] + "#q1" in prompt and card["title"] in prompt and "When?" in prompt
        assert (other if day == "Mon" else first["task"]) not in prompt


def test_queued_reply_keeps_the_earlier_question_and_session(choice):
    from connectonion.rem import tasks, work
    from connectonion.rem.files import RemError

    root, card = choice
    reply = "周三\nReply: after lunch"
    task_questions.answer_choice(root, dict(task=card["task"], revision=card["revision"], reply=reply),
                                 bot_turn=lambda *_: False, ensure_owner=lambda _: True)
    task_records.ask(root, card["task"], "bots/code", "Where?", from_="bot-code")
    receipt = tasks.receipt_for(root, f"answer:{card['task']}#q1")
    with pytest.raises(RemError, match="original Bot"):
        tasks._answer_prompt(root, {**receipt, "bot_session": "bot-research"})
    turns = []
    tasks.retry_bot_queue(root, lambda sid, prompt: turns.append((sid, prompt)))
    (session, prompt), = turns
    assert session == "bot-code" and prompt == decision(card, reply)
    assert work.display(prompt) == reply
    assert task_questions.chat_question(root, session)["question"] == "Where?"


def test_mismatched_session_cannot_starve_another_answer(choice, monkeypatch):
    from pathlib import Path
    from connectonion.rem import tasks
    from connectonion.rem.files import read_json, write_json

    root, first = choice
    other = task_records.create(root, "Ship release")["id"]
    task_records.ask(root, other, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    second = next(card for card in task_questions.pending(root) if card["task"] == other)
    paths = []
    for card in (first, second):
        task_questions.answer(root, card["task"], card["revision"], "Mon", bot_turn=lambda *_: False)
        receipt = tasks.receipt_for(root, f"answer:{card['task']}#q1")
        paths.append(Path(receipt["receipt"]))
    write_json(paths[0], {**read_json(paths[0], {}), "bot_session": "bot-product"})
    glob = Path.glob
    monkeypatch.setattr(Path, "glob", lambda p, pattern: iter(paths) if pattern == "do-*/receipt.json"
                        else glob(p, pattern))
    calls = []
    for _ in range(2):
        tasks.retry_bot_queue(root, lambda *args: calls.append(args))
    assert calls == [("bot-code", decision(second, "Mon"))]
    assert read_json(paths[0], {})["result"] == "failed"


def test_conversation_shows_one_answer_per_question_even_for_identical_text(choice):
    from connectonion.rem import bots, todo
    from connectonion.network.host.rem_http import bot_conversation

    root, first = choice
    bots.provision(root)
    other = task_records.create(root, "Ship release")["id"]
    task_records.ask(root, other, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    cards = task_questions.bot_choices(root)
    assert {card.get("id") for card in cards} == {event["card"] for event in todo.bot_events(root, "bots/code")}
    messages = []
    for card in cards:
        task_questions.answer(root, card["task"], card["revision"], "Tue",
                              bot_turn=lambda sid, prompt: messages.append(dict(role="user", content=prompt)))
    session = SimpleNamespace(session={"messages": messages[:1]})
    routes = dict(rem_root=root, bot_storage={"bot-code": session}, bot_registry={})
    view = bot_conversation(routes, "bots/code")
    assert [m["text"] for m in view["messages"]] == ["Tue"]
    assert [e["card"] for e in view["events"] if e["event"] == "answer"] == [cards[1]["id"]]
    session.session["messages"] = messages
    view = bot_conversation(routes, "bots/code")
    assert [m["text"] for m in view["messages"]] == ["Tue", "Tue"]
    assert [e["event"] for e in view["events"]] == ["ask", "ask"]
