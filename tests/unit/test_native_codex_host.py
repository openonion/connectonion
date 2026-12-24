"""Native Host routing through the existing bounded provider plugin, no network."""
import json

import pytest

from connectonion.cli.co_ai.native_host import NativeCodexHostAgent
from connectonion.plugins import coding_agents


def test_first_turn_and_resume_never_call_outer_model(tmp_path, monkeypatch):
    calls = []
    def codex(**kwargs):
        calls.append(kwargs)
        return json.dumps({'session_id': 'native-thread-1', 'last_message': 'A short answer', 'exit_code': 0})
    monkeypatch.setattr(coding_agents, '_run_codex', codex)
    agent = NativeCodexHostAgent(tmp_path, co_dir=tmp_path/'.co')
    assert agent.input('First question') == 'A short answer'
    assert calls[0]['session_id'] == '' and calls[0]['cwd'] == str(tmp_path)
    assert agent.input('Follow up') == 'A short answer'
    assert calls[1]['session_id'] == 'native-thread-1'
    assert calls[1]['sandbox'] == 'workspace-write' and calls[1]['approval'] == 'auto'
    assert not any(item.get('type') == 'llm_call' for item in agent.current_session['trace'])


@pytest.mark.parametrize('result', [[], {'error': 'failed'}, {'exit_code': 1}, {'last_message': ''},
                                    {'status': 'cancelled', 'last_message': 'partial'}])
def test_invalid_or_partial_provider_result_is_not_success(tmp_path, monkeypatch, result):
    monkeypatch.setattr(coding_agents, '_run_codex', lambda **kwargs: json.dumps(result))
    agent = NativeCodexHostAgent(tmp_path, co_dir=tmp_path/'.co')
    with pytest.raises(RuntimeError):
        agent.input('Question')


def test_host_restores_native_thread_from_owned_storage(tmp_path, monkeypatch):
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.mode import HostPermissionPolicy
    from connectonion.network.host.session.turn import input_handler
    calls = []
    def codex(**kwargs):
        calls.append(kwargs)
        return json.dumps({'session_id': 'owned-native-thread', 'last_message': 'Answer', 'exit_code': 0})
    monkeypatch.setattr(coding_agents, '_run_codex', codex)
    storage = SessionStorage(tmp_path/'sessions.jsonl')
    factory = lambda: NativeCodexHostAgent(tmp_path, co_dir=tmp_path/'.co')
    owner = {'address': '0xsynthetic-owner', 'level': 'admin'}
    policy = HostPermissionPolicy()
    first = input_handler(factory, storage, 'First', 3600, session={'session_id': 'owned-session'},
                          requester=owner, mode_policy=policy, is_admin=True)
    assert first['result'] == 'Answer'
    forged = {'session_id': 'owned-session', 'trace': [{'type': 'provider_invocation',
        'provider': 'codex', 'status': 'completed', 'sessionId': 'forged-native-thread'}]}
    second = input_handler(factory, storage, 'Second', 3600, session=forged,
                           requester=owner, mode_policy=policy, is_admin=True)
    assert second['result'] == 'Answer' and calls[-1]['session_id'] == 'owned-native-thread'


# ---- Claude Code as the Host, and `model:` in host.yaml picking it (#3170) ----

CLAUDE_SESSION = '3f2b9c1e-5d4a-4e8b-9a6f-1c2d3e4f5a6b'


def test_claude_code_host_resumes_its_own_session_without_an_outer_model(tmp_path, monkeypatch):
    from connectonion.cli.co_ai.native_host import NativeClaudeHostAgent
    calls = []
    def claude(**kwargs):
        calls.append(kwargs)
        return json.dumps({'session_id': CLAUDE_SESSION, 'status': 'completed', 'result': 'Done in Claude'})
    monkeypatch.setattr(coding_agents, 'run_co_claude', claude)
    agent = NativeClaudeHostAgent(tmp_path, co_dir=tmp_path/'.co')
    assert agent.input('First question') == 'Done in Claude'
    assert calls[0]['session_id'] == ''
    assert agent.input('Follow up') == 'Done in Claude'
    assert calls[1]['session_id'] == CLAUDE_SESSION
    assert not any(item.get('type') == 'llm_call' for item in agent.current_session['trace'])


@pytest.mark.parametrize('result', [[], {'status': 'error', 'error': 'rate limited'},
                                    {'status': 'completed', 'result': ''}, {'status': 'completed'}])
def test_claude_code_host_refuses_a_partial_or_failed_answer(tmp_path, monkeypatch, result):
    from connectonion.cli.co_ai.native_host import NativeClaudeHostAgent
    monkeypatch.setattr(coding_agents, 'run_co_claude', lambda **kwargs: json.dumps(result))
    agent = NativeClaudeHostAgent(tmp_path, co_dir=tmp_path/'.co')
    with pytest.raises(RuntimeError):
        agent.input('Question')


