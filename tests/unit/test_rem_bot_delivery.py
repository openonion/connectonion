"""Owner reads files produced by one successful native turn, without parsing reply paths."""
import asyncio
import base64
import json
from pathlib import Path

import pytest

from connectonion.cli.co_ai.native_host import host_agent_factory
from connectonion.network.host.rem_http import bot_conversation
from connectonion.network.host.session import SessionStorage
from connectonion.network.host.session.turn import input_handler
from connectonion.network.host.ws_router.rem import handle_rem_read
from connectonion.plugins import coding_agents
from connectonion.rem import bots


class Trust:
    def is_admin(self, address):
        return address == 'owner'


def read(routes, address='owner', **fields):
    sent = []

    async def send(frame):
        sent.append(frame)

    conn = dict(authenticated=True, signed_commands=True, agent_address=address)
    asyncio.run(handle_rem_read(dict(request_id='r', **fields), send, conn, routes))
    return sent[0]


@pytest.fixture
def run(tmp_path, monkeypatch):
    root = tmp_path / 'rem'
    root.mkdir()
    bots.provision(root)
    factory = host_agent_factory(tmp_path, tmp_path, model='codex')
    storage = SessionStorage(tmp_path / 'sessions.jsonl')
    storage.bot_root = root
    routes = dict(rem_root=root, bot_storage=storage, bot_registry={}, trust_agent=Trust())

    def invoke(write, failure=False, text='Ready', status='completed', unavailable=False):
        folders = []

        def provider(**kwargs):
            line = next((x for x in kwargs['prompt'].splitlines() if x.startswith('REM output folder: ')), None)
            if not line:
                return json.dumps(dict(last_message='Ready', exit_code=0))
            folder = Path(json.loads(line.split(': ', 1)[1]))
            folders.append(folder)
            write(folder)
            return json.dumps(dict(last_message=text, status=status, exit_code=int(failure)))

        monkeypatch.setattr(coding_agents, '_run_codex', provider)
        input_handler(factory, storage, 'Make a report', 3600, {'session_id': 'bot-code'},
                      requester={'address': 'owner', 'level': 'admin'}, is_admin=True)
        assert not folders if unavailable else len(folders) == 1 and not folders[0].exists()
        return routes

    return invoke


def test_bot_returns_private_files_only_on_open(run, tmp_path):
    def produce(folder):
        (folder / '数据.csv').write_bytes(b'a,b\n1,2')
        (folder / 'plot.png').write_bytes(b'\x89PNG\r\n\x1a\n')

    routes = run(produce)
    view = bot_conversation(routes, 'bots/code')
    message = view['messages'][-1]
    assert message['role'] == 'assistant' and message['text'] == 'Ready'
    assert len(message['files']) == 2
    assert str(tmp_path) not in json.dumps(view)
    item = next(f for f in message['files'] if f['name'] == '数据.csv')
    assert item.keys() == {'id', 'name', 'size', 'sha256'} and item['size'] == 7
    ask = dict(op='bot_file', bot='bots/code', id=item['id'])
    assert not read(routes, address='visitor', **ask)['ok']
    assert not read(routes, **{**ask, 'bot': 'bots/correspondence'})['ok']
    assert not read(routes, **{**ask, 'id': '../outside'})['ok']
    routes['bot_storage'] = SessionStorage(tmp_path / 'sessions.jsonl')
    routes['bot_storage'].bot_root = routes['rem_root']
    assert read(routes, **ask)['result'] == {**item, 'data': base64.b64encode(b'a,b\n1,2').decode()}
    history = dict(op='bot_session', bot='bots/code', message_page=True)
    first = read(routes, **history, message_cursor='')['result']
    assert first['messages'][-1] == message
    assert read(routes, **history, message_cursor=first['message_cursor'])['result']['messages'] == []
    stored = routes['rem_root'] / '.state' / 'bot-files' / item['id']
    stored.write_bytes(b'changed')
    assert not read(routes, **ask)['ok']


