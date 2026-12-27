"""Bots (#3707, #3601, #3636): role packs, the cards made from them, and where each Bot's work stands."""

import pytest

from connectonion.rem import bots, task_records
from connectonion.rem.work import display as display_reply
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


def edit(root, slug, **fields):
    return bots.update_bot(root, slug, lambda bot: {**bot, **fields})


def test_provision_creates_the_defaults_once_and_never_rewrites_a_bot(root):
    """#3726 D9: one Bot, one file — its identity, runtime, job, memory and its one conversation."""
    first = bots.provision(root)
    assert first == {"created": [f"bots/{bots.slug(role)}" for role in DEFAULTS], "kept": []}
    edit(root, "correspondence", name="我的邮件助手")
    again = bots.provision(root)
    assert again["created"] == [] and len(again["kept"]) == 5
    assert bots.read_bot(root, "correspondence")["name"] == "我的邮件助手"


def test_an_optional_pack_comes_only_when_asked_and_an_unknown_one_is_refused(root):
    assert bots.provision(root, ["creator_ops"], defaults=False) == {"created": ["bots/creator-ops"], "kept": []}
    with pytest.raises(RemError, match="No role pack 'designer'"):
        bots.provision(root, ["designer"])


def test_a_bot_is_one_file_with_its_memory_and_its_one_session(root):
    bots.provision(root, ["correspondence"], defaults=False)
    bot = bots.read_bot(root, "correspondence")
    assert (bot["id"], bot["name"], bot["title"], bot["role"], bot["status"]) == (
        "bot-correspondence", "往来管家", "Executive Assistant", "correspondence", "active")
    assert bot["runtime"] == {"harness": "codex", "provider": "", "model": ""} and bot["memory"] == []
    assert bot["automations"] == [{"name": "Draft replies to what waits on you", "when": "Each night", "on": False}]
    assert bot["session"] == {"session_id": "bot-correspondence", "messages": [], "trace": []}
    assert "## First useful result" in bot["instructions"] and not list((root / "bots").glob("*.md"))


def test_an_older_card_and_its_session_become_the_bots_file_once(root, tmp_path):
    """An a17/a18 card (bots/<slug>.md) with notes, and the session the Host kept for it, move into the file."""
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.storage import Session
    card = ("---\nrole: correspondence\npack: 1\nstatus: active\nicon: mail\nharness: claude\nmodel: opus\n---\n"
            "# 往来管家 · Executive Assistant\n\nDrafts replies.\n\n## Notes\n\n- Write to Mara in English\n")
    (root / "bots").mkdir()
    (root / "bots/correspondence.md").write_text(card)
    storage = SessionStorage(tmp_path / "sessions.jsonl")
    storage.save(Session(session_id="bot-correspondence", status="done", prompt="",
                         session={"messages": [{"role": "user", "content": "你好"}], "trace": []}))
    storage.bot_root = root
    bots.provision(root, defaults=False, storage=storage)
    bot = bots.read_bot(root, "correspondence")
    assert bot["runtime"] == {"harness": "claude", "provider": "", "model": "opus"} and bot["instructions"] == "Drafts replies."
    assert [m["text"] for m in bot["memory"]] == ["Write to Mara in English"]
    assert bot["session"]["messages"] == [{"role": "user", "content": "你好"}]
    assert (root / "bots/correspondence.md.migrated").is_file() and not (root / "bots/correspondence.md").exists()
    assert storage.get("bot-correspondence").session["messages"] == [{"role": "user", "content": "你好"}]
    assert bots.provision(root, defaults=False, storage=storage) == {"created": [], "kept": []}


def test_the_host_keeps_a_bots_session_in_its_file_and_out_of_the_log(root, tmp_path):
    """D9: no second copy. The Host's storage reads and writes `bot-<slug>` in the Bot's file; O Chat's list of
    sessions (the log) never shows a Bot."""
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.storage import Session
    bots.provision(root, ["code"], defaults=False)
    storage = SessionStorage(tmp_path / "sessions.jsonl")
    storage.bot_root = root
    storage.save(Session(session_id="bot-code", status="done", prompt="hi",
                         session={"messages": [{"role": "user", "content": "hi"}], "trace": []}))
    storage.atomic_update("bot-code", lambda record: record.model_copy(update={"status": "running"}))
    assert bots.read_bot(root, "code")["session"]["messages"] == [{"role": "user", "content": "hi"}]
    assert bots.read_bot(root, "code")["host"]["status"] == "running"
    assert storage.get("bot-code").status == "running" and storage.get("bot-code").metadata["title"] == "代码高手"
    assert not (tmp_path / "sessions.jsonl").exists() or "bot-code" not in (tmp_path / "sessions.jsonl").read_text()
    assert [s.session_id for s in storage.list()] == []


def test_memory_is_remembered_and_forgotten_and_the_bot_reads_it(root):
    bots.provision(root, ["research"], defaults=False)
    bots.remember(root, "research", "Cite the primary source", "rule")
    bots.remember(root, "research", "The owner reads Chinese", "preference")
    fields, body, revision = bots.session_card(root, "bot-research")
    assert "- Cite the primary source" in body and "co rem bots remember research" in body
    assert [m["text"] for m in bots.forget(root, "research", 1)] == ["The owner reads Chinese"]
    assert bots.session_card(root, "bot-research")[2] != revision
    with pytest.raises(RemError):
        bots.forget(root, "research", 5)