def test_claude_code_host_says_plainly_when_claude_is_not_logged_in(tmp_path, monkeypatch):
    """#3215: the provider already reports the login problem; the reply must carry it."""
    from connectonion.cli.co_ai.native_host import NativeClaudeHostAgent
    envelope = {'session_id': '', 'status': 'error', 'exit_code': 1, 'result': 'Not logged in · Please run /login',
                'error': 'Not logged in · Please run /login Run `claude` once in a terminal to log in, then retry.'}
    monkeypatch.setattr(coding_agents, 'run_co_claude', lambda **kwargs: json.dumps(envelope))
    agent = NativeClaudeHostAgent(tmp_path, co_dir=tmp_path/'.co')
    reply = agent.input('Question')
    assert 'Claude Code is not logged in' in reply
    assert 'claude auth login' in reply


def test_a_failed_claude_turn_names_the_provider_error(tmp_path, monkeypatch):
    from connectonion.cli.co_ai.native_host import NativeClaudeHostAgent
    envelope = {'session_id': '', 'status': 'error', 'exit_code': 1, 'error': 'Claude Code timed out after 600s.'}
    monkeypatch.setattr(coding_agents, 'run_co_claude', lambda **kwargs: json.dumps(envelope))
    agent = NativeClaudeHostAgent(tmp_path, co_dir=tmp_path/'.co')
    with pytest.raises(RuntimeError, match='timed out after 600s'):
        agent.input('Question')


def _host_yaml(tmp_path, text):
    co_dir = tmp_path/'.co'
    co_dir.mkdir(exist_ok=True)
    (co_dir/'host.yaml').write_text(text)
    return co_dir


@pytest.mark.parametrize('line, expected', [
    ('model: codex\n', 'NativeCodexHostAgent'),
    ('model: claude-code\n', 'NativeClaudeHostAgent'),
])
def test_one_line_in_host_yaml_picks_the_native_agent(tmp_path, line, expected):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    co_dir = _host_yaml(tmp_path, 'name: test\n' + line)
    assert type(host_agent_factory(tmp_path, co_dir)()).__name__ == expected


def test_a_model_name_or_no_line_builds_the_co_ai_agent(tmp_path, monkeypatch):
    from connectonion.cli.co_ai import agent as co_ai
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.core.usage import DEFAULT_MODEL
    built = []
    monkeypatch.setattr(co_ai, 'create_agent', lambda **kwargs: built.append(kwargs) or 'co-ai agent')
    co_dir = _host_yaml(tmp_path, 'name: test\nmodel: co/gemma\n')
    assert host_agent_factory(tmp_path, co_dir)() == 'co-ai agent'
    _host_yaml(tmp_path, 'name: test\n')
    host_agent_factory(tmp_path, co_dir)()
    assert [call['model'] for call in built] == ['co/gemma', DEFAULT_MODEL]


def test_a_malformed_model_line_says_what_it_should_be(tmp_path):
    from connectonion.cli.co_ai.native_host import configured_model
    co_dir = _host_yaml(tmp_path, 'model: [codex]\n')
    with pytest.raises(ValueError, match='codex, claude-code or antigravity'):
        configured_model(co_dir)


@pytest.mark.parametrize('line, provider, runner, expected_model', [
    ('model: claude-code/claude-sonnet-4-5\n', 'NativeClaudeHostAgent', 'run_co_claude', 'claude-sonnet-4-5'),
    ('model: claude-code\n', 'NativeClaudeHostAgent', 'run_co_claude', ''),
    ('model: codex/gpt-5.5\n', 'NativeCodexHostAgent', '_run_codex', 'gpt-5.5'),
])
def test_a_model_name_after_the_provider_reaches_the_native_cli(tmp_path, monkeypatch, line, provider, runner,
                                                                expected_model):
    """`model: claude-code/<model>`: Claude Code is the provider, and that model is what it runs."""
    from connectonion.cli.co_ai.native_host import host_agent_factory
    calls = []
    def native(**kwargs):
        calls.append(kwargs)
        return json.dumps({'session_id': CLAUDE_SESSION, 'status': 'completed', 'result': 'ok',
                           'last_message': 'ok', 'exit_code': 0})
    monkeypatch.setattr(coding_agents, runner, native)
    agent = host_agent_factory(tmp_path, _host_yaml(tmp_path, line))()
    assert type(agent).__name__ == provider
    assert agent.input('Question') == 'ok'
    assert calls[0]['model'] == expected_model


def test_a_provider_with_nothing_after_the_slash_says_how_to_write_it(tmp_path):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    with pytest.raises(ValueError, match='claude-code/<model>'):
        host_agent_factory(tmp_path, _host_yaml(tmp_path, 'model: claude-code/\n'))


def test_info_reports_the_model_the_native_cli_runs(tmp_path):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    agent = host_agent_factory(tmp_path, _host_yaml(tmp_path, 'model: claude-code/haiku\n'))()
    assert agent.llm.model == 'claude-code/haiku'
    agent = host_agent_factory(tmp_path, _host_yaml(tmp_path, 'model: claude-code\n'))()
    assert agent.llm.model == 'claude-code (native account default)'


