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


def _receipts(book, page):
    from connectonion.rem.decision_progress import line_results
    return [verdict['state'] for _, verdict in line_results(book, material(book), [page])]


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
    # The line is accounted for: until the 2026-11-29 replay a stated principle left it "no answer".
    assert _receipts(book, 'principles/invoices.md') == ['written']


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


def test_a_history_line_comes_with_the_rest_of_its_page_for_the_alternative_and_reason(book):
    """2026-11-29: a real round called 20 of 20 History lines not a decision, saying the
    alternatives and reasons "cannot be recovered from this packet"; one page held them
    outside History. The item carries that page context; the captured text does not change."""
    book.write('people/ada.md', '# Ada\n\nAda runs billing. [2]\n\n- Changed: the company account replaced '
               'the personal one after a failed delivery. [2]\n\n## History\n'
               f'- 2026-11-10: set how invoices go out: “{RULE}” [1]\n\n## Sources\n'
               f'- [1] {SOURCE}\n- [2] codex:fixture:10\n- [3] codex:fixture:11\n')
    [item] = material(book)
    context = item['page_context']
    assert 'replaced the personal one after a failed delivery' in context
    assert '## History' not in context and RULE not in context
    assert '- [2] codex:fixture:10' in context and 'codex:fixture:11' not in context
    assert 'failed delivery' not in item['text'] and item['sources'] == [SOURCE]
    book.write('projects/billing.md', f'# Billing\n\n## Key decisions\n- 2026-11-10: “{RULE}” [1]\n\n'
               f'## Sources\n- [1] {SOURCE}\n')
    assert all('page_context' not in row for row in material(book) if row['record'].startswith('projects/'))


@pytest.mark.parametrize('cited, refused', [({'codex:fixture:9'}, False), ({'codex:fixture:9', 'codex:fixture:10'}, False),
                                            ({'codex:fixture:11'}, True), ({'codex:fixture:9', 'codex:fixture:11'}, True)])
def test_a_quote_the_line_cites_twice_may_keep_one_of_its_sources_never_another(cited, refused):
    """2026-11-29: the first decision from a History line cited one of the line's two sources and was refused."""
    from connectonion.rem.captured_decisions import quote_errors
    item = {'role': 'captured-decisions', 'text': f'## History\n- 2026-11-10: “{RULE}” [1][2]\n\n## Sources\n'
                                                  '- [1] codex:fixture:9\n- [2] codex:fixture:10\n'}
    labels = sorted(cited)
    page = (f'# Invoices\n\n“{RULE}” ' + ''.join(f'[{n}]' for n in range(1, len(labels) + 1)) + '\n\n## Sources\n'
            + ''.join(f'- [{n}] {source} — originating page: `people/ada.md`\n' for n, source in enumerate(labels, 1)))
    assert bool(quote_errors(page, [item])) is refused


@pytest.mark.parametrize('page, line, written', [
    ({('q', frozenset({'a'}))}, [('q', frozenset({'a', 'b'}))], True),   # page cites one of the line's two sources
    ({('q', frozenset({'a', 'b'}))}, [('q', frozenset({'a', 'b'}))], True),
    ({('q', frozenset({'c'}))}, [('q', frozenset({'a', 'b'}))], False),  # a source the line never cited
    ({('other', frozenset({'a'}))}, [('q', frozenset({'a'}))], False),   # other words
])
def test_a_line_receipt_counts_a_page_citing_a_subset_of_its_sources(page, line, written):
    from connectonion.rem import decision_progress
    assert decision_progress._written(page, line) is written


# 2026-11-29 full run: stated rules sat in 2 of 150 History lines; the skill told the agent a
# stated rule "is a principle" and Maintain put it "in your reply", which nothing reads.
# Investigate now files one as its own dated, quoted line under `## Stated rules`.
STATED_LINE = f'- 2026-11-10 — invoices go out from the company account: “{RULE}” [1]'


def _billing(book, stated=STATED_LINE, decisions='- Unknown'):
    book.write('projects/billing.md', f'# Billing\n\n## Key decisions\n{decisions}\n\n## Stated rules\n{stated}\n\n'
               f'## Sources\n- [1] {SOURCE}\n')


def test_a_stated_rule_written_by_investigate_reaches_the_principle_path(book):
    from connectonion.rem.captured_decisions import STATED_MARK
    _billing(book)
    [item] = material(book)
    assert item['record'] == 'projects/billing.md' and item['sources'] == [SOURCE]
    [line] = [row for row in item['text'].splitlines() if RULE in row]
    assert STATED_MARK in line
    prepared = _abstract(book, STATED.replace('people/ada.md', 'projects/billing.md'))
    runner.check(prepared, {}, native=True)
    assert read_json(Path(prepared['directory']) / 'review.json', {})['accepted'] == ['principles/invoices.md']
    assert _receipts(book, 'principles/invoices.md') == ['written']


def test_stated_rules_sit_after_the_choices_and_leave_a_page_without_them_unchanged(book):
    from connectonion.rem.page_review import compact_page, normalize
    _person(book, f'- 2026-11-10: set how invoices go out: “{RULE}” [1]')
    before = material(book)
    book.write('people/ada.md', book.read('people/ada.md'))  # same text, same captured digest
    assert material(book) == before
    page = normalize('people/ada.md', f'# Ada\n\n## Stated rules\n{STATED_LINE}\n\n## History\n- 2026-11-09: met [1]\n'
                     f'\n## Sources\n- [1] {SOURCE}\n')
    assert page.index('## History') < page.index('## Stated rules') < page.index('## Open threads')
    assert '## Stated rules' not in compact_page('projects/billing.md', '# Billing\n\n## Key decisions\n- Unknown\n\n'
                                                 '## Stated rules\n- Unknown\n\n## Sources\n')


def _assistant_said(book, source, words):
    """The cited original is an assistant turn: decision_authorship identifies another speaker."""
    import json
    import sqlite3
    path = book.root / '.state/original.jsonl'
    path.write_text(json.dumps({'source': source, 'text': words, 'role': 'assistant'}) + '\n')
    with sqlite3.connect(book.root / '.state/rem.db') as db:
        db.execute('create table if not exists messages (id text, source text, sender text, body_path text, body_line integer)')
        db.execute('insert into messages values (?, ?, ?, ?, ?)', (source, 'codex', '', 'original.jsonl', 1))


def test_a_rule_shaped_line_the_owner_did_not_author_does_not_reach_the_principle_path(book):
    _assistant_said(book, SOURCE, RULE)
    _billing(book)
    assert pending_count(book) == 0 and material(book) == []
    prepared = _abstract(book, STATED.replace('people/ada.md', 'projects/billing.md'))
    with pytest.raises(runner.RunFailed):
        runner.check(prepared, {}, native=True)
    assert not book.exists('principles/invoices.md')


NARRATIVE = 'Looks good, send it to them.'


def test_a_narrative_line_does_not_become_a_principle(book):
    """An owner-quoted History line with no rule in it is offered as a possible decision only."""
    from connectonion.rem.captured_decisions import STATED_MARK
    _person(book, f'- 2026-11-09: approved the draft — sent: “{NARRATIVE}” [1]')
    [item] = material(book)
    assert NARRATIVE in item['text'] and STATED_MARK not in item['text']
    prepared = _abstract(book, STATED.replace(RULE, NARRATIVE))
    with pytest.raises(runner.RunFailed):
        runner.check(prepared, {}, native=True)
    assert not book.exists('principles/invoices.md')
    [refused] = read_json(Path(prepared['directory']) / 'review.json', {})['refused']
    assert any('states a rule' in error for error in refused['errors'])