def test_the_night_creates_the_defaults_once_and_a_deleted_bot_stays_deleted(root):
    assert len(bots.first_pass(root)["created"]) == 5
    bots.bot_file(root, "code").unlink()
    assert bots.first_pass(root) is None
    assert not bots.bot_file(root, "code").exists()


def test_the_night_leaves_a_notebook_that_already_has_a_bot_alone(root):
    bots.provision(root, ["research"], defaults=False)
    assert bots.first_pass(root) is None
    assert [row["record"] for row in bots.listing(root)] == ["bots/research"]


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
    states = {row["title"]: row["state"] for row in bots.bot_work(root)["bots/code"]}
    assert states == {"Asks": "needs_you", "Works": "in_progress", "Waits": "planned", "Finished": "done"}


def test_the_reader_lists_each_bot_from_its_file(root):
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    bots.remember(root, "code", "Run the tests first")
    row = next(r for r in snapshot(root, local=True)["records"] if r["path"] == "bots/code")
    assert row["category"] == "bots" and row["title"] == "代码高手 · The Maintainer" and "## First useful result" in row["text"]
    assert row["bot"]["role"] == "code" and row["bot"]["harness"] == "codex"
    assert [m["text"] for m in row["bot"]["memory"]] == ["Run the tests first"]


def test_the_command_lists_packs_creates_the_defaults_and_keeps_memory(root):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    run = lambda *args: CliRunner().invoke(app, ["rem", "--root", str(root), "bots", *args])  # noqa: E731
    empty = run()
    assert empty.exit_code == 0 and "No Bots yet" in empty.output and "co rem bots provision" in empty.output
    assert "creator_ops  自媒体主编 · Managing Editor  optional" in run("packs").output
    made = run("provision")
    assert made.exit_code == 0 and "Created: bots/context-manager" in made.output and "bots list" in made.output
    assert "Created: none" in run("provision").output
    listed = run("list").output.splitlines()
    assert listed[0].startswith("bots/context-manager  工作总管") and len([line for line in listed if line.startswith("bots/")]) == 5
    assert run("provision", "--role", "nobody").exit_code != 0
    assert "1. (rule) Reply in English" in run("remember", "correspondence", "Reply in English").output
    assert "Nothing remembered yet." in run("forget", "correspondence", "1").output


def test_handoff_roles_and_runtime_follow_active_bots(root):
    assert bots.recommend({"kind": "reply"}, []) is None
    bots.provision(root)
    cards = bots.active(root)
    for row, slug in [({"kind": "reply"}, "correspondence"), ({"repo": "fern"}, "code"),
                      ({"tags": ["research"]}, "research"), ({"text": "design decision"}, "product"),
                      ({}, "context-manager")]:
        assert bots.recommend(row, cards) == "bots/" + slug
    edit(root, "code", runtime={"harness": "claude", "provider": "", "model": ""})
    assert bots.runtime(root, "bots/code") == "claude"
    edit(root, "code", runtime={"harness": "codex", "provider": "", "model": ""})
    assert bots.runtime(root, "bots/code") == "codex"
    bots.configure(root, "bots/code", "antigravity", "", "")
    assert bots.runtime(root, "bots/code") == "antigravity"
    with pytest.raises(RemError, match="Google account"):
        bots.configure(root, "bots/code", "antigravity", "bedrock", "")
    script = (bots.PACKS.parent / "reader_ui/scripts/rail_and_settings.js").read_text()
    assert 'value: "antigravity"' in script
    edit(root, "code", runtime={"harness": "codex", "provider": "", "model": ""})
    edit(root, "code", status="paused")
    assert bots.recommend({"repo": "fern"}, bots.active(root)) == "bots/context-manager"
    with pytest.raises(RemError, match="active Bot"):
        bots.runtime(root, "bots/code")
    bots.bot_file(root, "context-manager").unlink()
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
    storage.bot_root = root      # the Host that serves REM keeps a Bot's session in its file (#3726 D9)
    bots.provision(root, ["code"], defaults=False, storage=storage, owner="fern")
    session = storage.get("bot-code")
    session.session["messages"] = [{"role": "assistant", "content": "Visible\nSecret [private]"}]
    session.status = "running"
    storage.save(session)
    shell = snapshot(root, local=True, today=True, public_only=public)
    card = next(r for r in shell["records"] if r["path"] == "bots/code")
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


def test_the_bot_chat_is_inside_rem_and_reads_the_session(root):
    """#3726 D8 (owner, 2026-12-12): «那个 BOT 不应该在 REM 里面吗？你为什么又打开了一个新的界面？» The Bot page talks to its
    own session through the Host (`/rem/bots` session/say); it never sends the owner to OO Chat."""
    from connectonion.rem.reader import snapshot
    bots.provision(root)
    assert 'bot_chats' not in snapshot(root, today=True)
    script = (bots.PACKS.parent / 'reader_ui/scripts/rail_and_settings.js').read_text()
    assert 'https://chat.openonion.ai/' not in script
    assert 'action: "session"' in script and 'action: "say"' in script


