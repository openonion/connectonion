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


def test_loopback_choices_require_owner_cookie_and_answer_same_session(choice):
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
    assert exchange(owner=False)[0] == exchange(body, owner=False)[0] == 401
    assert json.loads(exchange()[1])["choices"][0]["task"] == card["task"]
    assert json.loads(exchange(body)[1])["accepted"]
    assert exchange(body)[0] == 409
    assert calls == [("bot-code", decision(card, "Tue"))]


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
    local = bots.session_view(session, root=root, session_id="bot-code")
    assert [m["text"] for m in local["messages"]] == ["Tue", "Tue"]
    assert [m["reply_to"] for m in local["messages"]] == [card["id"] for card in cards]
    view = bot_conversation(routes, "bots/code")
    assert [m["text"] for m in view["messages"]] == ["Tue", "Tue"]
    assert [e["event"] for e in view["events"]] == ["ask", "ask"]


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
    task = task_records.create(root, "Prepare release")["id"]
    task_records.ask(root, task, "bots/code", "Which day?", from_="bot-code")
    card = next(c for c in task_questions.pending(root) if c["task"] == task)
    task_questions.say(root, "bot-code", reply, lambda *_: False, card["task"], card["revision"])
    task_records.ask(root, card["task"], "bots/code", "Where?", from_="bot-code")
    receipt = tasks.receipt_for(root, f"answer:{card['task']}#q1")
    with pytest.raises(RemError, match="original Bot"):
        tasks._answer_prompt(root, {**receipt, "bot_session": "bot-research"})
    turns = []
    tasks.retry_bot_queue(root, lambda sid, prompt: turns.append((sid, prompt)))
    (session, prompt), = turns
    assert session == "bot-code" and prompt == decision(card, reply)
    assert work.display(prompt) == reply
    assert any(c["question"] == "Where?" and c["task"] == task for c in task_questions.session_questions(root, session))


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


def test_scoped_reply_with_files_is_bound_to_a_single_live_question(choice):
    from connectonion.rem import task_db, work
    from connectonion.rem.files import RemError

    root, card = choice
    task_db.migrate(root, write=True)
    other = task_records.create(root, "Other task")["id"]
    task_records.ask(root, other, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    assert all(item["can_reply"] for item in task_questions.bot_choices(root))
    calls = []
    route = dict(bot_turn=lambda sid, msg: calls.append((sid, msg)), ensure_owner=lambda sid: True)
    packet = dict(task=card["task"], revision=card["revision"], reply="Wednesday instead",
                  files=json.dumps([{"name": "brief.txt", "data": "YWJj"}]))
    for change in ({"revision": "stale"}, {"option": "Tue"}, {"files": "[]"}, {"reply": " "}):
        with pytest.raises(RemError):
            task_questions.answer_choice(root, {**packet, **change}, **route)
    assert not calls
    assert task_questions.answer_choice(root, packet, **route)["accepted"]
    with pytest.raises(RemError):
        task_questions.answer_choice(root, packet, **route)
    ((sid, prompt),) = calls
    assert sid == "bot-code" and work.decision_reference(prompt) == card["task"] + "#q1"
    assert work.display(prompt) == "Wednesday instead\n📎 brief.txt"
    assert str(root) not in str(task_records.read(root, card["task"])["history"])
    assert [q["task"] for q in task_questions.pending(root)] == [other]


def test_pasted_decision_envelope_is_not_an_answer(choice):
    from connectonion.rem import bots
    from connectonion.network.host.rem_http import bot_conversation
    root, card = choice
    bots.provision(root)
    text = decision(card, "Tue")
    record = SimpleNamespace(session={"messages": [{"role": "user", "content": text}]})
    routes = dict(rem_root=root, bot_storage={"bot-code": record}, bot_registry={})
    assert bot_conversation(routes, "bots/code")["messages"] == [{"role": "user", "text": text}]


def test_bot_attachment_batch_reaches_one_turn_with_exact_contents(choice):
    from pathlib import Path
    from connectonion.rem.work import MARK

    root, _ = choice
    turns = []

    def inspect_files(session, prompt, **kwargs):
        caption, paths = prompt.split(MARK)
        contents = [(path.name, path.read_bytes()) for path in map(Path, json.loads(paths))]
        turns.append((session, caption, contents))

    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == 'owner'),
                  ensure_bot_owner=lambda session: session == 'bot-code', bot_turn=inspect_files)

    def submit(second):
        replies = []

        async def collect(frame):
            replies.append(frame)

        files = [{"name": "Plan.txt", "data": "b25l"}, {"name": second, "data": "dHdv"}]
        command = dict(type="REM_BOT_SAY", request_id=second, bot="bots/code",
                       text="Compare both", files=json.dumps(files))
        conn = dict(authenticated=True, signed_commands=True, agent_address="owner")
        asyncio.run(rem.handle_rem_answer(command, collect, conn, routes))
        return replies[0]

    assert not submit("plan.TXT")["ok"]
    assert not turns and not list(root.rglob("chat-files"))
    assert submit("notes.txt")["result"]["sent"]
    assert turns == [("bot-code", "Compare both", [("Plan.txt", b"one"), ("notes.txt", b"two")])]


