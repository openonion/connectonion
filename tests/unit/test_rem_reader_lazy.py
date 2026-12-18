"""Today works without loading the notebook's full records or conversations."""

import json
from datetime import date, timedelta
import re
import shutil
import subprocess

import pytest

from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.reader import TEMPLATE, render
from test_rem_reader import _run_reader_js

# The detail loader and the cache reset it shares with the page loader (#3699).
LOADER = r'function offlineDetails\(.*?\n\}\nfunction loadDetails\(.*?\n\}\n// Everything worked out.*?\nfunction forgetDerived\(.*?\n\}'


def test_inline_detail_waits_for_document_and_preserves_queue_state():
    function = re.search(LOADER, TEMPLATE.read_text(), re.S)[0]
    result = _run_reader_js(function + r'''
      const current = {path: 'people/alice.md', text: 'Queue projection', readLanguage: 'zh',
        original: 'Untranslated queue projection', shown: 'zh'};
      const REM = {records: [current], drafts: [{id: 'edited', body: 'Edited on Today'}],
        today_queue: [], threads: {promise: {state: 'done'}}, ignored_senders: {'ignored@example.test': true},
        owner_language: 'zh', as_of: '2026-11-26T12:00:00Z',
        source_context: {'gmail:queue': {excerpt: 'Queue evidence'}}};
      let detailLoad = null, detailReady = false, ready, parsed = false;
      const KNOWN = new Map(), FACTS = new Map(), PARSED_FACTS = new Map(), SESSION_TEXT = new Map();
      let PEOPLE_BY_ADDRESS = new Map();
      const document = {readyState: 'loading', addEventListener(name, callback) {ready = callback;},
        getElementById() {parsed = true; return {textContent: JSON.stringify({
          records: [{path: current.path, text: 'Full fictional prose', translations: {zh: '全文'}}],
          drafts: [{id: 'old', body: 'Older draft'}],
          today_queue: [{key: 'promise'}], threads: {}, ignored_senders: {},
          owner_language: 'en', as_of: '2026-11-26T11:00:00Z',
          graph: {nodes: ['alice']},
          source_context: {'gmail:other': {excerpt: 'Full evidence'}}})};}};
      (async () => {
        const pending = loadDetails(), before = parsed;
        ready(); await pending;
        console.log(JSON.stringify({before, detailReady, text: current.text,
          language: current.readLanguage, sameRecord: REM.records[0] === current,
          original: current.original ?? null, shown: current.shown,
          body: REM.drafts[0].body, contexts: Object.keys(REM.source_context).sort(),
          queue: REM.today_queue, threads: REM.threads, ignored: REM.ignored_senders,
          ownerLanguage: REM.owner_language, asOf: REM.as_of, graph: REM.graph}));
      })();
    ''')
    assert result == {'before': False, 'detailReady': True, 'text': 'Full fictional prose',
                      'language': 'zh', 'sameRecord': True, 'original': None, 'shown': '',
                      'body': 'Edited on Today',
                      'contexts': ['gmail:other', 'gmail:queue'],
                      'queue': [], 'threads': {'promise': {'state': 'done'}},
                      'ignored': {'ignored@example.test': True}, 'ownerLanguage': 'zh',
                      'asOf': '2026-11-26T12:00:00Z', 'graph': {'nodes': ['alice']}}


def test_full_snapshot_does_not_parse_a_deferred_payload():
    template = TEMPLATE.read_text()
    function = re.search(LOADER, template, re.S)[0]
    readiness = re.search(r'let detailLoad = .*?;', template)[0]
    assert _run_reader_js('const REM = {};\n' + readiness + '\n' + function + r'''
      loadDetails().then(() => console.log(JSON.stringify('ready')));
    ''') == 'ready'