@pytest.mark.parametrize('kind', ['empty', 'hidden', 'link', 'hardlink', 'dir', 'too_many', 'too_large', 'duplicate'])
def test_incomplete_set_keeps_reply_without_partial_files(run, kind, monkeypatch):
    def write(folder):
        first = folder / 'one.txt'
        first.write_text('one')
        if kind == 'empty':
            (folder / 'empty').touch()
        elif kind == 'hidden':
            (folder / '.private').write_text('hidden')
        elif kind == 'link':
            (folder / 'second').symlink_to(first)
        elif kind == 'hardlink':
            (folder / 'second').hardlink_to(first)
        elif kind == 'dir':
            (folder / 'second').mkdir()
        elif kind == 'too_many':
            for number in range(5):
                (folder / str(number)).write_bytes(b'z')
        elif kind == 'too_large':
            (folder / 'second').write_bytes(b'z' * 2_999_998)
        elif kind == 'duplicate':
            # Simulate the two entries a case-sensitive provider can create on Linux.
            original = Path.iterdir
            monkeypatch.setattr(Path, 'iterdir', lambda path: iter([first, folder / 'ONE.txt'])
                                if path == folder else original(path))

    routes = run(write)
    message = bot_conversation(routes, 'bots/code')['messages'][-1]
    assert 'files' not in message
    assert message['text'].startswith('Ready') and 'could not attach' in message['text']
    assert not list((routes['rem_root'] / '.state' / 'bot-files').glob('*'))


def test_failed_turn_does_not_publish_files(run):
    with pytest.raises(RuntimeError):
        run(lambda folder: (folder / 'draft.txt').write_text('private'), failure=True)


def test_a_message_the_engine_failed_on_stays_in_the_chat(tmp_path, monkeypatch):
    root = tmp_path / 'rem'
    root.mkdir()
    bots.provision(root)
    factory = host_agent_factory(tmp_path, tmp_path, model='codex')
    storage = SessionStorage(tmp_path / 'sessions.jsonl')
    storage.bot_root = root
    routes = dict(rem_root=root, bot_storage=storage, bot_registry={}, trust_agent=Trust())
    prompts = []

    def say(text, exit_code=0):
        monkeypatch.setattr(coding_agents, '_run_codex', lambda **kwargs: prompts.append(kwargs['prompt'])
                            or json.dumps(dict(last_message='Ready', exit_code=exit_code)))
        input_handler(factory, storage, text, 3600, {'session_id': 'bot-code'},
                      requester={'address': 'owner', 'level': 'admin'}, is_admin=True)

    say('FIRST')
    with pytest.raises(RuntimeError):
        say('SECOND', exit_code=1)
    view = bot_conversation(routes, 'bots/code')
    assert view['failed'] and [m['text'] for m in view['messages']] == ['FIRST', 'Ready', 'SECOND']
    say('THIRD')
    assert [m['text'] for m in bot_conversation(routes, 'bots/code')['messages']] == [
        'FIRST', 'Ready', 'SECOND', 'THIRD', 'Ready']


def test_no_files_keeps_plain_reply(run):
    routes = run(lambda folder: None)
    view = bot_conversation(routes, 'bots/code')
    assert view['messages'][-1] == {'role': 'assistant', 'text': 'Ready'}


@pytest.mark.parametrize('text', ['', '  \n'])
def test_attachment_alone_is_a_reply(run, text):
    routes = run(lambda folder: (folder / 'only.csv').write_text('a,b'), text=text)
    reply = bot_conversation(routes, 'bots/code')['messages'][-1]
    assert reply['text'] == '📎 only.csv' and reply['files'][0]['name'] == 'only.csv'


@pytest.mark.parametrize('status', ['cancelled', 'failed', 'interrupted'])
def test_no_partial_files_after_cancellation(run, status):
    with pytest.raises(RuntimeError):
        run(lambda folder: (folder / 'partial').write_text('draft'), status=status)


@pytest.mark.parametrize('fault', ['create', 'cleanup'])
def test_temporary_directory_failure_does_not_repeat_or_lose_text(run, monkeypatch, fault):
    from connectonion.rem import bot_files

    original = bot_files.TemporaryDirectory
    calls = []

    class Faulty(original):
        def __init__(self, *args, **kwargs):
            calls.append(fault)
            if fault == 'create':
                raise OSError()
            super().__init__(*args, **kwargs)

        def cleanup(self):
            super().cleanup()
            raise OSError()

    monkeypatch.setattr(bot_files, 'TemporaryDirectory', Faulty)
    routes = run(lambda folder: None, unavailable=fault == 'create')
    assert calls == [fault]
    assert bot_conversation(routes, 'bots/code')['messages'][-1]['text'] == 'Ready'


