from datetime import date

from connectonion.rem import today
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from test_rem_reader import _run_reader_js
from test_rem_today_3603 import _functions


def test_waiting_counterpart_and_thirty_day_boundary(tmp_path):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    for path, name, day in [('projects/docs-site.md', 'Docs Site', '11-20'),
                            ('people/mara.md', 'Mara', '11-12'),
                            ('orgs/fernhill.md', 'Fernhill', '11-11')]:
        book.write(path, f'# {name}\n\n## Open threads\n- You asked {name} for a quote since 2026-{day}.\n')
    book.write('people/mara.md', book.read('people/mara.md') +
               '- You asked Docs Site to fix the compiler.\n- You asked #docs to update the guide.\n')
    book.write('projects/docs-site.md', book.read('projects/docs-site.md') + '- You asked Fernhill for a new estimate.\n')
    rows = today.queue(tmp_path, as_of=date(2026, 12, 12))
    assert next(r for r in rows if 'compiler' in r['text'])['bucket'] == 'other'
    assert next(r for r in rows if '#docs' in r['text'])['bucket'] == 'other'
    genuine = next(r for r in rows if 'estimate' in r['text'])
    assert genuine['counterpart'] == 'orgs/fernhill.md' and genuine['bucket'] == 'theirs'
    rows.remove(genuine)
    assert {row['title']: row['bucket'] for row in rows if row['bucket'] in ('backlog', 'theirs')} == {
        'Mara': 'theirs', 'Fernhill': 'backlog'}


def test_headline_and_fallback_in_list_and_results():
    result = _run_reader_js(_functions('waitingTitle', 'homeNightResults') + """
      const entryPrivacyLevel = () => '', openDisplayTitle = e => ({title:e.t.text}), agToday = () => '2026-12-12',
        agDay = () => '2026-12-11', calendarDay = at => at.slice(0,10), localHour = () => 6,
        isDone = e => e.row.outcome.kind === 'already_handled', preparedReply = () => true,
        REM = {as_of:'2026-12-12T09:00:00Z'}, el = (_,attrs,kids) => kids || attrs.text,
        waitingSubject = (_,title) => title, openHref = () => '', openItemId = () => '';
      const entries = ['already_handled','prepared'].map((kind,i) => ({
        row:{headline:i ? '' : 'Mara wants the budget', outcome:{kind,prepared_at:'2026-12-12T06:00:00Z'}},
        t:{text:'Old detail'}}));
      console.log(JSON.stringify([entries.map(waitingTitle),homeNightResults(entries)]));
    """)
    assert result[0] == ['Mara wants the budget', 'Old detail']
    assert [row[-1] for row in result[1][1]] == result[0]


def test_night_metadata_preserves_detail_key_and_language(tmp_path):
    from connectonion.rem import census, headlines, threads
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'languages': {'languages': ['zh'], 'english_terms': []}}})
    page = 'people/mara.md'
    detail = 'You owe Mara a signed contract [1].'
    book = Notebook(tmp_path)
    book.write(page, '# Mara\n\n## Open threads\n- ' + detail +
               '\n  <!-- headline[zh]: 你答应给 Mara 发签好的合同 -->\n- You owe Mara the budget [2].\n')
    assert '<!-- headline[zh]: SENTENCE -->' in headlines.page_note(tmp_path)
    rows = {row['text']: row for row in today.queue(tmp_path)}
    assert rows[detail]['headline'] == '你答应给 Mara 发签好的合同'
    assert rows[detail]['key'] == threads.done_key(page, detail)
    assert rows['You owe Mara the budget [2].']['headline'] == ''
    assert not headlines.page_headlines(book.read(page), 'en')
    assert census.threads(book.read(page)) == [detail, 'You owe Mara the budget [2].']


def test_backfill_dry_run_validated_batches_and_retry(tmp_path, monkeypatch):
    import json
    import pytest
    from connectonion.rem import headlines, runner
    from connectonion.rem.files import RemError
    prepare(tmp_path)
    book = Notebook(tmp_path)
    page = 'people/mara.md'
    original = '# Mara\n\n## Open threads\n' + ''.join(f'- You owe Mara report {n}.\n' for n in range(3))
    book.write(page, original)
    calls = []

    def run(directory, prompt, config, stage):
        inputs = json.loads((directory / 'items.json').read_text())
        calls.append(len(inputs))
        answers = {i: row['detail'] for i, row in inputs.items()} if len(calls) != 2 else {}
        (directory / 'headlines.json').write_text(json.dumps(answers))

    monkeypatch.setattr(headlines, 'BATCH', 2)
    monkeypatch.setattr(runner, 'run_task', run)
    assert headlines.backfill(tmp_path)['pending'] == 3 and not calls
    with pytest.raises(RemError, match='every input ID'):
        headlines.backfill(tmp_path, write=True)
    assert headlines.backfill(tmp_path, write=True)['written'] == 1
    assert headlines.backfill(tmp_path)['pending'] == 0
    assert calls == [2, 1, 1] and book.read(page) == original


def test_real_help_passes_cli_audit():
    from typer.testing import CliRunner
    from connectonion.cli import audit
    from connectonion.cli.main import app
    name = 'co rem headlines'
    output = CliRunner().invoke(app, ['rem', 'headlines', '--help'])
    page = audit.Page(output.exit_code, output.stdout)
    assert audit.check(name, page, {name: page}) == []
