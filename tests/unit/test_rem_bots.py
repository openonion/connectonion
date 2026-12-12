"""Bots (#3707, #3601, #3636): role packs, the cards made from them, and where each Bot's work stands."""

import pytest

from connectonion.rem import bots, task_records
from connectonion.rem.files import Notebook, RemError

DEFAULTS = ["context_manager", "correspondence", "research", "product", "code"]


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "rem"
    path.mkdir()
    return path


def test_seven_packs_ship_five_of_them_defaults_with_the_chief_of_staff_first():
    packs = bots.packs()
    assert [pack["role"] for pack in packs] == DEFAULTS + ["marketing", "creator_ops"]
    assert [pack["name"] for pack in packs[:5]] == ["工作总管", "往来管家", "深度研究员", "产品大师", "代码高手"]
    assert [pack["default"] for pack in packs] == [True] * 5 + [False] * 2
    for pack in packs:
        assert pack["title"] and pack["icon"] and pack["version"] == 1 and "## First useful result" in pack["body"]


def test_provision_creates_the_defaults_once_and_never_rewrites_a_card(root):
    first = bots.provision(root)
    assert first == {"created": [f"bots/{bots.slug(role)}.md" for role in DEFAULTS], "kept": []}
    notebook = Notebook(root)
    renamed = notebook.read("bots/correspondence.md").replace("# 往来管家", "# 我的邮件助手")
    notebook.write("bots/correspondence.md", renamed)
    again = bots.provision(root)
    assert again["created"] == [] and len(again["kept"]) == 5
    assert notebook.read("bots/correspondence.md") == renamed


def test_an_optional_pack_comes_only_when_asked_and_an_unknown_one_is_refused(root):
    assert bots.provision(root, ["creator_ops"], defaults=False) == {"created": ["bots/creator-ops.md"], "kept": []}
    with pytest.raises(RemError, match="No role pack 'designer'"):
        bots.provision(root, ["designer"])


def test_a_card_is_a_header_for_code_and_a_body_for_the_bot(root):
    bots.provision(root, ["correspondence"], defaults=False)
    fields, body = bots.parse_card(Notebook(root).read("bots/correspondence.md"))
    assert fields["role"] == "correspondence" and fields["pack"] == 1 and fields["status"] == "active"
    assert fields["automations"] == [{"name": "Draft replies to what waits on you", "when": "Each night", "on": False}]
    assert body.startswith("# 往来管家 · Executive Assistant") and "## Notes" in body and "role:" not in body
    assert bots.parse_card("# Just a page\n") == ({}, "# Just a page\n")


def test_the_night_creates_the_defaults_once_and_a_deleted_bot_stays_deleted(root):
    assert len(bots.first_pass(root)["created"]) == 5
    Notebook(root).delete("bots/code.md")
    assert bots.first_pass(root) is None
    assert not (root / "bots/code.md").exists()


def test_the_night_leaves_a_notebook_that_already_has_a_bot_alone(root):
    bots.provision(root, ["research"], defaults=False)
    assert bots.first_pass(root) is None
    assert [row["record"] for row in bots.listing(root)] == ["bots/research.md"]


def test_each_bots_work_reads_needs_you_in_progress_planned_and_done(root):
    def handed(title):
        task = task_records.create(root, title, at="2026-12-01T09:00:00Z")["id"]
        task_records.append(root, task, "owner", "hand", bot="bots/code", at="2026-12-01T09:01:00Z")
        return task
    asking, working, planned, finished = (handed(title) for title in ("Asks", "Works", "Waits", "Finished"))
    task_records.ask(root, asking, "bots/code", "Which branch?", at="2026-12-01T09:02:00Z")
    task_records.append(root, working, "bots/code", "context", at="2026-12-01T09:03:00Z", name="c1")
    task_records.append(root, finished, "bots/code", "done", at="2026-12-01T09:04:00Z")
    task_records.create(root, "Nobody's", at="2026-12-01T09:05:00Z")
    states = {row["title"]: row["state"] for row in bots.bot_work(root)["bots/code.md"]}
    assert states == {"Asks": "needs_you", "Works": "in_progress", "Waits": "planned", "Finished": "done"}


def test_the_reader_shows_a_card_header_as_fields_and_its_body_as_the_page(root):
    from connectonion.rem import store
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    row = next(r for r in snapshot(root, local=True)["records"] if r["path"] == "bots/code.md")
    assert row["bot"]["role"] == "code" and row["title"] == "代码高手 · The Maintainer" and "role:" not in row["text"]
    store.refresh(root)
    page = store.get_record(root, "bots/code.md")
    assert page["bot"]["role"] == "code" and "role:" not in page["text"]