def test_bot_session_question_answer(root):
    from connectonion.rem import task_questions
    task_id = task_records.create(root, 'Plan lunch')['id']
    task_records.ask(root, task_id, 'bots/code', 'When?', from_='bot-code')
    calls = []
    card, = task_questions.pending(root)
    task_questions.answer(root, task_id, card['revision'], 'Noon',
                          bot_turn=lambda *args: calls.append(args))
    assert [(sid, display_reply(text)) for sid, text in calls] == [('bot-code', 'Noon')]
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
    assert retried['result'] == 'handed' and [(sid, display_reply(text)) for sid, text in calls] == [('bot-code', 'Noon')]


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
    reply, = [m['content'] for m in record.session['messages'] if m['role'] == 'user']
    assert task + '#q1' in reply and 'Book a table' in reply and display_reply(reply) == 'Noon'
    assert record.session['requester']['address'] == 'fern'
    assert not task_questions.pending(root) and not list(root.rglob('messages.jsonl'))


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", [True, False])
async def test_owner_input_in_oo_chat_records_answer_despite_busy_lock(root, monkeypatch, busy):
    from contextlib import nullcontext
    from connectonion.rem.files import maintenance_lock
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
    monkeypatch.setattr(task_questions, 'WRITE_WAIT_SECONDS', 0)
    with maintenance_lock(root) if busy else nullcontext():
        await asyncio.wait_for(ws.run_ws_session(send, frames.get, route_handlers=routes, storage=storage,
                               registry=ActiveSessionRegistry(), trust=None, enable_ping=False), timeout=10)
        if busy:
            assert task_questions.pending(root)
    if busy:
        from connectonion.network.host.rem_http import approval_tick
        await approval_tick(root, None, storage, 60, routes=routes)(task_records._at())
    assert storage.get("bot-correspondence").result == "Thursday it is"
    assert dict(task_records.read(root, task)["history"][-1]["keys"])["value"] == "Thursday"


def test_unrelated_host_input_keeps_shared_reader_cache(root):
    from connectonion.network.host.session.storage import Session, SessionStorage
    from connectonion.rem import reader
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.provision(root, storage=storage, owner='fern')
    reader.refresh(root, ('remote', 'shared'))
    storage.save(Session(session_id='elsewhere', prompt='hello', status='done'))
    for name in (reader.REMOTE_PAGE, reader.SHARED_PAGE):
        assert reader.cached_page(root, name)[0]
    rec = storage.get('bot-code')
    rec.session['messages'].append({'role': 'assistant', 'content': 'New preview'})
    storage.save(rec)
    assert reader.cached_page(root, reader.SHARED_PAGE)[0] is None


def test_provision_migrates_legacy_bot_chat_once(root):
    import json
    from connectonion.network.host.session.storage import SessionStorage
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    path = root / '.state/bots/code/messages.jsonl'
    path.parent.mkdir(parents=True)
    rows = [{'kind': 'message', 'text': 'When?'}, {'role': 'bot', 'text': 'Tomorrow.'}]
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    for _ in range(2):
        bots.provision(root, ['code'], defaults=False, storage=storage, owner='fern')
    assert storage.get('bot-code').session['messages'] == [
        {'role': 'user', 'content': 'When?'}, {'role': 'assistant', 'content': 'Tomorrow.'}]
    assert not path.exists() and path.with_suffix('.migrated').is_file()


def test_codex_rejects_unknown_provider(root):
    bots.provision(root)
    with pytest.raises(RemError, match='provider'):
        bots.configure(root, 'bots/code', 'codex', 'imaginary', '')


@pytest.mark.asyncio
async def test_bot_retry_failure_keeps_clock_and_release(root, monkeypatch):
    from connectonion.network.host import rem_http
    from connectonion.rem import approvals, tasks
    calls = []
    def retry(*args):
        calls.append('bots')
        raise RemError('busy')
    async def extra(at):
        calls.append('extra')
    monkeypatch.setattr(approvals, 'expire_asks', lambda *a: calls.append('expire'))
    monkeypatch.setattr(approvals, 'release', lambda *a, **kw: calls.append('release'))
    monkeypatch.setattr(tasks, 'retry_bot_queue', retry)
    await rem_http.approval_tick(root, None, None, None, extra, routes={'bot_turn': True})(0)
    assert calls == ['expire', 'release', 'bots', 'extra']