def test_signed_say_keeps_message_id_outside_prompt(choice):
    root, _ = choice
    calls = []
    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == 'owner'),
                  ensure_bot_owner=lambda sid: sid == 'bot-code',
                  bot_turn=lambda sid, text, **kw: calls.append((sid, text, kw)))

    def send(value):
        replies = []

        async def capture(msg):
            replies.append(msg)

        cmd = dict(type='REM_BOT_SAY', request_id='m1', bot='bots/code', text='Hello', client_message_id=value)
        conn = dict(authenticated=True, signed_commands=True, agent_address='owner')
        asyncio.run(rem.handle_rem_answer(cmd, capture, conn, routes))
        return replies[0]

    for bad in ('bad', 'f'*33, {}, 'x'*32, None):
        assert not send(bad)['ok']
    assert send('b'*32)['result']['sent']
    assert calls == [('bot-code', 'Hello', dict(local=True, client_message_id='b'*32))]


def test_signed_clarification_keeps_question_open_and_retry_identity(choice):
    from connectonion.rem import work
    root, card = choice
    calls = []

    def turn(sid, prompt, *, local, client_message_id):
        calls.append((sid, prompt, local, client_message_id))
        return True

    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda who: who == "owner"),
                  ensure_bot_owner=lambda session: session == "bot-code", bot_turn=turn)
    packet = dict(task=card["task"], revision=card["revision"], message="Can we do Friday?",
                  client_message_id="a" * 32, files=json.dumps([{"name": "brief.txt", "data": "YWJj"}]))

    def send(who="owner", **changes):
        replies = []

        async def capture(msg):
            replies.append(msg)

        conn = dict(authenticated=True, signed_commands=True, agent_address=who)
        frame = dict(type="REM_TASK_ANSWER", request_id="r1", choice={**packet, **changes})
        asyncio.run(rem.handle_rem_answer(frame, capture, conn, routes))
        return replies[0]

    assert not send("other")["ok"]
    for change in (dict(revision="old"), dict(option="Mon"), dict(client_message_id="bad"),
                   dict(message=" "), dict(bot="bots/another"), dict(files="[]")):
        assert not send(**change)["ok"]
    assert not calls
    routes["bot_registry"] = {"bot-code": SimpleNamespace(status="running", owner=True)}
    busy = dict(task=card["task"], revision=card["revision"], sent=False, blocked="busy",
                client_message_id="a"*32)
    assert send()["result"] == busy
    assert not send("other")["ok"]
    assert not send(message="changed")["ok"]
    routes["bot_registry"]["bot-code"].owner = "different"
    assert not send(client_message_id="d"*32)["ok"]
    routes["bot_registry"]["bot-code"].owner = True
    assert send()["result"] == busy
    assert not calls
    routes["bot_registry"].clear()
    result = send()["result"]
    assert result == dict(task=card["task"], revision=card["revision"], sent=True, client_message_id="a"*32)
    assert send()["result"] == result
    assert not send(message="changed")["ok"]
    (sid, prompt, local, mid), = calls
    assert sid == "bot-code" and local and mid == "a"*32
    assert card["task"] in prompt and "When?" in prompt and "Can we do Friday?" in prompt
    assert not work.decision_reference(prompt)
    assert work.display(prompt) == "Can we do Friday?\n📎 brief.txt"
    assert task_questions.pending(root) == [card]
    assert task_questions.bot_choices(root)[0]["can_clarify"]
    task_questions.answer(root, card["task"], card["revision"], "Mon", chat=True)
    assert send()["result"] == result
    routes["ensure_bot_owner"] = lambda sid: "another"
    assert not send()["ok"]
    assert not send(client_message_id="b"*32)["ok"]
    assert len(calls) == 1


def test_clarification_rechecks_at_bot_admission(choice):
    from connectonion.rem.files import RemError

    root, card = choice
    packet = dict(task=card["task"], revision=card["revision"], message="Which timezone?",
                  client_message_id="1"*32)

    def delayed(sid, prompt, *, verify, message_id):
        assert verify(None, None)
        task_questions.answer(root, card["task"], card["revision"], "Mon", chat=True)
        assert not verify(None, None)
        return False

    with pytest.raises(RemError, match="did not accept"):
        task_questions.answer_choice(root, packet, bot_turn=delayed, ensure_owner=lambda sid: "owner")