def test_the_command_lists_packs_creates_the_defaults_and_names_the_next_step(root):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    run = lambda *args: CliRunner().invoke(app, ["rem", "--root", str(root), "bots", *args])  # noqa: E731
    empty = run()
    assert empty.exit_code == 0 and "No Bots yet" in empty.output and "co rem bots provision" in empty.output
    assert "creator_ops  自媒体主编 · Managing Editor  optional" in run("packs").output
    made = run("provision")
    assert made.exit_code == 0 and "Created: bots/context-manager.md" in made.output and "bots list" in made.output
    assert "Created: none" in run("provision").output
    listed = run("list").output.splitlines()
    assert listed[0].startswith("bots/context-manager.md  工作总管") and len([line for line in listed if line.startswith("bots/")]) == 5
    assert run("provision", "--role", "nobody").exit_code != 0


def test_handoff_roles_and_runtime_follow_active_cards(root):
    assert bots.recommend({"kind": "reply"}, []) is None
    bots.provision(root)
    cards = bots.active(root)
    for row, slug in [({"kind": "reply"}, "correspondence"), ({"repo": "fern"}, "code"),
                      ({"tags": ["research"]}, "research"), ({"text": "design decision"}, "product"),
                      ({}, "context-manager")]:
        assert bots.recommend(row, cards) == "bots/" + slug
    book = Notebook(root)
    path = "bots/code.md"
    card = book.read(path)
    book.write(path, card.replace("harness: codex", "harness: claude"))
    assert bots.runtime(root, "bots/code") == "claude"
    book.write(path, card.replace("harness: codex\n", ""))
    assert bots.runtime(root, "bots/code") == "codex"
    book.write(path, card.replace("status: active", "status: paused"))
    assert bots.recommend({"repo": "fern"}, bots.active(root)) == "bots/context-manager"
    with pytest.raises(RemError, match="active Bot"):
        bots.runtime(root, "bots/code")
    book.delete("bots/context-manager.md")
    assert bots.recommend({"repo": "fern"}, bots.active(root)) == "bots/correspondence"


def test_chat_input_answers_only_its_bot(root):
    from connectonion.rem import task_questions
    task = task_records.create(root, "Reply to Fern")["id"]
    task_records.ask(root, task, "bots/code", "When?", from_="bot-code", options=["Tuesday"])
    task_questions.answer_input(root, "bot-research", "Later")
    assert task_questions.pending(root)
    task_questions.answer_input(root, "bot-code", "Tuesday after lunch")
    assert not task_questions.pending(root)
    answer = task_records.read(root, task)["history"][-1]
    assert answer["verb"] == "answer" and dict(answer["keys"])["value"] == "Tuesday after lunch"


def test_answer_continues_the_asking_receipt_in_its_own_runtime_and_folder(root, monkeypatch):
    from connectonion.rem import tasks, task_questions
    from connectonion.rem.files import write_json
    bot = "bots/correspondence"
    work = {"key": "people/fern.md\nReply", "keys": ["people/fern.md\nReply"], "title": "Reply",
            "record": "people/fern.md", "text": "Reply"}
    saved = tasks.reserve(root, work, bot=bot, agent="claude")
    saved.update(result="completed", session_id="fern-session", cwd=str(root), finished_at=saved["queued_at"])
    write_json(tasks.directory(root, saved["id"]) / "receipt.json", saved)
    task_records.record_hand(root, saved)
    task, = task_records.listing(root)
    task_records.ask(root, task["id"], bot, "Pick a day", from_="fern-session", options=["Monday"])
    card, = task_questions.pending(root)
    runs = []
    monkeypatch.setattr(tasks, "start", lambda root, id: runs.append(tasks.status(root, id)))
    task_questions.answer(root, task["id"], card["revision"], "Monday")
    run, = runs
    assert (run["resume_session"], run["resume_cwd"], run["agent"]) == ("fern-session", str(root), "claude")
    assert "Monday" in run["prompt"] and task_records.read(root, task["id"])["status"] == "open"


@pytest.mark.parametrize('text,role', [('你答应 Michael 加看门狗、禁休眠并更新 HANDOFF.md','code'),
                                      ('你答应 BREAD 合并 #2511 并纳入下一版本','code'),
                                      ('Jiexuan 想让你审阅源码草稿并给出方向','code'),
                                      ('Gabriella 想让你告知首选地点及地址用途','correspondence')])
def test_owner_examples_and_preferred_role(root, text, role):
    bots.provision(root)
    cards = bots.active(root)
    assert bots.recommend({'text': text}, cards) == 'bots/' + role
    assert bots.recommend({'text': text, 'role': 'product'}, cards) == 'bots/product'


