"""On a Host, a question goes to the Trust Agent, and to the owner only when no rule settles it."""

import json
from unittest.mock import Mock

import pytest

from connectonion import approvals
from connectonion.network.trust.judge import Verdict
from connectonion.useful_tools.ask_user import ask_user

OPTIONS = ['Send', "Don't send"]


class Trust:
    def __init__(self, co_dir, verdict):
        self._co_dir, self.verdict, self.asked, self.wanted_by = co_dir, verdict, [], []
        self.notebook = None

    def answer(self, question, options, who=None, call=None, level=None):
        self.asked.append(question)
        self.wanted_by.append(who)
        return self.verdict


def agent(tmp_path, verdict, requester=None, reply='Send'):
    co_dir = tmp_path / '.co'
    co_dir.mkdir(exist_ok=True)
    hosted = Mock(spec=['io', 'current_session', '_host_trust'])
    hosted.current_session = {'session_id': 's-1', **({'requester': requester} if requester else {})}
    hosted.io.receive.return_value = {'answer': reply}
    hosted._host_trust = Trust(co_dir, verdict)
    return hosted


def record(hosted):
    return approvals.read(hosted._host_trust._co_dir)


def test_a_settled_question_never_reaches_the_owner_and_names_its_rule(tmp_path):
    hosted = agent(tmp_path, Verdict('answered', 'Send', 'people/mira.policy.md: "schedule"', 'policy'))

    said = ask_user(hosted, 'Send Mira the schedule?', OPTIONS)

    hosted.io.send.assert_not_called()
    assert said.splitlines()[0] == 'Send'
    assert 'not by the owner' in said and 'people/mira.policy.md' in said
    assert record(hosted)[0]['answer'] == 'Send' and 'people/mira.policy.md' in record(hosted)[0]['reason']


def test_a_no_tells_the_agent_to_stop(tmp_path):
    hosted = agent(tmp_path, Verdict('refused', basis='the owner said never to people/mira: grades'))

    said = ask_user(hosted, 'Send Mira the grades?', OPTIONS)

    hosted.io.send.assert_not_called()
    assert said.startswith('NO.') and 'grades' in said
    assert record(hosted)[0]['decision'] == 'declined'


def test_the_owner_is_asked_once_when_no_rule_settles_it_and_his_answer_is_kept(tmp_path):
    hosted = agent(tmp_path, Verdict('ask', basis='no policy says anything about it'))

    assert ask_user(hosted, 'Send Mira the slides?', OPTIONS) == 'Send'

    assert [call.args[0]['type'] for call in hosted.io.send.call_args_list] == ['ask_user']
    kept, = record(hosted)
    assert kept['answer'] == 'Send' and 'the owner' in kept['reason'] and 'no policy' in kept['reason']
    assert kept['choices'] == approvals.choice_id(OPTIONS)


def test_with_nobody_there_an_unsettled_question_stays_unanswered(tmp_path):
    hosted = agent(tmp_path, Verdict('ask', basis='no policy says anything about it'))
    hosted.io = None

    assert ask_user(hosted, 'Send Mira the slides?', OPTIONS).startswith('NOT ANSWERED')


def test_a_settled_question_is_answered_with_nobody_there(tmp_path):
    hosted = agent(tmp_path, Verdict('answered', 'Send', 'a rule'))
    hosted.io = None

    assert ask_user(hosted, 'Send Mira the schedule?', OPTIONS).startswith('Send')


@pytest.mark.parametrize('level', ['contact', 'whitelist'])
def test_someone_elses_session_is_never_answered_from_the_owners_policies(tmp_path, level):
    hosted = agent(tmp_path, Verdict('answered', 'Send', 'a rule'), {'address': '0x1', 'level': level}, reply="Don't send")

    assert ask_user(hosted, 'Send the schedule?', OPTIONS) == "Don't send"

    assert hosted._host_trust.asked == [] and record(hosted) == []


def test_an_admin_on_another_device_is_the_owner(tmp_path):
    hosted = agent(tmp_path, Verdict('answered', 'Send', 'a rule'), {'address': '0x1', 'level': 'admin'})

    assert ask_user(hosted, 'Send the schedule?', OPTIONS).startswith('Send')


def test_what_the_owners_own_agent_wants_is_not_a_yes_because_the_owner_is_an_admin(tmp_path):
    """In an admin's session it is still the agent that asks, so it gets no admin's yes: the policies decide."""
    from connectonion.network.trust import TrustAgent
    me = '0x' + 'b' * 64
    hosted = agent(tmp_path, None, {'address': me, 'level': 'admin'}, reply='No')
    (tmp_path / '.co' / 'admins.txt').write_text(me + '\n', encoding='utf-8')
    hosted._host_trust = TrustAgent('careful', co_dir=tmp_path / '.co')

    assert ask_user(hosted, 'Shall I read the calendar?', ['Yes', 'No']) == 'No'

    hosted.io.send.assert_called_once()


def test_a_form_goes_straight_to_the_owner_and_is_not_kept(tmp_path):
    hosted = agent(tmp_path, Verdict('answered', 'Send', 'a rule'), reply='hunter2')

    ask_user(hosted, 'Enter your login.', [], fields=[{'name': 'password', 'label': 'Password', 'type': 'password'}])

    assert hosted._host_trust.asked == [] and record(hosted) == []


def test_an_answer_that_may_be_a_secret_is_not_written_down(tmp_path):
    hosted = agent(tmp_path, Verdict('ask'), reply='hunter2')

    assert ask_user(hosted, 'What is the password for the demo site?', []) == 'hunter2'

    assert 'hunter2' not in json.dumps(record(hosted))


def test_an_agent_that_is_not_on_a_host_asks_as_before():
    plain = Mock(spec=['io', 'current_session'])
    plain.current_session = {}
    plain.io.receive.return_value = {'answer': 'blue'}

    assert ask_user(plain, 'What colour?', ['red', 'blue']) == 'blue'
