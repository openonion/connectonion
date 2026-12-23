import json

import pytest

from connectonion.cli.co_ai.native_host import host_agent_factory
from connectonion.plugins import coding_agents
from connectonion.rem import bots
from connectonion.rem.files import RemError


def test_owner_switch_is_per_bot_and_revision_bound(tmp_path):
    bots.provision(tmp_path)
    bots.configure(tmp_path, 'bots/code', 'codex', 'openai', 'chosen-model')
    bots.update_bot(tmp_path, 'code', lambda row: {**row, 'session': {'messages': [
        {'role': 'user', 'content': 'remember pear'}]}})
    before = bots.read_bot(tmp_path, 'code')
    other = bots.read_bot(tmp_path, 'research')

    def switch(view, engine):
        return bots.owner_profile(tmp_path, 'bots/code',
                                  json.dumps(dict(revision=view['revision'], engine=engine)))

    first = bots.owner_profile(tmp_path, 'bots/code')
    assert first['engine'] == 'codex' and 'session' not in first
    second = switch(first, 'antigravity')
    assert second['engine'] == 'antigravity'
    assert not bots.read_bot(tmp_path, 'code')['runtime']['model']
    with pytest.raises(RemError, match='stale'):
        switch(first, 'codex')
    for invalid in ['arbitrary', 'claude-code', None, {}]:
        with pytest.raises(RemError):
            switch(second, invalid)
    assert switch(second, 'codex')['engine'] == 'codex'
    result = bots.read_bot(tmp_path, 'code')
    assert result['session'] == before['session'] and result['runtime'] == before['runtime']
    assert bots.read_bot(tmp_path, 'research') == other


def test_antigravity_uses_rem_instead_of_a_stale_native_conversation(tmp_path, monkeypatch):
    root = tmp_path / 'notes'
    bots.provision(root)
    bots.configure(root, 'bots/code', 'antigravity', '', '')
    calls = []

    def run(**kwargs):
        calls.append(kwargs)
        return json.dumps(dict(conversation_id='agy-old', status='SUCCESS', response='remembered'))

    monkeypatch.setattr(coding_agents, '_run_antigravity', run)
    agent = host_agent_factory(tmp_path, tmp_path, model='codex', rem_root=root)('bot-code')
    agent.input('Earlier question')
    agent.current_session['messages'].extend([
        {'role':'tool','content':'hidden result'},
        {'role':'user','content':'hidden instruction','internal':True},
        {'role':'user','content':'Codex chose pear'},
        {'role':'assistant','content':'Codex confirmed Tuesday'}])
    assert agent.input('What day?') == 'remembered'
    assert not calls[-1]['session_id']
    prompt = calls[-1]['prompt']
    assert 'Codex confirmed Tuesday' in prompt and 'Codex chose pear' in prompt
    assert 'hidden result' not in prompt and 'hidden instruction' not in prompt
    assert prompt.count('What day?') == 1


def test_bot_history_excludes_file_paths_and_reports_login_failure(tmp_path):
    from connectonion.rem.work import MARK
    bots.provision(tmp_path)
    bots.configure(tmp_path, 'bots/code', 'antigravity', '', '')
    agent = host_agent_factory(tmp_path, tmp_path, model='codex', rem_root=tmp_path)('bot-code')
    agent.current_session = {'messages': [
        {'role': 'user', 'content': 'Old report' + MARK + json.dumps(['/private/path/report.csv'])},
        {'role': 'assistant', 'content': 'Reviewed'},
        {'role': 'user', 'content': 'Next'}]}
    prompt = agent.bot_turn_prompt('Next')
    assert 'report.csv' in prompt and '/private/path' not in prompt
    assert 'agy login' in agent._failure_reply('authentication failed or timed out')