def test_headless_runtime_approval_is_a_request_bound_todo(root):
    import threading
    from types import SimpleNamespace
    from connectonion.network.host.session import ActiveSessionRegistry, SessionStorage
    from connectonion.network.host.ws_router.agent_io import bot_turn
    from connectonion.rem import task_questions

    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.provision(root, storage=storage, owner='fern')
    registry = ActiveSessionRegistry()
    requested = threading.Event()
    replies = []

    def turn(store, prompt, io, *args, **kwargs):
        io.send({'type': 'approval_needed', 'id': 'only-this-request', 'tool': 'calendar',
                 'arguments': {'action': 'book table'}})
        requested.set()
        replies.append(io.receive())

    routes = {'rem_root': root, 'trust_agent': SimpleNamespace(is_admin=lambda a: a == 'fern'), 'ws_input': turn}
    bot_turn(routes, storage, registry, 'bot-code', 'Book lunch', local=True)
    live = registry.get('bot-code')
    try:
        assert requested.wait(3)
        card, = task_questions.pending(root)
        assert 'calendar' in card['question'] and 'book table' in card['question']
        assert not bot_turn(routes, storage, registry, 'bot-code', 'Unrelated handoff', local=True)
        task_questions.answer(root, card['task'], card['revision'], 'Approve once',
                              approval_io=lambda sid: registry.get(sid).io)
        live.thread.join(2)
        assert replies == [{'approved': True, 'scope': 'once'}]
        assert live.status == 'connected' and not task_questions.pending(root)
    finally:
        live.io.request_interrupt()
        live.thread.join(3)


def test_runtime_decision_reopens_steering_and_orphans_expire(root):
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO, bot_turn
    from connectonion.network.host.session import SessionStorage
    from connectonion.rem import task_questions
    sid = 'bot-code'
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.provision(root, storage=storage, owner='fern')
    io = BotApprovalIO(root, sid)
    io.open_runtime_inputs()
    registry = SimpleNamespace(get=lambda sid: SimpleNamespace(status='running', io=io, owner='fern'))
    routes = {'rem_root': root, 'trust_agent': SimpleNamespace(is_admin=lambda a: a == 'fern')}
    io.send({'type': 'approval_needed', 'id': 'first', 'tool': 'calendar'})
    assert not bot_turn(routes, storage, registry, sid, 'queued work', local=True)
    assert io.answer_request({'type': 'APPROVAL_RESPONSE', 'request_id': 'first', 'approved': False}) is None
    assert bot_turn(routes, storage, registry, sid, 'queued work', local=True)
    assert not task_questions.pending(root)
    io.send({'type': 'approval_needed', 'id': 'second', 'tool': 'calendar'})
    card, = task_questions.pending(root)
    replacement = BotApprovalIO(root, sid)
    replacement_turn = SimpleNamespace(status='running', io=replacement, owner='fern')
    task_questions.expire_runtime_asks(root, SimpleNamespace(get=lambda sid: replacement_turn))
    assert not task_questions.pending(root)
    assert task_records.read(root, card['task'])['status'] == 'ignored'


def test_migration_never_copies_owner_history_to_another_requester(root):
    from connectonion.network.host.session import SessionStorage
    storage = SessionStorage(root.parent / 'session_results.jsonl')
    bots.seed(storage, 'bot-code', 'another-owner')
    path = root / '.state/bots/code/messages.jsonl'
    path.parent.mkdir(parents=True)
    path.write_text('{"kind":"message","text":"private"}\n')
    with pytest.raises(RemError, match='owner'):
        bots.provision(root, ['code'], defaults=False, storage=storage, owner='fern')
    assert path.is_file() and not storage.get('bot-code').session['messages']


def test_real_a17_reply_follows_its_owner_across_offsets(root):
    import json
    from connectonion.network.host.session import SessionStorage
    from connectonion.rem import tasks
    from connectonion.rem.files import write_json
    store = SessionStorage(root.parent / 'session_results.jsonl')
    run = tasks.reserve(root, {'key': 'message:one', 'keys': ['message:one'], 'text': 'First?', 'title': 'First?'}, bot='bots/code')
    folder = tasks.directory(root, run['id'])
    (folder / 'result.md').write_text('Yes.')
    write_json(folder / 'receipt.json', {**run, 'finished_at': '2026-12-01T00:04:00Z', 'result': 'completed'})
    log = root / '.state/bots/code/messages.jsonl'
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({'kind': 'message', 'receipt': run['id'], 'text': 'First?',
                               'at': '2026-12-01T11:02:00+11:00'}) + '\n{"unfinished":')
    bots.provision(root, ['code'], storage=store, owner='fern')
    assert [m['content'] for m in store.get('bot-code').session['messages']] == ['First?', 'Yes.']


def test_a_bot_turn_inside_a_tool_reads_runtime_input_through_the_revocable_view():
    """2026-12-12, the owner's first message to a Bot: Codex failed with "'InterruptibleIO' object has no attribute
    'pop_runtime_inputs'" — the tool's view of the IO did not pass the owner's mid-turn messages through."""
    from connectonion.core.interrupt import InterruptibleIO

    class Transport:
        def __init__(self):
            self.queued = [{"id": "m1", "prompt": "也看一下周三"}]

        def pop_runtime_inputs(self):
            taken, self.queued = self.queued, []
            return taken

    view = InterruptibleIO(Transport())
    assert view.pop_runtime_inputs() == [{"id": "m1", "prompt": "也看一下周三"}]
    assert view.pop_runtime_inputs() == []
    view.cancel()
    assert view.pop_runtime_inputs() == []
    assert InterruptibleIO(object()).pop_runtime_inputs() == []