def test_choose_another_bot_while_queued(root):
    from connectonion.rem import tasks
    work = dict(key='item', keys=['item'], text='hello', title='hello')
    first = tasks.reserve(root, work, bot='bots/code')
    second = tasks.reserve(root, work, bot='bots/product', agent='claude')
    assert (first['id'], 'bots/product', 'claude') == (second['id'], second['bot'], second['agent'])


@pytest.mark.parametrize("public", [False, True])
def test_recent_bot_message_and_card_in_shell(root, public):
    from connectonion.network.host.session.storage import SessionStorage
    from connectonion.rem.reader import snapshot
    storage = SessionStorage(root.parent / "session_results.jsonl")
    bots.provision(root, ["code"], defaults=False, storage=storage, owner="fern")
    session = storage.get("bot-code")
    session.session["messages"] = [{"role": "assistant", "content": "Visible\nSecret [private]"}]
    session.status = "running"
    storage.save(session)
    shell = snapshot(root, local=True, today=True, public_only=public)
    card = next(r for r in shell["records"] if r["path"] == "bots/code.md")
    assert card["bot"]["running"] and "Visible" in card["bot"]["last"]
    assert ("Secret" in card["bot"]["last"]) != public
    assert "Investigates, reviews, patches and tests" in card["text"]


def test_public_bot_suggestion_has_no_private_title_or_action_key(root):
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    Notebook(root).write("people/otis.md", "# Otis\n\n## Open threads\n"
                         "- You owe Otis a review of the brine-canary memo [private].\n")
    shell = snapshot(root, today=True, public_only=True)
    assert "bot_suggestions" not in shell
    assert "brine-canary" not in str(shell)


def test_owner_session_provision_and_configuration(root):
    from connectonion.network.host.session.storage import SessionStorage, session_owner
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.provision(root, storage=storage, owner='fern')
    assert session_owner(storage.get('bot-correspondence')) == 'fern'
    bots.configure(root, 'bots/correspondence', 'claude-code', 'bedrock', 'sonnet')
    fields = bots.listing(root)[1]
    assert (fields['provider'], fields['model'], fields['harness']) == ('bedrock', 'sonnet', 'claude-code')
    assert not list(root.rglob('messages.jsonl'))


def test_reader_uses_oo_chat(root):
    from connectonion.rem.reader import snapshot
    bots.provision(root)
    assert 'bot_chats' not in snapshot(root, today=True)
    script = (bots.PACKS.parent / 'reader_ui/scripts/rail_and_settings.js').read_text()
    assert 'https://chat.openonion.ai/' in script
    assert 'botComposer' not in script


def test_bot_session_question_answer(root):
    from connectonion.rem import task_questions
    task_id = task_records.create(root, 'Plan lunch')['id']
    task_records.ask(root, task_id, 'bots/code', 'When?', from_='bot-code')
    calls = []
    card, = task_questions.pending(root)
    task_questions.answer(root, task_id, card['revision'], 'Noon',
                          bot_turn=lambda *args: calls.append(args))
    assert calls == [('bot-code', 'Noon')]
    assert not task_questions.pending(root)


def test_retry_stopped_todo_answer_returns_to_same_session(root):
    from connectonion.rem import task_questions, tasks
    bots.provision(root, ['code'])
    task_id = task_records.create(root, 'Plan lunch')['id']
    task_records.ask(root, task_id, 'bots/code', 'When?', from_='bot-code')
    card, = task_questions.pending(root)
    task_questions.answer(root, task_id, card['revision'], 'Noon', bot_turn=lambda *_: False)
    receipt = tasks.receipt_for(root, f"answer:{task_id}#{card['q']}")
    tasks.stop(root, receipt['id'])
    calls = []
    retried = tasks.retry(root, receipt['id'], bot_turn=lambda *args: calls.append(args))
    assert retried['result'] == 'handed' and calls == [('bot-code', 'Noon')]


def test_bot_turn_requires_admin_and_steers_running_owner(root):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from connectonion.network.host.ws_router.agent_io import bot_turn
    from connectonion.network.host.session.storage import SessionStorage
    storage = SessionStorage(root.parent / 'sessions.jsonl')
    bots.provision(root, storage=storage, owner='fern')
    routes = {'trust_agent': SimpleNamespace(is_admin=lambda who: who == 'fern'), 'rem_root': root}
    running = SimpleNamespace(status='running', io=Mock(), owner='fern')
    registry = Mock(get=lambda sid: running)
    with pytest.raises(RemError):
        bot_turn(routes, storage, registry, 'bot-code', 'hello', requester='outsider')
    assert bot_turn(routes, storage, registry, 'bot-code', 'hello', requester='fern')
    with pytest.raises(RemError):
        bot_turn({}, storage, registry, 'bot-code', 'local but no admin', local=True)
    frame = running.io.push_runtime_input.call_args.args[0]
    assert (frame['type'], frame['prompt']) == ('RUNTIME_INPUT', 'hello')
    running.io.push_runtime_input.return_value = False
    assert not bot_turn(routes, storage, registry, 'bot-code', 'again', requester='fern')