def test_round_trip_after_reopening_owner_storage(tmp_path, monkeypatch):
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.turn import input_handler
    from connectonion.network.host.rem_http import bot_conversation
    root = tmp_path / 'notes'
    bots.provision(root)
    factory = host_agent_factory(tmp_path, tmp_path, model='codex', rem_root=root)
    turns = []

    def codex(**kwargs):
        assert not kwargs['session_id']
        prompt = kwargs['agent'].bot_turn_prompt(kwargs['prompt'])
        turns.append(('codex', prompt))
        return json.dumps(dict(session_id='codex-id', last_message='Answer from Codex', exit_code=0))

    def agy(**kwargs):
        assert not kwargs['session_id']
        turns.append(('antigravity', kwargs['prompt']))
        return json.dumps(dict(conversation_id='agy-id', status='SUCCESS', response='Answer from Antigravity'))

    monkeypatch.setattr(coding_agents, '_run_codex', codex)
    monkeypatch.setattr(coding_agents, '_run_antigravity', agy)
    for engine, text in [('codex', 'Pear'), ('antigravity', 'Apple'), ('codex', 'Recall both')]:
        storage = SessionStorage(tmp_path / 'sessions.jsonl')
        storage.bot_root = root
        profile = bots.owner_profile(root, 'bots/code')
        bots.owner_profile(root, 'bots/code', json.dumps(dict(revision=profile['revision'], engine=engine)))
        input_handler(factory, storage, text, 3600, {'session_id':'bot-code'},
                      requester={'address':'owner','level':'admin'}, is_admin=True)
    assert [engine for engine, _ in turns] == ['codex', 'antigravity', 'codex']
    assert 'Answer from Codex' in turns[1][1]
    assert 'Answer from Antigravity' in turns[2][1]
    assert 'agy-id' not in turns[2][1] and 'codex-id' not in turns[1][1]
    routes = dict(rem_root=root, bot_storage=storage, bot_registry={})
    assert [m['text'] for m in bot_conversation(routes, 'bots/code')['messages']] == [
        'Pear', 'Answer from Codex', 'Apple', 'Answer from Antigravity', 'Recall both', 'Answer from Codex']
    assert not bot_conversation(routes, 'bots/research')['messages']


def test_running_and_restricted_hosts_reject_switch_even_after_profile_load(tmp_path):
    from types import SimpleNamespace
    bots.provision(tmp_path)
    routes = {'bot_registry': {}}
    view = bots.owner_profile(tmp_path, 'bots/code', routes=routes)
    edit = json.dumps(dict(revision=view['revision'], engine='antigravity'))
    routes['bot_registry']['bot-code'] = SimpleNamespace(status='running')
    for reason in ('busy', 'restricted'):
        assert bots.owner_profile(tmp_path, 'bots/code', routes=routes)['engine_lock'] == reason
        with pytest.raises(RemError, match=reason):
            bots.owner_profile(tmp_path, 'bots/code', edit, routes=routes)
        assert bots.read_bot(tmp_path, 'code')['runtime']['harness'] == 'codex'
        routes = {'bot_engine_restricted': True}
    result = bots.owner_profile(tmp_path, 'bots/code', edit, routes={})
    assert result['engine'] == 'antigravity'


def test_session_start_waits_for_engine_write(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    bots.provision(tmp_path)
    started = Event()

    def start():
        started.set()
        return bots.session_card(tmp_path, 'bot-code')[0]['harness']

    def change(row):
        nonlocal pending
        pending = pool.submit(start)
        assert started.wait(3)
        with pytest.raises(TimeoutError):
            pending.result(timeout=0.1)
        return {**row, 'runtime': {**row['runtime'], 'harness': 'antigravity'}}

    pending = None
    with ThreadPoolExecutor(1) as pool:
        bots.update_bot(tmp_path, 'code', change)
        assert pending.result(timeout=3) == 'antigravity'


def test_native_factory_restricts_engine_switching(tmp_path):
    (tmp_path / 'host.yaml').write_text('model: claude-code/sonnet\nrestricted: {}\n')
    assert host_agent_factory(tmp_path, tmp_path).bot_engine_restricted


def test_switch_keeps_custom_identity_and_detects_concurrent_appearance_edit(tmp_path):
    path = 'bots/custom-' + 'a' * 32
    profile = bots.owner_profile(tmp_path, path, json.dumps(dict(
        create=True, name='Report editor', instructions='Read reports', shape=50,
        expression=10, color='Purple')))
    updated = bots.owner_profile(tmp_path, path, json.dumps(dict(
        revision=profile['revision'], expression=7, color='Blue')))
    with pytest.raises(RemError, match='stale'):
        bots.owner_profile(tmp_path, path, json.dumps(dict(
            revision=profile['revision'], engine='antigravity')))
    changed = bots.owner_profile(tmp_path, path, json.dumps(dict(
        revision=updated['revision'], engine='antigravity')))
    assert changed['engine'] == 'antigravity'
    for key in ('name', 'shape', 'color', 'expression', 'instructions'):
        assert updated[key] == changed[key]