def test_a_bot_chat_is_not_titled_as_a_c_program():
    """Every chat with 往来管家 showed a Codex card "Build and verify the requested C program": its card names domains."""
    from connectonion.core.provider_events import provider_task_title

    assert provider_task_title("你好，你是谁？ Reply from aaron@example.com about the pilot") != \
        "Build and verify the requested C program"
    assert provider_task_title("compile hello.c and run it") == "Build and verify the requested C program"
    assert provider_task_title("write a C program that prints primes") == "Build and verify the requested C program"


def test_chat_answer_and_done_share_the_handoff_history(root, monkeypatch):
    from connectonion.rem import tasks, task_questions, threads
    bots.provision(root)
    Notebook(root).write("people/fern.md", "# Fern\n")
    key = "people/fern.md\nResearch the options"
    work = dict(key=key, keys=[key], record="people/fern.md", title="Fern", text="Research the options")
    monkeypatch.setattr(tasks, "unfinished", lambda *args: work)
    turns = []
    send = lambda *args: turns.append(args)
    run = tasks.dispatch(root, key, bot="bots/research", bot_turn=send)
    task = run["decision_task"]
    task_records.ask(root, task, "bots/research", "Where?", options=["PC", "Cloud"], from_="bot-research")
    card, = task_questions.pending(root)
    assert task_questions.say(root, "bot-research", "Other topic", send)["sent"]
    assert task_questions.say(root, "bot-research", "PC", send)["sent"]
    assert task_questions.pending(root) == [card]
    with pytest.raises(RemError):
        task_questions.say(root, "bot-code", "PC", send, task, card["revision"])
    task_questions.say(root, "bot-research", "PC", send, task, card["revision"])
    with pytest.raises(RemError):
        task_questions.say(root, "bot-research", "PC", send, task, card["revision"])
    assert turns[1:3] == [("bot-research", "Other topic"), ("bot-research", "PC")]
    assert len(turns) == 4 and turns[-1][0] == "bot-research"
    assert task + "#q1" in turns[-1][1] and display_reply(turns[-1][1]) == "PC"
    assert not task_questions.pending(root)
    monkeypatch.setattr(threads, "_matching_keys", lambda root, key: [key])
    threads.set_state(root, key, "done")
    assert bots.bot_work(root)["bots/research"][0]["state"] == "done"
    threads.set_state(root, key, "open")
    assert [e["verb"] for e in task_records.read(root, task)["history"]] == [
        "create", "hand", "ask", "answer", "done", "reopen"]


def test_bot_refuses_unavailable_device(root):
    from connectonion.rem.policy_own import this_device
    bots.provision(root)
    bots.configure(root, "bots/code", "codex", "", "", this_device())
    with pytest.raises(RemError, match="Host"):
        bots.configure(root, "bots/code", "codex", "", "", "devices/unknown")
    assert bots.read_bot(root, "code")["runtime"]["device"] == this_device()


def test_handoff_queues_during_maintenance_then_delivers_once(root, monkeypatch):
    from connectonion.rem import tasks
    from connectonion.rem.files import maintenance_lock
    bots.provision(root)
    key = "people/fern.md\nVerify dates"
    work = dict(key=key, keys=[key], record="people/fern.md", title="Fern", text="Verify dates")
    monkeypatch.setattr(tasks, "unfinished", lambda *args: work)
    turns = []
    send = lambda *args: turns.append(args)
    with maintenance_lock(root):
        for _ in range(2):
            result = tasks.dispatch(root, key, bot="bots/research", bot_turn=send)
            assert result["result"] == "queued" and "decision_task" not in result
    assert not turns
    tasks.retry_bot_queue(root, send)
    tasks.retry_bot_queue(root, send)
    assert len(turns) == 1 and turns[0][1].startswith("Task t-")