def test_progress_is_live_private_and_independent_of_message_cursor(run):
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO

    routes = run(lambda folder: None)
    bot = "bots/code"
    io = BotApprovalIO(routes["rem_root"], "bot-code")
    active = SimpleNamespace(status="running", io=io)
    routes["bot_registry"]["bot-code"] = active
    initial = read(routes, op="bot_session", bot=bot, message_cursor="")["result"]
    assert initial["progress"]["phase"] == "connecting"
    assert not io.connecting_to_engine
    io.set_bot_phase("connecting")
    assert io.connecting_to_engine
    first = read(routes, op="bot_session", bot=bot, message_cursor="")["result"]
    assert first["progress"]["phase"] == "connecting"
    assert set(first["progress"]) == {"phase", "elapsed_seconds", "turn_id"}
    assert first["progress"]["elapsed_seconds"] >= 0
    io.set_bot_phase("tool")
    page = read(routes, op="bot_session", bot=bot, message_cursor=first["message_cursor"])["result"]
    assert page["messages"] == [] and page["progress"]["phase"] == "tool"
    io.set_bot_phase("sensitive name")
    io.approval = {"private":"secret"}
    assert bot_conversation(routes, bot)["progress"]["phase"] == "approval"
    io.approval = None
    assert bot_conversation(routes, bot)["progress"]["phase"] == "tool"
    assert "progress" not in bot_conversation(routes, "bots/research")
    assert "result" not in read(routes, address="other", op="bot_session", bot=bot)
    active.status = "done"
    assert "progress" not in bot_conversation(routes, bot)


def test_bot_progress_crosses_only_a_live_tool_lease(tmp_path):
    from connectonion.core.interrupt import InterruptibleIO
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    bot = BotApprovalIO(tmp_path, "bot-code")
    lease = InterruptibleIO(bot)
    lease.set_bot_phase("connecting")
    assert bot.bot_progress()["phase"] == "connecting"
    lease.cancel()
    lease.set_bot_phase("tool")
    assert bot.bot_progress()["phase"] == "connecting"


def test_stop_only_same_live_owner_turn(run):
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    from connectonion.network.host.ws_router.rem import handle_rem_answer

    routes = run(lambda folder: None)
    bot = "bots/code"
    io = BotApprovalIO(routes["rem_root"], "bot-code")
    active = SimpleNamespace(status="running", io=io)
    routes["bot_registry"]["bot-code"] = active
    turn = bot_conversation(routes, bot)["progress"]["turn_id"]

    def stop(address="owner", target=bot, sync=False, key=turn):
        replies = []

        async def send(frame):
            replies.append(frame)

        conn = dict(authenticated=True, signed_commands=True, agent_address=address, session_sync_only=sync)
        cmd = dict(request_id="stop", type="REM_BOT_STOP", bot=target, turn_id=key)
        asyncio.run(handle_rem_answer(cmd, send, conn, routes))
        return replies[0]

    assert not stop("other")["ok"]
    assert not stop(sync=True)["ok"]
    assert not stop(target="bots/research")["ok"]
    assert not stop(key="bad")["ok"]
    assert not io.take_interrupt()
    assert stop()["result"]["requested"]
    assert stop()["result"]["requested"]
    assert io.take_interrupt() and not io.take_interrupt()
    active.io = BotApprovalIO(routes["rem_root"], "bot-code")
    assert not stop()["ok"]
    assert not active.io.take_interrupt()
    active.status = "connected"
    assert not stop(key=active.io.turn_id)["ok"]
    assert not active.io.take_interrupt()


@pytest.mark.parametrize("consume", [False, True])
def test_consumed_bot_stop_is_distinct_from_failure(run, consume):
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO

    routes = run(lambda folder: None)
    io = BotApprovalIO(routes["rem_root"], "bot-code")
    io.request_interrupt()

    from types import SimpleNamespace

    def failing_input(*args, **kwargs):
        if consume:
            assert io.take_interrupt()
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError):
        input_handler(lambda: SimpleNamespace(input=failing_input), routes["bot_storage"], "Hi", 300,
                      {"session_id": "bot-code"}, connection=io,
                      requester={"address": "owner", "level": "admin"}, is_admin=True)
    view = bot_conversation(routes, "bots/code")
    assert view["failed"] and not view["running"]
    assert bool(view.get("interrupted")) == consume


