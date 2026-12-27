"""One owner's live and remote pages count the same work as the CLI."""
import json
import re

from rich.text import Text

from connectonion.cli.commands.rem_status import _waiting
from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json
from test_rem_reader import _run_reader_js
from test_rem_today import reader_functions


def waiting_views(payload):
    # Render the three real views. Stand-ins cover the DOM sinks, other pages,
    # and unrelated widgets. Counts, task rows, actions and snapshot copy stay real.
    functions = reader_functions(
        'overview', 'taskView', 'renderRail', 'threadCounts', 'connectionTasks',
        'connectionTaskRow', 'connectionAction', 'sourceFixButton', 'waitingCount',
        'hiddenWaiting', 'snapshotLine', 'liveReaderLine', 'weeklyPagesFold')
    return _run_reader_js(functions + '\nconst REM = ' + json.dumps(payload) + r""";
      const noop = () => null, list = () => [], always = () => true;
      const cells = {}, main = {appendChild: n => main.html += n, append: noop,
        replaceChildren: (...nodes) => main.html = nodes.join('')};
      const document = {querySelector: noop, getElementById: id => id === 'main' ? main :
        (cells[id] ||= {replaceChildren: (...nodes) => cells[id].html = nodes.join('')})};
      const el = (tag, attrs, children = []) =>
        '<' + tag + ' class="' + (attrs.class || '') + '">' + (attrs.text ?? children.join('')) + '</' + tag + '>';
      const liveHere = () => REM.live, threadEntries = () => REM.today_queue.map(row => ({row,t:{dir:row.bucket}}));
      const taskQuestionSection = noop, label = key => key, icon = noop;
      const whyNotes = list, sentNote = noop, todayCrumb = noop, waitingVisible = always, waitingOnYou = always;
      const inBacklog = noop, waitingEntries = entries => entries.filter(waitingOnYou), newestWaiting = noop, isDone = noop, answered = noop, agentBusy = noop;
      const openSessionDone = new Set(), doneKey = noop, waitingRow = () => '<li>Thread</li>';
      const dressTodoRow = row => row, todoMarkClosed = () => false;
      const agendaEntries = list, agOnDay = list, agToday = noop, calendarDay = noop, agTime = noop, fmtTime = noop;
      const todayCal = {}, homeMeetings = noop, homeNightResults = noop, weekChanges = list;
      const railPlace = x => x, railPlaces = () => [['open']], railCell = (...args) => args.at(-1);
      const railHas = noop, railMore = list, fitRail = noop, renderRailEnd = noop, renderTabbar = noop;
      const renderLangToggle = noop, renderPrivacyControl = noop, renderDisplayMenu = noop, renderSettings = noop;
      const byPath = noop, route = () => ({}), openHref = noop, markedDone = noop, approvalUndoBar = noop;
      overview();
      const home = main.html;
      renderRail('today');
      main.html = '';
      taskView('open');
      console.log(JSON.stringify([home, cells.nav.html, main.html]));
    """)


def test_live_and_remote_waiting_counts_and_recovery_match_cli(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setenv('GOOGLE_ACCESS_TOKEN', 'fixture')
    monkeypatch.setenv('GOOGLE_SCOPES', 'gmail.readonly calendar.readonly')
    write_json(state_path(tmp_path, 'source_reads.json'), {'gmail': {'code': 'reauth_required'}})
    Notebook(tmp_path).write('people/fern.md', '# Fern\n\n## Open threads\n- You owe Fern a review.\n')
    full = reader.snapshot(tmp_path, local=True)
    cli = Text.from_markup(' '.join(_waiting(tmp_path, None))).plain
    assert '2 of 2 open items' in cli

    for live in (True, False):
        page = reader._page(full, live=live, compact=not live, query_pages=not live)
        payload = json.loads(re.search(r'^const REM = (.*);$', page, re.M)[1])
        home, rail, todo = waiting_views(payload)
        assert '2 need your attention' in home and 'All to-dos (2)' in home
        assert 'class="n waiting">2<' in rail
        assert 'class="bau-dir-n">2<' in todo
        for view in (home, todo):
            assert view.index('source-quiet-line') < view.index('<li>Thread')
            assert ('Reconnect Gmail' if live else 'Gmail · Expired') in view and 'co auth' not in view
            assert ('<button class="link-btn source-quiet-fix">' in view) == live
            assert ('View connection' in view) != live
        assert ('This is a snapshot' in todo) != live
