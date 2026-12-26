"""A question nobody was there to answer waits in To Do, and its answer is there the next time it is asked (#4163)."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from connectonion import approvals
from connectonion.network.trust import steps
from connectonion.network.trust.judge import Verdict
from connectonion.rem import asked_later, task_questions, task_records, todo
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError
from connectonion.useful_tools import ask_user
from tests.unit.test_steps_used_up import MIRA, SAM, call, hosted

QUESTION, OPTIONS = 'Which report goes to the library?', ['Short', 'Long']


@pytest.fixture
def book(tmp_path):
    root = tmp_path / '.co' / 'rem'
    root.parent.mkdir()
    prepare(root)
    return root


@pytest.fixture
def agent(tmp_path, book):
    return hosted(tmp_path, Verdict('ask', basis='nothing settles it'), io=False)


def reply(book, option):
    card, = task_questions.pending(book)
    task_questions.answer(book, card['task'], card['revision'], option)


def later(monkeypatch, **more):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(timezone.utc) + timedelta(**more)
    monkeypatch.setattr(asked_later, 'datetime', Clock)


def test_it_waits_once_and_the_answer_is_used_once(book, agent):
    for _ in range(2):
        said = ask_user(agent, QUESTION, OPTIONS)
        assert said.startswith('NOT ANSWERED') and "in the owner's To Do" in said
    card, = todo.todo(book)
    assert card['title'] == QUESTION and card['options'] == OPTIONS

    reply(book, 'Long')

    assert ask_user(agent, QUESTION, OPTIONS) == 'Long'
    kept = approvals.read(book.parent)[-1]
    assert (kept['by'], kept['answer']) == ('owner', 'Long') and 'in To Do' in kept['reason']
    assert ask_user(agent, QUESTION, OPTIONS).startswith('NOT ANSWERED'), 'the next time is a new question'


def test_other_words_or_options_are_another_question(book, agent):
    ask_user(agent, QUESTION, OPTIONS)
    reply(book, 'Long')

    assert ask_user(agent, QUESTION, ['Short', 'Long', 'Both']).startswith('NOT ANSWERED')
    assert ask_user(agent, 'Which report goes to Mira?', OPTIONS).startswith('NOT ANSWERED')


def test_a_yes_in_to_do_covers_the_steps_that_were_shown(book, agent):
    ask = lambda: ask_user(agent, 'Send both the demo time?', ['Yes', 'No'], steps=[MIRA, SAM])
    ask()
    card, = task_questions.pending(book)
    assert MIRA in card['question'] and SAM in card['question']
    assert not call(agent, MIRA)

    reply(book, 'Yes')
    agent.current_session['session_id'] = 'tomorrow'

    assert 'These 2 steps' in ask()
    assert call(agent, MIRA) and call(agent, SAM) and not call(agent, SAM)


def test_a_day_without_an_answer_closes_it_and_asks_anew(book, agent, monkeypatch):
    ask_user(agent, QUESTION, OPTIONS)
    first, = task_questions.pending(book)
    later(monkeypatch, hours=25)

    ask_user(agent, QUESTION, OPTIONS)

    second, = task_questions.pending(book)
    assert second['task'] != first['task']


def test_an_answer_older_than_a_day_is_not_used(book, agent, monkeypatch):
    ask_user(agent, QUESTION, OPTIONS)
    reply(book, 'Long')
    later(monkeypatch, hours=25)

    assert ask_user(agent, QUESTION, OPTIONS).startswith('NOT ANSWERED')


def test_a_question_the_owner_put_away_does_not_come_back_the_same_day(book, agent):
    ask_user(agent, QUESTION, OPTIONS)
    card, = task_questions.pending(book)
    task_questions.mark(book, card['task'], card['revision'], 'ignored')

    assert ask_user(agent, QUESTION, OPTIONS).startswith('NOT ANSWERED')
    assert task_questions.pending(book) == []


@pytest.mark.parametrize('failure', [RemError('busy'), OSError('read-only'), sqlite3.OperationalError('locked')])
def test_a_notebook_that_cannot_take_it_does_not_stop_the_agent(book, agent, monkeypatch, failure):
    def fails(*_):
        raise failure
    monkeypatch.setattr(asked_later, 'ask', fails)

    said = ask_user(agent, QUESTION, OPTIONS)

    assert said.startswith('NOT ANSWERED') and 'To Do' not in said


def test_nothing_is_left_without_a_notebook_or_for_a_guest(tmp_path, book):
    guest = hosted(tmp_path, Verdict('ask'), io=False, requester={'address': '0x' + 'c' * 64, 'level': 'contact'})
    assert 'To Do' not in ask_user(guest, QUESTION, OPTIONS) and task_records.listing(book) == []

    bare = tmp_path / 'bare'
    bare.mkdir()
    assert 'To Do' not in ask_user(hosted(bare, Verdict('ask'), io=False), QUESTION, OPTIONS)


def test_a_scheduled_or_channel_turn_has_the_hosts_trust_agent(tmp_path):
    """Those turns got a bare agent, so the owner's rules never answered where nobody can be asked."""
    import inspect

    from connectonion.network.host import server
    from connectonion.network.trust import TrustAgent

    trust, made = TrustAgent('careful', co_dir=tmp_path), type('Agent', (), {})
    agent = server._with_trust(lambda: made(), trust)()
    assert agent._host_trust is trust and agent._host_trust_dir == trust._co_dir

    source = inspect.getsource(server.host)
    for lifespan in ('create_schedule_lifespan', 'create_inbox_lifespan'):
        assert 'co_dir, unattended, storage' in source.split(f'{lifespan}(')[1][:80]


def test_the_reader_is_told_which_card_is_an_agents(book, agent):
    ask_user(agent, QUESTION, OPTIONS)

    assert task_questions.pending(book)[0]['from_agent'] is True