def test_settings_inventory_owner_only(tmp_path, monkeypatch):
    from connectonion.rem import connections, reader_api
    routes = dict(rem_root=tmp_path, trust_agent=Trust())
    monkeypatch.setattr(reader_api, "read", lambda *a, **k: {"connections": None})
    monkeypatch.setattr(connections, "account_rows", lambda *a, **k: [
        dict(id="gmail", name="Gmail", state="Read failed", credential="oauth", command="PRIVATE", token="PRIVATE")])
    monkeypatch.setattr(connections, "local_rows", lambda *a: [])
    monkeypatch.setattr(connections, "other_services", lambda: [])
    monkeypatch.setattr(connections.service, "subscriptions", lambda root: {})
    args = dict(op="reader", version=1, resource="settings")
    assert not read(routes, "guest", **args)["ok"]
    result = read(routes, **args)["result"]
    assert result["connections"] == [dict(id="gmail", name="Gmail", state="Read failed", credential="oauth")]


def test_ordinary_bot_input_cannot_trigger_a_draft_save(run, monkeypatch):
    from connectonion.rem import mail_decisions
    monkeypatch.setattr(mail_decisions, '_revised_body', lambda text: pytest.fail('No draft authority'))
    routes = run(lambda folder: None, text='{"body":"Arbitrary reply"}')
    assert bot_conversation(routes, 'bots/code')['messages'][-1]['text'] == '{"body":"Arbitrary reply"}'


def test_bot_connection_failure_is_scoped_to_one_attempt(run):
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    routes = run(lambda folder: None)
    for phase in ("connecting", "working"):
        io = BotApprovalIO(routes["rem_root"], "bot-code")
        io.set_bot_phase(phase)

        def fail(*args, **kwargs):
            raise RuntimeError("PRIVATE")

        with pytest.raises(RuntimeError):
            input_handler(lambda: SimpleNamespace(input=fail), routes["bot_storage"], "Hi", 300,
                          {"session_id": "bot-code"}, connection=io,
                          requester={"address": "owner", "level": "admin"}, is_admin=True)
        view = bot_conversation(routes, "bots/code")
        assert view.get("connection_failed", False) is (phase == "connecting")
        assert "PRIVATE" not in str(view)

@pytest.mark.parametrize("codex", [True, False])
def test_bot_preparation_does_not_claim_connection_failure(run, codex):
    from types import SimpleNamespace
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO

    routes = run(lambda folder: None)
    io = BotApprovalIO(routes["rem_root"], "bot-code")
    seen = []

    def fail(*args, **kwargs):
        seen.append(io.bot_progress()["phase"])
        raise RuntimeError("invalid input")

    agent = SimpleNamespace(input=fail, ephemeral_codex=codex)
    with pytest.raises(RuntimeError, match="invalid input"):
        input_handler(lambda: agent, routes["bot_storage"], "Hi", 300,
                      {"session_id": "bot-code"}, connection=io,
                      requester={"address": "owner", "level": "admin"}, is_admin=True)
    assert seen == ["connecting" if codex else "working"]
    view = bot_conversation(routes, "bots/code")
    assert view["failed"] and not view.get("connection_failed")


@pytest.mark.parametrize("harness, provider, phase", [
    ("codex", "_run_codex", "connecting"),  # Codex reports working itself, once its turn starts
    ("claude-code", "run_co_claude", "working"),
    ("antigravity", "_run_antigravity", "working"),
])
def test_progress_never_says_working_before_the_engine_runs(tmp_path, monkeypatch, harness, provider, phase):
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO

    bots.provision(tmp_path)
    bots.configure(tmp_path, "bots/code", harness, "", "")
    io = BotApprovalIO(tmp_path, "bot-code")
    agent = host_agent_factory(tmp_path, tmp_path, model="codex", rem_root=tmp_path)("bot-code")
    agent.io = io
    seen = [io.bot_progress()["phase"]]

    def engine(**kwargs):
        seen.append(io.bot_progress()["phase"])
        raise RuntimeError("engine stopped")

    monkeypatch.setattr(coding_agents, provider, engine)
    with pytest.raises(RuntimeError):
        agent.input("Hello")
    assert seen == ["connecting", phase]