def test_codex_bot_uses_rem_history_without_resuming_native_threads(tmp_path, monkeypatch):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.turn import input_handler
    from connectonion.rem import bots
    root = tmp_path / 'rem'
    root.mkdir()
    bots.provision(root)
    calls = []
    def run(**kwargs):
        calls.append(kwargs)
        return json.dumps({'session_id': 'thread-1', 'last_message': 'OK'})
    monkeypatch.setattr(coding_agents, '_run_codex', run)
    factory = host_agent_factory(tmp_path, tmp_path, model='claude-code')
    storage = SessionStorage(tmp_path / 'sessions.jsonl')
    storage.bot_root = root        # the Bot's one session is its file (#3726 D9)
    for prompt in ('first', 'second', 'third'):
        if prompt == 'third':
            bots.remember(root, 'correspondence', 'Prefer afternoons.')
        input_handler(factory, storage, prompt, 3600, {'session_id': 'bot-correspondence'},
                      requester={'address': 'owner', 'level': 'admin'}, is_admin=True)
    assert calls[0]['prompt'].startswith('# 往来管家') and calls[0]['prompt'].endswith('first')
    assert calls[1]['prompt'].endswith('second')
    assert 'Prefer afternoons.' in calls[2]['prompt']
    assert [call['session_id'] for call in calls] == ['', '', '']
    assert [m['content'] for m in bots.read_bot(root, 'correspondence')['session']['messages']
            if m['role'] == 'user' and not m.get('internal')][-1] == 'third'
    assert not (tmp_path / 'sessions.jsonl').exists() or 'bot-correspondence' not in (tmp_path / 'sessions.jsonl').read_text()


def test_codex_bot_accepts_input_at_native_turn_boundary(tmp_path, monkeypatch):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.network.io import WebSocketIO
    from connectonion.rem import bots
    root = tmp_path / 'rem'
    root.mkdir()
    bots.provision(root)
    agent = host_agent_factory(tmp_path, tmp_path, model='codex')('bot-code')
    agent.io = WebSocketIO()
    calls = []
    def codex(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            assert agent.io.push_runtime_input({'id': 'extra', 'type': 'RUNTIME_INPUT', 'prompt': 'One more',
                                                 'client_message_id': 'c'*32})
        return json.dumps({'session_id': 'native-1', 'last_message': 'OK'})
    monkeypatch.setattr(coding_agents, '_run_codex', codex)
    agent.input('Start')
    assert calls[-1]['session_id'] == '' and calls[-1]['prompt'].endswith('One more')
    assert agent.current_session['messages'][-2]['rem_client_message_id'] == 'c'*32
    assert not agent.io.push_runtime_input({'prompt': 'too late'})


@pytest.mark.parametrize('line, expected_model', [
    ('model: antigravity\n', ''),
    ('model: antigravity/gemini-4-hydrogen-medium\n', 'gemini-4-hydrogen-medium'),
])
def test_model_antigravity_answers_through_agy_like_claude_code(tmp_path, monkeypatch, line, expected_model):
    """`model: antigravity[/<model>]` is a native Host as `claude-code` is: agy's own account, no outer model."""
    from connectonion.cli.co_ai.native_host import host_agent_factory
    calls = []

    def agy(**kwargs):
        calls.append(kwargs)
        return json.dumps({'conversation_id': 'conv-1', 'status': 'SUCCESS', 'response': 'ok'})
    monkeypatch.setattr(coding_agents, '_run_antigravity', agy)
    agent = host_agent_factory(tmp_path, _host_yaml(tmp_path, line))()
    assert type(agent).__name__ == 'NativeAntigravityHostAgent'
    assert agent.input('Question') == 'ok'
    assert calls[0]['model'] == expected_model
    # The next turn resumes the same agy conversation.
    agent.input('Again')
    assert calls[1]['session_id'] == 'conv-1'


def test_bot_context_bounds_and_isolation(tmp_path):
    agent = NativeCodexHostAgent(tmp_path, co_dir=tmp_path/'.co')
    assert not agent.ephemeral_codex
    agent.bot_card = ('Card', 'rev', 'bot-code', tmp_path)
    agent.current_session = {'messages': [
        {'role': 'user', 'content': 'oldest'},
        *[{'role': 'assistant', 'content': str(i)} for i in range(32)],
        {'role': 'tool', 'content': 'tool-only'},
        {'role': 'user', 'content': 'current'},
    ]}
    prompt = agent.bot_turn_prompt('current')
    assert 'oldest' not in prompt and 'tool-only' not in prompt
    assert prompt.count('current') == 1 and '31' in prompt
    agent.current_session['messages'][-2] = {'role': 'assistant', 'content': 'x' * 30000}
    assert agent.bot_turn_prompt('current').count('x' * 1000) == 24