@pytest.mark.asyncio
@pytest.mark.parametrize("dynamic, overlap", [(True, False), (False, False), (True, True), (False, True)])
async def test_internal_consultation_returns_to_manager_without_answering_owner_question(
        root, monkeypatch, dynamic, overlap):
    import asyncio
    import re
    from pathlib import Path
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
    factory.rem_root = root
    prompts = []

    def provider(**kw):
        prompt = kw['prompt']
        prompts.append(prompt)
        if len(prompts) == 1 and dynamic:
            assert 'rem_consult' in prompt
            result = kw['agent']._rem_mail.send(to='code', text='Check the patch')
            assert result['answer'] == 'Patch reviewed'
            answer = 'Review complete'
        elif len(prompts) == 1:
            folder = Path(json.loads(re.search(r'REM output folder: (.+)', prompt)[1]))
            (folder / '.rem-consult.json').write_text(json.dumps({'to': 'code', 'text': 'Check the patch'}))
            answer = 'Consulting'
        elif len(prompts) == 2:
            assert kw['agent']._rem_mail is None
            assert kw['sandbox'] == 'read-only' and kw['approval'] == 'deny'
            answer = 'Patch reviewed'
        else:
            answer = 'Review complete'
        return json.dumps({'session_id': 'native-1', 'last_message': answer})

    monkeypatch.setattr(coding_agents, '_run_codex', provider)

    def ws_input(store, prompt, io, session, images, files, *, requester_address):
        if session['session_id'] == 'bot-code':
            progress = registry.get('bot-context-manager').io.bot_progress()
            assert progress['phase'] == 'consulting' and progress['target'] == 'code'
        return input_handler(factory, store, prompt, 60, session, io, requester={'address': requester_address,
                             'level': 'admin'}, is_admin=True, mode_policy=HostPermissionPolicy())

    routes = {'trust_agent': SimpleNamespace(is_admin=lambda who: who == 'fern'), 'ws_input': ws_input}
    routes['rem_root'] = root
    task = task_records.create(root, 'Review')['id']
    task_records.ask(root, task, 'bots/code', 'Approve?', from_='bot-code')
    before = task_questions.pending(root)
    assert before
    from functools import partial
    from connectonion.network.host.rem_http import local_bot_sender

    routes['bot_turn'] = partial(bot_turn, routes, storage, registry)
    if overlap:
        from connectonion.network.host.ws_router.agent_io import BotApprovalIO
        registry.register('bot-code', BotApprovalIO(root, 'bot-code'), None, owner='fern')
    client_id = 'd'*32 if dynamic else None
    response = await asyncio.to_thread(task_questions.say, root, 'bot-context-manager', 'Consult code',
                                       local_bot_sender(routes, client_message_id=client_id))
    assert response == {'sent': True}
    sender = registry.get('bot-context-manager')
    if overlap:
        for _ in range(200):
            if sender.io.consulting or not sender.thread.is_alive():
                break
            await asyncio.sleep(0.01)
        assert sender.io.consulting == ('consulting', 'code')
        from connectonion.network.host.ws_router.rem import _conversation
        routes.update(bot_storage=storage, bot_registry=registry)
        live = _conversation(routes, 'bots/context-manager', '', True)
        if client_id:
            assert live['messages'] == [
                {'role': 'user', 'text': 'Consult code', 'client_message_id': client_id}
            ]
            again = _conversation(routes, 'bots/context-manager', live['message_cursor'], True)
            assert again['messages'] == []
        registry.mark_session_connected('bot-code')
    await asyncio.to_thread(sender.thread.join, 10)
    assert not sender.thread.is_alive()
    assert len(prompts) == (2 if dynamic else 3)
    assert 'REM internal message from bot-context-manager' in prompts[1]
    assert '.rem-consult.json' not in prompts[1]
    if not dynamic:
        assert 'Patch reviewed' in prompts[2]
    assert storage.get('bot-context-manager').result == 'Review complete'
    assert storage.get('bot-code').result == 'Patch reviewed'
    assert task_questions.pending(root) == before
    receipt = await asyncio.to_thread(sender.io.mail.send, to='code', text='Check the patch')
    assert receipt['status'] == 'answered' and receipt['id'] in prompts[1]
    assert len(prompts) == (2 if dynamic else 3)
    from connectonion.network.host.ws_router.rem import _conversation
    routes.update(bot_storage=storage, bot_registry=registry)
    history = _conversation(routes, 'bots/context-manager', '', True)
    assert history['client_message_ids']
    assert 'code' in history['consult_targets']
    assert 'context-manager' not in history['consult_targets']
    routes['trust_agent'].is_admin = lambda _: False
    assert not _conversation(routes, 'bots/context-manager', '', True)['consult_targets']
    if overlap and client_id:
        delta = _conversation(routes, 'bots/context-manager', live['message_cursor'], True)
        assert delta['messages'] == history['messages'][1:]
        assert len(history['messages']) == 2
    assert history['messages'][-2].get('client_message_id') == client_id
    assert all('d'*32 not in prompt for prompt in prompts)
    outgoing = bots.session_view(storage.get('bot-context-manager'))['messages'][-1]
    assert outgoing['consultation'] == {'id': receipt['id'], 'to': 'code', 'status': 'answered'}
    incoming = bots.session_view(storage.get('bot-code'))['messages'][-2]
    assert incoming['from_bot'] == 'bot-context-manager' and incoming['message_id'] == receipt['id']
    assert incoming['role'] != 'user' and 'Check the patch' in incoming['text']


@pytest.mark.asyncio
@pytest.mark.parametrize('scenario', ['self', 'missing', 'foreign', 'busy', 'disabled', 'spoof'])
async def test_consultation_refuses_unsafe_delivery(root, scenario):
    import asyncio
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.bot_mail import BotMail
    from connectonion.network.host.session import SessionStorage

    store = SessionStorage(root.parent / 'consult.jsonl')
    bots.provision(root, owner='fern', storage=store)
    source = SimpleNamespace(status='running', io=SimpleNamespace(approval=None))
    active = {'bot-context-manager': source}
    routes = dict(rem_root=root, trust_agent=SimpleNamespace(is_admin=lambda address: True))
    mail = BotMail(asyncio.get_running_loop(), routes, store, active, 'bot-context-manager', 'fern')
    source.io.mail = mail
    if scenario == 'busy':
        active['bot-code'] = SimpleNamespace(status='running')
    if scenario == 'disabled':
        edit(root, 'code', status='disabled')
    if scenario == 'spoof':
        source.io.mail = None
    if scenario == 'foreign':
        store.atomic_update('bot-code', lambda record: record.model_copy(
            update={'session': {**record.session, 'owner': 'other'}}))
    from connectonion.network.host.ws_router.bot_mail import consult_targets
    advertised = consult_targets(dict(routes, bot_storage=store, bot_turn=True), 'bots/context-manager')
    assert 'context-manager' not in advertised
    if scenario in ('disabled', 'foreign'):
        assert 'code' not in advertised
    target = {'self': 'context-manager', 'missing': 'missing'}.get(scenario, 'code')
    result = await asyncio.to_thread(mail.send, to=target, text='Review')
    assert result['status'] == ('busy' if scenario == 'busy' else 'unavailable')
    assert (await asyncio.to_thread(mail.send, to='product', text='Retry'))['status'] == 'limit'


