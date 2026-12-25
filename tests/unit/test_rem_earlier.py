"""A reply draft and a task start with what the owner decided before (#4165). Invented people and decisions only."""
import json

import pytest

from connectonion.rem import drafts, earlier, tasks
from connectonion.rem.config import prepare, read_config
from connectonion.rem.files import Notebook, read_json

PILOT = ("# Who reviews a pilot before it goes to a client\n\nMara reviews every pilot first: “she knows the client's setup.” [1]\n\n"
         "## Why\nTwo pilots went out with the wrong units.\n\n## Sources\n- [1] codex:s1:4\n")
ROOM = "# Which room the club uses\n\nThe small one. [1]\n\n## Why\nIt is quieter.\n\n## Sources\n- [1] codex:s2:1\n"
EARLY = "# Send a pilot review within a week\n\nLate reviews cost more than short ones.\n\nDrawn from:\n- [Hidden](../decisions/pilot.md)\n"


@pytest.fixture
def book(tmp_path):
    prepare(tmp_path)
    return Notebook(tmp_path)


def row(**extra):
    return {'id': 'a' * 32, 'to': 'fern@example.test', 'subject': 'Re: Pilot review',
            'obligations': [{'record': 'people/fern.md', 'text': 'You owe Fern a pilot review.'}],
            'material': [{'source': 'gmail:one', 'message': {'body': 'Who reviews the pilot before the client sees it?'}}], **extra}


def drafted(book, answer):
    task = drafts.prepare(book.root, row(), read_config(book.root), directory=book.root)
    value = {'body': 'Mara will look at it first.', 'sources': ['gmail:one'], **answer}
    return read_json(book.root / 'reply-material.json', {}), drafts.check(task, {'result': json.dumps(value)})


def test_only_pages_that_share_more_than_one_word_match_and_each_says_what_was_decided(book):
    book.write('decisions/pilot.md', PILOT)
    book.write('decisions/room.md', ROOM)
    book.write('principles/early.md', EARLY)

    found = {item['page']: item['said'] for item in earlier.matching(book.root, 'Fern asks who does the pilot review for the client')}

    assert set(found) == {'decisions/pilot.md', 'principles/early.md'}
    assert found['decisions/pilot.md'].startswith('Who reviews a pilot before it goes to a client: Mara reviews every pilot first')
    assert found['principles/early.md'] == 'Send a pilot review within a week: Late reviews cost more than short ones.'
    assert 'wrong units' not in str(found) and 'codex:s1' not in str(found) and 'Hidden' not in str(found)
    assert earlier.matching(book.root, 'Which day is the club dinner?') == []


def test_five_pages_at_most_and_a_long_one_is_cut_at_a_word(book):
    for number in range(8):
        book.write(f'decisions/pilot-{number}.md', PILOT.replace('Mara reviews', 'Mara reviews ' + 'and checks ' * 60))
    found = earlier.matching(book.root, 'Who reviews the pilot for the client?')
    assert len(found) == earlier.MOST
    assert all(len(item['said']) <= earlier.SAID_CHARS + 2 and item['said'].endswith(' …') for item in found)


@pytest.mark.parametrize('page', [
    PILOT.replace('\n## Sources', '\n## Uncertainties\n- Speaker unverified.\n\n## Sources'),
    PILOT.replace('\n## Why', '\n- Tags: personal [1]\n\n## Why'),
])
def test_a_page_that_is_private_or_that_nobody_could_tie_to_the_owner_is_never_shown(book, page):
    book.write('decisions/pilot.md', page)
    assert earlier.matching(book.root, 'Who reviews the pilot for the client?') == []


def test_a_draft_that_follows_an_earlier_decision_names_it_and_waits_for_the_owner(book, monkeypatch):
    book.write('decisions/pilot.md', PILOT)
    monkeypatch.setattr(drafts, '_check_send', lambda *a: 'now')

    material, draft = drafted(book, {'based_on': ['decisions/pilot.md']})

    assert [item['page'] for item in material['earlier']] == ['decisions/pilot.md']
    assert draft['based_on'] == ['decisions/pilot.md'] and draft['send'] == 'owner'


@pytest.mark.parametrize('said', [None, [], 'decisions/pilot.md', ['decisions/made-up.md'], [{'page': 'decisions/pilot.md'}]])
def test_a_page_the_writer_was_not_shown_is_no_basis_and_changes_nothing(book, monkeypatch, said):
    book.write('decisions/pilot.md', PILOT)
    monkeypatch.setattr(drafts, '_check_send', lambda *a: 'now')

    _, draft = drafted(book, {'based_on': said})

    assert 'based_on' not in draft and draft['send'] == 'now'


def test_with_no_matching_decision_the_material_is_as_before(book):
    book.write('decisions/room.md', ROOM)
    material, draft = drafted(book, {})
    assert 'earlier' not in material and 'based_on' not in draft


OUTCOME = {'keys': ['people/fern.md#pilot'], 'record': 'people/fern.md', 'title': 'Fern Vale',
           'text': 'You owe Fern a pilot review for the client.', 'task': {'prompt': 'Prepare the review.'}}


def test_a_task_reads_the_decisions_that_match_and_is_told_to_name_them(book):
    book.write('decisions/pilot.md', PILOT)

    receipt = tasks.reserve(book.root, OUTCOME)

    prompt = tasks._prompt(receipt)
    assert '- decisions/pilot.md: Who reviews a pilot before it goes to a client: Mara reviews every pilot first' in prompt
    assert 'name its page in the report' in prompt and prompt.index('decisions/pilot.md') < prompt.index('Done means')


def test_a_task_with_no_matching_decision_reads_no_new_words(book):
    receipt = tasks.reserve(book.root, OUTCOME)
    assert 'earlier' not in receipt and 'decided before' not in tasks._prompt(receipt)


def test_the_owners_answer_to_a_bot_goes_as_it_is(book):
    book.write('decisions/pilot.md', PILOT)
    receipt = tasks.reserve(book.root, {**OUTCOME, 'continuation': {'answer_q': '1'}})
    assert 'earlier' not in receipt
