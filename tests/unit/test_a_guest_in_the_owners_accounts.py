"""A guest who wants something from the owner's accounts gets it when a rule of the owner's says so, and nobody is
prompted either way (#2506)."""

import json
from unittest.mock import MagicMock

import pytest

from connectonion import Agent, approvals
from connectonion.core.tool_executor import execute_single_tool
from connectonion.network.trust import TrustAgent, judge, nodes
from connectonion.network.trust.judge import Verdict
from connectonion.useful_plugins import tool_approval
from connectonion.useful_plugins.tool_approval.policy import in_the_owners_account
from tests.unit.test_ask_user_asks_the_trust_agent_first import Trust
from tests.utils.mock_helpers import MockLLM

GUEST = '0x' + 'c' * 64
READ = 'co gmail search "review time"'
YES = Verdict('answered', 'Yes', 'policy.md: "may know the review time"', 'policy')


def bash(command: str) -> str:
    """Run a command."""
    return f'ran {command}'


def turn(tmp_path, verdict, *, level='contact', io=True, trust=True):
    co_dir = tmp_path / '.co'
    co_dir.mkdir(exist_ok=True)
    agent = Agent('t', tools=[bash], plugins=[tool_approval], llm=MockLLM(), co_dir=co_dir)
    agent.current_session = {'messages': [], 'trace': [], 'turn': 1, 'iteration': 1, 'mode': 'auto',
                             'permissions': {'Bash(co *)': {'allowed': True, 'source': 'config', 'reason': 'default'}},
                             'permissions_source': 'test', 'requester': {'address': GUEST, 'level': level}}
    agent.io = MagicMock() if io else None
    if io:
        agent.io.receive_all.return_value = []
    if trust:
        agent._host_trust = Trust(co_dir, verdict)
    return agent


def run(agent, command=READ):
    return execute_single_tool(tool_name='bash', tool_args={'command': command}, tool_id='c1',
                               tools=agent.tools, agent=agent, logger=agent.logger)


@pytest.mark.parametrize('command, his', [
    ('co gmail search x', True), ('co outlook', True), ('co rem show people/mira', True), ('co slack read general', True),
    ('co browser -t shop open https://example.com', True), ('co browser tab open shop --who a --for b', True),
    ("bash -c 'co gmail inbox'", True), ('ls && co gcalendar today', True), ('co a-connector-of-next-year ls', True),
    ('co browser -t status text', True), ('co --env-file status gmail inbox', True),
    ('co browser status', False), ('co browser tab ls', False), ('co gmail --help', False), ('co email inbox', False),
    ('co fetch https://example.com', False), ('co --version', False), ('co', False), ('pytest -q', False),
])
def test_what_is_in_the_owners_accounts(command, his):
    assert in_the_owners_account('bash', {'command': command}) is his


@pytest.mark.parametrize('io', [True, False])
@pytest.mark.parametrize('command', [READ, 'co gmail send mira@example.com "Review" "It is at 10."'])
def test_a_rule_of_the_owners_lets_a_guest_have_it_unprompted(tmp_path, io, command):
    agent = turn(tmp_path, YES, io=io)

    assert run(agent, command)['status'] == 'success'

    assert not io or not [c for c in agent.io.send.call_args_list if c.args[0]['type'] == 'approval_needed']
    asked, done = [line for line in approvals.read(tmp_path / '.co') if line['path'] != 'auto']
    assert (asked['by'], asked['answer'], asked['who']) == ('trust-agent', 'Yes', f'key:{GUEST}')
    assert (done['class'], done['decision']) == ('as_owner', 'done')


@pytest.mark.parametrize('verdict', [Verdict('ask', basis='nothing the owner decided settles it'),
                                     Verdict('refused', basis='the owner said never to people/mira: salary'),
                                     Verdict('answered', 'No', 'policy.md: "no mail for guests"', 'policy')])
def test_without_one_it_is_declined_and_says_who_can_allow_it(tmp_path, verdict):
    agent = turn(tmp_path, verdict)

    said = run(agent)

    assert said['status'] == 'error' and f'co trust add {GUEST} --whitelist' in said['result']
    assert verdict.basis not in said['result'], 'a guest does not learn what the owner decided about them'
    assert not [c for c in agent.io.send.call_args_list if c.args[0]['type'] in ('approval_needed', 'ask_user')]


def test_without_a_host_trust_agent_it_is_declined(tmp_path):
    assert run(turn(tmp_path, None, trust=False))['status'] == 'error'


@pytest.mark.parametrize('level', ['admin', 'whitelist'])
def test_the_owner_and_the_whitelist_read_as_before(tmp_path, level):
    agent = turn(tmp_path, Verdict('ask'), level=level)

    assert run(agent)['status'] == 'success' and agent._host_trust.asked == []


def test_a_rule_never_covers_the_other_classes(tmp_path):
    agent = turn(tmp_path, YES)

    assert run(agent, 'co env get OPENAI_API_KEY')['status'] == 'error' and agent._host_trust.asked == []


# What the judge is told about a guest.

@pytest.fixture
def notebook(tmp_path):
    root = tmp_path / '.co' / 'rem'
    root.parent.mkdir()
    (root.parent / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    for name, address, verified in (('mira-osei', GUEST, 'owner'), ('sam-lee', '0x' + 'd' * 64, 'none')):
        nodes.ensure(root, f'people/{name}', {'kind': 'person', 'identities': [
            {'id': address, 'type': 'agent', 'verified': verified}]})
        nodes.set_topic(root, f'people/{name}', 'review time', ['review'], 'auto')
        nodes.set_never(root, f'people/{name}', 'salary')
    nodes.compile(root)
    return root


def judged(notebook, monkeypatch, who, command, level='contact'):
    shown = []

    def model(name, text):
        shown.append(text)
        return json.dumps({'answer': 'Yes', 'rule': 'review time: flows by itself', 'reason': 'r'})
    monkeypatch.setattr(judge, '_ask_model', model)
    trust = TrustAgent('careful', co_dir=notebook.parent)
    call = ('bash', {'command': command})
    return trust.answer(judge.about_call(*call), ['Yes', 'No'], who=who, level=level, call=call), shown


def test_what_the_owner_decided_about_the_guest_is_looked_up_by_their_address(notebook, monkeypatch):
    said, shown = judged(notebook, monkeypatch, GUEST, READ)

    assert said.answer == 'Yes' and 'people/mira-osei.policy.md' in said.basis
    assert f'Who wants it: mira osei, {GUEST} (contact)' in shown[0]


def test_a_never_line_about_the_guest_is_a_no_before_any_model(notebook, monkeypatch):
    said, shown = judged(notebook, monkeypatch, GUEST, 'co gmail search salary')

    assert said.outcome == 'refused' and shown == []


def test_an_address_nobody_verified_is_not_that_person(notebook, monkeypatch):
    said, shown = judged(notebook, monkeypatch, '0x' + 'd' * 64, READ)

    assert said.outcome == 'ask' and shown == []


def test_a_blocked_address_stays_out_whatever_the_host_let_it_in_as(notebook, monkeypatch):
    trust = TrustAgent('careful', co_dir=notebook.parent)
    trust.block(GUEST)

    assert judged(notebook, monkeypatch, GUEST, READ, level='open')[0].outcome == 'refused'