def test_todo_answer_runs_idle_host_turn_with_owner_and_session_history(root, monkeypatch):
    import json
    from types import SimpleNamespace
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.network.host.session.active import ActiveSessionRegistry
    from connectonion.network.host.session.mode import HostPermissionPolicy
    from connectonion.network.host.session.storage import SessionStorage
    from connectonion.network.host.session.turn import input_handler
    from connectonion.network.host.ws_router.agent_io import bot_turn
    from connectonion.plugins import coding_agents
    from connectonion.rem import task_questions
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.provision(root, owner='fern', storage=storage)
    registry = ActiveSessionRegistry()
    factory = host_agent_factory(root.parent, root.parent, model='codex')
    monkeypatch.setattr(coding_agents, '_run_codex', lambda **kw: json.dumps(
        {'session_id': 'native-1', 'last_message': 'Booked'}))

    def ws_input(store, prompt, io, session, images, files, *, requester_address):
        return input_handler(factory, store, prompt, 60, session, io, requester={'address': requester_address,
                             'level': 'admin'}, is_admin=True, mode_policy=HostPermissionPolicy())

    routes = {'trust_agent': SimpleNamespace(is_admin=lambda who: who == 'fern'), 'ws_input': ws_input}
    task = task_records.create(root, 'Book a table')['id']
    task_records.ask(root, task, 'bots/code', 'When?', from_='bot-code')
    question, = task_questions.pending(root)
    task_questions.answer(root, task, question['revision'], 'Noon',
                          bot_turn=lambda sid, prompt: bot_turn(routes, storage, registry, sid, prompt, local=True))
    registry.get('bot-code').thread.join(10)
    record = storage.get('bot-code')
    assert record.result == 'Booked' and record.expires is None
    assert {'role': 'user', 'content': 'Noon'} in record.session['messages']
    assert record.session['requester']['address'] == 'fern'
    assert not task_questions.pending(root) and not list(root.rglob('messages.jsonl'))


@pytest.mark.asyncio
async def test_owner_input_in_oo_chat_answers_before_the_native_turn(root, monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.network.host.session import ActiveSessionRegistry, SessionStorage
    from connectonion.network.host.session.mode import HostPermissionPolicy
    from connectonion.network.host.session.turn import input_handler
    from connectonion.network.host.ws_router import session as ws
    from connectonion.plugins import coding_agents
    from connectonion.rem import task_questions

    storage = SessionStorage(root.parent / "session_results.jsonl")
    bots.provision(root, storage=storage, owner="fern")
    task = task_records.create(root, "Find a slot")["id"]
    task_records.ask(root, task, "bots/correspondence", "Which day?", from_="bot-correspondence")
    factory = host_agent_factory(root.parent, root.parent, model="claude-code")
    frames = asyncio.Queue()
    await frames.put({"type": "CONNECT"})
    await frames.put({"type": "INPUT", "prompt": "Thursday"})

    async def connect(data, send_msg, conn, *args, **kwargs):
        conn.update(authenticated=True, agent_address="fern", session_id="bot-correspondence", session={})

    def native(**kwargs):
        assert not task_questions.pending(root)
        assert kwargs["prompt"].endswith("Thursday")
        return json.dumps({"session_id": "fern-thread", "last_message": "Thursday it is"})

    async def send(frame):
        if frame["type"] in ("OUTPUT", "ERROR"):
            await frames.put(None)

    def run(store, prompt, io, session, images, files, *, requester_address):
        return input_handler(factory, store, prompt, 60, session, io, is_admin=True, mode_policy=HostPermissionPolicy(),
                             requester={"level": "admin", "address": requester_address})

    monkeypatch.setattr(ws, "handle_connect", connect)
    monkeypatch.setattr(coding_agents, "_run_codex", native)
    routes = {"ws_input": run, "bot_turn": True, "rem_root": root,
              "trust_agent": SimpleNamespace(is_admin=lambda who: who == "fern", get_level=lambda who: "admin")}
    await asyncio.wait_for(ws.run_ws_session(send, frames.get, route_handlers=routes, storage=storage,
                           registry=ActiveSessionRegistry(), trust=None, enable_ping=False), timeout=10)
    assert storage.get("bot-correspondence").result == "Thursday it is"
    assert dict(task_records.read(root, task)["history"][-1]["keys"])["value"] == "Thursday"