def test_only_a_control_file_can_request_consultation(tmp_path):
    from connectonion.rem.bot_files import consultation
    assert consultation(tmp_path, None) is None
    for body in ('{}', 'bad json', '{"from":"owner","to":"code","text":"yes"}'):
        (tmp_path / '.rem-consult.json').write_text(body)
        assert consultation(tmp_path, None) == {'status': 'invalid'}
        assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['free', 'stopped', 'replaced', 'disabled', 'sender_disabled', 'revoked', 'approval', 'expires'])
async def test_consultation_during_last_moment_of_previous_turn(root, monkeypatch, change):
    import asyncio
    from types import SimpleNamespace
    from connectonion.network.host.ws_router import agent_io, bot_mail
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.active import ActiveSessionRegistry

    store = SessionStorage(root.parent / 'wait.jsonl')
    bots.provision(root, owner='fern', storage=store)
    registry = ActiveSessionRegistry()
    source = agent_io.BotApprovalIO(root, 'bot-context-manager')
    target = agent_io.BotApprovalIO(root, 'bot-code')
    registry.register('bot-context-manager', source, None, owner='fern')
    registry.register('bot-code', target, None, owner='fern')
    trust = SimpleNamespace(is_admin=lambda address: address == 'fern')
    routes = dict(rem_root=root, trust_agent=trust)
    source.mail = bot_mail.BotMail(asyncio.get_running_loop(), routes, store, registry,
                                   'bot-context-manager', 'fern')
    launches = []

    def launch(*args, internal_reply, consultation):
        launches.append(consultation)
        internal_reply.set_result({'result': 'Ready'})

    monkeypatch.setattr(agent_io, 'launch_session_turn', launch)
    monkeypatch.setattr(bot_mail, 'BUSY_GRACE', 0.4)

    def send():
        return source.mail.send(to='code', text='Review')

    pair = asyncio.gather(asyncio.to_thread(send), asyncio.to_thread(send))
    for _ in range(100):
        if source.consulting or pair.done():
            break
        await asyncio.sleep(0.005)
    phase = source.consulting
    assert not launches
    if change == 'stopped':
        source.request_interrupt()
    if change == 'replaced':
        registry.mark_session_running('bot-context-manager', agent_io.BotApprovalIO(root, 'bot-context-manager'), None)
    if change == 'disabled':
        edit(root, 'code', status='disabled')
    if change == 'sender_disabled':
        edit(root, 'context-manager', status='disabled')
    if change == 'revoked':
        trust.is_admin = lambda address: False
    if change == 'approval':
        target.approval = 'pending'
    if change not in ('expires', 'approval'):
        registry.mark_session_connected('bot-code')
    first, second = await pair
    assert first == second
    if change == 'free':
        assert first['status'] == 'answered'
        assert len(launches) == 1 and launches[0]['id'] == first['id']
        assert phase == ('consulting', 'code')
        assert source.consulting == ('summarizing', 'code')
    else:
        assert first['status'] == ('busy' if change in ('expires', 'approval') else 'unavailable')
        assert not launches and source.consulting is None


@pytest.mark.parametrize('alias', ['代码高手', 'code'])
@pytest.mark.parametrize('status,zh,en', [
    ('answered', '32', '32'),
    ('busy', '未发出', 'not sent'),
    ('unavailable', '不可用', 'unavailable'),
    ('accepted', '已接收', 'accepted'),
    ('unknown', '无法确认', 'unconfirmed'),
    ('failed', '未能取得', 'could not retrieve'),
])
def test_explicit_consultation_skips_manager_inference(root, monkeypatch, alias, status, zh, en):
    from connectonion.cli.co_ai.native_host import NativeCodexHostAgent
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    from connectonion.network.host.ws_router.bot_mail import BotMail

    agent = NativeCodexHostAgent(root.parent, co_dir=root.parent / '.co')
    agent.bot_card = ('Card', 'rev', 'bot-context-manager', root)
    agent.io = BotApprovalIO(root, 'bot-context-manager')
    mail = BotMail(None, {}, None, None, 'bot-context-manager', 'fern')
    agent.io.mail = mail
    calls = []
    monkeypatch.setattr(mail, 'targets', lambda: {'code': '代码高手'})
    def send(**kw):
        calls.append(kw)
        return dict(id='abc', status=status, to='code', answer='32' if status == 'answered' else None)
    monkeypatch.setattr(mail, 'send', send)
    prompt = f'@{alias} 2**5?'
    agent.io.accepted_message = dict(text=prompt, client_message_id='d'*32)
    agent.current_session = {'messages': [{'role': 'user', 'content': prompt}], 'trace': []}
    monkeypatch.setattr(agent, 'execute_tool', lambda *args: pytest.fail('unexpected manager inference'))
    assert agent._direct_question('quote ' + prompt) is None
    assert agent._direct_question(prompt + ' extra') is None
    reply = agent._direct_question(prompt)
    assert (zh if alias == '代码高手' else en) in reply.lower()
    assert agent.current_session['messages'][-1]['content'] == reply
    assert calls == [dict(to='code', text='2**5?')]
    assert agent.current_session['messages'][-1]['rem_receipt'] == dict(id='abc', status=status, to='code')


