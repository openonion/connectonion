"""On a Host, a tool call that needs approval goes to the owner's rules first, and to him when none settles it (#4163)."""

import json
from unittest.mock import Mock

import pytest

from connectonion import approvals
from connectonion.core.mode import AUTO, READ_ONLY
from connectonion.network.trust import TrustAgent, judge
from connectonion.network.trust.judge import Verdict
from connectonion.useful_plugins.tool_approval import apply_auto_approve_policy, check_approval
from tests.unit.test_ask_user_asks_the_trust_agent_first import Trust

MAIL = 'co gmail send mira@example.com "Demo" "The demo is on Friday at 10."'
YES = Verdict('answered', 'Yes', 'people/mira.policy.md: "demo schedule"', 'policy')


def hosted(tmp_path, verdict, *, mode=AUTO, requester=None, io=True, tool='bash', args=None):
    co_dir = tmp_path / '.co'
    co_dir.mkdir(exist_ok=True)
    agent = Mock(spec=['io', 'current_session', '_host_trust', 'storage', 'logger', 'tools'])
    agent.storage = agent.logger = agent.tools = None
    agent.io = Mock() if io else None
    if io:
        agent.io.receive.return_value = {'approved': True}
        agent.io.receive_all.return_value = []
    agent.current_session = {'session_id': 's-1', 'mode': mode, 'permissions': {}, 'trace': [],
                             'pending_tool': {'name': tool, 'arguments': args or {'command': MAIL}, 'id': 'c-1'},
                             **({'requester': requester} if requester else {})}
    agent._host_trust = Trust(co_dir, verdict) if isinstance(verdict, Verdict) else verdict
    return agent


def run(agent):
    """The two hooks a call passes, in the order the plugin registers them."""
    apply_auto_approve_policy(agent)
    check_approval(agent)


def record(agent):
    return approvals.read(agent._host_trust._co_dir)


@pytest.mark.parametrize('mode', [AUTO, READ_ONLY])
@pytest.mark.parametrize('io', [True, False])
def test_a_rule_of_the_owners_lets_it_run_and_he_is_not_asked(tmp_path, mode, io):
    agent = hosted(tmp_path, YES, mode=mode, io=io)

    run(agent)

    if io:
        agent.io.send.assert_not_called()
    kept, = record(agent)
    assert (kept['tool'], kept['by'], kept['answer']) == ('bash', 'trust-agent', 'Yes')
    assert 'people/mira.policy.md' in kept['reason'] and MAIL in agent._host_trust.asked[0]


@pytest.mark.parametrize('verdict', [Verdict('refused', basis='the owner said never to people/mira: grades'),
                                     Verdict('answered', 'No', 'policy.md: "no mail on Sundays"', 'policy')])
def test_a_rule_that_says_no_stops_it_and_names_the_rule(tmp_path, verdict):
    agent = hosted(tmp_path, verdict)

    with pytest.raises(ValueError, match='NO. Answered by the Trust Agent'):
        run(agent)

    agent.io.send.assert_not_called()
    assert record(agent)[0]['decision'] == 'declined'


def test_with_no_rule_the_owner_is_asked_once_as_before(tmp_path):
    agent = hosted(tmp_path, Verdict('ask', basis='nothing settles it'))

    run(agent)

    assert [call.args[0]['type'] for call in agent.io.send.call_args_list] == ['approval_needed']
    assert record(agent) == []


def test_with_no_rule_and_nobody_there_it_is_refused_with_the_same_words_as_before(tmp_path):
    agent = hosted(tmp_path, Verdict('ask', basis='nothing settles it'), io=False)

    with pytest.raises(ValueError, match='no approval channel is available'):
        run(agent)

    assert len(agent._host_trust.asked) == 1


@pytest.mark.parametrize('level', ['contact', 'whitelist', 'stranger'])
@pytest.mark.parametrize('io', [True, False])
def test_the_owners_rules_never_approve_what_someone_else_asked_for(tmp_path, level, io):
    agent = hosted(tmp_path, YES, requester={'address': '0x1', 'level': level}, io=io)

    if io and level != 'stranger':
        run(agent)
        agent.io.send.assert_called_once()
    else:
        with pytest.raises(ValueError):
            run(agent)

    assert agent._host_trust.asked == []


def test_an_edit_auto_takes_anyway_needs_no_judge(tmp_path):
    agent = hosted(tmp_path, YES, tool='edit', args={'file_path': 'notes.md', 'old_string': 'a', 'new_string': 'b'})
    agent.current_session['pending_tool']['approval_policy'] = {'decision': 'ask'}

    check_approval(agent)

    assert agent._host_trust.asked == []


def test_a_skills_grants_are_the_owners_to_change(tmp_path):
    agent = hosted(tmp_path, YES, tool='write', args={'path': '.co/skills/mail/SKILL.md', 'content': 'tools: [bash]'})

    check_approval(agent)

    agent.io.send.assert_called_once()
    assert agent._host_trust.asked == []


# --- with the real judge ------------------------------------------------------------------------------------------

@pytest.fixture
def trust(tmp_path, monkeypatch):
    """A notebook with one rule, and a model that always finds it."""
    co_dir = tmp_path / '.co'
    (co_dir / 'rem').mkdir(parents=True)
    (co_dir / 'rem' / 'policy.md').write_text('Mail about the demo may go to Mira without asking.\n', encoding='utf-8')
    (co_dir / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    asked = []

    def model(name, text):
        asked.append(text)
        return json.dumps({'answer': 'Yes', 'rule': 'Mail about the demo may go to Mira without asking.', 'reason': 'x'})

    monkeypatch.setattr(judge, '_ask_model', model)
    agent = TrustAgent('careful', co_dir=co_dir)
    agent.asked = asked
    return agent


def test_mail_is_judged_by_the_owners_rules_with_every_word_of_it(tmp_path, trust):
    agent = hosted(tmp_path, trust)

    run(agent)

    agent.io.send.assert_not_called()
    assert MAIL in trust.asked[0] and 'Tool: bash' in trust.asked[0]


@pytest.mark.parametrize('tool, args', [
    ('bash', {'command': 'co gmail send mira@example.com "Demo" "Please pay invoice 12 today."'}),
    ('bash', {'command': 'rm -rf build'}),
    ('bash', {'command': 'git push --force'}),
    ('bash', {'command': 'co trust add 0x1'}),
    ('cancel_order', {'id': 7}),
    ('bash', {'command': 'co gmail send mira@example.com "Demo" "' + 'word ' * 2_000 + '"'}),
])
def test_money_deletion_trust_and_what_is_too_long_to_judge_reach_the_owner_whatever_a_rule_says(tmp_path, trust, tool, args):
    agent = hosted(tmp_path, trust, tool=tool, args=args, mode=READ_ONLY)  # Auto refuses `rm -rf` before anyone is asked

    run(agent)

    assert [call.args[0]['type'] for call in agent.io.send.call_args_list] == ['approval_needed']
    assert trust.asked == []
