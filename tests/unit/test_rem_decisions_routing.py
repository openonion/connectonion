"""#2997: choices made by mail or chat reach Abstract, and a rule the owner stated is filed as a principle."""

from pathlib import Path

import pytest

from connectonion.rem import runner
from connectonion.rem.captured_decisions import material, pending_count
from connectonion.rem.config import default_config, prepare
from connectonion.rem.files import Notebook, read_json

pytestmark = pytest.mark.usefixtures('rem_clock')
RULE = 'From now on, always send invoices from the company account.'
SOURCE = 'codex:fixture:9'


@pytest.fixture
def book(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('TMPDIR', str(home))
    root = tmp_path / 'notebook'
    prepare(root)
    return Notebook(root)


def _person(book, history):
    book.write('people/ada.md', f'# Ada\n\n## History\n{history}\n\n## Sources\n- [1] {SOURCE}\n')


def test_an_owner_quoted_history_line_on_a_person_page_is_offered_to_abstract(book):
    """Abstract read only sessions and projects; mail and chat choices sit on person pages."""
    _person(book, f'- 2026-11-10: set how invoices go out: “{RULE}” [1]\n- 2026-11-09: met for lunch [1]')
    assert pending_count(book) == 1  # the unquoted line costs no model turn
    items = material(book)
    assert [item['record'] for item in items] == ['people/ada.md']
    assert RULE in items[0]['text'] and 'met for lunch' not in items[0]['text']
    assert items[0]['sources'] == [SOURCE]


def test_a_person_page_without_owner_quotes_offers_nothing(book):
    _person(book, '- 2026-11-09: met for lunch [1]')
    assert pending_count(book) == 0 and material(book) == []


def _abstract(book, page):
    prepared = runner.prepare(book, material(book), default_config(), stage='abstract',
                              directory=book.root / 'task', native=True)
    Notebook(Path(prepared['task_root'])).write('principles/invoices.md', page)
    return prepared


STATED = f'''# Invoices go out from the company account

The owner set this for every future invoice. “{RULE}” [1]

Scope: every invoice, whoever it is for.

## Sources
- [1] {SOURCE} — originating page: `people/ada.md`.
'''


def test_a_stated_principle_is_written_from_its_one_captured_line(book):
    _person(book, f'- 2026-11-10: set how invoices go out: “{RULE}” [1]')
    prepared = _abstract(book, STATED)
    runner.check(prepared, {}, native=True)
    assert book.exists('principles/invoices.md')
    assert read_json(Path(prepared['directory']) / 'review.json', {})['accepted'] == ['principles/invoices.md']


@pytest.mark.parametrize('page,reason', [
    (STATED.replace(f'“{RULE}” [1]', 'Invoices should come from the company.'), "owner's words"),
    (STATED.replace(RULE, 'Always send invoices from my personal account.'), "owner's words"),
    ('# Invoices go out from the company account\n', 'numbered evidence'),
])
def test_a_principle_not_drawn_from_decisions_needs_the_owners_captured_words(book, page, reason):
    """Until #2997 a principles/ page had no review at all: a bare title was accepted."""
    _person(book, f'- 2026-11-10: set how invoices go out: “{RULE}” [1]')
    prepared = _abstract(book, page)
    with pytest.raises(runner.RunFailed):
        runner.check(prepared, {}, native=True)
    assert not book.exists('principles/invoices.md')
    refused = read_json(Path(prepared['directory']) / 'review.json', {})['refused']
    assert refused[0]['record'] == 'principles/invoices.md'
    assert reason in ' '.join(refused[0]['errors'])


def test_an_inferred_principle_drawn_from_three_decisions_keeps_its_old_shape(book):
    _person(book, f'- 2026-11-10: set how invoices go out: “{RULE}” [1]')
    page = '# Measure, do not trust\n\nDrawn from:\n' + ''.join(
        f'- [{name}](../decisions/{name}.md)\n' for name in ('a', 'b', 'c'))
    assert not runner.stated_principle('principles/measure.md', page)
    assert runner.stated_principle('principles/invoices.md', STATED)


def test_unquoted_person_history_is_not_counted_as_a_skipped_capture(book):
    from connectonion.rem.captured_decisions import skipped_counts
    _person(book, '- 2026-11-09: met for lunch [1]\n- 2026-11-08: “an unbound quote”')
    counts = skipped_counts(book)
    assert counts['no_quote'] == 0 and counts['no_source'] == 1