def test_direct_mention_needs_one_unambiguous_recipient():
    from connectonion.network.host.ws_router.bot_mail import addressed_question
    targets = {'code': '代码高手', 'review': '代码高手', 'news': 'code'}
    assert addressed_question('@bots/code hi', targets) == ('code', 'hi')
    assert addressed_question('@bots/code hi', {'news': 'bots/code'}) is None
    for text in ['@代码高手 hi', '@code hi', '@removed hi', '@news', 'quote @news hi',
                 '@news hi @code there', '@news ' + 'a'*4001]:
        assert addressed_question(text, targets) is None


def test_consultation_preserves_stop_handle_and_priority(root):
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    io = BotApprovalIO(root, 'bot-context_manager')
    turn = io.bot_progress()['turn_id']
    io.consulting = ('consulting', 'code')
    progress = io.bot_progress()
    assert progress['turn_id'] == turn
    assert (progress['phase'], progress['target']) == ('consulting', 'code')
    io.approval = {'id': 'pending'}
    assert io.bot_progress()['phase'] == 'approval'
    assert 'target' not in io.bot_progress()
    io._interrupt_requested = True
    assert io.bot_progress()['phase'] == 'stopping'
    assert io.bot_progress()['turn_id'] == turn
    assert 'target' not in io.bot_progress()

@pytest.mark.parametrize("active", [True, False])
def test_direct_question_replay_after_shared_refusal(root, monkeypatch, active):
    from types import SimpleNamespace
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.ws_router import agent_io

    store = SessionStorage(root.parent / 'duplicate.jsonl')
    bots.provision(root, owner='fern', storage=store)
    sid = 'bot-context-manager'
    prompt = '@bots/code Check patch'
    mid = 'a' * 32
    io = agent_io.BotApprovalIO(root, sid)
    io.accepted_message = dict(role='user', text=prompt, client_message_id=mid)
    registry = {}
    calls = []
    monkeypatch.setattr(io, 'push_runtime_input', lambda packet: calls.append(packet))
    monkeypatch.setattr(agent_io, 'launch_session_turn', lambda *a, **kw: calls.append(kw))
    if active:
        registry[sid] = SimpleNamespace(status='running', owner='fern', io=io)
    else:
        row = store.get(sid)
        row.session['messages'] = [dict(role='user', content=prompt, rem_client_message_id=mid)]
        store.save(row)
        store = SessionStorage(store.path)

    routes = dict(trust_agent=SimpleNamespace(is_admin=lambda who: who == 'fern'))
    def send(text, tag):
        return agent_io.bot_turn(routes, store, registry, sid, text, local=True, client_message_id=tag)

    assert send(prompt, mid)
    assert not calls
    assert not send('@bots/code Different question', mid)
    assert not calls
    if active:
        assert not send(prompt, 'b' * 32)
        assert not calls
    else:
        assert send(prompt, 'b' * 32)
        assert len(calls) == 1


@pytest.mark.parametrize('status,followup,summary,expected', [
    ('answered', True, 'No reply arrived', 'Record task'),
    ('answered', True, '这次没有收到可见的答复，无法转述。', 'Record task'),
    ('answered', True, 'Use the shorter version.', 'Use the shorter version.'),
    ('unknown', True, 'No reply arrived', 'No reply arrived'),
    ('answered', False, 'No reply arrived', 'No reply arrived'),
])
def test_task_followup_returns_confirmed_specialist_answer(root, monkeypatch, status, followup, summary, expected):
    import json

    from connectonion.cli.co_ai.native_host import NativeCodexHostAgent
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    from connectonion.network.host.ws_router.bot_mail import BotMail

    agent = NativeCodexHostAgent(root.parent, co_dir=root.parent / '.co')
    agent.bot_card = ('Card', 'rev', 'bot-context-manager', root)
    agent.io = BotApprovalIO(root, 'bot-context-manager')
    agent.current_session = {'messages': [], 'trace': []}
    mail = BotMail(None, {}, None, None, 'bot-context-manager', 'fern')
    mail._receipt = dict(id=mail.id, status=status, to='product', answer='Record task')
    agent._task_followup = followup
    monkeypatch.setattr(agent, 'execute_tool', lambda *args: {
        'status': 'success', 'result': json.dumps({'last_message': summary})})
    reply = agent._finish_native('prompt', '', None, consult=(mail, 'question'))
    assert reply == expected
    message, = agent.current_session['messages']
    assert message['content'] == reply
    assert message['rem_receipt'] == {'id': mail.id, 'status': status, 'to': 'product'}