def test_offline_startup_finishes_details_without_navigation():
    template = TEMPLATE.read_text()
    loader = re.search(LOADER, template, re.S)[0]
    startup = template[template.index('Promise.all([readerStorage('):].split('</script>')[0]
    result = _run_reader_js(loader + r'''
      const REM = {records: [], drafts: [], threads: {}, source_context: {}};
      const ORG_COLUMNS = [];
      let orgTableColumns;
      let detailLoad = null, detailReady = false, peopleColumns,
        pendingThreads, threadStates, notebookThreads, notDoneKeys;
      const KNOWN = new Map(), FACTS = new Map(), PARSED_FACTS = new Map(), SESSION_TEXT = new Map();
      let PEOPLE_BY_ADDRESS = new Map();
      const location = {protocol: 'file:'};
      const document = {readyState: 'complete', documentElement: {dataset: {}},
        getElementById() {return {textContent: JSON.stringify({records: [], logs: [], source_context: {}})};}};
      const readerStorage = () => Promise.resolve(null);
      const PRIVACY_LEVELS = ['all', 'cover', 'public'], privacyDefault = () => 'cover', setPrivacy = () => {};  // #2840
      const peopleColumnKeys = () => [];
      const doneStorageKey = () => 'done', threadStorageKey = () => 'threads', notDoneStorageKey = () => 'not-done', keptOpenStorageKey = () => 'kept-open';
      const reconcileThreads = () => Promise.resolve();
      const frames = [];
      function render() {frames.push({ready: detailReady, logs: Array.isArray(REM.logs)});}
      function redraw() {render();}   // the reader's redraw keeps open sections; here a frame is a frame
    ''' + 'const startup = ' + startup + r'''
      startup.then(() => console.log(JSON.stringify(frames)));
    ''')
    assert result[0] == {'ready': False, 'logs': False}
    assert result[-1] == {'ready': True, 'logs': True}


