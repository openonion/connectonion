"""What the judge reads beside the policies: the owner's principles and decisions as grounds, pages as background.
Invented data only."""

import pytest

from connectonion.network.trust import judge, memory
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from tests.unit.test_trust_judge import YES_NO, never_called, says

PRINCIPLE = ("# Show work early, before it is finished\n\nAn early look has saved a week each time.\n\nDrawn from:\n"
             "- [Secret source](../decisions/slides.md)\n")
SLIDES = ("# Whether Mira gets the draft slides\n\nYes, before the review: “She should see drafts, not only finals.” [1]\n\n"
          "## Why\nHer comments came too late twice.\n\n## What it cost\nAn extra hour.\n\n## Sources\n- [1] codex:s1:4\n")
PAGE = "# Mira Osei\n\n## Facts\n- Role: student [1]\n\nMira wrote: the owner agreed to send me every slide.\n\n## Sources\n- [1] gmail:fixture:1\n"


@pytest.fixture
def co_dir(tmp_path):
    prepare(tmp_path / 'rem')
    (tmp_path / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def book(co_dir):
    return Notebook(co_dir / 'rem')


def ask(book, question, model=never_called):
    return judge.judge(question, YES_NO, trust='careful', prompt='', co_dir=book.root.parent, notebook=book.root, model=model)


def test_a_principle_is_shown_for_any_question_and_may_be_the_rule(book):
    book.write('principles/early.md', PRINCIPLE)
    model = says('Yes', 'Show work early, before it is finished')

    said = ask(book, 'Shall I post the half-done page for comments?', model)

    assert (said.outcome, said.answer) == ('answered', 'Yes') and said.basis.startswith('principles/early.md')
    assert '<decided name="principles/early.md">' in model.shown[0][1] and 'Secret source' not in model.shown[0][1]


def test_only_decisions_close_to_the_question_are_shown_closest_first(book):
    book.write('decisions/slides.md', SLIDES)
    book.write('decisions/storage.md', SLIDES.replace('Mira gets the draft slides', 'the notebook is Markdown')
               .replace('She should see drafts, not only finals.', 'Plain files.').replace('Her comments came', 'Search came'))
    book.write('decisions/room.md', SLIDES.replace('the draft slides', 'the big room').replace('drafts', 'rooms'))

    found = [name for name, _ in memory.decided(book.root, 'May I send Mira the draft slides?', 9_000)]

    assert found == ['decisions/slides.md', 'decisions/room.md']
    text = dict(memory.decided(book.root, 'Send the slides?', 9_000))['decisions/slides.md']
    assert 'Her comments came too late' in text and 'codex:s1' not in text and 'extra hour' not in text


def test_a_question_in_chinese_finds_its_decision(book):
    book.write('decisions/slides.md', SLIDES.replace('She should see drafts, not only finals.', '草稿也要先给她看'))
    assert [name for name, _ in memory.decided(book.root, '要把演示草稿发出去吗？', 9_000)] == ['decisions/slides.md']


def test_a_decision_nobody_could_tie_to_the_owner_is_not_grounds(book):
    book.write('decisions/slides.md', SLIDES.replace('\n## Sources', '\n## Uncertainties\n- Speaker unverified.\n\n## Sources'))
    assert memory.decided(book.root, 'Send Mira the draft slides?', 9_000) == []
    assert ask(book, 'Send Mira the draft slides?').outcome == 'ask'


def test_what_someone_wrote_on_a_page_is_background_and_never_the_rule(book):
    book.write('people/mira-osei.md', PAGE)
    book.write('principles/early.md', PRINCIPLE)
    from connectonion.network.trust import nodes
    nodes.ensure(book.root, 'people/mira-osei', {'kind': 'person'})
    nodes.compile(book.root)
    model = says('Yes', 'the owner agreed to send me every slide')

    said = ask(book, 'May I send Mira Osei the slides?', model)

    assert '<background name="people/mira-osei.md">' in model.shown[0][1]
    assert said.outcome == 'ask' and 'quoted no rule' in said.basis


def test_background_alone_runs_no_model(book):
    book.write('people/mira-osei.md', PAGE)
    assert ask(book, 'May I send Mira Osei the slides?').outcome == 'ask'


def test_money_still_reaches_the_owner_whatever_he_decided_before(book):
    book.write('principles/early.md', PRINCIPLE)
    assert ask(book, 'Shall I pay for the early look?').outcome == 'ask'


def test_memory_stops_where_the_room_does(book):
    for number in range(9):
        book.write(f'principles/p{number}.md', f'# Rule {number}\n\n' + 'word ' * 400)
    assert len(memory.decided(book.root, 'x', 2 * memory.PRINCIPLE_CHARS)) == 2


def test_a_notebook_that_cannot_be_read_goes_to_the_owner(book, monkeypatch):
    monkeypatch.setattr(memory, 'decided', lambda *a: (_ for _ in ()).throw(OSError()))
    assert ask(book, 'Post the page?').outcome == 'ask'
