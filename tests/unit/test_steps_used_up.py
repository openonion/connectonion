"""One yes for the steps of a task: exactly those, once each, for an hour (#3853)."""

import os
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest
from typer.testing import CliRunner

from connectonion import approvals
from connectonion.cli.main import app
from connectonion.network.trust import steps
from connectonion.network.trust.judge import Verdict
from connectonion.useful_plugins.tool_approval.approval import _is_control_file
from connectonion.useful_tools import ask_user
from tests.unit.test_tool_approval_asks_the_trust_agent_first import hosted, run

MIRA = "co gmail send mira@example.com 'Demo' 'Friday at 10.'"
SAM = "co gmail send sam@example.com 'Demo' 'Friday at 10.'"
ASK = Verdict('ask', basis='nothing settles it')


def asked(tmp_path, answer='Yes', verdict=ASK, commands=(MIRA, SAM), **more):
    agent = hosted(tmp_path, verdict, **more)
    if agent.io:
        agent.io.receive.return_value = {'answer': answer}
    said = ask_user(agent, 'Send both the demo time?', ['Yes', 'No'], steps=list(commands))
    if agent.io:
        agent.io.receive.return_value = {'approved': False}
        shown = agent.io.send.call_args.args[0] if agent.io.send.called else None
        agent.io.send.reset_mock()
        return agent, said, shown
    return agent, said, None


def call(agent, command, **more):
    agent.current_session.pop('stop_signal', None)  # an earlier no in this test
    agent.current_session['pending_tool'] = {'name': 'bash', 'arguments': {'command': command, **more}, 'id': 'c'}
    try:
        run(agent)
    except ValueError:
        return False
    return True


def test_one_yes_covers_each_step_once_and_the_owner_sees_every_command(tmp_path):
    agent, said, shown = asked(tmp_path)

    assert MIRA in shown['question'] and SAM in shown['question'] and shown['options'] == ['Yes', 'No']
    assert said.startswith('Yes') and 'These 2 steps' in said
    assert call(agent, SAM) and call(agent, MIRA, description='tell Mira')
    agent.io.send.assert_not_called()

    assert not call(agent, SAM), 'the second time is a new question'
    assert agent.io.send.call_args.args[0]['type'] == 'approval_needed'
    ran = [line['reason'] for line in approvals.read(tmp_path / '.co') if line.get('by') == 'step']
    assert ran == ['Yes: step 2 of 2 of what was already answered', 'Yes: step 1 of 2 of what was already answered']


@pytest.mark.parametrize('command, more', [
    (MIRA.replace('10', '11'), {}), (MIRA.replace('mira', 'lena'), {}), (f'{MIRA} && {SAM}', {}), (MIRA, {'cwd': '/elsewhere'})])
def test_anything_but_the_exact_step_is_a_new_question(tmp_path, command, more):
    agent, _, _ = asked(tmp_path)

    assert not call(agent, command, **more) and agent.io.send.called
    assert len(steps.waiting(tmp_path / '.co')) == 2


@pytest.mark.parametrize('answer', ['No', '', 'yes, but only Mira'])
def test_without_a_plain_yes_nothing_is_covered_and_an_earlier_yes_ends(tmp_path, answer):
    asked(tmp_path)
    agent, said, _ = asked(tmp_path, answer)

    assert said == answer and steps.waiting(tmp_path / '.co') == [] and not call(agent, MIRA)


def test_a_new_plan_replaces_the_earlier_one(tmp_path):
    asked(tmp_path)
    agent, _, _ = asked(tmp_path, commands=[SAM])

    assert not call(agent, MIRA) and call(agent, SAM)


def test_it_is_this_sessions_and_ends_after_an_hour(tmp_path, monkeypatch):
    agent, _, _ = asked(tmp_path)
    agent.current_session['session_id'] = 's-2'
    assert not call(agent, MIRA)

    agent.current_session['session_id'] = 's-1'
    now = steps.time.time()
    monkeypatch.setattr(steps.time, 'time', lambda: now + steps.HOUR + 1)
    assert not call(agent, MIRA)


def test_a_rule_of_the_owners_may_cover_the_steps_with_nobody_there(tmp_path):
    rule = Verdict('answered', 'Yes', 'policy.md: "demo times may be sent"', 'policy')
    agent, said, _ = asked(tmp_path, verdict=rule, io=False)
    agent._host_trust.verdict = ASK

    assert 'These 2 steps' in said and MIRA in agent._host_trust.asked[0]
    assert call(agent, MIRA) and not call(agent, MIRA)


def test_nobody_there_and_no_rule_covers_nothing(tmp_path):
    agent, said, _ = asked(tmp_path, io=False)

    assert said.startswith('NOT ANSWERED') and not call(agent, MIRA)


def test_a_guests_yes_covers_nothing(tmp_path):
    agent, said, _ = asked(tmp_path, requester={'address': '0x' + 'c' * 64, 'level': 'contact'})

    assert said == 'Yes' and steps.waiting(tmp_path / '.co') == []


@pytest.mark.parametrize('bad', ['', 'echo a\nrm b', 'echo `id`', 7])
def test_a_step_the_owner_could_misread_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        asked(tmp_path, commands=[bad])


def test_two_at_once_and_only_one_runs(tmp_path):
    steps.allow(tmp_path, 's', ['co x'])

    with ThreadPoolExecutor(8) as pool:
        used = list(pool.map(lambda _: steps.use(tmp_path, 's', 'co x'), range(8)))

    assert used.count('step 1 of 1') == 1 and used.count(None) == 7


def test_the_owner_sees_what_is_left_and_takes_it_back(tmp_path):
    agent, _, _ = asked(tmp_path)
    call(agent, MIRA)
    show = lambda *words: CliRunner().invoke(app, ['trust', 'steps', *words, '--co-dir', str(tmp_path / '.co')]).output

    assert SAM in show() and MIRA not in show()
    assert '1 step taken back' in show('--stop') and 'No step is waiting' in show()
    assert not call(agent, SAM)


def test_no_agent_writes_itself_a_step(tmp_path):
    steps.allow(tmp_path, 's', ['co x'])

    assert _is_control_file(str(tmp_path / '.co' / steps.FILE))
    if os.name == 'posix':
        assert stat.S_IMODE((tmp_path / steps.FILE).stat().st_mode) == 0o600