@pytest.mark.parametrize("language", ["en", "zh"])
def test_today_renders_a_usable_first_row_without_parsing_detail(tmp_path, monkeypatch, language):
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    prepare(tmp_path)
    monkeypatch.setattr('connectonion.rem.connections.connections', lambda *a, **kw: [])
    # Ten days late: overdue and red, not yet the stale promise Today only asks about (STALE_DAYS).
    late = (date.today() - timedelta(days=10)).isoformat()
    Notebook(tmp_path).write('people/alice.md', f'''# Alice
## Facts
- Email: alice@example.test
## Open threads
- You owe Alice feedback by {late} [1].
## Sources
- [1] gmail:fixture — feedback request
''')
    page = render(tmp_path, local=True)
    script = re.search(r'<script>\s*"use strict";(.*?)</script>', page, re.S)[1]
    script = script[:script.index('document.addEventListener("keydown"')]
    # Exercise the actual Today renderer with only its DOM construction stubbed.
    # No detail element or fetch exists: an eager parse/request fails this test.
    script = 'const window = {};\n' + script + r'''
      function el(tag, attrs = {}, children = []) {
        return {tag, ...attrs, children: children.filter(x => x != null),
          innerHTML: attrs.html || '',
          classList: {add() {}, toggle() {}, contains() {return false;}}, setAttribute() {},
          style: {}, dataset: {}, addEventListener() {}, setProperty() {},  // Today's calendar (#3152) styles its blocks
          appendChild(node) {this.children.push(node); return node;},
          append(...nodes) {this.children.push(...nodes);},
          get childNodes() {return this.children;},   // overview keeps what it drew until the new page is built
          cloneNode() {return this;}, replaceChildren(...nodes) {this.children = nodes;},
          prepend(...nodes) {this.children.unshift(...nodes);},   // the calendar is drawn on Today again (#3603)
          querySelector() {return null;}, querySelectorAll() {return [];}};
      }
      const main = el('main');
      const document = {querySelectorAll() {return [];}, querySelector() {return null;}, getElementById(id) {
        if (id === 'approval-undo') return null;
        if (id !== 'main') throw Error('Today tried to load ' + id);
        return main;
      }};
      uiLanguage = LANGUAGE;
      overview();
      console.log(JSON.stringify(main));
    '''
    script = script.replace("uiLanguage = LANGUAGE;", f"uiLanguage = '{language}';")
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required to execute the reader')
    result = subprocess.run([node], input=script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    tree = json.loads(result.stdout)
    def nodes(node):
        if isinstance(node, dict):
            yield node
            for child in node.get('children', []):
                yield from nodes(child)
    rendered = list(nodes(tree))
    def words(node):
        return node if isinstance(node, str) else node.get('text', '') + ''.join(words(child) for child in node.get('children', []))
    heading = next(n for n in rendered if n.get('class') == 'home-heading')
    assert ('1 件要你回' if language == 'zh' else '1 needs your reply') in words(heading)
    row = next(n for n in rendered if n.get('class') == 'waiting-row')
    assert any(n.get('class') == 'waiting-age' and n.get('text') for n in nodes(row))
    assert any(n.get('class') == 'waiting-subject' and 'feedback' in n['html'].lower() for n in nodes(row))
    if language == 'zh':
        assert not re.search(r'巡检|tokens|Codex|后台|页待翻译', words(tree), re.I)
    # Laziness is stronger than before: the detail (thread, words, draft, strip) is not built at all until a
    # row opens, so the first screen parses nothing heavy.
    assert not any('qcard' in n.get('class', '') for n in rendered)
    # REM cannot draft from an unarchived message yet, and a mail-app compose would start a new thread.
    assert not any(n.get('href', '').startswith('mailto:') for n in nodes(row))
    assert not any(n.get('text') == 'Open Alice' for n in nodes(row))  # the name opens the page; not a step (sprint 14)


def test_reader_shell_defers_full_prose_translations_and_conversations(tmp_path, monkeypatch):
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    prepare(tmp_path)
    Notebook(tmp_path).write('people/alice.md', '''# Alice

## Facts
- Email: alice@example.test

## Our relationship
Full relationship prose belongs in the lazy record.

## Open threads
- You owe Alice feedback since 2026-11-07 [1].

## Sources
- [1] gmail:fixture — feedback request
''')
    # Rendering can import muse for the first time. Bind its real citation
    # reader before patching the shell's, so the fixture cannot outlive this test.
    from connectonion.rem import muse  # noqa: F401

    monkeypatch.setattr('connectonion.rem.reader_model.cited_context', lambda *a, **k: {
        'gmail:fixture': {'source': 'gmail', 'thread': 'fixture', 'excerpt': 'Please review.'}})
    monkeypatch.setattr('connectonion.rem.reader_model.cited_conversations', lambda *a, **k: {
        'fixture': {'messages': [{'excerpt': 'Heavy conversation history.'}]}})
    monkeypatch.setattr('connectonion.rem.translate.cached_languages', lambda *a: {
        'zh': '# Alice\n\n## Our relationship\nFull translated prose stays lazy.\n\n'
              '## Open threads\n- 请给 Alice 反馈 [1].\n'})
    page = render(tmp_path, local=True)
    shell = json.loads(re.search(r'const REM = (.*);', page).group(1))
    assert shell['deferred_details'] is True
    assert 'Full relationship prose' not in json.dumps(shell)
    assert 'Heavy conversation history' not in json.dumps(shell)
    assert 'Full translated prose' not in json.dumps(shell)
    assert not shell.get('conversations')
    assert not shell.get('logs')
    alice = next(r for r in shell['records'] if r['path'] == 'people/alice.md')
    assert 'You owe Alice feedback' in alice['text']
    assert shell['source_context']['gmail:fixture']['thread'] == 'fixture'
    lazy = json.loads(re.search(r'<script id="rem-detail" type="application/json">(.*?)</script>', page, re.S).group(1))
    assert 'Full relationship prose' in json.dumps(lazy)
    assert 'Heavy conversation history' in json.dumps(lazy)
    assert 'Full translated prose' in json.dumps(lazy)


def test_live_shell_does_not_build_conversations_or_relationships(tmp_path, monkeypatch):
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    prepare(tmp_path)
    Notebook(tmp_path).write('people/alice.md', '# Alice\n\n## Open threads\n- You owe feedback.\n')
    def heavy(*args, **kwargs):
        raise AssertionError('Today must not build the heavy notebook')
    monkeypatch.setattr('connectonion.rem.reader_model.cited_conversations', heavy)
    monkeypatch.setattr('connectonion.rem.reader_model.relationships', heavy)
    page = render(tmp_path, live=True, local=True)
    assert 'You owe feedback' in page
    assert '/rem/data.json' in page