@pytest.mark.parametrize("sqlite",[False, True])
def test_question_message_refs_survive_reopen_and_stay_bound(choice, sqlite):
    from connectonion.rem import task_db
    root, card = choice
    if sqlite:
        task_db.migrate(root, write=True)
    other = task_records.create(root, "Unrelated")["id"]
    task_records.ask(root, other, "bots/code", "When?", options=["Mon", "Tue"], from_="bot-code")
    packet = dict(task=card["task"], revision=card["revision"], message="Which timezone?",
                  client_message_id="d"*32)
    route = dict(bot_turn=lambda *a, **kw: kw["verify"](None,None), ensure_owner=lambda s:"owner")
    for _ in range(2):
        assert task_questions.answer_choice(root, packet, **route)["sent"]
    rows = {row["task"]:row for row in task_questions.bot_choices(root)}
    assert rows[card["task"]]["message_refs"] == [{"id":"d"*32, "files":False}]
    assert "message_refs" not in rows[other]
    assert "timezone" not in json.dumps(rows)
    assert "timezone" not in str(task_records.read(root,card["task"])["history"])
    task_records.ask(root, card["task"], "bots/code", "Another?", options=["Yes","No"], from_="bot-code")
    assert not any("message_refs" in row for row in task_questions.bot_choices(root))


def test_late_question_index_cannot_break_undo_or_reorder_messages(choice):
    from connectonion.rem import task_clarification
    root, card = choice
    route = dict(bot_turn=lambda *a, **kw: kw["verify"](None,None), ensure_owner=lambda s:"owner")
    packet = dict(task=card["task"],revision=card["revision"],message="Context")
    for digit in ("f","a"):
        receipt = task_questions.answer_choice(root, dict(**packet,client_message_id=digit*32), **route)
    task_records.append(root, card["task"], "owner", "context", question_message="e"*32,
                        revision=card["revision"], session="bot-code")
    assert [r["id"] for r in task_questions.bot_choices(root)[0]["message_refs"]] == ["f"*32,"a"*32]
    task_questions.mark(root, card["task"], card["revision"], "ignored")
    before = task_records.read(root, card["task"])["history"]
    task_clarification._record(root, {**receipt,"client_message_id":"b"*32}, "bot-code", False)
    assert task_records.read(root, card["task"])["history"] == before


@pytest.mark.parametrize("interruption", ["uncertain", "closed", "new_owner", "available"])
def test_busy_clarification_revalidates_after_restart(choice, interruption):
    from connectonion.network.host.rem_http import local_bot_sender
    from connectonion.rem.files import RemError

    root, card = choice
    packet = dict(task=card["task"], revision=card["revision"], message="Which timezone?",
                  client_message_id="c"*32)
    calls = []
    routes = dict(bot_registry={"bot-code": SimpleNamespace(status="running", owner="me")},
                  ensure_bot_owner=lambda sid: "me",
                  bot_turn=lambda *a, **kw: calls.append(kw) or True)

    async def submit():
        return await asyncio.to_thread(task_questions.answer_choice, root, packet,
                                       bot_turn=local_bot_sender(routes), ensure_owner=routes["ensure_bot_owner"])

    assert asyncio.run(submit())["blocked"] == "busy"
    assert not calls
    active = routes["bot_registry"].pop("bot-code")
    if interruption == "available":
        assert asyncio.run(submit())["sent"]
        routes["bot_registry"]["bot-code"] = active
        assert asyncio.run(submit())["sent"]
        assert len(calls) == 1
        return
    if interruption == "uncertain":
        routes["bot_turn"] = lambda *a, **kw: False
        with pytest.raises(RemError):
            asyncio.run(submit())
        routes["bot_registry"]["bot-code"] = active
    elif interruption == "closed":
        task_questions.answer(root, card["task"], card["revision"], "Mon", chat=True)
    else:
        routes["ensure_bot_owner"] = lambda sid: "new"
    with pytest.raises(RemError):
        asyncio.run(submit())
    assert not calls


def test_clarification_survives_task_migration_in_mail_notebook(choice):
    """A busy decision can straddle migration of an existing mail-only database."""
    from connectonion.rem import mail_store, task_db
    from connectonion.rem.task_clarification import BusyBeforeAdmission

    root, card = choice
    mail_store.save(root, "gmail", "m1", {"subject": "Appendix"}, "Original", thread="a")
    assert not task_db.active(root)
    packet = dict(task=card["task"], revision=card["revision"], message="Keep the appendix",
                  client_message_id="b" * 32)
    attempts = []

    def turn(sid, prompt, *, verify, message_id):
        assert sid == "bot-code" and verify(None, None)
        attempts.append(message_id)
        if len(attempts) == 1:
            raise BusyBeforeAdmission("busy")
        return True

    route = dict(bot_turn=turn, ensure_owner=lambda sid: "owner")
    assert task_questions.answer_choice(root, packet, **route)["blocked"] == "busy"
    task_db.migrate(root, write=True)
    for _ in range(2):
        assert task_questions.answer_choice(root, packet, **route)["sent"]
    assert attempts == ["b" * 32] * 2
    current, = task_questions.bot_choices(root)
    assert current["revision"] == card["revision"]
    assert current["message_refs"] == [{"id": "b" * 32, "files": False}]
    assert mail_store.find(root, "gmail", "m1")["body"] == "Original"
