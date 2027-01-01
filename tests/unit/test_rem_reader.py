"""The HTML reader is disposable presentation over the notebook, never a second store."""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from urllib.parse import unquote

import pytest

from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.reader import TEMPLATE, contact_candidates, open_reader, reader_path, render, write_reader
from connectonion.rem.reader_template import read_part

HOSTILE = "# Alice\n\nSaid: <script>alert(1)</script> and </script><img src=x onerror=alert(2)>\n"


def _run_reader_js(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed; it runs the reader's JavaScript")
    privacy = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
                        for name in ["privatePassages", "unlabelled", "mendCuts", "hasPrivacy"])
    privacy += "\n" + re.search(r"function privateTopicHidden\(.*?\}", TEMPLATE.read_text(), re.S).group(0)
    for name in ("pageCovered", "listRecord", "privateMaskLabel", "privateMaskNo", "threadTagEditor", "sourceUnnamed"):
        if "function " + name + "(" not in script:
            privacy += "\n" + re.search(r"function " + name + r"\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
    script = privacy + "\n" + script
    # A snapshot keeps no mark and says why on each close (#2990): snapshotWhy and markThread ask liveHere. A test
    # that does not set the page up as one or the other gets the live reader; snapshots are browser-tested.
    if "function snapshotWhy" not in script:
        script = re.search(r"function snapshotWhy\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + script
    if "publicClosing =" not in script and "function publicClosing" not in script:
        script = "function publicClosing() { return false; }\n" + script
    if "liveHere =" not in script and "function liveHere" not in script:
        script = "function liveHere() { return true; }\n" + script
    # stdin, not -e: Linux caps one argument at 128 KB and the template is larger.
    script = "const UI = {en: {}}; let uiLanguage = 'en'; let privacyLevel = 'cover';\n" + re.search(r"function t\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + re.search(r"function uiLocale\(.*?\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + script
    result = subprocess.run([node], input=script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_source_sender_preserves_archived_display_names_and_normalizes_addresses():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['mailbox', 'sourceSender', 'sourceIdentity'])
    result = _run_reader_js(functions + r'''
      const REM = {}, byPath = () => null, personByAddress = () => null;
      console.log(JSON.stringify({
        identity: sourceIdentity({sender: 'Mara'}),
        quoted: mailbox('"Mara Ostrowski" <MARA@EXAMPLE.TEST>'),
        bare: mailbox('MARA@EXAMPLE.TEST'),
        path: sourceIdentity({sender: '/private/people/mara.md'})
      }));
    ''')
    assert result == {'identity': 'Mara',
                      'quoted': {'name': 'Mara Ostrowski', 'address': 'mara@example.test'},
                      'bare': {'name': 'mara', 'address': 'mara@example.test'}, 'path': ''}


@pytest.mark.parametrize('record', ['projects/harbour.md', 'orgs/fernhill-labs.md', 'people/mara-ostrowski.md'])
@pytest.mark.parametrize('language', ['en', 'zh'])
def test_round_nine_browser_fixture_retains_all_four_context_disclosures(tmp_path, monkeypatch, record, language):
    """Run the browser's exact fixture edit against the real citation projection."""
    import ast
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    from connectonion.rem.reader import snapshot

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    data = snapshot(build(tmp_path / 'rem', datetime(2026, 10, 1, 12, tzinfo=timezone.utc), zh=True))
    browser = TEMPLATE.parents[2] / 'tests/e2e/cli/test_rem_reader_design_browser.py'
    test = next(node for node in ast.parse(browser.read_text()).body
                if isinstance(node, ast.FunctionDef) and node.name == 'test_round_nine_full_purpose_and_quiet_record_disclosures')
    injection = next(node.value for node in ast.walk(test) if isinstance(node, ast.Constant)
                     and isinstance(node.value, str) and 'const r = byPath(path), links = []' in node.value)
    names = ['recordContext', 'connectedContext', 'relationDisclosure', 'dedupeRelationSnippets',
             'conversationFor', 'sourceList', 'sourceId', 'rawSection', 'listItems']
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + '\nUI.zh = ' + ui + ';\nconst REM = ' + json.dumps(data) + ';\n' + r'''
      const COMMENT = /<!--[\s\S]*?-->/g, UNKNOWN_TEXT = /^Unknown$/;
      const byPath = path => REM.records.find(r => r.path === path);
      const codedOrgName = () => null, pageName = page => page?.title;  // course/team codes: tested in the browser
      const KNOWN = new Map(), FACTS = new Map(), render = () => {};
      const projectSessions = () => null, fmtDate = value => value;
      const localizedRelation = link => link, relationCard = () => ({tag: 'card'});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        appendChild(node) {this.children.push(node)}});
    ''' + 'uiLanguage = ' + json.dumps(language) + ';\n'
        + 'const record = ' + json.dumps(record) + ';\n' + r'''
      for (const r of REM.records) {
        r.original = r.text;
        if (r.translations?.[uiLanguage]) { r.shown = uiLanguage; r.text = r.translations[uiLanguage]; }
      }
    ''' + '(' + injection + ')(record);\n' + r'''
      const context = recordContext(byPath(record)), classes = [];
      function visit(node) {
        if (!node || typeof node !== 'object') return;
        if (node.tag === 'details') classes.push(node.class);
        (node.children || []).forEach(visit);
      }
      visit(context);
      console.log(JSON.stringify({classes, conversations: Array.from({length: 6}, (_, i) =>
        conversationFor(byPath(record), 'pilot-conversation-' + i)?.messages.length)}));
    ''')
    assert result['conversations'] == [1] * 6
    assert len(result['classes']) == 4
    assert all('more-relations' in value for value in result['classes'])
    assert any('notebook-links' in value for value in result['classes'])
    assert any('mention-hints' in value for value in result['classes'])


@pytest.mark.parametrize('card', [
    'Business card handed over at the Lantern meetup — photo on 2026-11-01 <card> https://example.com/card',
    'Photo: Business `card*copy` handed over at Lantern',
])
def test_numbered_card_source_keeps_its_label_and_popup_text(card):
    page = TEMPLATE.read_text()
    names = ['sourceList', 'sourceId', 'rawSection', 'listItems', 'openEvidence', 'isWebSource', 'webSource', 'webLink', 'dismissControl']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + 'const card = ' + json.dumps(card) + ';' + r'''
      const COMMENT = /<!--[\s\S]*?-->/g, UNKNOWN_TEXT = /^Unknown$/;
      const r = {text: '# Elara Finch\n\n## Sources\n1. ' + card + '\n'
        + '- [3] gmail:followup — 2026-11-02\n\n## Notes\n9. Not a source\n'};
      const sources = sourceList(r), REM = {}, evidenceLayout = () => {}, scrollEvidenceSpan = () => {};
      const evidenceLine = () => ({numbers: [], text: 'elara@example.com [1]'});
      const supportingSpan = () => null, markedSpan = text => text, chipLabel = () => 'source 1', icon = () => ({});
      const tidyText = node => node;
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children, focus() {}});
      const panel = {children: [], parentElement: {}, replaceChildren(...nodes) {this.children = nodes;},
        appendChild(node) {this.children.push(node);}, querySelectorAll() { return []; }};
      const evidencePanel = () => panel, closeEvidence = () => {}, document = {body: {classList: {add() {}}}};
      let evidenceTrigger;
      openEvidence(r, '1', {});
      console.log(JSON.stringify({sources, panel}));
    ''')
    assert result['sources'][0]['n'] == '1' and result['sources'][0]['text'] == card
    assert result['sources'][1] == {'n': '3', 'text': 'gmail:followup — 2026-11-02'}
    assert any(node.get('text') == card for node in result['panel']['children'])
    assert "The original isn't in this snapshot." not in json.dumps(result['panel'])
    assert not any(node.get('class') == 'private-hidden-notice' for node in result['panel']['children'])


def test_numbered_card_source_hover_shows_escaped_text_and_keeps_typed_context():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['citeChip', 'citationId', 'sourceId', 'esc'])
    result = _run_reader_js(functions + r'''
      const REM = {source_context: {'gmail:followup': {subject: 'Card follow-up'}}};
      const byPath = () => ({}), citationDate = () => 'source 1', chipLabel = () => 'Gmail';
      const citationSource = (r, n) => ({1: 'Photo: Business card <photo> & notes', 3: 'gmail:followup — 2026-11-02'})[n] || '';
      const sourceList = () => [{n: '1', plain: true}, {n: '3'}];
      console.log(JSON.stringify([citeChip('1', 'people/elara-finch.md'),
        citeChip('3', 'people/elara-finch.md'), citeChip('9', 'people/elara-finch.md')]));
    ''')
    assert 'title="Source: Photo: Business card &lt;photo&gt; &amp; notes"' in result[0]
    assert ' missing' not in result[0]
    assert 'subject “Card follow-up”' in result[1] and ' missing' not in result[1]
    assert 'original not in this snapshot' in result[2] and ' missing' in result[2]


def test_weekly_row_uses_the_visible_title_count_and_no_private_excerpt():
    page = TEMPLATE.read_text(encoding="utf-8")
    fold = re.search(r"function weeklyPagesFold\(.*?\n\}", page, re.S)[0]
    result = _run_reader_js(fold + """
        const r = {path: "knowledge/pilot.md", title: "Private pilot", category: "knowledge"};
        const weekChanges = () => [{r, day: "2026-12-11", count: 2}];
        const shortDate = day => day, moon = () => null, href = r => r.path;
        const known = () => ({status: "Investigated", summary: "Private delivery details"});
        const pageName = () => "Personal item 1", updatedMarker = () => null;
        const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
        console.log(JSON.stringify(weeklyPagesFold()));
    """)
    row = result["children"][1]["children"][0]["children"][2]
    assert row["children"][0]["text"] == "Personal item 1"
    assert row["children"][-1]["text"] == "2 lines added"
    assert "Private" not in json.dumps(result)


def test_empty_highlight_terms_finish_and_keep_literal_text():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['esc', 'highlight', 'sessionHighlight'])
    # Bound execution inside Node as well: a zero-width match used to grow forever.
    script = functions + r'''
      console.log(JSON.stringify([
        highlight('<pilot>', ''), sessionHighlight('<pilot>', ['']),
        sessionHighlight('<pilot>', ['', 'pilot']), highlight('pilot pilot', 'pilot')
      ]));
    '''
    result = _run_reader_js("require('node:vm').runInNewContext(" + json.dumps(script) +
                            ", {console}, {timeout: 1000});")
    assert result == ['&lt;pilot&gt;', '&lt;pilot&gt;', '&lt;<mark>pilot</mark>&gt;',
                      '<mark>pilot</mark> <mark>pilot</mark>']


@pytest.mark.parametrize('written', [False, True])
def test_first_build_keeps_failures_and_written_pages_visible(written):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['morningBrief', 'failureSummary'])
    result = _run_reader_js(functions + 'const written = ' + json.dumps(written) + ';' + r'''
      const REM = {owner: 'people/avery-lin.md'};
      const pass = {claims: [], changed: written ? [{path: 'people/mara-ostrowski.md'}] : [],
        failed: [{error: 'Failed to authenticate: 403 private payload'}, {error: 'TimeoutError'}]};
      const lastPass = () => pass, firstBuild = () => true, nightlyUpdatesOff = () => true, nightTallyLine = () => null;
      const known = () => ({status: 'Investigated'}), sectionHead = text => ({text});
      const inline = text => text, remCommand = text => text, commandChip = command => ({command});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        appendChild(node) { this.children.push(node); }, append(...nodes) { this.children.push(...nodes); }});
      console.log(JSON.stringify(morningBrief()));
    ''')
    assert result['aria-label'] == 'First build'
    paragraphs = [node.get('text', '') for node in result['children']]
    assert any('2 investigations failed' in text and 'Model access was refused' in text
               and 'A request timed out' in text for text in paragraphs)
    assert any('Your notebook was just built' in text for text in paragraphs) is written
    assert any('No memory pages were written' in text for text in paragraphs) is not written
    assert 'private payload' not in json.dumps(result)
    assert result['children'][-1]['href'] == '#view=activity'
    assert not any(node.get('class') == 'translation-note' for node in result['children'])


def test_fact_list_omits_placeholder_only_fields_and_keeps_mail():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['factList', 'knownValue', 'plainLine', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const FACT_LABELS = {people: ['Phone', 'Role', 'Location']}, COPYABLE = new Set();
      const UNFILLED_LINE = /^Unknown — not verified\.?$/i, youify = text => text;
      const parseFacts = () => new Map([['Phone', [{value: 'Unknown'}]], ['Role', [{value: '—'}]],
        ['Location', [{value: 'Unknown — not verified.'}]]]);
      const legacyFact = () => [], mappedContact = () => false, softBreaks = node => node;
      const changedValue = node => node, factValue = item => ({text: item.value});
      const known = () => ({status: 'Investigated'});  // an investigated page: its gaps are 'not found' (#3381)
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        append(...nodes) { this.children.push(...nodes); }});
      const panel = (title, children) => ({title, children});
      const r = {category: 'people'}, empty = factList(r);
      r.mail = {mails: 3, received: 2, sent: 1};
      console.log(JSON.stringify({empty, withMail: factList(r)}));
    ''')
    assert result['empty'] is None
    mail_rows = result['withMail']['children'][1]['children']
    assert mail_rows[-2]['text'] == 'Mail'
    assert mail_rows[-1]['children'][0]['text'] == '3 · 2 in, 1 out'


def test_statement_capitalisation_preserves_code_and_paths():
    page = TEMPLATE.read_text(encoding="utf-8")
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0)
                          for name in ["capFirst", "memoryStatement", "newestStanding", "plainLine", "listItems", "pageWords"])
    cases = [
        ("origin/main is ahead", "origin/main is ahead"),
        ("`co rem` runs nightly", "`co rem` runs nightly"),
        ("src/app.py fails", "src/app.py fails"),
        ("waiting on review", "Waiting on review"),
        ("iOS builds pass", "iOS builds pass"),
        ("camelCase stays", "camelCase stays"),
        *[(word + " is pending", word + " is pending")
          for word in [r"src\app", "app.py", "task_id", "a`b", "user@example.com", "ref:main", "issue#2", "v2"]],
        ("équipe ready", "Équipe ready"),
        ("", ""),
    ]
    script = "\n".join([
        functions, 'const REM = {owner: "people/owner.md"}, youify = text => text;',
        'const known = r => ({summary: ""});',
        'const section = (r, name) => name === "where it stands" && r.statement ? {text: "- 2026-10-16 — " + r.statement} : null;',
        'const cases = ' + json.dumps(cases) + ';',
        'console.log(JSON.stringify(cases.map(([text]) => [capFirst(text),',
        'memoryStatement({path: "projects/pilot.md", category: "projects", statement: text})])));',
    ])
    for (text, expected), (capitalised, lead) in zip(cases, _run_reader_js(script)):
        assert capitalised == expected, text
        assert lead == expected.replace("`", ""), text


def test_snapshot_uses_stated_org_names_without_changing_notebook(tmp_path):
    from connectonion.rem.reader import snapshot

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    pages = {
        "orgs/brightlane-example-1.md": "# brightlane.example\n\nBrightlane's legal identity is recorded.\n",
        "orgs/connectonion-com-2.md": "# connectonion.com\n\nAn agent framework.\n",
        "orgs/harbourpost-example-3.md": "# harbourpost.example\n\nNo name stated.\n\n## Sources\n- HarbourPost archived mail\n",
        "orgs/stonefield-example-4.md": "# stonefield.example\n\nStone Field manages properties.\n",
        "orgs/named.md": "# An existing title\n\nConnectOnion operates here.\n",
        "projects/domain.md": "# brightlane.example\n\nBrightlane operates here.\n",
        "people/alice.md": "# Alice\n\n## Facts\n- Company: [ConnectOnion](../orgs/connectonion-com-2.md) [3]\n",
        "people/bob.md": "# Bob\n\n- Company: [An older name](../orgs/brightlane-example-1.md) [1]\n",
    }
    for path, text in pages.items():
        notebook.write(path, text)
    before = {p.relative_to(tmp_path).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
              for p in tmp_path.rglob("*") if p.is_file()}

    records = {r["path"]: r for r in snapshot(tmp_path)["records"]}
    for path, name, domain in [("orgs/brightlane-example-1.md", "Brightlane", "brightlane.example"),
                               ("orgs/connectonion-com-2.md", "ConnectOnion", "connectonion.com"),
                               ("orgs/stonefield-example-4.md", "Stone Field", "stonefield.example")]:
        assert records[path]["title"] == name
        assert records[path]["domain"] == domain
        assert records[path]["text"] == pages[path]
    assert records["orgs/harbourpost-example-3.md"]["title"] == "harbourpost.example"
    assert "domain" not in records["orgs/harbourpost-example-3.md"]
    assert records["orgs/named.md"]["title"] == "An existing title"
    assert "domain" not in records["orgs/named.md"]
    assert records["projects/domain.md"]["title"] == "brightlane.example"
    assert "domain" not in records["projects/domain.md"]
    assert before == {p.relative_to(tmp_path).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                      for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("domain, text, expected", [
    ("stonefield.example", "Stone Field manages properties.", "Stone Field"),
    ("connectonion.com", "Connectonion began. ConnectOnion grew. ConnectOnion ships.", "ConnectOnion"),
    ("brightlane.example", "Brightlane’s legal identity.", "Brightlane"),
    ("onetwothreefourfive.com", "One Two Three Four Five operates here.", ""),
    ("stonefield.example", "Stone and Field are separate words.", ""),
    ("brightlane.example", "brightlane is lowercase.", ""),
    ("brightlane.example", "No name.\n\n## Sources\nBrightlane is only a source.\n\n## History\nNothing new.", ""),
    # A domain that shortens the name: each capitalised word gives a prefix, "of" gives none.
    ("unibright.example", "Talks went through the University of Brightlane’s office.", "University of Brightlane"),
    # A shortened name needs "of"-style joiners and two-letter prefixes; two names that both fit is no answer.
    ("unibright.example", "The University of Brightlane hosts it. Mara studied at the University of Brightwater. "
     "The University of Brightwater again.", ""),
    ("unibright.example", "The University of Brightlane hosts it. The University of Brightlane again.",
     "University of Brightlane"),
    ("micro.example", "Microsoft sent the invoice. Microsoft Teams too.", ""),
    ("intel.example", "Intelligence reports came in.", ""),
    ("stone.example", "Stonehenge Tours wrote. Stonehenge Tours again.", ""),
    ("teamco.example", "Team Coordination meeting. Team Coordination again.", ""),
    ("dmorrow.example", "Dina Morrow wrote. Dina Morrow replied.", ""),
    ("unibright.example", "UniBright is short for University of Brightlane.", "UniBright"),
    ("ub.example", "The University of Brightlane hosts it.", ""),
    ("stonefield.example", "Stone and the Field are separate words.", ""),
])
def test_org_prose_name_matches_capitalised_runs_and_most_frequent_spelling(domain, text, expected):
    from connectonion.rem.reader import _org_name

    assert _org_name(domain, f"# {domain}\n\n{text}\n") == expected


def test_snapshot_names_an_org_its_page_spells_out_and_keeps_the_mark_for_one_nobody_names(tmp_path):
    from connectonion.rem.reader import snapshot

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.write("orgs/unibright-example-5.md", "# unibright.example\n\n## Who they are\n"
                   "The correspondence identifies the University of Brightlane as the host.\n\n"
                   "## Uncertainties\n- The University of Brightlane's role is not established.\n")
    notebook.write("people/dina.md", "# Dina of Morrow\n")
    notebook.write("people/brightlane.md", "# Brightlane\n")
    notebook.write("orgs/brightlane-example-8.md", "# brightlane.example\n\nBrightlane runs the shop.\n")
    notebook.write("orgs/dimo-example-7.md", "# dimo.example\n\nDina of Morrow wrote. Dina of Morrow replied.\n")
    notebook.write("orgs/quietharbour-example-6.md", "# quietharbour.example\n\n## Who they are\n"
                   "- Domain candidate; organisation identity unverified.\n")
    records = {r["path"]: r for r in snapshot(tmp_path)["records"]}
    assert records["orgs/unibright-example-5.md"]["title"] == "University of Brightlane"
    assert records["orgs/unibright-example-5.md"]["domain"] == "unibright.example"
    assert records["orgs/quietharbour-example-6.md"]["title"] == "quietharbour.example"
    assert records["orgs/dimo-example-7.md"]["title"] == "dimo.example"
    # A founder-named org spelled in full keeps its name even when a person shares it.
    assert records["orgs/brightlane-example-8.md"]["title"] == "Brightlane"


def test_every_record_on_screen_is_named_by_what_it_is_not_a_generic_heading(tmp_path):
    """A stub called "The draft" became the top knowledge node, joined to people by the phrase alone."""
    from connectonion.rem.reader import snapshot

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    stub = "\n## What it is\n- Unknown — not investigated yet\n"
    notebook.write("knowledge/the-draft.md", "# The draft\n\n- Also known as: The draft\n" + stub)
    notebook.write("knowledge/lease-draft.md", "# The draft\n\n- Also known as: The draft; Harbour lease draft\n" + stub)
    notebook.write("knowledge/thermal-storage.md", "#\n\nNo heading text.\n")
    notebook.write("people/mara.md", "# Mara\n\nMara sent the draft back on 2026-01-02 [1].\n\n"
                   "## Sources\n[1]: gmail:m1 2026-01-02\n")
    data = snapshot(tmp_path)
    records = {r["path"]: r for r in data["records"]}
    assert records["knowledge/lease-draft.md"]["title"] == "Harbour lease draft"
    assert records["knowledge/thermal-storage.md"]["title"] == "thermal storage"
    # Nothing names it: still openable by path, but off every list and out of the graph.
    assert records["knowledge/the-draft.md"]["unnamed"] and not records["knowledge/the-draft.md"]["needs_review"]
    assert "knowledge/the-draft.md" not in {n["id"] for n in data["graph"]["nodes"]}
    assert not [e for e in data["graph"]["edges"] if "knowledge/the-draft.md" in (e["source"], e["target"])]
    assert all(n["title"].casefold() not in ("the draft", "") for n in data["graph"]["nodes"] if not n["private"])


def _calendar_maths():
    """The Agenda calendar's layout maths (owner, 2026-11-17): minutes into pixels, lanes for overlaps, all-day bars."""
    text = TEMPLATE.read_text()
    many = [re.search(r"function " + name + r"\(.*?\n\}", text, re.S).group(0) for name in ("agDay", "agBlock", "agLanes", "agBars")]
    return "\n".join(["const AG_HOUR = 44;", re.search(r"function agSpan\(.*", text).group(0), re.search(r"function agMinutes\(.*", text).group(0), *many])


def test_a_calendar_block_is_placed_by_its_start_and_sized_by_its_minutes():
    out = _run_reader_js(_calendar_maths() + """
      console.log(JSON.stringify([agMinutes("09:30"), agBlock(600, 690, 44), agBlock(510, 525, 44), agBlock(0, 1440, 60)]));""")
    assert out[0] == 570
    assert out[1] == {"top": 440, "height": 66}, "10:00 for 90 minutes is ten hour-rows down and one and a half tall"
    assert out[2] == {"top": 374, "height": 20}, "a quarter of an hour keeps the height of its title"
    assert out[3] == {"top": 0, "height": 1440}


def test_overlapping_calendar_events_share_the_column_and_back_to_back_ones_do_not():
    segments = [{"id": "renewal", "start": 570, "end": 600}, {"id": "review", "start": 600, "end": 690}, {"id": "supplier", "start": 630, "end": 660},
                {"id": "third", "start": 640, "end": 700}, {"id": "later", "start": 660, "end": 680}, {"id": "lunch", "start": 750, "end": 810}]
    out = {seg["id"]: (seg["lane"], seg["lanes"]) for seg in _run_reader_js(_calendar_maths() + "\nconsole.log(JSON.stringify(agLanes(" + json.dumps(segments) + ")));")}
    assert out["renewal"] == (0, 1) and out["lunch"] == (0, 1), "alone in its time, the whole column"
    assert out["review"] == (0, 3) and out["supplier"] == (1, 3) and out["third"] == (2, 3)
    assert out["later"] == (1, 3), "it takes the lane the supplier call left at 11:00"


def test_an_all_day_event_is_one_bar_clipped_to_the_row_and_packed_into_the_first_free_line():
    entries = [{"title": "Offsite", "first": "2026-10-05", "last": "2026-10-07"}, {"title": "Kiln", "first": "2026-10-03", "last": "2026-10-03"},
               {"title": "Filing", "first": "2026-10-06", "last": "2026-10-06"}, {"title": "Fair", "first": "2026-09-29", "last": "2026-10-02"},
               {"title": "Elsewhere", "first": "2026-10-20", "last": "2026-10-20"}, {"title": "Voyage", "first": "2026-10-07", "last": "2026-10-12"}]
    bars = _run_reader_js(_calendar_maths() + "\nconsole.log(JSON.stringify(agBars(" + json.dumps(entries) + ", '2026-10-01', 7).map(bar => [bar.entry.title, bar.from, bar.to, bar.line, bar.before, bar.after])));")
    assert bars == [["Fair", 0, 1, 0, True, False], ["Kiln", 2, 2, 0, False, False], ["Offsite", 4, 6, 0, False, False],
                    ["Filing", 5, 5, 1, False, False], ["Voyage", 6, 6, 1, False, True]]


def _graph_cut():
    """graphShort and what it is made of: a width, and lines cut only between words."""
    text = TEMPLATE.read_text()
    return "\n".join([re.search(r"function graphWidth\(.*", text).group(0), re.search(r"function graphLines\(.*?\n\}", text, re.S).group(0),
                      re.search(r"function graphShort\(.*", text).group(0)])


def test_a_graph_name_is_cut_only_between_words_and_wraps_onto_the_lines_it_is_given():
    """#3085: four of five names on the map ended mid-phrase ("Lantern glass sourcin…")."""
    cases = [["Lantern glass sourcing after the kiln cooperative closed", 24, 1], ["Lantern glass sourcing after the kiln cooperative closed", 28, 2],
             ["Heat storage for off-grid dairy barns in cold valleys and the hills beyond them", 28, 2], ["Wool grading", 28, 2]]
    out = _run_reader_js(_graph_cut() + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map(([t, per, max]) => graphLines(t, per, max))));")
    assert out[0] == {"lines": ["Lantern glass sourcing…"], "text": "Lantern glass sourcing…"}
    assert out[1] == {"lines": ["Lantern glass sourcing after", "the kiln cooperative closed"], "text": "Lantern glass sourcing after the kiln cooperative closed"}
    assert out[2]["lines"] == ["Heat storage for off-grid", "dairy barns in cold valleys…"] and out[2]["text"].endswith("cold valleys…")
    assert out[3] == {"lines": ["Wool grading"], "text": "Wool grading"}


def test_graph_labels_cut_chinese_titles_by_width_so_they_stay_inside_the_card():
    """A one-hop label of 18 Chinese characters ran across the neighbouring card."""
    short = _graph_cut()
    cases = [["Dina Morrow", 18], ["Brightlane annual planning review", 18],
             ["接收港湾租约邮件订单处理项目交接", 18], ["接收港湾租约邮件订单处理项目交接", 10], ["𠀀𠀁𠀂𠀃𠀄𠀅", 8]]
    out = _run_reader_js(short + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map(([t, n]) => graphShort(t, n))));")
    assert out == ["Dina Morrow", "Brightlane annual…", "接收港湾租约邮件…", "接收港湾…", "𠀀𠀁𠀂…"]


def test_one_hop_label_gets_the_room_past_its_offset_and_is_dropped_under_three_letters():
    label = re.search(r"function graphLocalLabel\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
    short = _graph_cut()
    cases = [["Dina Morrow", 120, 236, True], ["Applied Brightlane Holdings", 61, 236, False],
             ["Applied Brightlane Holdings", 25, 236, False], ["Ian Chan", 230, 236, True]]
    out = _run_reader_js(short + "\n" + label + "\nconsole.log(JSON.stringify(" + json.dumps(cases)
                         + ".map(([t, x, w, right]) => graphLocalLabel(t, x, w, right))));")
    assert out == ["Dina Morrow", "Applied…", "", ""]


def test_a_persons_relationship_names_stay_inside_and_never_overlap():
    """Names are placed from the widget's width alone: no browser measures them (review on #3033)."""
    src = TEMPLATE.read_text()
    fns = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", src, re.S).group(0) for name in ["localWidth", "nameLeft", "localPlace"])
    names = [
        # a first-ring name centred on a mark near the right edge: moves left, still under its mark's row
        {"id": "edge", "text": "Brindlewood Mobile Holdings", "px": 13, "mx": 360, "my": 90, "half": 8, "far": False, "quiet": False,
         "rank": 5, "anchor": "middle", "x": 360, "y": 113},
        # an outer-ring name leaning left off the widget: moves under its mark
        {"id": "side", "text": "Rufus Albright", "px": 11, "mx": 12, "my": 40, "half": 5, "far": True, "quiet": False,
         "rank": 1, "anchor": "end", "x": 1, "y": 44},
        # two first-ring names on one spot: the better linked keeps its place, the other waits to be lit
        {"id": "big", "text": "Larkspur Networks", "px": 13, "mx": 186, "my": 160, "half": 8, "far": False, "quiet": False,
         "rank": 9, "anchor": "middle", "x": 186, "y": 183},
        {"id": "small", "text": "Larkspur Billing", "px": 13, "mx": 190, "my": 162, "half": 8, "far": False, "quiet": False,
         "rank": 2, "anchor": "middle", "x": 190, "y": 185},
        {"id": "wide", "text": "接收港湾租约邮件订单", "px": 13, "mx": 40, "my": 20, "half": 8, "far": False, "quiet": False,
         "rank": 3, "anchor": "middle", "x": 40, "y": 43},
        # a name that would cover another record's mark waits to be lit too
        {"id": "covers", "text": "Ruth Calloway", "px": 13, "mx": 300, "my": 200, "half": 8, "far": False, "quiet": False,
         "rank": 4, "anchor": "middle", "x": 300, "y": 223},
    ]
    marks = [{"x": 300, "y": 218, "r": 8}]
    out = _run_reader_js(fns + "\nconsole.log(JSON.stringify(localPlace(" + json.dumps(names) + ", 372, " + json.dumps(marks) + ").map(n => "
                         "[n.id, n.anchor, Math.round(n.x - (n.anchor === 'middle' ? n.w / 2 : 0)) >= 0 && "
                         "Math.round(n.x + (n.anchor === 'middle' ? n.w / 2 : n.w)) <= 372, n.quiet])));")
    assert out == [["edge", "middle", True, False], ["side", "middle", True, False],
                   ["big", "middle", True, False], ["small", "middle", True, True], ["wide", "middle", True, False],
                   ["covers", "middle", True, True]]


def test_the_card_explains_a_line_by_a_written_link_then_sessions_then_a_mention():
    """localReason picks what the card says, with no browser: the session rule was the one first got wrong."""
    fn = re.search(r"function localReason\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
    pages = {"sessions/a.md": {"category": "sessions", "relations": [{"path": "projects/depot.md"}]},
             "sessions/b.md": {"category": "sessions", "relations": [{"path": "projects/depot.md"}]}}
    relations = [{"path": "orgs/tern.md", "kind": "linked from this page"},
                 {"path": "projects/depot.md", "kind": "mentioned on this page"},
                 {"path": "sessions/a.md", "kind": "linked here"}, {"path": "sessions/b.md", "kind": "linked here"},
                 {"path": "orgs/wick.md", "kind": "mentioned on this page"}]
    cases = [["orgs/tern.md", None], ["projects/depot.md", None], ["orgs/wick.md", None], ["people/sol.md", {"via": ["orgs/tern.md"]}],
             ["people/nobody.md", None]]
    out = _run_reader_js(fn + "\nconst pages = " + json.dumps(pages) + ", relations = " + json.dumps(relations) + ";\n"
                         "console.log(JSON.stringify(" + json.dumps(cases) + ".map(([id, reached]) => {"
                         " const why = localReason(relations, id, reached, path => pages[path]);"
                         " return why && (why.via ? 'via ' + why.via : why.link.path + (why.sessions ? ' x' + why.sessions : '')); })));")
    # A written link wins; a project only mentioned on the page but named by two sessions is explained by them;
    # a bare mention is the last resort; the outer ring is reached through; no link at all says nothing.
    assert out == ["orgs/tern.md", "sessions/a.md x2", "orgs/wick.md", "via orgs/tern.md", None]


def test_org_company_name_uses_the_most_common_linked_company_fact():
    from connectonion.rem.reader import _org_company_name

    values = ["Older name", "connectonion.com", "connectonion.com", "ConnectOnion", "ConnectOnion"]
    records = [{"path": f"people/{i}.md", "category": "people",
                "text": f"# Person {i}\n\n- Company: [{value}](../orgs/co.md) [3]\n"}
               for i, value in enumerate(values)]
    assert _org_company_name("orgs/co.md", records) == "ConnectOnion"
    assert _org_company_name("orgs/other.md", records) == ""


@pytest.mark.parametrize("protocol", ["file:", "about:"])
def test_copy_path_keeps_the_notebook_root(tmp_path, protocol):
    root = tmp_path / "owner's notebook"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice\n")
    page = render(root)
    data = json.loads(re.search(r"const REM = (.*);", page).group(1))
    record = next(r for r in data["records"] if r["path"] == "people/alice.md")
    # Execute the generated handlers with only the clipboard and footer DOM stubbed.
    copy = re.search(r"pathBtn.onclick = .*", page).group(0)
    # D-60 (build 3b review): Reader settings no longer prints a re-open command; only the path copy remains.
    assert not [line for line in page.splitlines() if "settings.appendChild" in line and "remCommand(" in line]
    script = "\n".join([
        "const REM = " + json.dumps(data) + "; const r = " + json.dumps(record) + ";",
        "const location = {protocol: " + json.dumps(protocol) + "};",
        "const result = {}, pathBtn = {};",
        "const copyToClipboard = path => result.path = path;",
        "const el = (tag, attrs) => attrs.text;",
        "const settings = {appendChild: text => result.footer = text};",
        copy, "pathBtn.onclick(); console.log(JSON.stringify(result));",
    ])
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed; it runs the reader's JavaScript")
    privacy = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
                        for name in ["privatePassages", "unlabelled", "mendCuts", "hasPrivacy"])
    privacy += "\n" + re.search(r"function privateTopicHidden\(.*?\}", TEMPLATE.read_text(), re.S).group(0)
    for name in ("pageCovered", "listRecord", "privateMaskLabel", "privateMaskNo", "threadTagEditor", "sourceUnnamed"):
        if "function " + name + "(" not in script:
            privacy += "\n" + re.search(r"function " + name + r"\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0)
    script = privacy + "\n" + script
    # A snapshot keeps no mark and says why on each close (#2990): snapshotWhy and markThread ask liveHere. A test
    # that does not set the page up as one or the other gets the live reader; snapshots are browser-tested.
    if "function snapshotWhy" not in script:
        script = re.search(r"function snapshotWhy\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + script
    if "publicClosing =" not in script and "function publicClosing" not in script:
        script = "function publicClosing() { return false; }\n" + script
    if "liveHere =" not in script and "function liveHere" not in script:
        script = "function liveHere() { return true; }\n" + script
    # stdin, not -e: Linux caps one argument at 128 KB and the template is larger.
    script = "const UI = {en: {}}; let uiLanguage = 'en';\n" + re.search(r"function t\(.*?\n\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + re.search(r"function uiLocale\(.*?\}", TEMPLATE.read_text(), re.S).group(0) + "\n" + script
    result = subprocess.run([node], input=script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"path": str(root / record["path"])}


def test_render_embeds_records_and_neutralizes_markup(tmp_path):
    prepare(tmp_path)
    Notebook(tmp_path).write("people/alice.md", HOSTILE)
    Notebook(tmp_path).write("decisions/markdown.md", "# Markdown over a database\n\nSee [Alice](../people/alice.md).")
    page = render(tmp_path)
    assert "people/alice.md" in page and "decisions/markdown.md" in page
    # Note text reaches the page only as JSON data; no raw tag from a note may appear as markup.
    assert "<script>alert(1)" not in page
    assert "<img src=x" not in page
    assert page.count("</script>") == page.count("<script")
    assert "as_of" in page


def test_the_snapshot_carries_the_package_version_for_the_sidebar_footer(tmp_path, monkeypatch):
    """The sidebar footer reads "co 1.9.3" from the page's own data, in the live reader and the file snapshot alike."""
    import connectonion
    prepare(tmp_path)
    monkeypatch.setattr(connectonion, "__version__", "9.8.7")
    for live in (False, True):
        page = render(tmp_path, live=live, local=True)
        data = json.loads(re.search(r"const REM = (.*?);\nwindow\.REM", page, re.S).group(1))
        assert data["version"] == "9.8.7"


def test_render_does_not_export_uncited_session_window_text(tmp_path):
    from connectonion.rem.files import state_path, write_json

    prepare(tmp_path)
    Notebook(tmp_path).write("people/alice.md", "# Alice\n\nA short, cited page.\n")
    cache = state_path(tmp_path, "session-windows/example.json")
    write_json(cache, {"items": [{"source": "codex:example:123", "text": "private uncited session marker"}]})

    assert "private uncited session marker" not in render(tmp_path)


def test_snapshot_shows_dead_running_run_as_interrupted(tmp_path, monkeypatch):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    from connectonion.rem.service import run_logs, running_marker

    prepare(tmp_path)
    write_json(state_path(tmp_path, "runs/run_dead.json"), {
        "started_at": "2026-10-16T00:00:00+00:00", "outcome": "running", **running_marker()})
    monkeypatch.setattr("connectonion.rem.service._alive", lambda pid: False)

    assert snapshot(tmp_path)["logs"][0]["outcome"] == "interrupted"
    assert run_logs(tmp_path)[0]["outcome"] == "running"


def test_reader_lists_unreviewed_mail_contacts_without_making_empty_pages(tmp_path):
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    write_json(state_path(tmp_path, "map.json"), {
        "all_history": True, "people": [],
        "without_page": [{"address": "leah@example.org", "name": "Leah Bell", "mails": 1,
                          "sent": 1, "received": 0, "last": "1998-06-01", "subject": "private subject"}],
        "errors": [{"source": "outlook", "stage": "metadata-window", "error": "ReadTimeout"}]})
    rows, coverage = contact_candidates(tmp_path)
    assert rows == [{"name": "Leah Bell", "email": "leah@example.org", "last": "1998-06-01",
                     "mails": 1, "sent": 1, "received": 0, "machine": False}]
    assert coverage["incomplete"] and coverage["scope"] == "all available history since 1970"
    assert "private subject" not in render(tmp_path)
    assert Notebook(tmp_path).list("people") == []


def test_render_is_self_contained_with_no_remote_assets(tmp_path):
    page = render(tmp_path)
    assert not re.search(r'(src|href)\s*=\s*["\']https?://', page)
    # Styles are inline; a stylesheet would be a fetch. The one <link> is the tab icon, and it is a data: drawing.
    assert page.count('<link') == 1 and re.findall(r'<link\b[^>]*?\bhref="([^",]*)', page) == ['data:image/svg+xml']
    assert "@import" not in page


def test_render_before_start_shows_not_started_and_creates_nothing(tmp_path):
    root = tmp_path / "rem"
    page = render(root)
    assert "Not started" in page
    assert not root.exists()


def test_write_reader_lands_outside_the_notebook_and_leaves_notes_untouched(tmp_path):
    prepare(tmp_path)
    note = tmp_path / "notes" / "idea.md"
    Notebook(tmp_path).write("notes/idea.md", "# Idea\n")
    before = sorted((p.relative_to(tmp_path).as_posix(), p.stat().st_mtime_ns)
                    for p in tmp_path.rglob("*") if p.is_file())
    page = write_reader(tmp_path)
    assert page.is_file()
    assert tmp_path not in page.parents  # rendered output is not inside the collected tree
    if os.name != "nt":
        assert oct(page.stat().st_mode & 0o777) == "0o600"
    after = sorted((p.relative_to(tmp_path).as_posix(), p.stat().st_mtime_ns)
                   for p in tmp_path.rglob("*") if p.is_file())
    assert before == after
    assert note.read_text() == "# Idea\n"
    assert Notebook(tmp_path).list() == ["notes/idea.md"]  # the page is not a record


def test_write_reader_refuses_to_follow_a_planted_symlink(tmp_path, monkeypatch):
    """The page name is predictable, so a symlink planted there must not become a write elsewhere."""
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    try:
        os.symlink(victim, reader_path(tmp_path / "rem"))
    except OSError as error:
        if os.name == "nt" and getattr(error, "winerror", None) == 1314:
            pytest.skip("symlinks require Windows Developer Mode or elevation")
        raise
    with pytest.raises(OSError):
        write_reader(tmp_path / "rem")
    assert victim.read_text() == "keep"


def test_write_reader_replaces_its_snapshot_without_posix_only_flags(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    root = tmp_path / "rem"
    first = write_reader(root)
    first.write_text("old snapshot")
    second = write_reader(root)
    assert second == first
    assert "old snapshot" not in second.read_text()
    assert list(tmp_path.glob("co-rem-*.html")) == [second]


def test_open_reader_launches_the_file_uri_only_when_asked(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    page = open_reader(tmp_path, launch=False)
    assert opened == []
    page = open_reader(tmp_path, launch=True)
    assert opened == [page.as_uri()]
    assert opened[0].startswith("file://")


def test_summary_values_hide_only_empty_placeholders():
    page = TEMPLATE.read_text(encoding="utf-8")
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0)
                          for name in ["plainLine", "knownValue", "pageWords"])
    unfilled = next(line for line in page.splitlines() if line.startswith("const UNFILLED_LINE ="))
    cases = [None, "", "  ", "Unknown", "unknown", "Unknown.", "—", "Unknown — not verified.",
             "Unknown — not verified. The latest session confirms a changed owner.", "Avery Lin", 0]
    result = _run_reader_js("\n".join([functions, unfilled, "const youify = text => text;",
                                     "console.log(JSON.stringify(" + json.dumps(cases) + ".map(knownValue))); "]))
    assert result == [False] * 8 + [True] * 3




def test_source_focus_candidates_exclude_unreachable_controls():
    page = TEMPLATE.read_text(encoding="utf-8")
    function = re.search(r"function evidenceControls\(.*?\n\}", page, re.S).group(0)
    result = _run_reader_js("\n".join([
        function,
        'const getComputedStyle = node => ({visibility: node.visibility || "visible"});',
        'const cases = [{id: "close"}, {id: "disabled", disabled: true}, {id: "negative", tab: -1},',
        '{id: "aria-hidden", hidden: true}, {id: "hidden-ancestor", hidden: true},',
        '{id: "no-layout", rects: []}, {id: "invisible", visibility: "hidden"}, {id: "last"}];',
        'const controls = cases.map(c => ({...c, tabIndex: c.tab ?? 0, matches: () => !!c.disabled,',
        'closest: () => c.hidden ? {} : null, getClientRects: () => c.rects || [{}]}));',
        'console.log(JSON.stringify(evidenceControls({querySelectorAll: () => controls}).map(c => c.id)));',
    ]))
    assert result == ["close", "last"]


def test_reader_template_javascript_compiles():
    script = TEMPLATE.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    assert _run_reader_js("new Function(" + json.dumps(script) + "); console.log(true);") is True


def test_project_thread_direction_requires_an_explicit_debtor():
    page = TEMPLATE.read_text(encoding="utf-8")
    functions = page[page.index('let OWING = null;'):page.index('const DIRECTION_LABEL =')]
    cases = {
        '2026-10-13: You asked to revisit a title.': 'plain',
        '2026-10-13: Requested confirmation of the plan.': 'plain',
        'Avery promised to send a draft.': 'mine',
        'The user owes Mara an answer.': 'mine',
        'Mara owes you feedback.': 'theirs',
        'Waiting on Fernhill for a test inbox; promised 2026-09-12.': 'theirs',
        'Promised a draft; owner is unclear.': 'plain',
    }
    script = '\n'.join([
        'const REM = {owner: "people/avery.md"};',
        'const byPath = () => ({title: "Avery Lin"});', functions,
        'console.log(JSON.stringify(' + json.dumps(list(cases)) + '.map(projectDirection)));',
    ])
    assert _run_reader_js(script) == list(cases.values())


def test_activity_disclosure_filters_and_refreshes_private_rows():
    page = TEMPLATE.read_text(encoding="utf-8")
    activity = page[page.index('function activityDisclosure('):page.index('\nfunction record(')]
    script = r'''
      let hidePrivate = false;
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        dataset: {type: attrs['data-type']},
        classList: {contains: name => (attrs.class || '').split(' ').includes(name), toggle() {}},
        appendChild(child) { this.children.push(child); },
        append(...nodes) { this.children.push(...nodes); },
        setAttribute(key, value) { this[key] = value; },
        querySelectorAll() { return this.children; }
      });
      const document = {documentElement: {classList: {contains: () => hidePrivate}}};
      const section = () => ({text: ''});
      const historyItems = () => Array.from({length: 9}, (_, i) => ({day: '2026-09-0' + (9-i), text: String(i)}));
      const historyRowContent = text => el('p', {class: Number(text) < 2 ? 'privacy-only' : ''});
      const activityType = text => Number(text) < 7 ? 'Decision' : 'Conversation';
      const threadDate = day => day;
      const privateHistoryNotice = () => el('p', {class: 'private-history-notice'});
    ''' + activity + r'''
      const panel = activityPanel({path: 'orgs/example.md'});
      const filters = panel.children.find(n => n.class === 'activity-filters');
      const list = panel.children.find(n => n.class === 'activity-list');
      const more = panel.children.find(n => n.class === 'btn-action activity-more');
      const shown = () => list.children.filter(n => !n.hidden).length;
      const states = [[shown(), more.textContent, more.hidden]];
      more.onclick(); states.push([shown(), more.textContent, more.hidden]);
      hidePrivate = true; list.refreshActivity();
      states.push([shown(), more.textContent, more.hidden]);
      more.onclick(); states.push([shown(), more.textContent, more.hidden]);
      filters.children.find(b => b.text === 'Conversation 2').onclick();
      states.push([shown(), more.textContent, more.hidden]);
      console.log(JSON.stringify({states, noticeNext: panel.children[panel.children.indexOf(list)+1].class}));
    '''
    assert _run_reader_js(script) == {
        'states': [[5, 'Show all 9', False], [9, 'Show less', False],
                   [7, 'Show less', False], [5, 'Show all 7', False], [2, 'Show all 2', True]],
        'noticeNext': 'private-history-notice',
    }


def test_unquoted_inline_html_never_parses_a_dom():
    page = TEMPLATE.read_text(encoding="utf-8")
    function = re.search(r"function quoteSpans\(.*?\n\}", page, re.S).group(0)
    inputs = ["plain prose", "<em>formatted prose</em>", "", "a &amp; b",
              '<a href="#r=sessions%2Fexample.md">Session</a>',
              '<span class="private" data-level="personal">Labelled prose</span>',
              '<code title="a long identifier">identifier</code>']
    # No document exists in Node: even attempting to build a DOM fails this test.
    assert _run_reader_js(function + "\nconsole.log(JSON.stringify(" + json.dumps(inputs)
                          + ".map(quoteSpans)));") == inputs


def test_thread_priority_uses_only_explicit_deadlines_and_blocking_words():
    page = TEMPLATE.read_text(encoding="utf-8")
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0)
                          for name in ["blocksWork", "blockerTag", "threadAge", "dueLabel", "threadDate", "fmtDate", "age", "daysSince"])
    cases = [
        {"text": "Please review the draft.", "since": "2026-10-17"},
        {"text": "This blocks the launch.", "since": "2026-10-17"},
        {"text": "The launch is blocked.", "since": "2026-10-17"},
        {"text": "Blocking the export.", "since": "2026-10-17"},
        {"text": "Review before we can launch.", "since": "2026-10-17"},
        {"text": "Review before lunch.", "since": "2026-10-17", "due": "2026-10-23"},
        {"text": "Unblocked already.", "since": "2026-09-01", "due": "2026-09-10"},
    ]
    result = _run_reader_js("\n".join([
        functions, 'const REM = {as_of: "2026-10-20"}, DAY_MS = 86400000;',
        'const calendarDay = text => text.slice(0, 10);',
        'const el = (tag, attrs) => attrs;',
        'const upcomingWhen = () => "", momentClass = () => "", momentData = () => ({}), ageNodes = text => [text], qageNode = (late, thread, r) => el(`span`, { class: `qage` + (late ? ` late` : ``), text: late ? t(late === 1 ? `1 day overdue` : `{n} days overdue`, { n: late }) : threadAge(thread, r) });',  # no calendar here: the age alone (#3406 in the browser test)
        'console.log(JSON.stringify(' + json.dumps(cases)
        + '.map(t => ({age: threadAge(t), tag: blockerTag(t)}))));',
    ]))
    assert [row["age"] for row in result] == ["3 days"] * 5 + ["3 days · due Oct 23", "49 days · overdue · Sep 10"]
    assert [bool(row["tag"]) for row in result] == [False, True, True, True, True, False, False]


@pytest.mark.parametrize('languages', [['zh', 'en'], ['en', 'zh']])
def test_interface_language_prefers_supported_non_english_and_leaves_record_prose_alone(tmp_path, monkeypatch, languages):
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build

    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    # A configured list: either order means Chinese (a detected one is ordered by share; test_rem_owner_language).
    monkeypatch.setattr('connectonion.rem.languages.owner_languages', lambda root: {'languages': languages, 'from': 'set (co rem config set languages)'})
    page = render(build(tmp_path / 'rem', datetime(2026, 10, 1, tzinfo=timezone.utc)), local=True)
    data = json.loads(re.search(r'const REM = (.*);', page).group(1))
    interface = page[page.index('let uiLanguage ='):page.index('function setInterfaceLanguage(')]
    script = '\n'.join([
        '(function() {', 'const REM = ' + json.dumps(data) + ';', interface,
        'const original = REM.records.find(r => r.path === "people/mara-ostrowski.md").text;',
        'const labels = [t("People"), t("Between you")];',
        'uiLanguage = "en"; labels.push(t("People"));',
        'REM.your_languages = ["en", "zh"];',
        'console.log(JSON.stringify({labels, original}));', '})();',
    ])
    result = _run_reader_js(script)
    assert result['labels'] == ['人物', '我们之间', 'People']
    assert result['original'] == next(r['text'] for r in data['records'] if r['path'] == 'people/mara-ostrowski.md')


@pytest.mark.parametrize('storage', [
    "Object.defineProperty(globalThis, 'localStorage', {get() { throw Error('blocked'); }});",
    "globalThis.localStorage = {getItem() { throw Error('blocked'); }, setItem() { throw Error('blocked'); }};",
    "delete globalThis.localStorage;",
])
def test_reader_preferences_survive_unavailable_or_throwing_storage(storage):
    function = re.search(r'function readerStorage\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js('\n'.join([
        function, storage,
        '(async () => { console.log(JSON.stringify([await readerStorage("co-rem-ui-language"),',
        'await readerStorage("co-rem-ui-language", "zh")])); })();',
    ]))
    assert result == [None, None]


def test_dynamic_reader_chrome_translates_without_changing_english():
    page = TEMPLATE.read_text()
    interface = page[page.index('const UI ='):page.index('function setInterfaceLanguage(')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['age', 'dueLabel', 'threadDate', 'fmtDate', 'citationDate', 'chipLabel', 'isWebSource', 'webSource'])
    result = _run_reader_js('\n'.join([
        '(() => { let uiLanguage = "en";', interface, functions,
        'const REM = {as_of: "2026-10-20"}, calendarDay = day => day;',
        'const daysSince = day => Number(day), citationSource = () => "", citationId = () => "";',
        'const sourceChannel = () => "";',
        'const labels = () => [age("10"), age("1"), age("0"), citationDate({}, "99"),',
        'dueLabel({due: "2026-10-19"}), dueLabel({due: "2026-10-21"}),',
        't("Read {n} items", {n: 240}), t("Rewrote {n} pages", {n: 7}),',
        't("{n} runs", {n: 10}), t("{n} written of {m}", {n: 3, m: 6, unit: " 人"})];',
        'const en = labels(); uiLanguage = "zh"; const zh = labels();',
        'console.log(JSON.stringify({en, zh})); })();',
    ]))
    assert result['en'] == ['10 days', '1 day', 'today', 'source 99', 'overdue · Yesterday', 'due Oct 21',
                            'Read 240 items', 'Rewrote 7 pages', '10 runs', '3 written of 6']
    assert result['zh'] == ['10 天', '1 天', '今天', '来源 99', '已逾期 · 昨天', '到期 10月21日',
                            '阅读了 240 项', '改写了 7 页', '10 次运行', '6 人中，3 人有内容']


@pytest.mark.parametrize('source', ['unbroken' * 80 + ':fixture', 'gmail:fixture', ''],
                         ids=['long-source', 'undated-mail', 'missing'])
def test_undated_quiet_citation_uses_number_instead_of_source_label(source):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['citationDate', 'notebookZone', 'calendarDay', 'fmtDate'])
    result = _run_reader_js('\n'.join([
        functions, 'const REM = {source_context: {}};',
        'const citationSource = () => ' + json.dumps(source) + ', citationId = citationSource;',
        'const chipLabel = () => ' + json.dumps(source) + ';',
        'const labels = [citationDate({}, "99")];',
        'REM.source_context[' + json.dumps(source) + '] = {time: "2026-10-20"};',
        'labels.push(citationDate({}, "99")); console.log(JSON.stringify(labels));',
    ]))
    assert result == ['source 99', 'Oct 20']


def test_reader_browser_evaluate_strings_compile():
    import ast
    scripts = []
    for path in sorted((TEMPLATE.parents[2] / 'tests/e2e/cli').glob('test_rem*reader*browser.py')):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'evaluate' and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                scripts.append({'file': path.name, 'line': node.lineno, 'source': node.args[0].value})
    assert scripts
    script = '\n'.join([
        'const vm = require("node:vm"), scripts = ' + json.dumps(scripts) + ';',
        'for (const script of scripts) new vm.Script(script.source, {filename: script.file + ":" + script.line});',
        'console.log(JSON.stringify(scripts.length));',
    ])
    assert _run_reader_js(script) == len(scripts)


# owner: what reader.py hands the page as owner_language (languages.owner_language) for that list.
@pytest.mark.parametrize('languages,owner,browser,expected', [
    (['en', 'zh'], 'zh', 'en-AU', 'zh'), (['ja', 'en', 'zh'], 'ja', 'en-AU', 'zh'),
    (['en'], 'en', 'zh-CN', 'zh'), ([], None, 'zh-TW', 'zh'),
    (['ja', 'en'], 'ja', 'ja-JP', 'en'), ([], None, 'en-AU', 'en'),
])
def test_reader_interface_language_default(languages, owner, browser, expected):
    page = TEMPLATE.read_text()
    default = page[page.index('let uiLanguage ='):page.index('let peopleColumns =')]
    result = _run_reader_js('\n'.join([
        '(() => { const REM = ' + json.dumps({'your_languages': languages, 'owner_language': owner}) + ';',
        'const navigator = {language: ' + json.dumps(browser) + '};', default,
        'console.log(JSON.stringify(uiLanguage)); })();',
    ]))
    assert result == expected


def test_changed_field_matches_raw_facts_before_display_formatting():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['changedValue', 'factText', 'plainLine', 'pageWords'])
    script = '\n'.join([
        '(() => {', functions, 'const youify = value => value;',
        'const r = {path: "people/avery-lin.md"};',
        'let items; const parseFacts = () => new Map([["First contact", items]]);',
        'const firstBuild = () => false; let memoryPass = {claims: [{record: r.path, field: "first contact",',
        'before: "2026-09-01", after: "2026-10-01"}]};',
        'const check = () => { const classes = [];',
        'const node = {textContent: "1 Oct 2026", classList: {add: value => classes.push(value)}};',
        'changedValue(node, r, "First contact"); return {classes, title: node.title}; };',
        'items = [{value: "2026-10-01", qualifier: ""}]; const date = check();',
        'items = [{value: "2026-10-02", qualifier: ""}]; const superseded = check();',
        'items = [{value: "https://example.com", qualifier: "work"}, {value: "https://example.com/pilot", qualifier: ""}];',
        'memoryPass.claims[0].after = "https://example.com (work); https://example.com/pilot";',
        'const multiple = check(); memoryPass.claims = []; const older = check();',
        'console.log(JSON.stringify({date, superseded, multiple, older})); })();',
    ])
    result = _run_reader_js(script)
    assert result['date'] == {'classes': ['changed-value'], 'title': 'Changed last night: 2026-09-01 → 2026-10-01'}
    assert result['multiple']['classes'] == ['changed-value']
    assert result['superseded'] == result['older'] == {'classes': []}


def test_update_markers_follow_latest_pass_in_the_invented_notebook(tmp_path, monkeypatch):
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    from connectonion.rem.reader import snapshot
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build

    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    data = snapshot(build(tmp_path / 'rem', datetime(2026, 10, 1, 12, tzinfo=timezone.utc)))
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['passRuns', 'lastPass', 'firstBuild', 'runTime', 'sameClaim', 'updatedMarker'])
    result = _run_reader_js('\n'.join([
        '(() => { const REM = ' + json.dumps(data) + ';', functions,
        'const HOUR = 3600e3, FAILED = /^(failed|abandoned|error|refused|timeout)/i;',
        re.search(r'^const STAMP = .*$', page, re.M).group(0),
        'const byPath = path => REM.records.find(r => r.path === path);',
        'const listedRecords = () => REM.records, byActivity = () => 0, sourceName = value => value;',
        'const el = (tag, attrs, children) => ({...attrs, children});',
        'const memoryPass = lastPass();',
        'console.log(JSON.stringify({changed: memoryPass.changed.map(r => r.path).sort(),',
        'mara: updatedMarker(byPath("people/mara-ostrowski.md")),',
        'eyebrow: updatedMarker(byPath("people/mara-ostrowski.md"), true),',
        'tomas: updatedMarker(byPath("people/tomas-reyes.md"))})); })();',
    ]))
    assert result['changed'] == ['orgs/fernhill-labs.md', 'people/avery-lin.md',
                                 'people/mara-ostrowski.md', 'projects/harbour.md']
    assert result['mara'] == {'class': 'fresh-label', 'text': 'last night',
                              'title': "Updated in last night's pass"}
    assert result['eyebrow']['children'][0]['text'] == '●'
    assert result['eyebrow']['children'][1] == 'updated last night'
    assert result['tomas'] is None


def test_record_freshness_labels_translate_without_changing_english():
    page = TEMPLATE.read_text()
    interface = page[page.index('const UI ='):page.index('function setInterfaceLanguage(')]
    labels = ['last activity', 'file updated', 'last mapped session', 'last name match',
              'archived messages', 'last night', "Updated in last night's pass"]
    result = _run_reader_js('\n'.join([
        '(() => { let uiLanguage = "en";', interface,
        'const labels = ' + json.dumps(labels) + ';',
        'const en = labels.map(label => t(label)); uiLanguage = "zh";',
        'console.log(JSON.stringify({en, zh: labels.map(label => t(label))})); })();',
    ]))
    assert result['en'] == labels
    assert result['zh'] == ['最近动态', '文件更新于', '最近会话', '最近名称匹配',
                            '条存档消息', '昨夜', '昨夜整理时更新']


def test_audited_chrome_uses_category_nouns_and_keeps_english_labels():
    page = TEMPLATE.read_text()
    interface = page[page.index('const UI ='):page.index('function setInterfaceLanguage(')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['categoryCount', 'usageCaption', 'refusalReason', 'sourceLabel', 'threadDate', 'fmtDate', 'notebookZone', 'calendarDay'])
    result = _run_reader_js('\n'.join([
        '(() => { let uiLanguage = "zh";', interface, functions,
        'const REM = {source_context: {"claude-code:12345678-1234-1234-1234-123456789abc:1": {time: "2026-09-03T12:00:00Z"}}};',
        'const categories = ["people", "orgs", "projects", "skills", "decisions", "principles"];',
        'const zh = categories.map(c => categoryCount(c, {written: 3, mapped: 6}, 6));',
        'const emptyCounts = categories.map(c => categoryCount(c, null, 3));',
        'const labels = [t("Waiting on you"), t("Current context"), t("daily-update"),',
        'usageCaption({count: 2, last: "2026-10-10"}),',
        'refusalReason("Changed page has no numbered evidence references"),',
        'refusalReason("Missing or duplicate citation: 22"),',
        'sourceLabel("claude-code:12345678-1234-1234-1234-123456789abc:1"), sourceLabel("claude-code:" + "a".repeat(50))];',
        'uiLanguage = "en";',
        'const en = categories.map(c => categoryCount(c, {written: 3, mapped: 6}, 6));',
        'console.log(JSON.stringify({zh, emptyCounts, labels, en, englishReason: refusalReason("Missing or duplicate citation: 22")})); })();',
    ]))
    units = ['人', '个组织', '个项目', '项', '项', '条']
    # Skills say how many there are; "written of" was the notebook's bookkeeping, not the owner's (sprint 13).
    assert result['zh'] == [f'6 {unit}中，3 {unit}有内容' if unit != '项' or i == 4 else '6 个技能' for i, unit in enumerate(units)]
    assert result['emptyCounts'] == [f'3 {unit}' if unit != '项' or i == 4 else '3 个技能' for i, unit in enumerate(units)]
    assert result['en'] == ['3 written of 6'] * 3 + ['6 skills'] + ['3 written of 6'] * 2
    assert result['labels'] == ['等你处理', '当前背景', '每日更新', '2 次技能名称匹配 · 最近 10月10日 · 版本未验证',
                                '改动的页面缺少编号来源引用', '缺失或重复的引用：22', 'Claude Code 会话 · 9月3日', 'claude-code:aaaaaaaa…']
    assert result['englishReason'] == 'Missing or duplicate citation: 22'


def test_activity_translates_known_refusals_before_joining_separate_errors():
    page = TEMPLATE.read_text()
    interface = page[page.index('const UI ='):page.index('function setInterfaceLanguage(')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['refusalReason', 'unwritten'])
    errors = ['Missing section: Facts', 'Cited local file needs a file: source ID and SHA-256: 22',
              'Fact without a citation: Role; cite the message it came from, or write Unknown',
              'Page cites only the page itself and the coverage note; nothing about the subject was read']
    result = _run_reader_js('\n'.join([
        '(() => { let uiLanguage = "zh";', interface, functions,
        'const run = {refusals: [{record: "people/avery-lin.md", errors: ' + json.dumps(errors) + '}]};',
        'const zh = unwritten(run)[0].why; uiLanguage = "en";',
        'console.log(JSON.stringify({zh, en: unwritten(run)[0].why})); })();',
    ]))
    assert result['en'] == '; '.join(errors)
    assert result['zh'] == ('缺少章节：Facts；引用本地文件须有 file: 来源 ID 与 SHA-256：22；'
                            '事实缺少引用：Role；请引用原消息，或填写 Unknown；'
                            '页面仅引用自身与覆盖记录，未阅读主题相关材料')


@pytest.mark.parametrize('source,dated,expected', [
    ('outlook:123456789abc:Returned client agreement.pdf', True,
     'outlook:123456789abc:Returned client agreement.pdf'),
    ('outlook:' + 'a' * 40 + ':Returned client agreement.pdf', False,
     'outlook:' + 'a' * 40 + ':Returned client agreement.pdf'),
    ('gmail:123456789abc', True, 'gmail:123456789abc'),
    ('claude-code:human-readable-session-name:1', True, 'claude-code:human-readable-session-name:1'),
    ('codex:12345678-1234-1234-1234-123456789abc:2', True, 'Codex session · Sep 3'),
    ('claude-code:12345678-1234-1234-1234-123456789abc:2', True, 'Claude Code session · Sep 3'),
    ('codex:12345678-1234-1234-1234-123456789abc:2', False, 'codex:12345678…:2'),
    ('file:' + 'b' * 32, True, 'file:bbbbbbbb…'),
    ('gmail:' + 'c' * 31, False, 'gmail:' + 'c' * 31),
])
def test_source_labels_only_shorten_opaque_segments(source, dated, expected):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['sourceLabel', 'threadDate', 'fmtDate', 'notebookZone', 'calendarDay'])
    context = {source: {'time': '2026-09-03T12:00:00Z'}} if dated else {}
    result = _run_reader_js('\n'.join([
        functions, 'const REM = {source_context: ' + json.dumps(context) + '};',
        'console.log(JSON.stringify(sourceLabel(' + json.dumps(source) + ')));',
    ]))
    assert result == expected


def test_reader_near_duplicate_obligations_keep_direction_dates_and_sources():
    page = TEMPLATE.read_text()
    functions = page[page.index('function obligationWords('):page.index('function threadCounterpart(')]
    raw = re.search(r'function rawSection\(.*?\n\}', page, re.S).group(0)
    script = r'''
      const REM = {source_context: {}}, COMMENT = /<!--[\s\S]*?-->/g, DAY_MS = 86400000;
    ''' + raw + functions + r'''
      const entry = (name, text, source = 'gmail:letter', day = '2026-09-30', dir = 'mine') => ({
        r: {path: 'people/' + name + '.md', text: '# ' + name + '\n\n## Sources\n- [1] ' + source},
        t: {text, since: day, dir}
      });
      const a = entry('mara', 'You owe a Letter of Support draft with contribution questions [1].');
      const b = entry('tomas', 'Please send a support letter draft with contribution questions [1].', 'gmail:other', '2026-10-01');
      const c = entry('ines', 'A completely reworded request [1].');
      const groups = threadGroups([a, b, c]);
      const bridge = threadGroups([a, {...a, t: {...a.t, since: '2026-10-06'}},
        {...a, t: {...a.t, since: '2026-10-12'}}]);
      REM.source_context = {'gmail:one': {source: 'gmail', thread: 'fixture-thread'},
        'gmail:two': {source: 'gmail', thread: 'fixture-thread'}};
      const evidence = item => obligationEvidence(item);
      console.log(JSON.stringify({
        grouped: groups.map(group => group.map(entry => entry.r.path)),
        bridge: bridge.map(group => group.length),
        sharedThread: sameObligation(evidence(entry('mara', 'Travel itinerary [1].', 'gmail:one')),
          evidence(entry('ines', 'Please check invoices [1].', 'gmail:two'))),
        opposite: sameObligation(evidence(a), evidence({...b, t: {...b.t, dir: 'theirs'}})),
        older: sameObligation(evidence(a), evidence({...b, t: {...b.t, since: '2026-10-08'}})),
        quoteOnly: sameObligation(evidence(entry('mara', 'Invoice audit “send the details” [1].')),
          evidence(entry('tomas', 'Travel itinerary “send the details” [1].', 'gmail:travel'))),
        unresolved: sameObligation(evidence(entry('mara', 'First request [9].')),
          evidence(entry('tomas', 'Unrelated invoice [9].')))
      }));
    '''
    result = _run_reader_js(script)
    assert result == {'grouped': [['people/mara.md', 'people/tomas.md'], ['people/ines.md']],
                      'bridge': [2, 1], 'sharedThread': False,
                      'opposite': False, 'older': False, 'quoteOnly': False, 'unresolved': False}


def test_reader_language_swap_reuses_parsing_and_restores_original():
    page = TEMPLATE.read_text()
    swap = re.search(r'function swapLanguage\(.*?\n\}', page, re.S).group(0)
    parsing = page[page.index('const UNKNOWN_LINE ='):page.index('function mappedContact(')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['splitTrailers', 'plainLine', 'pageWords'])
    script = parsing + functions + swap + r'''
      const FACTS = new Map(), SESSION_TEXT = new Map(), youify = text => text;
      const r = {path: 'people/avery-lin.md', category: 'people', title: 'Avery Lin',
        text: '# Avery Lin\n\nAn original lead [1].',
        translations: {zh: '# Avery Lin\n\n中文摘要 [1].'}};
      const summaries = [known(r).summary];
      swapLanguage(r, 'zh'); summaries.push(known(r).summary);
      swapLanguage(r, ''); summaries.push(known(r).summary);
      swapLanguage(r, 'ja'); summaries.push(known(r).summary);
      console.log(JSON.stringify(summaries));
    '''
    assert _run_reader_js(script) == ['An original lead.', '中文摘要.', 'An original lead.', 'An original lead.']


def test_skills_table_says_last_used_in_words_keeps_tab_and_view_in_the_address_and_orders_families():
    """#3094: the Skills table's pure parts. Last used reads in words; the tab and the view are in the address
    (the default view adds nothing); the largest family is the first tab and Other the last."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['notebookZone', 'calendarDay', 'skillAgo', 'skillsHref', 'skillsState', 'skillFamilyCounts'])
    result = _run_reader_js(re.search(r'const SKILL_VIEWS = .*', page)[0] + '\n' + functions + r"""
      const REM = {as_of: '2026-10-01T12:00:00Z'}, location = {hash: ''};
      const rows = ['Lark', 'Other', 'Other', 'Other', 'Other', 'co', 'co', 'Lark', 'Lark'].map(family => ({family}));
      const at = hash => { location.hash = hash; return skillsState(rows); };
      console.log(JSON.stringify({
        ago: ['2026-10-01', '2026-09-30', '2026-09-26', '2026-09-18', '2026-09-17', '2026-08-03', '2026-08-02', '2026-06-23'].map(skillAgo),
        hrefs: [{family: '', view: 'most'}, {family: 'Lark', view: 'most'}, {family: '', view: 'recent'}, {family: 'A B', view: 'family'}].map(skillsHref),
        states: ['#c=skills', '#c=skills&family=Lark&v=recent', '#c=skills&family=Gone&v=nope', '#c=skills&v=family'].map(at),
        families: skillFamilyCounts(rows)}));
    """)
    assert result['ago'] == ['Today', 'Yesterday', '5 days ago', '13 days ago', '2 weeks ago', '8 weeks ago', '2 months ago', '3 months ago']
    assert result['hrefs'] == ['#c=skills', '#c=skills&family=Lark', '#c=skills&v=recent', '#c=skills&family=A%20B&v=family']
    assert result['states'] == [{'family': '', 'view': 'most'}, {'family': 'Lark', 'view': 'recent'},
                                {'family': '', 'view': 'most'}, {'family': '', 'view': 'family'}]  # an unknown tab or view is All, Most used
    assert result['families'] == [['Lark', 3], ['co', 2], ['Other', 4]]


def test_reader_skill_line_is_the_first_plain_clause():
    """Sprint 13: a skill shows one line of what it does, not the description's whole paragraph."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['skillClause', 'plainLine', 'pageWords'])
    result = _run_reader_js(page[page.index('const UNKNOWN_LINE ='):page.index('const UNKNOWN_LINE =') + 400].split('\n')[0] + '\n'
                            + ''.join(page[page.index('const ' + name + ' ='):].split('\n')[0] + '\n'
                                      for name in ['UNFILLED_LINE', 'SKILL_NO_DESCRIPTION', 'SKILL_ABBREVIATION'])
                            + 'const youify = text => text;\n' + functions + r'''
      console.log(JSON.stringify([
        'Drive one browser from the shell to open pages, with the outcome checked against browser state.[1]',
        'Install the framework — `pip install x` for Python. Then run it.',
        'This skill guides an agent through a short group reply; it aims to keep context.',
        '飞书日记流程提供记录规则；目标是把消息保存到 daily/。[1]',
        '用故事化漫画讲客户案例——从大纲到成品。',
        'AI语言特征修复 (user)',
        'Unknown — description not provided',
        'Unknown — not investigated yet',
        'Run a prompt on a recurring interval (e.g. /loop 5m /foo). Omit it to self-pace.',
        "Write to Mr. Smith's team about the launch.",
        'An A.I. helper for the inbox. It also files.',
        'Send mail (see docs; it works) to people',
        'Compare plans vs. budgets and flag drift.',
        '飞书视频会议：查询会议记录与会议产物，妙记搜索与上传下载编辑，机器人参与会议，查询进行中的会议与实时会议内容。',
        '...',
        '。',
        'Unknown — the source gives no summary',
      ].map(skillClause)));
    ''')
    assert result == ['Drive one browser from the shell to open pages', 'Install the framework',
                      'Guides an agent through a short group reply', '飞书日记流程提供记录规则',
                      '用故事化漫画讲客户案例', 'AI语言特征修复', '', '',
                      'Run a prompt on a recurring interval (e.g. /loop 5m /foo)', "Write to Mr. Smith's team about the launch",
                      'An A.I. helper for the inbox', 'Send mail (see docs; it works) to people',
                      'Compare plans vs. budgets and flag drift', '飞书视频会议：查询会议记录与会议产物',
                      '...', '。', 'Unknown — the source gives no summary']


def test_reader_translated_relationship_takes_precedence_over_index_prose():
    page = TEMPLATE.read_text()
    parsing = page[page.index('const UNKNOWN_LINE ='):page.index('// ---------- the sheet:')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['splitTrailers', 'swapLanguage'])
    script = parsing + functions + r'''
      const REM = {}, SESSION_TEXT = new Map(), youify = text => text;
      const r = {path: 'people/avery-lin.md', title: 'Avery Lin', category: 'people',
        index: {how_known: 'Original indexed relationship'},
        text: '# Avery Lin\n\n## Our relationship\n- An original relationship [1].',
        translations: {zh: '# Avery Lin\n\n## Our relationship\n- 中文相识经过 [1].'}};
      const values = [facts(r).how];
      swapLanguage(r, 'zh'); values.push(facts(r).how);
      swapLanguage(r, ''); values.push(facts(r).how);
      console.log(JSON.stringify(values));
    '''
    assert _run_reader_js(script) == ['Original indexed relationship', '中文相识经过.', 'Original indexed relationship']


@pytest.mark.parametrize('separator', ['；', ';', '：', ':', '—'])
def test_reader_waiting_summary_trims_chinese_separators(separator):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['morningWords', 'withoutDateClutter', 'plainLine', 'capFirst', 'threadWords', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const inCategory = () => [], youify = text => text;
      const r = {title: 'Avery Lin'}, separator = ''' + json.dumps(separator) + r''';
      uiLanguage = 'zh';
      const chinese = morningWords('请签署试点协议' + separator + ' ，、；：— 后续安排明天讨论 [4]', r);
      uiLanguage = 'en';
      console.log(JSON.stringify([chinese,
        morningWords('Review the draft: keep this clause — and this one; discuss tomorrow [4]', r)]));
    ''')
    assert result == [{'words': '请签署试点协议' + separator + ' ，、；：— 后续安排明天讨论', 'context': '[4]'},
                      {'words': 'Review the draft: keep this clause — and this one; discuss tomorrow', 'context': '[4]'}]


def test_reader_parsed_facts_cache_follows_language_override_and_text_changes():
    page = TEMPLATE.read_text()
    parsing = page[page.index('const UNKNOWN_LINE ='):page.index('// ---------- the sheet:')]
    result = _run_reader_js(parsing + r'''
      const r = {path: 'people/avery.md', text: '# Avery\n\n## Facts\n- Role: Professor [1]\n- Company: Example Lab [1]\n',
        translations: {zh: '# Avery\n\n## Facts\n- Role: 理学院教授 [1]\n- Company: 示例实验室（历史任职） [1]\n'}};
      uiLanguage = 'zh';
      const chinese = parseFacts(r), reused = parseFacts(r) === chinese;
      uiLanguage = 'en';
      const english = parseFacts(r);
      uiLanguage = 'zh';
      const restored = parseFacts(r) === chinese;
      r.readLanguage = '';
      const override = parseFacts(r) === english;
      delete r.readLanguage;
      r.translations.zh = r.translations.zh.replace('理学院教授', '副教授');
      console.log(JSON.stringify({role: chinese.get('Role'), company: chinese.get('Company'),
        english: english.get('Role')[0].value, reused, restored, override,
        updated: parseFacts(r).get('Role')[0].value}));
    ''')
    assert result == {'role': [{'value': '理学院教授', 'qualifier': '', 'citations': ['1']}],
                      'company': [{'value': '示例实验室', 'qualifier': '历史任职', 'citations': ['1']}],
                      'english': 'Professor', 'reused': True, 'restored': True, 'override': True, 'updated': '副教授'}



def test_reader_history_accepts_chinese_colon_and_preserves_citations():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['listItems', 'historyItems'])
    result = _run_reader_js(functions + r'''
      console.log(JSON.stringify(historyItems('- 2026-10-15：Theo Park 发来合同 [3].\n- 2026-10-14: 已确认 [2].')));
    ''')
    assert result == [{'day': '2026-10-15', 'end': '', 'text': 'Theo Park 发来合同 [3].'},
                      {'day': '2026-10-14', 'end': '', 'text': '已确认 [2].'}]


def test_reader_merged_threads_exclude_empty_prose_and_the_rows_own_person():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['threadEntries', 'threadGroups', 'obligationEvidence', 'obligationWords',
                                       'sameObligation', 'plainLine', 'threadWords', 'rawSection', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const REM = {owner: 'people/ellis.md'}, COMMENT = /<!--[\s\S]*?-->/g, DAY_MS = 86400000;
      const youify = text => text;
      const records = [
        {path: REM.owner, title: 'Avery Lin', category: 'people'},
        {path: 'people/mara.md', title: 'Mara Ostrowski', category: 'people'},
        {path: 'people/mara-alias.md', title: 'Mara Ostrowski', category: 'people'},
        {path: 'people/mia-chen.md', title: 'Mia Chen', category: 'people'}
      ];
      const inCategory = () => records, listedRecords = () => records;
      const threads = r => ({items: r.items});
      for (const r of records) {
        r.text = '# ' + r.title + '\n\n## Sources\n- [1] gmail:shared';
        r.items = [{text: 'You owe Mara Ostrowski a signed agreement [1].', dir: 'mine', since: '2026-10-15'}];
      }
      records[0].items = [{text: ' ', originalText: 'You owe Mara Ostrowski a signed agreement [1].', dir: 'mine', since: '2026-10-16'},
        {text: 'You owe Mia Chen [1]', dir: 'mine', since: '2026-10-15'},
        {text: '[1].', dir: 'mine', since: '2026-10-16'}];
      records[1].items.push({...records[1].items[0]});
      const merged = threadEntries();
      console.log(JSON.stringify(merged.map(({r, t, also}) => ({person: r.title, text: t.text,
        also: also.map(person => person.title)}))));
    ''')
    assert result == [{'person': 'Mara Ostrowski', 'text': 'You owe Mara Ostrowski a signed agreement [1].',
                       'also': ['Mia Chen']}]


@pytest.mark.parametrize('marker', ['Now:', 'Now：', '现在：'])
def test_reader_insight_labels_tolerate_chinese_punctuation(marker):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['memoryStatement', 'newestStanding', 'plainLine', 'listItems', 'capFirst', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const REM = {}, youify = text => text;
      const section = (r, name) => name === 'insight' ? {text: '- ' + r.marker + ' 已完成交付 [1].'} : null;
      const known = () => ({summary: ''});
      console.log(JSON.stringify(memoryStatement({path: 'people/arthur.md', category: 'people',
        marker: ''' + json.dumps(marker) + r'''})));
    ''')
    assert result == '已完成交付.'


@pytest.mark.parametrize('separator', [': ', '：', '： ', ' — '])
def test_reader_project_standing_tolerates_date_colon_without_space(separator):
    page = TEMPLATE.read_text()
    function = re.search(r'function newestStanding\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js(function + r'''
      const REM = {}, section = () => ({text: ''' + json.dumps('- 2026-10-15' + separator + '已经交付 [1].') + r'''});
      console.log(JSON.stringify(newestStanding({path: 'projects/launch.md', category: 'projects'})));
    ''')
    assert result == '已经交付 [1].'


@pytest.mark.parametrize('text,expected', [
    ('Earlier finding! Dr. Mara gives examples, e.g. support letters',
     'Dr. Mara gives examples, e.g. support letters'),
    ('Earlier question? You owe Mara a draft: “I will send it. Please wait!” (2026-10-14)',
     'You owe Mara a draft: “I will send it. Please wait!” (2026-10-14)'),
    ('Earlier finding; A separate supported clause', 'A separate supported clause'),
    ('Version 3.5 uses example.test: keep this, and that.',
     'Version 3.5 uses example.test: keep this, and that.'),
    ('前文。需要草稿：保留说明，及细节', '需要草稿：保留说明，及细节'),
    ('前文！「请等待。稍后答复！」（日期）需要草稿', '「请等待。稍后答复！」（日期）需要草稿'),
    ('前文？需要草稿', '需要草稿'),
    ('前文；需要草稿', '需要草稿'),
])
def test_reader_evidence_boundaries_preserve_english_and_add_cjk(text, expected):
    function = re.search(r'function sentenceEnds\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + '\nconst text = ' + json.dumps(text) + r''';
      console.log(JSON.stringify(text.slice(sentenceEnds(text).at(-1)).trim()));
    ''')
    assert result == expected


@pytest.mark.parametrize('punctuation', ['.', '!', '?', ';', ':', ',', '。', '！', '？', '；', '：', '，'])
@pytest.mark.parametrize('brackets,space', [('[]', ' '), ('[]', ''), ('［］', ' '), ('［］', '')])
def test_reader_privacy_passages_keep_chinese_tags_with_their_words(punctuation, brackets, space):
    label = brackets[0] + 'personal' + brackets[1]
    secret = '私密日期' + space + label + ' [13]' + punctuation
    text = '公开介绍。' + secret + '用户还需进行秘密后续联系' + space + label + '。公开结尾。'
    result = _run_reader_js('const text = ' + json.dumps(text) + r''';
      const passages = [];
      const publicText = privatePassages(text, (passage, level) => { passages.push([passage, level]); return ''; });
      console.log(JSON.stringify({passages, publicText, labelled: hasPrivacy(text)}));
    ''')
    assert result['publicText'] == '公开介绍。公开结尾。'
    assert len(result['passages']) == 2
    assert all(level == 'personal' for passage, level in result['passages'])
    assert result['labelled']


def test_reader_privacy_plain_summaries_preserve_public_words_links_and_inline_code():
    page = TEMPLATE.read_text()
    plain = re.search(r'function plainLine\(.*?\n\}', page, re.S).group(0)
    plain += '\n' + re.search(r'function pageWords\(.*?\n\}', page, re.S).group(0)
    text = ('公开介绍。秘密文件 `case.txt` 和 [同事](people/secret.name.md)[sensitive] [1]。'
            '秘密日期。 [personal] [13]用户秘密后续联系[personal]。公开结尾。')
    result = _run_reader_js(plain + '\nconst youify = text => text;\nconst text = ' + json.dumps(text) + r''';
      console.log(JSON.stringify({plain: plainLine(text), original: plainLine(text, true),
        stripped: unlabelled(text)}));
    ''')
    assert result['plain'] == result['stripped'] == '公开介绍。公开结尾。'
    assert '[personal]' in result['original'] and '秘密文件' in result['original']


@pytest.mark.parametrize('secret', [
    '秘密的报价是3.5万元[personal]。',
    '“秘密一。秘密二”[personal]。',
    '「秘密一！秘密二？」［sensitive］。',
    '"秘密一。秘密二"[personal]。',
    '秘密网址https://secret.example/path[personal]。',
    '秘密地址secret@example.test[sensitive]。',
    '秘密资料 [同事](people/secret.name.md) 和 `case.txt`[personal]。',
])
def test_reader_privacy_does_not_split_quotes_decimals_or_addresses(secret):
    text = '公开介绍。' + secret + '公开结尾。'
    result = _run_reader_js('const text = ' + json.dumps(text) + r''';
      const passages = [];
      const publicText = privatePassages(text, passage => { passages.push(passage); return ''; });
      console.log(JSON.stringify({publicText, passages}));
    ''')
    assert result['publicText'] == '公开介绍。公开结尾。'
    assert result['passages'] == [secret]


def test_reader_session_search_removes_labelled_passages_before_indexing_and_truncating():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['ownerAsYou', 'sessionPreview', 'sessionText', 'sessionExcerpt', 'sessionMessages', 'sessionOpen', 'markedText', 'sessionUnquote', 'sessionSection'])
    result = _run_reader_js(functions + r'''
      const SESSION_TEXT = new Map();
      const r = {path: 'sessions/fixture.md', title: 'Public session',
        session_summary: '公开摘要。秘密摘要[personal]。',
        text: '## What you typed\n公开问题。秘密问题［personal］。\n## Final reply\n秘密答复[sensitive]。公开答复。'};
      console.log(JSON.stringify({text: sessionText(r), excerpt: sessionExcerpt(r, ['秘密'])}));
    ''')
    assert '秘密' not in json.dumps(result, ensure_ascii=False)
    assert result['text']['you'] == '公开问题。'
    assert result['text']['agent'] == '公开答复。'


@pytest.mark.parametrize('secret', [
    '"秘密引语。秘密后半句"[personal]。',
    '“秘密引语！秘密后半句”［sensitive］。',
    '秘密的报价是3.5万元[personal]。',
    '秘密地址secret@example.test[sensitive]。',
    '秘密条件 & 更多条件[personal]。',
])
def test_reader_inline_privacy_wraps_the_full_passage_after_html_escaping(secret):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['esc', 'inline', 'pageWords'])
    html = _run_reader_js(functions + r'''
      const youify = text => text, quoteSpans = text => text,
        uncertainCitations = text => text, tetherCitations = text => text;
      console.log(JSON.stringify(inline('公开介绍。' + ''' + json.dumps(secret) + r''' + '公开结尾。', 'fixture.md')));
    ''')
    assert html.count('class="private"') == 1
    assert html.startswith('公开介绍。<span class="private"')
    assert html.endswith('</span>公开结尾。')
    assert not re.search(r'[\[［](personal|sensitive)[\]］]', html)
    from xml.etree.ElementTree import fromstring
    root = fromstring('<p>' + html + '</p>')
    assert len(root) == 1 and root[0].get('class') == 'private'
    assert root.text + root[0].tail == '公开介绍。公开结尾。'


def test_reader_classifies_a_full_session_reply_before_truncating_its_preview():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['sessionFinalReply', 'sessionQuote'])
    result = _run_reader_js(functions + r'''
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children, appendChild() {}});
      const sessionUnquote = text => text, sessionSection = r => r;
      const sessionButton = () => ({});
      const full = '秘密'.repeat(700) + '［personal］。';
      const result = sessionFinalReply(full);
      console.log(JSON.stringify(result.children[1]));
    ''')
    assert result['class'] == 'session-quote private'
    assert len(result['textContent']) == 601
    assert result['sessionFullText'].endswith('［personal］。')


def test_written_thread_dates_and_evidence_backed_request_groups():
    page = TEMPLATE.read_text()
    names = ['writtenDatePattern', 'writtenDates', 'threads', 'listItems', 'isCalm', 'direction', 'projectDirection', 'owing', 'rawSection',
             'threadEntries', 'obligationWords', 'obligationEvidence', 'sameObligation', 'threadGroups']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      const REM = {as_of: '2026-10-20T12:00:00Z', owner: 'people/avery-lin.md'}, DAY_MS = 86400000;
      const COMMENT = /<!--[\s\S]*?-->/g, calendarDay = value => value.slice(0, 10), daysSince = () => 0;
      let OWING = null;
      const byPath = () => ({title: 'Avery Lin'}), plainLine = text => text, threadWords = text => text;
      let records = [];
      const listedRecords = () => records;
      const entry = (path, text, n = 4, source = 'outlook:aa11bb22cc33') => ({
        path, title: path.startsWith('people') ? 'Theo Park' : 'Northgate University',
        category: path.split('/')[0], text: '# Page\n\n## Open threads\n- ' + text + '\n\n## Sources\n- [' + n + '] ' + source
      });
      records = [entry('people/theo-park.md', 'T3 capstone agreement: Theo asks the user to fill in the collaborator details, sign the execution section and reply all by 2026-10-23 [15][16].', 15),
        entry('orgs/northgate-university.md', 'Northgate asked the user to complete and sign the capstone agreement by 23 October 2026. [32][33]', 32)];
      const a = threadEntries().map(({t, also}) => ({due: t.due, copies: also.length}));
      records = [entry('people/theo-park.md', 'Theo — send the meeting link the user requested on 2026-09-03 [4].'),
        entry('orgs/northgate-university.md', 'The user asked Theo to send a Meet link on Sep 3 [4].'),
        entry('projects/harbour.md', 'The user requested a meeting link on Sept 3; whether it was sent is unknown [4].')];
      const b = threadEntries().map(({t, also}) => ({since: t.since, copies: also.length}));
      records = [entry('orgs/northgate-university.md', 'Mia Chen requested written approval to upload client code to LLMs for planning; no approval is supplied. [43]', 43),
        entry('people/mia-chen.md', 'The team, through Mia Chen, said on 2026-10-17 that written approval is required before uploading client code to LLMs; the user owes the team a decision [2].', 2)];
      const c = threadEntries().map(({r, t, also}) => ({path: r.path, dir: t.dir, copies: also.length}));
      records = [entry('people/theo-park.md', 'Theo Park — sign the agreement by 23 Oct [4].'),
        entry('orgs/northgate-university.md', 'Theo Park — send the invoice for September by 23 Oct [4].')];
      REM.records = [...records, {title: 'Theo Park', category: 'people'}];
      const negative = threadEntries().length;
      records = [entry('people/theo-park.md', 'Theo Park promised on 2026-08-31 to send the first work-package draft covering milestones, staffing, dependencies, delivery, scope and costs [4].'),
        entry('orgs/northgate-university.md', 'Northgate University promised a standalone Work Package draft on 2026-08-31 detailing research objectives, methods, resources, evaluation and acceptance [4].')];
      REM.records = records;
      const evidence = records.map(r => obligationEvidence({r, t: threads(r).items[0]}));
      const overlap = [...evidence[0].words].filter(word => evidence[1].words.has(word)).length;
      const coefficient = overlap / Math.min(...evidence.map(item => item.words.size));
      const workPackage = threadEntries().map(({t, also}) => ({since: t.since, copies: also.length}));
      const undated = sameObligation({...evidence[0], day: ''}, {...evidence[1], day: ''});
      const crossDirection = sameObligation({...evidence[0], dir: 'plain'}, {...evidence[1], dir: 'mine'});
      records = [entry('people/theo-park.md', 'You owe Theo Park a Harbour sprint budget forecast covering staffing allocations [4].'),
        entry('orgs/northgate-university.md', 'You owe Theo Park a Harbour sprint security checklist covering access permissions [4].')];
      REM.records = records;
      const undatedRequests = threadEntries().length;
      const byPerson = ['You owe a reply requested by Theo Park on Sep 3; due October 23, 2026 [4].',
        'You owe a reply requested by Theo Park, due October 23, 2026 [4].'].map(text => threads(entry('people/theo-park.md', text)).items[0].due);
      const dates = writtenDates('23 October 2026; October 23, 2026; 23 Oct; Sep 3; Sept 3; March 3');
      const due = threads(entry('people/theo-park.md', 'The user owes a review, since Sep 3, due October 23, 2026 [4].')).items[0];
      REM.as_of = '2026-01-10T12:00:00Z';
      console.log(JSON.stringify({a, b, c, negative, workPackage, coefficient, undated, crossDirection, undatedRequests,
        byPerson, dates, due: [due.since, due.due], rollover: writtenDates('Dec 20')}));
    ''')
    assert result == {
        'a': [{'due': '2026-10-23', 'copies': 1}],
        'b': [{'since': '2026-09-03', 'copies': 2}],
        'c': [{'path': 'people/mia-chen.md', 'dir': 'mine', 'copies': 1}], 'negative': 2,
        'workPackage': [{'since': '2026-08-31', 'copies': 1}], 'coefficient': 1 / 3,
        'undated': False, 'crossDirection': False, 'undatedRequests': 2,
        'dates': ['2026-10-23', '2026-10-23', '2026-10-23', '2026-09-03', '2026-09-03', '2026-03-03'],
        'due': ['2026-09-03', '2026-10-23'], 'byPerson': ['2026-10-23', '2026-10-23'], 'rollover': ['2025-12-20']}


@pytest.mark.parametrize('blocked', [False, True])
def test_done_threads_filter_today_and_counts_without_changing_record_threads(blocked):
    page = TEMPLATE.read_text()
    names = ['doneKey', 'doneStorageKey', 'threadStorageKey', 'isDone', 'closedMark', 'putOffOver', 'clockNow', 'citedVersions', 'saveThreadState', 'threadMark', 'markDrafts', 'markThread', 'setDone', 'shortHash', 'readerStorage', 'queueEntries', 'todayEntries', 'answered', 'waitingOnYou', 'threadCounts']
    functions = '\n'.join(re.search(r'(?:async )?function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + 'const blocked = ' + json.dumps(blocked) + ';' + r'''
      const REM = {root: '/fixture/notebook', as_of: '2026-10-20T12:00:00Z'}, DAY_MS = 86400000;
      const obligationEvidence = () => ({ids: new Set()}), staleEntry = () => false;
      const threadDraft = () => null;  // no reply drafted: counts stay the items'
      let threadStates = {}, pendingThreads = {}, saved = {}, rendered = 0;
      const navigator = {platform: "test"};
      const localStorage = {setItem: (key, value) => { if (blocked) throw new Error('Storage blocked'); saved[key] = value; }};
      const render = () => rendered++, doneNotice = () => {}, window = {scrollY: 0, scrollTo() {}};
      const document = {getElementById: () => null}, calendarDay = value => value.slice(0, 10);
      const make = (text, dir, due = '', since = '') => ({r: {path: 'people/theo-park.md'}, t: {text, dir, due, since}});
      const entries = [make('You owe the signed agreement', 'mine', '2026-10-18'),
        make('You owe the draft', 'mine', '2026-10-20'), make('They owe a link', 'theirs', '', '2026-10-20'),
        make('Old thread', 'mine', '', '2026-10-19'), make('Future thread', 'mine', '2026-10-23'),
        {...make('Quiet thread', 'theirs', '2026-09-01'), t: {text: 'Quiet thread', dir: 'theirs', due: '2026-09-01', quiet: true}}];
      const threadEntries = () => entries, agentBusy = () => false;
      REM.thread_counts = {mine:4, theirs:1, other:0, quiet:1, open:5};
      entries.forEach(e => e.row = {bucket:e.t.quiet ? 'quiet' : e.t.dir, closed:false});
      REM.today_queue = [0, 1, 2, 4].map(i => ({key: doneKey(entries[i]), section: 'today'}));
      (async () => {
        const before = todayEntries(entries).length;
        setDone(entries[0], true);
        await Promise.resolve(); await Promise.resolve();
        const marked = {today: todayEntries(entries).length, counts: threadCounts(), saved: Object.values(saved).map(JSON.parse),
          sameTranslation: doneKey({...entries[0], t: {...entries[0].t, originalText: entries[0].t.text, text: '已翻译'}}) === doneKey(entries[0])};
        setDone(entries[0], false);
        await Promise.resolve(); await Promise.resolve();
        console.log(JSON.stringify({before, marked, after: todayEntries(entries).length, open: threadCounts().mine,
          stored: Object.values(saved).map(JSON.parse), rendered, records: entries.length}));
      })();
    ''')
    assert result['before'] == result['after'] == 4
    assert result['marked']['today'] == 3
    assert result['marked']['counts'] == {'mine': 3, 'theirs': 1, 'other': 0, 'quiet': 1, 'open': 4}
    assert result['marked']['saved'] == [] if blocked else len(result['marked']['saved'][0]['states']) == 1
    assert result['marked']['sameTranslation']
    assert result['open'] == 4
    assert result['stored'] == [] if blocked else result['stored'][0]['states'] == {}
    assert result['rendered'] == 2 and result['records'] == 6


@pytest.mark.parametrize('enabled', [True, False])
def test_no_reply_draft_note_shows_the_reason_instead_of_a_pending_draft(enabled):
    function = re.search(r'function draftNote\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js('const REM = ' + json.dumps({'status': {'worker': {'enabled': enabled}}}) + ';\n' + function + r'''
      const el = (tag, attrs) => ({tag, ...attrs});
      console.log(JSON.stringify(draftNote({status: 'no_reply', gist: '需要你到场，已等3天。'})));
    ''')
    assert result['text'] == 'No reply needed: 需要你到场，已等3天。'
    assert result['class'] == 'quiet-line'


def test_no_reply_actions_offer_completion_without_another_reply():
    function = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                         for name in ['threadActions', 'threadDraft'])
    result = _run_reader_js(function + r'''
      const REM = {drafts: [{status: 'no_reply', provider: 'gmail', thread: 'mail:gmail:pilot'}]};
      const isDone = () => false, setDone = () => {}, primaryAction = () => ({text: 'Draft the reply'});
      const obligationEvidence = () => ({ids: new Set(['thread:gmail:mail:gmail:pilot'])});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      console.log(JSON.stringify(threadActions({t: {}})));
    ''')
    assert [node['text'] for node in result['children'] if node] == ['Mark done']


@pytest.mark.parametrize('renderer', ['threadRow'])
def test_no_reply_reason_is_visible_in_open_threads_and_the_person_ledger(renderer):
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in [renderer, 'draftNote'])
    result = _run_reader_js(functions + r'''
      const REM = {owner: 'people/owner.md'}, DIRECTION_LABEL = {mine: 'Waiting on you'};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const draft = {status: 'no_reply', gist: '需要你到场，已等3天。'}, threadDraft = () => draft;
      const inline = text => text, threadWords = text => text, withoutDateClutter = text => text, rowWords = text => ({ lead: text, quote: "" }), capFirst = text => text, privateFallback = node => node;
      const threadActions = () => null, age = () => '', threadAge = () => '', blockerTag = () => null, daysSince = () => 1;
      const r = {path: 'people/fern.md'}, thread = {text: 'You owe Fern a response.', dir: 'mine'};
    ''' + f'console.log(JSON.stringify({renderer}(r, thread, false)));')
    assert 'No reply needed: 需要你到场，已等3天。' in json.dumps(result, ensure_ascii=False)


def test_thread_actions_show_drafts_and_discarded_state_without_copy_prompt():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['threadActions', 'primaryAction', 'threadUrl', 'mailtoLink', 'draftNowButton', 'threadDraft', 'draftNote', 'editableMail', 'replyDraftCard', 'outlookMark', 'gmailMark', 'draftPanel', 'gmailMark', 'replyChannel', 'remDid', 'directSendItem', 'gistTitle', 'textLanguage', 'nativeName'])
    result = _run_reader_js(functions + "\nconst icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live; const translationPending = () => false; const kindBadge = () => null, threadKind = () => null;\n" + r'''
      const REM = {live: true, drafts: [{thread: 'mail:gmail:pilot', provider: 'gmail', status: 'prepared',
        to: 'avery@example.com', subject: 'Re: Pilot', body: 'I will review the pilot.'}], status: {worker: {enabled: true}}};
      const isDone = () => false, setDone = () => {}, obligationEvidence = () => ({ids: new Set(['thread:gmail:mail:gmail:pilot'])});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const mailbox = address => ({address, name: 'Avery'}), personByAddress = () => null;
      const href = r => '#r=' + r.path;
      let contact = {address: 'avery@example.com', subject: 'Pilot', name: 'Avery'};
      const threadContact = () => contact;
      const entry = {r: {path: 'people/avery.md'}, t: {dir: 'mine'}};
      const prepared = replyDraftCard(threadDraft(entry)), actions = threadActions(entry);
      contact = null;
      const fallback = threadActions(entry);
      REM.drafts[0].status = 'discarded';
      const discarded = draftNote(threadDraft(entry));
      REM.drafts[0].status = 'pending';
      const pending = draftNote(threadDraft(entry));
      REM.status.worker.enabled = false;
      const paused = draftNote(threadDraft(entry));
      REM.drafts[0].status = 'sent';
      console.log(JSON.stringify({prepared, actions, fallback, discarded, pending, paused, sent: draftNote(threadDraft(entry))}));
    ''')
    assert result['prepared']['class'] == 'mailcard'
    # [head, body, why, dock, status, what REM did]; the dock holds [choices, defect, actions] (#3312 B, H).
    actions = result['prepared']['children'][3]['children'][2]['children']
    # Send is the one filled button; the labeled Write full screen control stays beside it
    # (sprint 22: behind 更多 the owner could not find it); editing in Gmail and Skip wait behind ⋯ (D-120).
    buttons = [actions[-1], actions[2], *actions[3]['children'][1]['children']]
    assert [button.get('text') or button.get('aria-label') for button in buttons if button['tag'] == 'button'] == [
        'Send', 'Write full screen', 'Edit in Gmail', 'Skip']
    assert actions[2]['children'][-1]['text'] == 'Write full screen'
    assert result['actions']['children'][0]['href'] == '#r=people/avery.md&h=open-threads'
    assert result['actions']['children'][0]['text'] == 'Open the page'  # no archived thread identity
    assert result['actions']['children'][1]['text'] == 'Mark done'
    assert result['fallback']['children'][0]['text'] == 'Open the page'
    assert result['fallback']['children'][0]['href'] == '#r=people/avery.md&h=open-threads'
    assert result['discarded']['text'] == 'Draft discarded'
    assert result['pending']['text'] == 'Reply draft queued for tonight'
    assert result['paused']['text'] == 'Reply draft pending — background updates off'
    assert result['sent']['text'] == 'Sent'
    assert 'Copy prompt' not in json.dumps(result)


def test_person_card_prepared_draft_replaces_primary_action_with_mailcard():
    page = TEMPLATE.read_text()
    functions = re.search(r'const STEPS = .*?;', page).group(0) + '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['personCard', 'snapshotCloseLine', 'cardHead', 'dismissControl', 'cardItem', 'wordsLine', 'rowMark', 'snapshotWhy', 'ownerLine', 'cardDraft', 'stepAction', 'notDoneAction', 'cardStep', 'groupStep', 'mailboxLink', 'threadUrl',
                                       'taskResult', 'threadDraft', 'draftNote', 'editableMail', 'replyDraftCard', 'outlookMark', 'gmailMark', 'draftPanel', 'gmailMark', 'replyChannel', 'remDid', 'directSendItem', 'gistTitle', 'textLanguage', 'nativeName', 'draftNowButton', 'mailtoLink'])
    result = _run_reader_js(functions + "\nconst icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live; const translationPending = () => false; const momentClass = () => '', momentData = () => ({}), ageNodes = text => [text], qageNode = (late, thread, r) => el(`span`, { class: `qage` + (late ? ` late` : ``), text: late ? t(late === 1 ? `1 day overdue` : `{n} days overdue`, { n: late }) : threadAge(thread, r) }); const kindBadge = () => null, threadKind = () => ({kind: 'gmail', channel: 'Gmail', thread: 'mail:gmail:pilot', mail: true});\n" + r'''
      const draft = {id: 'pilot-reply', thread: 'mail:gmail:pilot', provider: 'gmail', status: 'prepared',
        to: 'avery@example.com', from: 'owner@example.com', subject: 'Re: Pilot',
        body: 'I will send the review tomorrow.', gist: '明天发出审阅意见。', why: '先确认收到，再给出明确的回复时间。'};
      const REM = {live: true, as_of: '2026-10-30', drafts: [draft], today_queue: [{key: 'avery', keys: ['avery'], reply: {state: 'queued', provider: 'gmail', thread: 'mail:gmail:pilot'}}]};
      const doneKey = () => 'avery';
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const isDone = () => false, setDone = () => {}, obligationEvidence = () => ({ids: new Set(['thread:gmail:mail:gmail:pilot'])});
      const mailbox = address => ({address, name: 'Avery'}), personByAddress = () => null;
      const threadContact = () => ({address: draft.to, name: 'Avery', subject: 'Pilot'});
      const morningWords = () => ({words: 'Review the pilot.', context: ''});
      const contactFields = () => [], company = () => '', calendarDay = day => day;
      const href = r => '#r=' + r.path, threadWho = r => r.title, blockerTag = () => null, alsoOn = () => null;
      const queuedReply = () => REM.today_queue[0].reply, looksDone = () => false, approvalTask = () => null, overdueDays = () => 0;
      const handedLine = () => null, rowTask = () => null, handOff = () => null;
      const firstName = r => r.title.split(' ')[0], threadAge = () => 'due today', CHECK_ICON = '', roleSummary = text => text;
      const entry = {r: {path: 'people/avery.md', title: 'Avery Lin'}, t: {dir: 'mine', text: 'Review the pilot.'}};
      const group = {r: entry.r, entries: [entry]};
      const prepared = personCard(group, true);
      REM.drafts = [];
      console.log(JSON.stringify({prepared, withoutDraft: personCard(group, true)}));
    ''')
    card = result['prepared']
    assert card['data-step'] == 'send'
    # The draft is its own component beside the asks, not a part of one of them (owner, 2026-11-29).
    panel = card['children'][2]
    assert 'today-draft' in panel['class'] and panel['aria-label'] == 'Reply draft' and panel['tag'] == 'section'
    mail = card['children'][2]['children'][1]
    assert mail['class'] == 'mailcard'
    # Only channels the person can be reached on (#3302): a draft with no reachable chat offers its own channel alone.
    assert [pill['text'] for pill in mail['children'][0]['children'][0]['children']] == ['Mail']
    assert mail['children'][0]['children'][1]['children'][0]['text'] == 'To'
    # D-10: the CC row is always there, and says when nobody is copied.
    assert [cell['text'] for cell in mail['children'][0]['children'][2]['children']] == ['CC', 'No one']
    assert mail['children'][0]['children'][3]['children'][1]['text'] == 'Re: Pilot'
    assert mail['children'][1]['children'][0]['text'] == 'I will send the review tomorrow.'
    gist = mail['children'][1]['children'][1]
    assert gist['class'] == 'mail-gist' and gist['children'][1]['text'] == '明天发出审阅意见。'
    # Build 3b review: Why this reply sits under the owner's-language reading, beside the letter.
    why = gist['children'][2]
    assert why['class'] == 'mail-why' and '先确认收到，再给出明确的回复时间。' in why['children'] and mail['children'][2] is None
    assert mail['children'][3]['children'][0] is None  # no question for the owner, so no choice rows above Send
    assert mail['children'][3]['children'][2]['children'][-1]['text'] == 'Send'
    assert 'mailto:' not in json.dumps(card)
    # Without a draft the primary drafts in place using its archived identity.
    actions = result['withoutDraft']['children'][3]['children'][0]
    assert actions['class'] == 'draft-now' and actions['children'][0]['text'] == 'Draft now'
    assert actions['children'][0]['class'] == 'btn-act'
    assert 'mailto:' not in json.dumps(actions)
    assert 'Copy prompt' not in json.dumps(result)


def _words(node):
    """The words a serialised reader node reads as, children in order (the poster splits its sentence)."""
    if isinstance(node, str):
        return node
    return (node or {}).get('text', '') + ''.join(_words(child) for child in (node or {}).get('children', []))


def test_night_card_counts_people_and_burns_each_face_by_days_overdue_and_translates_find():
    """N3 (D-123): the count of people waiting is the display element; each face wears a fuse burnt by days overdue."""
    page = TEMPLATE.read_text()
    interface = page[page.index('const UI ='):page.index('function setInterfaceLanguage(')]
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['waitingLine', 'countLine', 'answered', 'waitingOnYou', 'faceStrip', 'fusedFace', 'groupLate', 'todayCrumb'])
    result = _run_reader_js('(() => { let uiLanguage = "en";\n' + interface + 'const RING = 314.16;\n' + functions + r'''
      const REM = {as_of: '2026-10-20'}, calendarDay = day => day, threadWho = r => r.title, threadAge = () => 'new', icon = () => null, nightChart = () => null, nightWords = () => null, nightStall = () => null, nightTimeline = () => null, nightLine = () => null, coverageLine = () => null;
      let mine = 5;
      const threadCounts = () => ({mine}), staleEntry = () => false, threadDraft = () => null;
      const overdueDays = thread => thread.due && thread.due < REM.as_of ? Math.round((Date.parse(REM.as_of) - Date.parse(thread.due)) / 86400000) : 0;
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const face = name => ({tag: 'span', text: name.slice(0, 2), children: [], append(node) { this.children.push(node); }});
      const groups = [{r: {path: 'a', title: 'Ada'}, entries: [{t: {dir: 'mine', since: '2026-10-20'}}, {t: {dir: 'mine', due: '2026-10-18'}}]},
        {r: {path: 'b', title: 'Bea'}, entries: [{t: {dir: 'mine', due: '2026-10-19'}}, {t: {dir: 'mine', due: '2026-10-23'}}]},
        {r: {path: 'c', title: 'Cy'}, entries: [{t: {dir: 'mine', since: '2026-10-20'}}]}];
      const card = waitingLine(groups, 'b');
      mine = 0;
      const quiet = waitingLine([], null);
      mine = 5;
      const faces = card.children[0].children[1].children, date = todayCrumb();
      uiLanguage = 'zh';
      const zh = waitingLine(groups, 'b');
      console.log(JSON.stringify({count: card.children[0].children[0].children.map(c => c.text),
        faces: faces.map(f => [f['aria-pressed'], f.children[1].text, f.children[1].class, f.children[0].children[0].html.includes('class="burn"')]),
        quiet: quiet.children[0].children[0].children.map(c => c.text), solo: card.class,
        zh: zh.children[0].children[0].children.map(c => c.text), zhLate: zh.children[0].children[1].children[0].children[1].text,
        date, find: t('Find')}));
    })();''')
    # The number is the badge's (items waiting on you, sprint 14 #4); the faces beside it are the people to start
    # with, and no sentence says so (owner, 2026-11-13, #2994).
    # Three cards for five items: the title names the set the deck's ‹ 1 / 3 › pages through (#3379).
    assert result['count'] == ['5', 'things waiting on you', '· start with these 3']
    # Days overdue in red under the face, the ring burnt; a face with nothing overdue says its age and has no burn.
    assert result['faces'] == [['false', '2 d', 'dd late', True], ['true', '1 d', 'dd late', True], ['false', 'new', 'dd', False]]
    assert result['quiet'] == ['0', 'Nobody is waiting on you today.']
    # Since sprint T3 the waiting line is the desk's title (waitingLine), no longer a row of the night card.
    assert result['solo'] == 'nb solo'
    assert result['zh'] == ['5', '件在等你', '· 先看这 3 张'] and result['zhLate'] == '2 天'
    assert result['date'] == 'Tue, 20 October'
    assert result['find'] == '查找'


def test_seven_distinct_review_threads_keep_overdue_due_soon_and_new_counts():
    """The round-seven browser fixture shares a citation, but has seven requests."""
    page = TEMPLATE.read_text()
    names = ['writtenDatePattern', 'writtenDates', 'threads', 'listItems', 'isCalm',
             'direction', 'owing', 'rawSection', 'threadEntries', 'obligationWords',
             'obligationEvidence', 'sameObligation', 'threadGroups', 'queueEntries', 'todayEntries', 'personGroups', 'waitingLine', 'countLine', 'answered', 'waitingOnYou', 'faceStrip', 'fusedFace', 'groupLate']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      const DAY_MS = 86400000, COMMENT = /<!--[\s\S]*?-->/g;
      const REM = {as_of: '2026-10-20T12:00:00Z', records: []};
      const calendarDay = value => value.slice(0, 10), daysSince = () => 0;
      let OWING = null;
      const byPath = path => REM.records.find(r => r.path === path), listedRecords = () => REM.records;
      const plainLine = text => text, threadWords = text => text, isDone = () => false;
      const threadWho = r => r.title, RING = 314.16, threadCounts = () => ({mine: 7}), threadDraft = () => null, staleEntry = () => false;
      const icon = () => null, nightChart = () => null, nightWords = () => null, nightStall = () => null, nightTimeline = () => null, nightLine = () => null, coverageLine = () => null, threadAge = () => 'new', overdueDays = () => 0;
      const face = name => ({tag: 'span', text: name, append() {}});
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const pairs = ['budget forecast', 'product outline', 'contract revision', 'receipt bundle', 'design proposal', 'renewal summary'];
      const lines = pairs.map((words, i) => '- You owe Mara a review of the ' + words
        + '; due ' + (i === 0 ? '2026-10-18' : '2026-10-20') + ' [4].');
      lines.push('- You owe Mara an access decision; since 2026-10-20 [4].');
      REM.records = [{path: 'people/mara-ostrowski.md', title: 'Mara Ostrowski', category: 'people',
        text: '# Mara\n\n## Open threads\n' + lines.join('\n') + '\n\n## Sources\n- [4] outlook:shared'}];
      const entries = threadEntries(), doneKey = entry => entry.r.path + '\n' + entry.t.text;
      REM.today_queue = entries.map(entry => ({key: doneKey(entry), section: 'today'}));
      const today = todayEntries(entries);
      console.log(JSON.stringify({parsed: threads(REM.records[0]).items.length,
        merged: entries.length, today: today.length,
        headline: waitingLine(personGroups(today), null).children[0].children[0]}));
    ''')
    # Seven asks from one person are one card: one person is waiting.
    # One card for seven asks, and the title says so (#3379).
    assert _words(result.pop('headline')) == '7things waiting on you· start with this one'
    assert result == {'parsed': 7, 'merged': 7, 'today': 7}


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_mapped_gaps_keep_count_while_written_pages_name_remaining_sections(language):
    page = TEMPLATE.read_text()
    notice = page[page.index('  if (k.missing.length) {'):page.index('\n  const foot = el("div", { class: "page-foot"')]
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    queued = page[page.index('function queuedLine(r) {'):page.index('\nfunction safeHref(')]
    result = _run_reader_js('UI.zh = ' + ui + '; uiLanguage = ' + json.dumps(language) + ';\n' + queued + r'''
      const REM = {status: {worker: {enabled: true}}, night_throughput: 5}, r = {queue_place: 1}, deep = {};
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children}), youify = text => text;
      const rows = [], main = {insertBefore: node => rows.push(node)}, column = {appendChild: node => rows.push(node)};
      const k = {status: 'Mapped', missing: ['Insight', 'Who they are']};
    ''' + notice + r'''
      k.status = 'Partly investigated';
    ''' + notice + r'''
      console.log(JSON.stringify(rows));
    ''')
    mapped, written = result
    assert mapped['children'][0]['text'] == ('此页已排入今晚队列' if language == 'zh' else 'Page queued for tonight')
    assert mapped['children'][-1]['text'] == (
        '调查后会写出 2 个章节。' if language == 'zh'
        else '2 sections will be written when it is investigated.')
    assert written['children'][-1]['text'] == (
        '仍不明确：洞察、他们是谁。' if language == 'zh' else 'Still unknown: Insight, Who they are.')


def test_today_includes_three_day_boundary_and_preserves_shared_page_context():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['queueEntries', 'todayEntries', 'threadAge', 'cardHead', 'cardItem', 'wordsLine', 'rowMark', 'snapshotWhy', 'morningWords', 'withoutDateClutter'])
    result = _run_reader_js(functions + "\nconst icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live; const translationPending = () => false; const kindBadge = () => null, threadKind = () => null; const upcomingWhen = () => '', momentClass = () => '', momentData = () => ({}), ageNodes = text => [text], qageNode = (late, thread, r) => el(`span`, { class: `qage` + (late ? ` late` : ``), text: late ? t(late === 1 ? `1 day overdue` : `{n} days overdue`, { n: late }) : threadAge(thread, r) });\n" + r'''
      const threadWho = r => r.title, overdueDays = () => 0;
      const REM = {as_of: '2026-10-30'}, DAY_MS = 86400000, calendarDay = day => day;
      const r = {path: 'people/theo-park.md', title: 'Theo Park'}, also = [{path: 'orgs/northgate-university.md'}];
      const make = (text, due = '', since = '', extra = {}) => ({r, also, t: {text, due, since, dir: 'mine', ...extra}});
      const entries = [make('overdue', '2026-10-29'), make('today', '2026-10-30'),
        make('three days', '2026-11-02'), make('four days', '2026-11-03'),
        make('new', '', '2026-10-30', {dir: 'theirs'}), make('old', '', '2026-10-29'),
        make('done', '2026-10-30'), make('quiet', '2026-10-01', '', {quiet: true}),
        make('undirected', '2026-10-30', '', {dir: 'plain'})];
      const isDone = entry => entry.t.text === 'done', doneKey = entry => entry.r.path + '\n' + entry.t.text;
      REM.today_queue = [0, 1, 2, 4, 6].map(i => ({key: doneKey(entries[i]), section: 'today'}));
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children, classList: {add() {}}}), href = page => page.path;
      const capFirst = text => text, threadWords = text => text, plainLine = text => text;
      const privateFallback = node => node, inline = text => text, threadActions = () => null;
      const contactFields = () => [], company = () => '', blockerTag = () => null;
      const threadDraft = () => null, draftNote = () => null;
      const age = () => '', taskResult = () => null, roleSummary = text => text, CHECK_ICON = '';
      const handedLine = () => null, rowTask = () => null, handOff = () => null; const dueLabel = thread => 'due ' + thread.due, alsoOn = pages => ({also: pages});
      const quoted = make('You owe Theo a Letter of Support draft; “Please include the contribution details.” [4].', '2026-11-02');
      const dated = make('Review the pilot (2026-10-30) — due 2026-11-02, overdue; open as of 2026-10-30', '2026-11-02');
      console.log(JSON.stringify({selected: todayEntries(entries).map(entry => entry.t.text),
        row: cardHead({r, entries: [entries[2]]}, 0), also: cardItem(entries[2], false), quoted: cardItem(quoted, false),
        dated: cardItem(dated, false), datedHead: cardHead({r, entries: [dated]}, 0)}));
    ''')
    assert result['selected'] == ['overdue', 'today', 'three days', 'new']
    assert result['row']['children'][4]['text'] == 'due 2026-11-02'  # after the card's hover actions
    assert result['also']['children'][1]['children'][1]['also'] == [{'path': 'orgs/northgate-university.md'}]
    quoted = result['quoted']['children']
    assert 'Letter of Support draft' in quoted[0]['text']
    assert '“Please include the contribution details.”' in quoted[0]['text']
    assert quoted[0]['children'][0]['html'] == '[4]'
    assert result['dated']['children'][0]['text'] == 'Review the pilot'
    assert result['datedHead']['children'][4]['text'] == 'due 2026-11-02'


def test_claim_values_use_only_current_cached_facts_for_chinese_after():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['parseFacts', 'topLevelParts', 'rawSection', 'factText', 'plainLine',
                                       'originalMark', 'claimValue', 'overnightChange', 'changeCard', 'localDates', 'fmtDate', 'pageWords'])
    result = _run_reader_js(functions + r'''
      UI.zh = {Original: '原文', 'No Chinese translation yet; showing original': '尚无中文译文，显示原文', role: '职位'};
      const PARSED_FACTS = new Map(), COMMENT = /<!--[\s\S]*?-->/g, youify = text => text;
      const translationPending = () => false; const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const r = {path: 'people/mara-ostrowski.md', title: 'Mara Ostrowski', readLanguage: '',
        text: '# Mara Ostrowski\n\n## Facts\n- Role: **Head of Partnerships** (work); Pilot lead [2]\n',
        translations: {zh: '# Mara Ostrowski\n\n## Facts\n- Role: 合作负责人（工作）; 试点负责人 [2]\n'}};
      const byPath = () => r, href = r => '#r=' + r.path;
      const claim = {record: r.path, field: 'role', before: 'Partnerships lead',
        after: 'Head of Partnerships (work); Pilot lead', sources: ['2']};
      uiLanguage = 'zh';
      const translated = overnightChange(claim), card = changeCard(claim);
      const stale = claimValue({...claim, after: 'Old role'}, r, true);
      const absent = claimValue(claim, {...r, translations: {}}, true);
      const missingField = claimValue(claim, {...r, translations: {zh: '## Facts\n- Email: mara@fernhill.example'}}, true);
      uiLanguage = 'en';
      const english = overnightChange(claim);
      console.log(JSON.stringify({translated, card, stale, absent, missingField, english}));
    ''')
    before, _, after = result['translated']['children'][2]['children']
    # The 原文 mark sits beside the struck value, not inside the strike-through.
    assert before['children'][0] == {'tag': 'del', 'text': 'Partnerships lead', 'children': []}
    assert before['children'][1] == {'tag': 'span', 'class': 'lang-status', 'text': '原文',
                                      'title': '尚无中文译文，显示原文', 'children': []}
    assert after['children'] == [{'tag': 'span', 'text': '合作负责人 (工作); 试点负责人', 'children': []}, None]
    assert result['translated']['children'][1]['text'] == ' · 职位'
    assert result['card']['children'][2]['children'][1] == before
    assert result['card']['children'][3]['children'][1] == after
    for key in ['stale', 'absent', 'missingField']:
        assert result[key]['children'][1]['text'] == '原文'
    assert result['stale']['children'][0]['text'] == 'Old role'
    assert result['absent']['children'][0]['text'] == 'Head of Partnerships (work); Pilot lead'
    en_before, _, en_after = result['english']['children'][2]['children']
    assert en_before['children'] == [{'tag': 'del', 'text': 'Partnerships lead', 'children': []}, None]
    assert en_after['children'] == [{'tag': 'span', 'text': 'Head of Partnerships (work); Pilot lead', 'children': []}, None]
    assert '原文' not in json.dumps(result['english'], ensure_ascii=False)


def test_unknown_is_localised_only_on_display_paths():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['esc', 'inline', 'plainLine', 'displayLine', 'parseFacts', 'topLevelParts', 'rawSection', 'pageWords'])
    result = _run_reader_js(functions + r'''
      UI.zh = {Unknown: '未知'};
      const PARSED_FACTS = new Map(), COMMENT = /<!--[\s\S]*?-->/g;
      const youify = text => text, quoteSpans = text => text,
        uncertainCitations = text => text, tetherCitations = text => text, shortHash = text => text;
      const text = '审阅结果：Unknown。是否已回复仍为 Unknown。';
      const r = {path: 'people/mara-ostrowski.md', text: '## Facts\n- Phone: Unknown\n'};
      uiLanguage = 'zh';
      const zh = {inline: inline(text), plain: displayLine(text), parsed: parseFacts(r).get('Phone'),
        raw: plainLine(text), code: inline('`Unknown`')};
      uiLanguage = 'en';
      console.log(JSON.stringify({zh, en: [inline(text), displayLine(text)], text, markdown: r.text}));
    ''')
    original = '审阅结果：Unknown。是否已回复仍为 Unknown。'
    assert result['zh'] == {'inline': '审阅结果：未知。是否已回复仍为 未知。',
                            'plain': '审阅结果：未知。是否已回复仍为 未知。',
                            'parsed': [], 'raw': original, 'code': '<code>Unknown</code>'}
    assert result['en'] == [original, original] and result['text'] == original
    assert result['markdown'] == '## Facts\n- Phone: Unknown\n'


def test_summary_line_strips_only_leading_insight_labels():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['plainLine', 'displayLine', 'summaryLine', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const youify = text => text;
      const labels = ['Now:', '**Now:**', '**Pattern**:', 'At stake:', 'Changed:', '现在：', '规律：', '关键所在：', '变化：'];
      console.log(JSON.stringify({stripped: labels.map(label => summaryLine('- ' + label + ' waiting on review [2]')),
        kept: summaryLine('Discuss the Pattern: now'), raw: plainLine('Now: waiting on review')}));
    ''')
    assert result['stripped'] == ['waiting on review'] * 9
    assert result['kept'] == 'Discuss the Pattern: now'
    assert result['raw'] == 'Now: waiting on review'


def test_dates_inside_a_sentence_use_the_pages_calendar_format():
    """The org lede printed "allocated the teams on 2026-09-23" on a page that says 10月29日 everywhere else."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['datesInProse', 'calendarDate', 'notebookZone', 'calendarDay'])
    result = _run_reader_js(functions + r'''
      const REM = {as_of: '2026-11-09T10:00:00Z', status: {timezone: 'UTC'}};
      uiLanguage = 'zh';
      const english = datesInProse('The university allocated the teams on 2026-09-23 and met on 2025-11-29.');
      const chinese = datesInProse('学校在 2026-09-23 分好了组。');
      uiLanguage = 'en';
      console.log(JSON.stringify([english, chinese, datesInProse('Allocated on 2026-11-08.')]));
    ''')
    # One language per line: the date speaks the sentence's language, whatever the interface is in.
    assert result[0] == 'The university allocated the teams on Sep 23 and met on Nov 29, 2025.'
    assert result[1] == '学校在 9月23日 分好了组。'
    assert result[2] == 'Allocated on Nov 8.'  # a date in a sentence is never "Yesterday"


def test_role_lede_is_the_title_and_parse_facts_splits_like_facts_py():
    """The lede read "Events Coordinator (Entrepreneurship; email signature through 2026-10-29) +1"."""
    from connectonion.rem.facts import values
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['parseFacts', 'topLevelParts', 'roleLede', 'plainLine', 'pageWords'])
    line = 'Events Coordinator (Entrepreneurship; email signature through 2026-10-29); Mentor [3]'
    result = _run_reader_js(functions + '\nconst labelWord = value => value;\n' + r'''
      const PARSED_FACTS = new Map(), el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const rawSection = page => page.text, inline = text => text, youify = text => text, roleSummary = () => null;
      const r = {path: 'people/tamsin.md', text: '- Role: ' + LINE + '\n'};
      const items = parseFacts(r).get('Role');
      console.log(JSON.stringify({items, lede: roleLede(items, LINE, r.path)}));
    '''.replace('LINE + ', json.dumps(line) + ' + ').replace('items, LINE,', 'items, ' + json.dumps(line) + ','))
    assert [{k: i[k] for k in ('value', 'qualifier')} for i in result['items']] == [{k: v[k] for k in ('value', 'qualifier')} for v in values(line)]
    assert result['lede']['children'][0]['html'] == 'Events Coordinator (Entrepreneurship)'
    assert result['lede']['children'][1]['text'] == ' +1'
    assert 'email signature through 2026-10-29' in result['lede']['title']


def test_role_lede_keeps_when_a_role_ended_or_started():
    """"Product Owner (until 2025-06); Advisor" read "Product Owner +1": a past role as if current."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['topLevelParts', 'roleLede', 'plainLine', 'pageWords'])
    result = _run_reader_js(functions + '\nconst labelWord = value => value;\n' + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const inline = text => text, youify = text => text, roleSummary = () => null;
      const lede = (value, qualifier) => roleLede([{value, qualifier}, {value: 'Advisor', qualifier: ''}], value, '').children[0].html;
      console.log(JSON.stringify([lede('Product Owner', 'until 2025-06'), lede('Engineer', 'since 2024'), lede('Founder', 'former'),
        lede('Mentor', '2019–2021'), lede('Events Coordinator', 'Entrepreneurship; email signature through 2026-10-29'), lede('Lead', 'observed in mail')]));
    ''')
    assert result == ['Product Owner (until 2025-06)', 'Engineer (since 2024)', 'Founder (former)', 'Mentor (2019–2021)',
                      'Events Coordinator (Entrepreneurship)', 'Lead']


def test_role_lede_sends_provenance_in_any_language_to_the_tooltip():
    """The owner's copy read "Events Coordinator (Entrepreneurship; 截至 2026-10-29 的 email 签名) +1" under the name:
    a translated note on where the role came from, which the English-only pattern let through (owner, 2026-11-18)."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['topLevelParts', 'roleLede', 'plainLine', 'pageWords'])
    result = _run_reader_js(functions + '\nconst labelWord = value => value;\n' + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const inline = text => text, youify = text => text, roleSummary = () => null;
      const lede = (value, qualifier) => roleLede([{value, qualifier}], value + ' (' + qualifier + ')', '');
      const out = [['Events Coordinator', 'Entrepreneurship; 截至 2026-10-29 的 email 签名'], ['Events Coordinator', 'Entrepreneurship; as of 2026-10-29 signature'],
        ['Lead', 'per email, 2026-09'], ['Tutor', '根据邮件推断'], ['Owner', '见她的 2026-10-29 签名'], ['Coordinator', 'MCIC; 公开名录'],
        ['Product Owner', 'until 2025-06'], ['Mentor', '2019–2021']].map(([v, q]) => { const n = lede(v, q); return [n.children[0].html, n.title]; });
      console.log(JSON.stringify(out));
    ''')
    assert [html for html, _ in result] == ['Events Coordinator (Entrepreneurship)', 'Events Coordinator (Entrepreneurship)', 'Lead', 'Tutor',
                                            'Owner', 'Coordinator (MCIC)', 'Product Owner (until 2025-06)', 'Mentor (2019–2021)']
    assert '截至 2026-10-29 的 email 签名' in result[0][1]  # the note is not lost: it is in the tooltip


def test_chinese_interface_never_assumes_a_single_persons_gender():
    """"他说过的话" headed a woman's quotes. A single person is 对方 (or their name), never 他/她;
    the words that only look gendered (其他, 他人, 他们 for a plural) are allowed."""
    page = TEMPLATE.read_text()
    table = page[page.index('const UI = {'):page.index('function t(')]
    values = re.findall(r'"(?:[^"\\]|\\.)*":\s*"((?:[^"\\]|\\.)*)"', table)
    allowed = re.compile(r'其他|他人|他们|她们')
    gendered = [value for value in values if re.search(r'[他她]', allowed.sub('', value))]
    assert gendered == [], gendered


def test_role_summary_shows_first_and_count_with_full_title():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['roleSummary', 'topLevelParts', 'plainLine', 'pageWords'])
    result = _run_reader_js(functions + '\nconst labelWord = value => value;\n' + r'''
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const youify = text => text, inline = text => text, privateFallback = node => node;
      const roles = 'Head of Partnerships; Pilot lead; Research liaison';
      console.log(JSON.stringify([roleSummary(roles, ''), roleSummary('Pilot lead', ''),
        roleSummary('Public role; Secret role [sensitive]', ''),
        roleSummary('Events coordinator (Founders space; Startup week); Mentor; Judge; Panel host', '')]));
    ''')
    assert result[0]['title'] == 'Head of Partnerships; Pilot lead; Research liaison'
    assert result[0]['children'][0]['html'] == 'Head of Partnerships'
    assert result[0]['children'][1]['text'] == ' +2'  # neutral: no word in either language (one language per line)
    # A semicolon inside brackets belongs to its role: the first role is shown whole, never cut mid-parenthesis.
    assert result[3]['children'][0]['html'] == 'Events coordinator (Founders space; Startup week)'
    assert result[3]['children'][1]['text'] == ' +3'
    assert result[0]['children'][1]['class'] == 'role-more'
    assert result[1]['children'][1] is None
    assert result[2]['title'] == ''  # No private words in a tooltip.
    assert '[sensitive]' in result[2]['children'][0]['html']


def test_category_heading_names_the_place_without_an_explanatory_lede():
    category = _reader_function('category')
    assert 'CATEGORY_ASK' not in category
    assert 'class: "lede"' not in category
    assert 'class: "eyebrow"' not in category
    assert 'label(c)' in category


@pytest.mark.parametrize('name, sentence', [
    ('sessionsView', 'What you worked on with your coding agents'),
    ('paKey', 'Sorted by health; a sub-project sits under its project'),
    ('projectBoard', "The board's axis is a question:"),
    ('skillsView', 'Most used'),
    ('graphPanelGuide', 'Click a point to see what it connects'),
    ('topicList', 'Subjects that tie your records together'),
])
def test_category_renderers_do_not_emit_explanatory_headings(name, sentence):
    # Test the rendering expression, not translation dictionaries: these words must not be emitted.
    assert '"' + sentence not in _reader_function(name)


def test_all_builtin_facts_and_sheet_labels_have_chinese_entries():
    page = TEMPLATE.read_text()
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    labels = re.search(r'const FACT_LABELS = (\{.*?\n\});', page, re.S).group(1)
    columns = re.search(r'const COLUMNS = (\{.*?\n\});', page, re.S).group(1)
    # Column rendering closures are defined but never called here.
    result = _run_reader_js('UI.zh = ' + ui + '; const FACT_LABELS = ' + labels + '; const COLUMNS = ' + columns + r''';
      const labels = [...new Set([...Object.values(FACT_LABELS).flat(),
        ...Object.values(COLUMNS).flat().map(column => column.label), 'Facts', '— not found'])];
      uiLanguage = 'zh';
      console.log(JSON.stringify(labels.filter(label => /[A-Za-z]/.test(t(label)))));
    ''')
    assert result == []


def test_changed_role_keeps_full_list_tooltip_inside_change_tooltip():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['personSub', 'roleSummary', 'roleLede', 'topLevelParts', 'changedValue', 'factText', 'plainLine', 'pageWords'])
    result = _run_reader_js(functions + '\nconst englishProse = () => false, originalQuote = node => node, kindWord = value => value, factWords = text => text, labelWord = value => value, sectionWords = text => text, ourRole = role => role;\n' + r"""
      const role = '合作负责人; 试点负责人; 研究联络人', original = 'Head of Partnerships; Pilot lead; Research liaison';
      const r = {path: 'people/mara-ostrowski.md'};
      const facts = () => ({role}), personOrg = () => null, personProject = () => null, knownValue = Boolean;
      const youify = text => text, inline = text => text, privateFallback = node => node;
      const parseFacts = () => new Map([['Role', original.split('; ').map(value => ({value, qualifier: ''}))]]);
      const firstBuild = () => false; const memoryPass = {claims: [{record: r.path, field: 'role', before: 'Partnerships lead', after: original}]};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        childNodes: children, classList: {add() {}},
        appendChild(node) { this.children.push(node); }, append(text) { this.children.push(text); }});
      console.log(JSON.stringify(personSub(r)));
    """)
    changed = result['children'][0]
    compact_role = changed['children'][0]
    assert changed['title'].startswith('Changed last night:')
    assert compact_role['title'] == '合作负责人; 试点负责人; 研究联络人'


# A Chinese tail is two characters, so none is left alone on a line, and a value about four characters wide goes
# whole (#3405: the tail used to take only 「队」 of 「团队」).
@pytest.mark.parametrize('value, tail', [
    ('Head of the Pilot Programme', 'Programme'), ('试点项目负责人', '责人'), ('合作负责人。', '责人。'),
    ('团队', '团队'), ('Swift', 'Swift'),
])
def test_fact_citations_stay_with_the_last_word_or_chinese_character(value, tail):
    page = TEMPLATE.read_text()
    function = re.search(r'function oneDate\(.*?\n\}', page, re.S).group(0) + '\n' + re.search(r'function factValue\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js(function + '\nconst englishProse = () => false, originalQuote = node => node, kindWord = value => value, factWords = text => text, labelWord = value => value, sectionWords = text => text, ourRole = role => role;\n' + r'''
      const inline = text => text, softBreaks = node => node;
      const citeChip = n => '<a class="cite">' + n + '</a>';
      const citeChips = ns => ns.map(n => citeChip(n)).join('');
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        get firstChild() { return this.children[0]; }, get childNodes() { return this.children; },
        appendChild(node) { this.children.push(node); }});
      const NodeFilter = {SHOW_TEXT: 4};
      const document = {
        createTreeWalker(node) {
          const text = {data: node.html, parentElement: {closest: () => null}};
          let seen = false;
          return {currentNode: text, nextNode() { if (seen) return false; seen = true; return true; }};
        },
        createRange() {
          let text, offset;
          return {setStart(node, start) { text = node; offset = start; }, setEnd() {},
            extractContents() { return text.data.slice(offset); }};
        }
      };
      console.log(JSON.stringify(factValue({value: ''' + json.dumps(value) + r''', citations: ['2'], qualifier: ''}, 'people/theo-park.md')));
    ''')
    tether = result['children'][-1]
    assert tether['class'] == 'fact-tail'
    assert tether['children'][0] == tail
    assert tether['children'][1]['html'] == '<a class="cite">2</a>'
    assert '.fact-tail { white-space: nowrap; }' in page


def test_cached_chinese_facts_reach_every_compact_value_path(tmp_path, monkeypatch):
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    from connectonion.rem.reader import snapshot

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    data = snapshot(build(tmp_path / 'rem', datetime(2026, 10, 20, 12, tzinfo=timezone.utc), zh=True))
    mara = next(r for r in data['records'] if r['path'] == 'people/mara-ostrowski.md')
    # An English index and a previously selected English page must not override the interface's values.
    mara['shown'] = ''
    mara['index'] = {'role': 'Old role', 'location': 'Old harbour town'}
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in [
        'parseFacts', 'topLevelParts', 'rawSection', 'facts', 'contactFields', 'company', 'contactStrip', 'personSub', 'roleLede', 'personOrg', 'orgNamed', 'domainName', 'startsWords', 'personDomain', 'sameCompany', 'personProject',
        'factList', 'roleSummary', 'topLevelParts', 'plainLine', 'threadDate', 'fmtDate', 'notebookZone', 'calendarDay', 'threadWho', 'threadAge', 'cardHead', 'snapshotWhy', 'translatedRelationBasis',
        'closeStripped', 'relationCard', 'markedText', 'privacyChip', 'localizedRelation', 'resolve', 'originalMark', 'pageWords'])
    labels = page[page.index('const FACT_LABELS ='):page.index('function legacyFact(')]
    columns = re.search(r'const PEOPLE_COLUMNS = \[.*?\}\];', page, re.S).group(0)
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + '\nconst englishProse = () => false, originalQuote = node => node, kindWord = value => value, factWords = text => text, labelWord = value => value, sectionWords = text => text, ourRole = role => role;\n' + "\nconst icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live; const translationPending = () => false; const kindBadge = () => null, threadKind = () => null; const upcomingWhen = () => '', momentClass = () => '', momentData = () => ({}), ageNodes = text => [text], qageNode = (late, thread, r) => el(`span`, { class: `qage` + (late ? ` late` : ``), text: late ? t(late === 1 ? `1 day overdue` : `{n} days overdue`, { n: late }) : threadAge(thread, r) });\n" + labels + columns + '\nUI.zh = ' + ui + r''';
      const PARSED_FACTS = new Map(), FACTS = new Map(), COMMENT = /<!--[\s\S]*?-->/g;
      const r = ''' + json.dumps(mara) + r''';
      const REM = {as_of: '2026-10-20'};
      const known = () => ({last: '', summary: ''}), section = () => null, historyItems = () => [];
      const listItems = () => [], threads = () => ({items: [], calm: false});
      const youify = text => text, inline = text => text, softBreaks = node => node, privateFallback = node => node;
      const changedValue = node => node, mappedContact = () => false, legacyFact = () => [], knownValue = Boolean;
      const withoutWechatIds = (r, item) => item, chatActivity = () => null;  // WeChat ids: tested in the browser (#3372)
      const inCategory = () => [], orgName = page => page.title;
      const codedOrgName = () => null, pageName = page => page?.title;  // course/team codes: tested in the browser
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        get childNodes() { return this.children; },
        get textContent() { return (this.text || this.html || '') + this.children.map(n => typeof n === 'string' ? n : n?.textContent || '').join(''); },
        appendChild(node) { this.children.push(node); }, append(...nodes) { this.children.push(...nodes); },
        querySelectorAll() { return []; }, querySelector() { return null; }});
      const panel = (title, children) => el('section', {title}, children);
      const factValue = item => el('span', {text: item.value});
      const textCell = text => el('span', {text}), dateCell = () => null;
      const href = r => r.path, singular = () => '', byPath = path => path === r.path ? r : null;
      const morningWords = () => ({words: '', context: ''}), threadActions = () => null, alsoOn = () => null;
      const age = () => '', blockerTag = () => null, threadDraft = () => null, draftNote = () => null;
      const english = facts(r);
      uiLanguage = 'zh';
      const f = facts(r), role = PEOPLE_COLUMNS.find(c => c.key === 'role').cell({r, f});
      const relation = relationCard(localizedRelation({path: r.path, via: r.path, kind: 'linked',
        basis: 'Role: Head of Partnerships', sources: []}, 'orgs/fernhill-labs.md'), 'orgs/fernhill-labs.md');
      console.log(JSON.stringify({english: english.role, role: f.role, location: f.location,
        paths: {facts: factList(r), subtitle: personSub(r), contact: contactStrip(r), table: role,
          home: cardHead({r, entries: [{t: {text: '', since: ''}}]}, 0), relation}}));
    ''')
    assert result['english'] == 'Head of Partnerships'
    assert result['role'] == '合作负责人'
    assert result['location'] == '新西兰惠灵顿'
    for name, output in result['paths'].items():
        rendered = json.dumps(output, ensure_ascii=False)
        assert '合作负责人' in rendered, name
        assert 'Head of Partnerships' not in rendered, name
    assert '新西兰惠灵顿' in json.dumps(result['paths']['facts'], ensure_ascii=False)


def test_record_header_dates_appear_once_and_strip_dates_are_localized():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in [
        'recordEyebrow', 'leadRow', 'projectStateLine', 'recordFacts', 'fmtDate', 'notebookZone', 'calendarDay', 'daysSince', 'age'])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + '\nUI.zh = ' + ui + r''';
      const REM = {as_of: '2026-10-20', owner: 'people/avery-lin.md'}, DAY_MS = 86400000;
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        appendChild(node) { this.children.push(node); }, append(...nodes) { this.children.push(...nodes); }});
      const known = () => ({last: '2026-10-17', status: 'Written'}), threads = () => ({items: [], calm: false});
      const projectState = () => 'active', projectLate = () => null, PD_STATES = [['active', 'Active']], pdT = s => s;
      const paActivity = () => ({kinds: {}, last: ''});
      const section = () => null, categoryHref = () => '', categoryName = () => '', updatedMarker = () => null;
      const statusPill = () => null, originalMark = () => null, translationMark = () => null, mappedContact = () => false;
      const knownValue = Boolean, changedValue = node => node, inline = text => text, plainLine = text => text;
      const localPath = text => text;
      const facts = () => ({last: '2026-10-17', sessions: 4, repo: '/work/harbour', domain: 'fernhill.example'});
      const r = {path: 'projects/harbour.md', category: 'projects', translations: {zh: ''}, updated: '2026-10-19'};
      const output = {};
      for (const language of ['en', 'zh']) {
        uiLanguage = language;
        output[language] = ['projects', 'orgs'].map(category => {
          r.category = category;
          return {eyebrow: recordEyebrow(r, false), lead: category === "projects" ? projectStateLine(r) : leadRow(r), strip: recordFacts(r)};
        });
        r.category = 'people'; output[language].push(recordFacts(r));
      }
      console.log(JSON.stringify(output));
    ''')
    for language, date in [('en', '3 days ago'), ('zh', '3 天前')]:
        for record in result[language][:2]:
            header = json.dumps([record['eyebrow'], record['lead']], ensure_ascii=False)
            assert header.count(date) == 1
            assert '2026-10-17' not in header
            assert 'file updated' not in json.dumps(record['eyebrow'])
            assert '2026-10-17' not in json.dumps(record['strip'])
        # A strip date that isn't represented in the record header is still localized.
        assert date in json.dumps(result[language][2], ensure_ascii=False)
    assert '3 天前' in json.dumps(result['zh'][1]['lead'], ensure_ascii=False)


def test_purpose_expansion_controls_are_independent_and_keep_collapse_available():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['expansionButton', 'refreshFocusExpansion'])
    result = _run_reader_js(functions + r''';
      const statements = ['what-it-is', 'focus-statement'].map(id => {
        const classes = new Set(['clamped']);
        return {id, scrollHeight: 180, clientHeight: 80, classList: {
          contains: value => classes.has(value),
          toggle(value) { if (classes.has(value)) { classes.delete(value); return false; }
            classes.add(value); return true; }}};
      });
      const el = (tag, attrs) => ({...attrs, setAttribute(k, v) { this[k] = v; },
        getAttribute(k) { return this[k]; }});
      const controls = statements.map(statement => expansionButton(statement, 'Read full purpose'));
      const document = {querySelectorAll: () => controls,
        getElementById: id => statements.find(statement => statement.id === id)};
      refreshFocusExpansion();
      const visible = controls.every(control => !control.hidden);
      controls[0].onclick();
      const expanded = controls[0]['aria-expanded'] === 'true' && controls[0].textContent === 'Show less'
        && !statements[0].classList.contains('clamped') && statements[1].classList.contains('clamped');
      statements[0].clientHeight = statements[0].scrollHeight;
      statements[1].clientHeight = statements[1].scrollHeight;
      refreshFocusExpansion();
      const shortHidden = !controls[0].hidden && controls[1].hidden;
      controls[0].onclick();
      console.log(JSON.stringify({visible, expanded, shortHidden,
        collapsed: controls[0]['aria-expanded'] === 'false' && controls[0].textContent === 'Read full purpose'
          && statements[0].classList.contains('clamped')}));
    ''')
    assert result == dict(visible=True, expanded=True, shortHidden=True, collapsed=True)


@pytest.mark.parametrize('days, inputs, expected', [
    (None, 1, '提供的会话样本未能确认项目当前的工作。'),
    (7, 1, '7 天的会话样本未能确认项目当前的工作。'),
    (None, 0, '本次调查没有为此项目分配编程会话输入。'),
    (7, 0, '本次 7 天的调查没有为此项目分配编程会话输入。'),
])
def test_project_coverage_limit_has_chinese_copy(days, inputs, expected):
    page = TEMPLATE.read_text()
    function = re.search(r'function projectLimit\(.*?\n\}', page, re.S).group(0)
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js('UI.zh = ' + ui + '; uiLanguage = "zh";\nconst r = ' + json.dumps({
        'category': 'projects', 'project_coverage': {'days': days, 'inputs_read': inputs}}) + ';\n' + function + r'''
      const known = () => ({status: 'Investigated'}), newestStanding = () => '', section = () => null;
      const el = (tag, attrs) => attrs;
      console.log(JSON.stringify(projectLimit(r).text));
    ''')
    assert result == expected


def test_relation_cards_use_translated_origin_lines_and_mark_original_fallback():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['translatedRelationBasis', 'closeStripped', 'relationCard', 'markedText', 'privacyChip', 'localizedRelation', 'resolve', 'originalMark', 'pageWords', 'englishProse'])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + '\nconst originalQuote = node => node, kindWord = value => value, factWords = text => text, labelWord = value => value, sectionWords = text => text, ourRole = role => role;\n' + '\nUI.zh = ' + ui + r'''; uiLanguage = 'zh';
      const origin = {path: 'orgs/fernhill-labs.md', title: 'Fernhill Labs', category: 'orgs', translations: {zh:
        '# Fernhill Labs\n## People here\n- [Theo Park](../people/theo-park.md) — 代表试点团队确认了计划 [2].\n\n## Sources\n- [2] mail:invented'}};
      const person = {path: 'people/theo-park.md', title: 'Theo Park', category: 'people'};
      const byPath = path => [origin, person].find(r => r.path === path), href = r => r.path;
      const pageName = page => page.title;  // course/team codes: tested in the browser
      const youify = text => text, singular = () => '', inline = text => text;
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        appendChild(node) { this.children.push(node); }});
      const link = {path: person.path, via: origin.path, basis: 'Theo Park — confirmed the plan [2].', kind: 'linked', sources: ['2']};
      const forward = relationCard(localizedRelation(link, origin.path), origin.path),
        reverse = relationCard(localizedRelation({...link, path: origin.path, kind: 'linked from'}, person.path), person.path);
      origin.translations.zh = '# Fernhill Labs\n## Sources\n- [Theo Park](../people/theo-park.md) — 来源说明不是关系。';
      const missingLine = relationCard(localizedRelation(link, origin.path), origin.path);
      delete origin.translations;
      const missingCache = relationCard(localizedRelation(link, origin.path), origin.path);
      console.log(JSON.stringify({forward, reverse, missingLine, missingCache}));
    ''')
    for direction in ['forward', 'reverse']:
        basis = result[direction]['children'][0]['children'][2]
        assert basis['text'] == 'Theo Park — 代表试点团队确认了计划.'
        assert '[2]' not in basis['text']
        assert result[direction]['children'][0]['children'][3] is None
    assert result['reverse']['children'][1]['children'][0]['children'][0] == '来自 '
    for fallback in ['missingLine', 'missingCache']:
        basis = result[fallback]['children'][0]['children'][2]
        assert basis['text'] == 'Theo Park — confirmed the plan [2].'
        assert result[fallback]['children'][0]['children'][3]['text'] == '原文'


def test_chinese_connected_context_collapses_repeated_origin_without_borrowing_claims():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['translatedRelationBasis', 'localizedRelation', 'dedupeRelationSnippets',
                                       'connectedContext', 'closeStripped', 'relationCard', 'markedText', 'privacyChip', 'relationDisclosure', 'resolve', 'plainLine', 'privateTopicHidden', 'pageWords'])
    result = _run_reader_js(functions + '\nconst englishProse = () => false, originalQuote = node => node, kindWord = value => value, factWords = text => text, labelWord = value => value, sectionWords = text => text, ourRole = role => role;\n' + r'''
      UI.zh = {}; uiLanguage = 'zh';
      const origin = {path: 'orgs/fernhill-labs.md', category: 'orgs', title: 'Fernhill Labs',
        translations: {zh: '# Fernhill Labs\n- [Theo Park](../people/theo-park.md) 和 [Mia Chen](../people/mia-chen.md) 共同审阅了试点计划 [2].'}};
      const theo = {path: 'people/theo-park.md', category: 'people', title: 'Theo Park', translations: {zh: ''}};
      const mia = {path: 'people/mia-chen.md', category: 'people', title: 'Mia Chen', translations: {zh: '# Mia Chen\n负责核对试点团队的下一步安排。'}};
      origin.relations = [theo, mia].map(r => ({path: r.path, via: origin.path, kind: 'linked',
        basis: 'Theo Park and Mia Chen reviewed the pilot plan.', sources: ['2']}));
      const byPath = path => [origin, theo, mia].find(r => r.path === path);
      const known = r => ({intro: r === mia ? '负责核对试点团队的下一步安排。' : '负责试点。'}), facts = () => ({});
      const pageName = page => page.title;  // course/team codes: tested in the browser
      const youify = text => text, inline = text => text, singular = () => '', href = r => r.path;
      const originalMark = () => ({text: '原文'});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        appendChild(node) { this.children.push(node); }});
      console.log(JSON.stringify(connectedContext(origin)));
    ''')
    cards = result['children'][2]['children']
    snippets = [card['children'][0]['children'][2] for card in cards]
    assert snippets[0]['text'] == 'Theo Park 和 Mia Chen 共同审阅了试点计划.'
    assert snippets[1] is None
    assert cards[1]['children'][1]['children'][1]['html'] == '[2]'
    assert '负责核对试点团队的下一步安排' not in str(cards)
    assert all(card['children'][0]['children'][3] is None for card in cards)


def test_first_build_uses_fixture_pass_window_and_first_run_copy(tmp_path, monkeypatch):
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    from connectonion.rem.reader import snapshot

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    root = build(tmp_path / 'rem', datetime(2026, 10, 20, 12, tzinfo=timezone.utc), zh=True)
    runs = sorted((root / '.state/runs').glob('*.json'), key=lambda p: json.loads(p.read_text())['started_at'])
    for run in runs[:-1]:
        run.unlink()
    data = snapshot(root)
    assert len(data['logs']) == 1
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in [
        'runTime', 'passRuns', 'lastPass', 'firstBuild', 'sameClaim', 'scheduleState', 'nightlyUpdatesOff',
        'passSummary', 'morningBrief', 'pagesLine', 'translationNotice'])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js('const REM = ' + json.dumps(data) + '; UI.zh = ' + ui + ';\n' + functions + r'''
      const HOUR = 3600e3, FAILED = /^(failed|abandoned)/, STAMP = /^Investigation:[^\n]*$/m;
      const byPath = path => REM.records.find(r => r.path === path), listedRecords = () => REM.records;
      const byActivity = () => 0, sourceName = value => value, calendarDay = value => value.slice(0, 10);
      const translateAll = () => null;  // the live page's button (#2999)
      const translationPending = () => false; const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
        appendChild(node) { this.children.push(node); }});
      const inline = value => value, sectionHead = text => ({text}), commandChip = command => ({command});
      const remCommand = args => 'co rem ' + args, nightTallyLine = () => null, fmtDate = day => day;
      REM.status = {state: 'Stopped — background maintenance is off'};
      const first = firstBuild(), header = passSummary(), brief = morningBrief();
      REM.status.state = 'Running in background (launchd)';
      const scheduled = morningBrief();
      uiLanguage = 'zh';
      const zhHeader = passSummary();
      const cached = REM.records.filter(r => r.translations?.zh).map(r => ({...r, translations: {...r.translations}}));
      for (const r of REM.records) delete r.translations;
      const notice = translationNotice();
      REM.records = [...cached.slice(0, 2), ...REM.records.filter(r => ['people', 'orgs', 'projects'].includes(r.category) && !cached.some(c => c.path === r.path)).slice(0, 2)];
      const enough = translationNotice();
      REM.logs.push({...REM.logs[0], started_at: '2026-10-01T01:00:00Z'});
      const returning = firstBuild();
      REM.logs = []; REM.night_runs = [];  // a notebook with no runs has neither (#3391)
      console.log(JSON.stringify({first, header, brief, scheduled, zhHeader, notice, enough,
        returning, noPass: firstBuild()}));
    ''')
    assert result['first'] is True and result['returning'] is False and result['noPass'] is False
    assert result['header']['children'][0].startswith('Built today: read ')
    assert result['brief']['children'][1]['text'] == 'Your notebook was just built. Overnight changes appear here after the next update.'
    assert result['brief']['children'][2]['children'] == [{'tag': 'p', 'text': 'Nightly updates are off.', 'children': []}]
    assert len(result['scheduled']['children']) == 2
    assert result['zhHeader']['children'][0].startswith('今天建立：读取 ')
    assert result['notice']['text'] == '打开页面时会翻译成中文。'
    assert result['enough'] is None


def test_a_busy_day_does_not_make_an_old_notebook_look_new(tmp_path, monkeypatch):
    """The page carries the latest 20 runs; 33 runs in one day hid every older one,
    and a weeks-old notebook said "Your notebook was just built"."""
    import sys
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from connectonion.rem.reader import snapshot

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_reader_notebook import build
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    root = build(tmp_path / 'rem', datetime(2026, 10, 20, 12, tzinfo=timezone.utc), zh=True)
    runs = sorted((root / '.state/runs').glob('*.json'), key=lambda p: json.loads(p.read_text())['started_at'])
    latest = json.loads(runs[-1].read_text())
    started = datetime.fromisoformat(latest['started_at'])
    for n in range(1, 26):
        run = {**latest, 'id': f'run_busy_{n:02d}', 'started_at': (started - timedelta(minutes=10 * n)).isoformat()}
        (root / f'.state/runs/run_busy_{n:02d}.json').write_text(json.dumps(run))
    data = snapshot(root)
    assert len(data['logs']) <= 21
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['runTime', 'passRuns', 'lastPass', 'firstBuild', 'sameClaim'])
    result = _run_reader_js('const REM = ' + json.dumps(data) + ';\n' + functions + r'''
      const HOUR = 3600e3, FAILED = /^(failed|abandoned)/, STAMP = /^Investigation:[^\n]*$/m;
      const byPath = path => REM.records.find(r => r.path === path), listedRecords = () => REM.records;
      const sourceName = value => value, byActivity = () => 0, calendarDay = value => value.slice(0, 10);
      console.log(JSON.stringify({first: firstBuild()}));
    ''')
    assert result['first'] is False


def test_schedule_reader_states_are_short_and_translated():
    page = TEMPLATE.read_text()
    function = re.search(r'function scheduleState\(.*?\n\}', page, re.S).group(0)
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js('UI.zh = ' + ui + '; uiLanguage = "zh";\n' + function + r'''
      console.log(JSON.stringify(['Not started', 'Stopped — background maintenance is off',
        'Not scheduled here — another notebook', 'Running in background (launchd); next slot unknown',
        'Background needs attention — last pass failed'].map(state => t(scheduleState({state})))));
    ''')
    assert result[:3] == ['后台更新未开启'] * 3
    assert result[3:] == ['夜间更新已开启', '后台更新需要处理']


def test_owner_thread_surfaces_use_your_page_without_counterpart_metadata():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['threadWho', 'cardHead', 'snapshotWhy', 'threadRow', 'withoutDateClutter', 'rowWords'])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + "\nconst icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live; const translationPending = () => false; const momentClass = () => '', momentData = () => ({}), ageNodes = text => [text], qageNode = (late, thread, r) => el(`span`, { class: `qage` + (late ? ` late` : ``), text: late ? t(late === 1 ? `1 day overdue` : `{n} days overdue`, { n: late }) : threadAge(thread, r) }); const kindBadge = () => null, threadKind = () => null;\n" + '\nUI.zh = ' + ui + r''';
      const REM = {owner: 'people/theo-park.md', as_of: '2026-10-20'};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children, classList: {add() {}}});
      const href = r => '#r=' + r.path, morningWords = () => ({words: 'Review the pilot.', context: ''});
      const contactFields = () => [{label: 'Role', value: 'Pilot lead'}], company = () => 'Northgate University';
      const roleSummary = value => value, calendarDay = day => day, dueLabel = () => '', threadActions = () => null;
      const privateFallback = node => node, inline = text => text, plainLine = text => text, alsoOn = () => null;
      const threadAge = () => '', threadDate = day => day, blockerTag = () => null, singular = () => 'person', daysSince = () => 0;
      const age = () => '', threadDraft = () => null, draftNote = () => null;
      const DIRECTION_LABEL = {mine: 'You owe'};
      const owner = {path: REM.owner, title: 'Theo Park'}, person = {path: 'people/mia-chen.md', title: 'Mia Chen'};
      const thread = {text: 'You owe a pilot review.', since: '2026-10-20', dir: 'mine'};
      const renderRows = r => ({today: cardHead({r, entries: [{r, t: thread}]}, 0), open: threadRow(r, thread, true)});
      const en = renderRows(owner), counterpart = renderRows(person);
      uiLanguage = 'zh';
      console.log(JSON.stringify({en, zh: renderRows(owner), counterpart}));
    ''')
    for lang, who in [('en', 'Your page'), ('zh', '你的页面')]:
        rows = result[lang]
        head = rows['today']['children']
        assert head[1]['text'] == who
        assert head[1]['href'] == '#r=people/theo-park.md'
        assert head[2] is None
        assert rows['open']['children'][1]['children'][1]['children'][0]['text'] == who
    head = result['counterpart']['today']['children']
    assert head[1]['text'] == 'Mia Chen'
    # N3: the organisation is a chip (its mark, its name); the role is the chip's title, not a third phrase.
    assert head[2]['children'][1] == 'Northgate University' and head[2]['title'] == 'Pilot lead'


@pytest.mark.parametrize('configured', [True, False])
def test_reader_exposes_language_origin_and_home_display_root(tmp_path, monkeypatch, configured):
    from pathlib import Path
    from connectonion.rem.config import set_config
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    root = tmp_path / '.co/owner notebook/rem'
    prepare(root)
    write_json(state_path(root, 'map.json'), {'owner': {'languages': {'languages': ['zh', 'en']}}})
    if configured:
        set_config(root, ['languages', 'zh,en'])
    data = snapshot(root)
    assert data['root_display'] == '~/.co/owner notebook/rem' and not data['default_root']
    assert data['your_languages'] == ['zh', 'en']
    assert data['languages_from'] == ('set' if configured else 'detected')
    outside = tmp_path / 'outside'
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: outside))
    assert snapshot(root)['root_display'] == str(root)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: root.parents[1]))
    # Default root uses the plain command, independent of the display path.
    default_root = Path.home() / '.co/rem'
    prepare(default_root)
    assert snapshot(default_root)['default_root']


@pytest.mark.parametrize('origin', ['detected', 'set'])
def test_reader_languages_setting_is_visible_inside_disclosure_and_read_only(origin):
    page = TEMPLATE.read_text()
    function = re.search(r'function notebookLanguages\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js('const REM = ' + json.dumps({'your_languages': ['zh', 'en'], 'languages_from': origin}) + ';\n'
        + function + r'''
        const nativeName = tag => ({zh: '中文', en: 'English'})[tag];
        const el = (tag, attrs, children) => ({tag, ...attrs, children});
        const remCommand = args => 'co rem ' + args, copyToClipboard = () => {};
        console.log(JSON.stringify(notebookLanguages()));
    ''')
    assert result['children'][0]['text'] == 'Notebook languages: 中文 · English — ' + origin
    # D-60/D-103 (build 3b review): REM detects the languages; there is no command to copy beside them.
    assert len(result['children']) == 1 and 'co rem' not in json.dumps(result)
    settings = re.search(r'function renderSettings\(.*?\n\}', page, re.S).group(0)
    assert 'notebookLanguages(),' in settings  # one row of the settings sheet


def test_translation_notice_is_one_quiet_line_for_missing_written_pages():
    function = re.search(r'function translationNotice\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      UI.zh = {};
      const REM = {logs: [], records: [
        {path: 'people/avery-lin.md', category: 'people', written: true, translations: {zh: '译文'}},
        ...Array.from({length: 20}, (_, n) => ({path: 'projects/mapped-' + n + '.md', category: 'projects', written: false}))]};
      const listedRecords = () => REM.records, remCommand = args => 'co rem ' + args;
      const translateAll = () => null;  // the live page's button (#2999)
      const commandChip = command => ({command}), el = (tag, attrs, children) => ({...attrs, children});
      uiLanguage = 'zh';
      const mapped = translationNotice();
      delete REM.records[0].translations;
      const missing = translationNotice();
      REM.logs = [{phase: 'daily-translation', pages: [{page: 'people/avery-lin.md', outcome: 'failed', error: 'fixture refusal'}]}];
      const failed = translationNotice();
      REM.logs.unshift({phase: 'init-translation', pages: []});
      const last = translationNotice();
      REM.status = {worker: {enabled: true}};
      const queued = translationNotice();
      uiLanguage = 'en';
      console.log(JSON.stringify({mapped, missing, failed, last, queued, english: translationNotice()}));
    ''')
    assert result['mapped'] is None and result['english'] is None
    for state in ['missing', 'failed', 'last', 'queued']:
        prefix = '1 page could not be translated. ' if state == 'failed' else ''
        assert result[state]['text'] == prefix + 'Pages are translated when you open them.'
        assert 'children' not in result[state]


def test_reader_keeps_latest_translation_summary_after_many_page_runs(tmp_path, monkeypatch):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'runs/run_summary.json'), {
        'started_at': '2026-10-21T00:00:00+00:00', 'phase': 'init-translation', 'pages': [
            {'page': 'people/avery-lin.md', 'outcome': 'failed'}]})
    for n in range(25):
        write_json(state_path(tmp_path, f'runs/run_page{n}.json'), {
            'started_at': f'2026-10-21T00:01:{n:02d}+00:00', 'phase': 'translate', 'outcome': 'completed'})
    assert any(log['phase'] == 'init-translation' for log in snapshot(tmp_path)['logs'])


@pytest.mark.parametrize('tag', ['zh-TW', 'zh-CN'])
def test_chinese_interface_uses_the_owners_regional_cached_prose(tag):
    page = TEMPLATE.read_text()
    cache = re.search(r'function cacheChineseInterface\(.*?\n\}', page, re.S).group(0)
    notice = re.search(r'function translationNotice\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js('const REM = ' + json.dumps({'your_languages': ['en', tag], 'logs': [], 'records': [
        {'path': 'people/avery-lin.md', 'category': 'people', 'written': True, 'translations': {tag: '草稿。'}}]}) + ';\n'
        + cache + '\n' + notice + r'''
        const listedRecords = () => REM.records;
        cacheChineseInterface(); uiLanguage = 'zh';
        console.log(JSON.stringify({translated: REM.records[0].translations.zh, notice: translationNotice()}));
    ''')
    assert result == {'translated': '草稿。', 'notice': None}


def test_settings_say_nightly_updates_are_off_without_a_command():
    """D-60 (build 3b review): Reader settings states the schedule in words, never a command to type."""
    page = TEMPLATE.read_text()
    function = re.search(r'function remStateWords\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js(function + r'''
        const nightlyUpdatesOff = () => true, scheduleState = () => '', fmtTime = time => time;
        console.log(JSON.stringify(remStateWords({next_run: '02:00'})));
    ''')
    assert result == 'Nightly updates are off.'


def test_citation_dates_share_the_notebook_local_calendar_and_reader_format():
    names = ['notebookZone', 'calendarDay', 'fmtDate', 'fmtTime', 'shortDate', 'citationDate', 'chipLabel', 'messageMeta', 'isWebSource', 'webSource']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      const REM = {status: {timezone: 'Australia/Sydney'}, as_of: '2026-10-28', source_context: {
        'outlook:example': {time: '2026-10-26T13:17:00Z', source: 'outlook', sender: 'Nora'}}};
      const citationSource = () => 'outlook:example — 2026-10-26', citationId = () => 'outlook:example';
      const sourceChannel = text => text, sourceSender = context => context.sender;
      console.log(JSON.stringify([fmtDate('2026-10-27'), shortDate('2026-10-27'), citationDate({}, '1'),
        chipLabel({}, '1'), fmtTime('2026-10-26T13:17:00Z'), messageMeta(REM.source_context['outlook:example'])]));
    ''')
    assert result[:3] == ['Yesterday'] * 3
    assert all('Yesterday' in text for text in result[3:])


def test_conversation_windows_are_scoped_to_sources_on_the_current_page():
    function = re.search(r'function conversationFor\(.*?\n\}', TEMPLATE.read_text(), re.S)
    # This projection is needed even when two pages cite the same session.
    assert function, 'The reader has no page-scoped conversation projection'
    result = _run_reader_js(function.group(0) + r'''
      const REM = {source_context: {'codex:example:3': {thread: 'session:example'}}, conversations: {
        'session:uncited': {anchors: {}, windows: {'other:100': ['100']}, messages: [{id: '100'}]},
        'session:example': {subject: 'Example', total: 1358, cited_ids: ['3', '100'], anchors: {'codex:example:3': '3'},
          windows: {'codex:example:3': ['1', '2', '3', '4', '5'], 'codex:example:100': ['99', '100']},
          messages: [1, 2, 3, 4, 5, 99, 100].map(i => ({id: String(i)}))}}};
      const sourceList = r => r.sources.map(text => ({text})), sourceId = text => text;
      const r = {sources: ['codex:example:3']};
      console.log(JSON.stringify([conversationFor(r, 'session:example'), conversationFor(r, 'session:uncited')]));
    ''')
    assert [m['id'] for m in result[0]['messages']] == ['1', '2', '3', '4', '5']
    assert result[0]['cited_ids'] == ['3']
    assert result[1] is None


def test_page_navigation_closes_the_conversation_dialog():
    page = TEMPLATE.read_text()
    listener = re.search(r'window.addEventListener\("hashchange", \(\) => \{\s*document.getElementById\("conversation-dialog"\)\?\.close\(\);\s*\}\);', page)
    assert listener, 'Conversation dialog has no navigation cleanup'
    result = _run_reader_js(r'''
      const callbacks = [], dialog = {open: true, close() {this.open = false;}};
      const document = {getElementById: () => dialog}, window = {addEventListener: (event, callback) => callbacks.push(callback)};
    ''' + listener.group(0) + r'''
      callbacks[0](); console.log(JSON.stringify(dialog.open));
    ''')
    assert result is False


def test_redundant_investigation_badge_is_omitted_and_owner_stays_out_of_people():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['listedRecords', 'inCategory', 'privateTopicHidden'])
    pill = re.search(r'function statusPill\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(functions + '\n' + pill + r'''
      const REM = {owner: 'people/owner.md', records: [
        {path: 'people/owner.md', category: 'people'}, {path: 'people/nora.md', category: 'people'}]};
      const ACTIVITY = new Set(), known = () => ({status: 'Investigated'}), moon = () => null;
      const el = (tag, attrs, children) => ({tag, ...attrs, children});
      console.log(JSON.stringify([inCategory("people").map(r => r.path), statusPill(REM.records[1])]));
    ''')
    assert result == [['people/nora.md'], None]


def test_neighbor_cited_on_another_page_is_not_highlighted_as_this_pages_citation():
    function = re.search(r'function conversationFor\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const REM = {source_context: {'outlook:hash': {thread: 'mail:example'}}, conversations: {
        'mail:example': {cited_ids: ['native:3', 'native:4'], anchors: {'outlook:hash': 'native:3'},
          windows: {'outlook:hash': ['native:2', 'native:3', 'native:4']},
          messages: [2, 3, 4].map(i => ({id: 'native:' + i}))}}};
      const sourceList = () => [{text: 'outlook:hash'}], sourceId = text => text;
      console.log(JSON.stringify(conversationFor({}, 'mail:example').cited_ids));
    ''')
    assert result == ['native:3']


def test_unfiltered_sheet_count_is_a_total_instead_of_a_perfect_ratio():
    count = next(line.strip() for line in TEMPLATE.read_text().splitlines() if 'count.textContent = ' in line and 'rows.length' in line)
    result = _run_reader_js(r'''
      const count = {}, rows = [1, 2, 3], items = [1, 2, 3];
    ''' + count + r'''
      console.log(JSON.stringify(count.textContent));
    ''')
    assert result == '3 pages'


def test_source_find_uses_the_panel_scroll_that_reserves_mail_header_space():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['sourceFind'])
    result = _run_reader_js(functions + r'''
      const panel = {}, nodes = [], scrolls = [];
      const el = (tag, attrs, children) => {const node = {tag, ...attrs, children, scrollIntoView() {}}; nodes.push(node); return node;};
      const quote = {innerHTML: 'Original', replaceChildren() {}, closest: () => panel};
      const document = {createTextNode: text => ({text})};
      const scrollEvidenceSpan = (target, mark) => scrolls.push({correctPanel: target === panel, text: mark.text});
      sourceFind('Earlier text. The cited example. Later text.', quote);
      const input = nodes.find(n => n.tag === 'input'); input.value = 'cited example'; input.oninput();
      console.log(JSON.stringify(scrolls));
    ''')
    assert result == [{'correctPanel': True, 'text': 'cited example'}]


def test_owner_stays_in_obligation_inputs_when_removed_from_people_rows():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['listedRecords', 'inCategory', 'privateTopicHidden'])
    result = _run_reader_js(functions + r'''
      const REM = {owner: 'people/owner.md', records: [
        {path: 'people/owner.md', category: 'people'}, {path: 'people/nora.md', category: 'people'}]};
      const ACTIVITY = new Set();
      console.log(JSON.stringify({taskInputs: listedRecords().map(r => r.path), people: inCategory('people').map(r => r.path)}));
    ''')
    assert result == {'taskInputs': ['people/owner.md', 'people/nora.md'], 'people': ['people/nora.md']}


def test_project_mobile_row_omits_the_redundant_investigated_label():
    function = re.search(r'function nameCell\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const translationPending = () => false; const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const known = r => ({status: r.status}), moon = () => null, href = () => '#', updatedMarker = () => null;
      const labels = ['Investigated', 'Mapped'].map(status => nameCell({category: 'projects', title: 'Example', status}, {}, false)
        .children.filter(n => n?.class === 'mobile-status-label').map(n => n.text));
      console.log(JSON.stringify(labels));
    ''')
    assert result == [[], []]


def test_conversation_reopens_at_the_cited_message_instead_of_old_scroll_position():
    function = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                         for name in ('openConversation', 'dismissControl'))
    result = _run_reader_js(function + r'''
      const scrolls = [], cited = {scrollIntoView: options => scrolls.push(options)};
      const dialog = {scrollTop: 999, append() {}, appendChild() {}, addEventListener() {}, showModal() {}, querySelector: () => cited};
      const document = {getElementById: () => dialog};
      const el = (tag, attrs, children) => ({tag, ...attrs, children, focus() {}});
      const byPath = () => null, sourceSender = () => 'You', pageName = page => page?.title, icon = () => ({});
      const conversationFor = () => ({subject: 'Example', cited_ids: ['example:3'], messages: [{id: 'example:3', sender: 'You', excerpt: 'Cited example.'}]});
      openConversation({}, 'example', {focus() {}});
      console.log(JSON.stringify({scrollTop: dialog.scrollTop, scrolls}));
    ''')
    assert result == {'scrollTop': 0, 'scrolls': [{'block': 'center'}]}


def test_omitted_status_leaves_no_empty_field_or_header_separator():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['recordEyebrow', 'sidePanels'])
    result = _run_reader_js(functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children, append(...nodes) {this.children.push(...nodes);}});
      const known = () => ({}), categoryHref = () => '#', categoryName = () => 'Projects', updatedMarker = () => null, translationMark = () => null;
      const statusPill = () => null, factList = () => null, panel = (text, children) => el('section', {text}, children);
      const r = {category: 'projects', text: '# Example'};
      console.log(JSON.stringify({separators: recordEyebrow(r, false).children.filter(n => n?.class === 'sep').map(n => n.text),
        fields: sidePanels(r, {}).flatMap(p => p.children[0].children.filter(n => n?.tag === 'dt').map(n => n.text))}));
    ''')
    assert result == {'separators': [], 'fields': []}


def test_plain_words_date_grammar_uses_notebook_year_and_week_boundary():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['notebookZone', 'calendarDay', 'fmtDate', 'threadDate', 'shortDate'])
    result = _run_reader_js(functions + r'''
      const REM = {as_of: '2026-11-07T01:00:00Z', status: {timezone: 'Australia/Sydney'}};
      uiLanguage = 'zh';
      const dates = ['2026-11-07', '2026-11-06', '2026-11-04', '2026-10-31', '2026-10-30', '2025-10-23'];
      console.log(JSON.stringify([fmtDate, threadDate, shortDate].map(format => dates.map(format))));
    ''')
    assert result == [['今天', '昨天', '3 天前', '7 天前', '10月30日', '2025年10月23日']] * 3


@pytest.mark.parametrize('text, expected', [
    ('2026-10-23: You owe Mara the signed plan — (2026-10-23) — due 2026-10-25, overdue; open as of 2026-11-03 [2].',
     '2026-10-23: You owe Mara the signed plan — due 2026-10-25, overdue.'),
    ('Acceptance is not recorded — open as of 2026-10-27 [3].', 'Acceptance is not recorded.'),
    ('请确认计划 (2026-10-23) [W4]。', '请确认计划。'),
])
def test_plain_words_headlines_remove_dates_status_and_inline_citation_numbers(text, expected):
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    assert _run_reader_js(function + '\nconsole.log(JSON.stringify(withoutDateClutter(' + json.dumps(text) + ')));') == expected


def test_debt_age_ignores_observation_dates_and_uses_latest_request_evidence():
    page = TEMPLATE.read_text()
    names = ['threads', 'writtenDates', 'writtenDatePattern', 'notebookZone', 'calendarDay', 'daysSince', 'rawSection', 'listItems', 'isCalm']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      const REM = {as_of: '2026-11-07', source_context: {
        'gmail:request': {time: '2026-10-08T10:00:00Z'},
        'gmail:reminder': {time: '2026-10-23T10:00:00Z'}}}, DAY_MS = 86400000;
      const COMMENT = /<!--[\s\S]*?-->/g, UNKNOWN_TEXT = /^Unknown$/;
      const direction = () => 'mine';
      const record = text => ({path: 'people/mara.md', category: 'people', text: '# Mara\n\n## Open threads\n- ' + text +
        '\n\n## Sources\n- [1] gmail:request\n- [2] gmail:reminder\n'});
      console.log(JSON.stringify([
        threads(record('You owe Mara a signed plan; requested on 2026-10-08; last moved 2026-11-03; open as of 2026-11-07 [1].')).items[0].since,
        threads(record('You owe Mara a signed plan; requested on 2026-10-08; open as of 2026-11-07 [1] [2].')).items[0].since
      ]));
    ''')
    assert result == ['2026-10-08', '2026-10-23']


def test_primary_surfaces_have_no_command_copy_controls():
    page = TEMPLATE.read_text()
    for name in ['morningBrief', 'category', 'contactDirectory', 'record', 'threadActions', 'translationNotice']:
        function = re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
        assert 'commandChip(' not in function, name
        assert not re.search(r't\("(?:Copy (?:prompt|command|setup|review)|Prepare in terminal)', function), name
    strip = re.search(r'function contactStrip\(.*?\n\}', page, re.S).group(0)
    assert 'copyToClipboard' not in strip


def test_session_previews_hide_paths_including_paths_with_spaces():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['ownerAsYou', 'sessionExcerpt', 'sessionText', 'sessionPreview', 'sessionMessages', 'sessionOpen', 'markedText', 'sessionUnquote', 'sessionSection'])
    result = _run_reader_js(functions + r'''
      const SESSION_TEXT = new Map();
      const r = {path: 'sessions/fiction.md', title: 'Plan review', text: '',
        session_summary: 'Reviewed `/Users/fiction/Library/Application Support/work/plan.md` and /private/tmp/fiction.txt with Mara.'};
      console.log(JSON.stringify([sessionExcerpt(r, []), sessionExcerpt(r, ['Mara'])]));
    ''')
    assert all('/Users' not in row['text'] and '/private' not in row['text'] and 'Application Support' not in row['text'] for row in result)
    assert all('Mara' in row['text'] for row in result)


def test_chinese_missing_page_queues_its_translation_once_only_in_the_live_reader():
    function = re.search(r'function translationQueued\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      uiLanguage = 'zh';
      const REM = {live: true}, requests = [], fetch = (url, options) => requests.push({url, ...JSON.parse(options.body)});
      const r = {path: 'people/mara.md', category: 'people', title: 'Mara', text: 'English obligation sentence.'};
      const live = [translationQueued(r), translationQueued(r)];
      const native = ['zh', 'zh-CN', 'zh-TW'].map(written_in => translationQueued({...r, written_in}));
      const translated = translationQueued({...r, path: 'people/ida.md', translations: {zh: 'x'}});
      REM.live = false;
      const offline = translationQueued({...r, path: 'people/noa.md'});
      console.log(JSON.stringify({live, native, translated, offline, requests}));
    ''')
    assert result['live'] == [True, True]
    assert result['native'] == [False] * 3 and result['translated'] is False and result['offline'] is False
    assert result['requests'] == [{'url': '/rem/translation-request', 'page': 'people/mara.md', 'language': 'zh'}]


def test_session_preview_preserves_web_links_while_hiding_local_paths():
    function = re.search(r'function sessionPreview\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    text = 'Reviewed https://example.test/plan with Mara; files: /work/plan.md ~/notes/plan.md ./src/plan.py src/plan.py C:\\work\\plan.md.'
    result = _run_reader_js(function + '\nconsole.log(JSON.stringify(sessionPreview(' + json.dumps(text) + ')));')
    assert 'https://example.test/plan' in result
    assert all(path not in result for path in ['/work', '~/notes', './src', 'src/plan.py', 'C:\\work'])


def test_person_and_today_use_the_same_merged_obligation_and_source_record():
    function = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in ('entriesFor', 'personEntries'))
    result = _run_reader_js(function + r"""
      const r = {path: 'people/mara.md'}, origin = {path: 'people/avery.md'};
      const current = {dir: 'mine', text: 'You owe Mara the signed plan [2].', since: '2026-10-23'};
      const threadEntries = () => [{r: origin, t: current, also: [r], members: [{r: origin, t: current}, {r, t: {text: 'Mara copy.'}}]},
        {r, t: {dir: 'third', text: 'Fern owes Avery.'}}, {r: origin, t: {dir: 'mine', text: 'Unrelated.'}, also: []}];
      const doneKey = entry => entry.t.text;
      // The page's copy is already merged; the new request is not projected yet; a third-party line stays out.
      const threads = () => ({items: [{dir: 'mine', text: 'Mara copy.'}, {dir: 'theirs', text: 'Mara owes the export.'}, {dir: 'third', text: 'Quinn owes Tomás.'}]});
      console.log(JSON.stringify(personEntries(r).map(entry => [entry.r.path, entry.t.text])));
    """)
    assert result == [['people/avery.md', 'You owe Mara the signed plan [2].'], ['people/mara.md', 'Mara owes the export.']]


def test_plain_words_drops_observation_stamps_and_the_due_suffix_the_card_header_already_shows():
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    text = 'Feedback on the Sprint 1 demo — “I will watch the demo and send feedback that week.” (2026-10-23) — due 2026-10-25, overdue.'
    script = function + '\nconsole.log(JSON.stringify([withoutDateClutter(' + json.dumps(text) + ', {since: "2026-10-23", due: "2026-10-25"}), withoutDateClutter(' + json.dumps(text) + ')]));'
    with_header, bare = _run_reader_js(script)
    assert with_header == 'Feedback on the Sprint 1 demo — “I will watch the demo and send feedback that week.”.'
    assert 'due 2026-10-25' in bare and '(2026-10-23)' not in bare


@pytest.mark.parametrize('text, expected', [
    ('她在等你提供收据；从 2026-10-08 起尚未交齐，她将在 2026-11-09 前报税。', '她在等你提供收据；从 2026-10-08 起尚未交齐，她将在 2026-11-09 前报税。'),
    ('等 Fernhill 提供测试收件箱；承诺于 2026-10-23。', '等 Fernhill 提供测试收件箱；承诺于 2026-10-23。'),
    ('她负责合作事务 [1]。最近联系：2026-11-06，邮件 [2]。', '她负责合作事务。'),
    ('You owe Mara the signed plan [4]. Last contact: 2026-11-06 [6].', 'You owe Mara the signed plan.'),
    ('She said "open as of 2026-11-09 [2]"; meet on 2026-11-10.', 'She said "open as of 2026-11-09 [2]"; meet on 2026-11-10.'),
    ("She said 'It's open as of 2026-11-09'.", "She said 'It's open as of 2026-11-09'."),
    ('She said ‘It’s open as of 2026-11-09’.', 'She said ‘It’s open as of 2026-11-09’.'),
    ('她说：“自 2026-11-09 起等你，最近联系：2026-11-10 [2]。”', '她说：“自 2026-11-09 起等你，最近联系：2026-11-10 [2]。”'),
    ('Review from 2026-11-09 until 2026-11-12; deliver by 2026-11-13.', 'Review from 2026-11-09 until 2026-11-12; deliver by 2026-11-13.'),
])
def test_plain_words_removes_date_connectors_and_redundant_contact_clauses(text, expected):
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    assert _run_reader_js(function + '\nconsole.log(JSON.stringify(withoutDateClutter(' + json.dumps(text) + ')));') == expected


def test_plain_words_only_removes_since_when_the_card_shows_its_age():
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const text = 'Waiting since 2026-10-08; meet on 2026-11-09.';
      console.log(JSON.stringify([withoutDateClutter(text), withoutDateClutter(text, {since: '2026-10-08'}),
        withoutDateClutter(text, {since: '2026-10-10'}),
        withoutDateClutter('她在等收据；从 2026-10-08 起尚未交齐，将在 2026-11-09 前报税。', {since: '2026-10-08'})]));
    ''')
    assert result == ['Waiting since 2026-10-08; meet on 2026-11-09.', 'Waiting; meet on 2026-11-09.',
                      'Waiting since 2026-10-08; meet on 2026-11-09.', '她在等收据；尚未交齐，将在 2026-11-09 前报税。']


@pytest.mark.parametrize('text, expected', [
    ('Since 2026-10-02, fern owes the discovery findings.', 'Fern owes the discovery findings.'),
    ('Since 2026-10-02; mara owes the plan.', 'Mara owes the plan.'),
    ('Since 2026-10-02: avery owes the plan.', 'Avery owes the plan.'),
    ('Since 2026-10-02 — mara owes the plan.', 'Mara owes the plan.'),
    ('Mara owes the plan, since 2026-10-02, and the findings.', 'Mara owes the plan, and the findings.'),
    ('Mara owes the plan ; since 2026-10-02 ; send it tomorrow.', 'Mara owes the plan; send it tomorrow.'),
    ('Mara owes the plan, since 2026-10-02.', 'Mara owes the plan.'),
    ('Mara owes the plan — since 2026-10-02', 'Mara owes the plan'),
    ('从 2026-10-02 起，等待确认计划。', '等待确认计划。'),
    ('从 2026-10-02 起；等待确认计划。', '等待确认计划。'),
    ('从 2026-10-02 起：等待确认计划。', '等待确认计划。'),
    ('等待计划，从 2026-10-02 起，尚未交齐。', '等待计划，尚未交齐。'),
    ('等待计划 ；从 2026-10-02 起 ；尚未交齐。', '等待计划；尚未交齐。'),
    ('等待计划；从 2026-10-02 起。', '等待计划。'),
    ('等待计划：从 2026-10-02 起', '等待计划'),
    ('(2026-10-02), mara owes the plan [1].', 'Mara owes the plan.'),
    ('Since 2026-10-02 [1], fern owes the plan.', 'Fern owes the plan.'),
    ('Since 2026-10-02, [1] fern owes the plan.', 'Fern owes the plan.'),
    ('Mara owes the plan, since 2026-10-02 [1], and the findings.', 'Mara owes the plan, and the findings.'),
    ('从 2026-10-02 起 [1]，等待计划。', '等待计划。'),
    ('[1], fern owes the plan.', 'Fern owes the plan.'),
    ('Mara owes the plan, [1], and the findings.', 'Mara owes the plan, and the findings.'),
    ('Last contact: 2026-10-02. mara owes the plan.', 'Mara owes the plan.'),
    ('Since 2026-10-02, “leave , , and ; untouched”; mara owes the plan.',
     '“leave , , and ; untouched”; mara owes the plan.'),
])
def test_plain_words_repairs_orphan_punctuation_after_metadata_removal(text, expected):
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    script = function + '\nconsole.log(JSON.stringify(withoutDateClutter(' + json.dumps(text) + ', {since: "2026-10-02"})));'
    assert _run_reader_js(script) == expected


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_person_stats_strip_names_mail_first_contact_reply_time_and_who_wrote_last(language):
    page = TEMPLATE.read_text()
    ui = page[page.index('const UI = {'):page.index('function t(')].strip()
    ui = ui.replace('const UI = ', 'Object.assign(UI, ', 1)[:-1] + ');'
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['personStats', 'replyDuration', 'firstName', 'fmtDate', 'notebookZone', 'calendarDay'])
    result = _run_reader_js(ui + functions + r"""
      uiLanguage = """ + json.dumps(language) + r""";
      const REM = {as_of: '2026-11-08T12:00:00Z'};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const facts = () => ({mails: 9, first: '2026-09-23', last: '2026-11-07'});
      const relationship = {weekly_messages: [...Array(50).fill(0), 20, 32], last_mail: '2026-11-07T12:00:00Z', reply_seconds_owner: 37269, last_from_you: false};
      const personFuseData = () => ({wait: '2026-11-07'});
      const stats = personStats({title: 'Mara Ostrowski', index: {relationship}});
      const bare = personStats({title: 'Fern Ivy', index: null});
      console.log(JSON.stringify([stats.children.map(cell => [cell.children[0].text, cell.children[1].text, cell.class]), bare.children.length]));
    """)
    # The first exchange sits under the contact rhythm (N3); the last one is red while their mail waits on you.
    expected = {'en': [['52', 'mails this year', ''], ['10 hours', 'your median reply', ''], ['Yesterday', 'Mara wrote last', 'late']],
                'zh': [['52', '封邮件往来 · 一年内', ''], ['10 小时', '你的回复中位数', ''], ['昨天', 'Mara 最后来信', 'late']]}
    assert result[0] == expected[language]
    assert result[1] == 2


@pytest.mark.parametrize('language', ['en', 'zh'])
@pytest.mark.parametrize('code', ['blocked', 'repeated_failure'])
def test_schedule_failure_header_uses_interface_language(language, code):
    page = TEMPLATE.read_text()
    ui = page[page.index('const UI = {'):page.index('function t(')].strip()
    ui = ui.replace('const UI = ', 'Object.assign(UI, ', 1)[:-1] + ');'
    function = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in ['scheduleFailure', 'turnTrouble'])
    result = _run_reader_js(ui + function + r'''
      uiLanguage = ''' + json.dumps(language) + r''';
      const waitingMore = () => null, threadWho = r => r.title;
      const REM = {as_of: '2026-11-07', status: {schedule_failure: {code: ''' + json.dumps(code) + r''', evidence: 'exit 124'}}};
      const lastPass = () => null, firstBuild = () => false, calendarDay = day => day;
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const line = scheduleFailure();
      console.log(JSON.stringify([line.text, line.title]));
    ''')
    text, title = result
    # D-71 (polish): the runner's raw English stays out of the line, in the reader's language or not;
    # it is kept on the title for whoever debugs it.
    assert 'exit 124' not in text and title == 'exit 124'
    # D-60 (build 3b review): the next step is said in words, never as a command to type.
    assert 'co rem' not in text
    expected = {('zh', 'blocked'): '上一轮定时任务被挡住了，没有跑完，正在等阻塞解除。',
                ('en', 'blocked'): 'The last scheduled round could not finish and is waiting for its blocker to clear.',
                ('zh', 'repeated_failure'): '最近两轮定时任务都没有跑完；REM 会自动重试。',
                ('en', 'repeated_failure'): 'The last two scheduled rounds did not finish; REM retries them automatically.'}
    assert text == expected[(language, code)]


@pytest.mark.parametrize('language, used, said', [
    ('en', 96, "This week's Codex allowance is 96% used: investigation is paused, translation and tagging continue. "
               "Resumes Wed 17:46, when it resets."),
    ('en', 99, "This week's Codex allowance is 99% used: investigation, translation and tagging are paused. "
               "Resumes Wed 17:46, when it resets."),
    ('zh', 96, '本周 Codex 额度已用 96%，调查先暂停，翻译和标签照常；周三 17:46 额度重置后继续。'),
])
def test_today_says_the_week_is_used_up_and_when_rem_goes_on(language, used, said):
    """Two nights stopped at the floor, and Today showed nothing about it (#2938)."""
    function = re.search(r'function quotaPause\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r"""
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      uiLanguage = """ + json.dumps(language) + r""";
      const REM = {timezone: 'Australia/Sydney', status: {paused: {used_percent: """ + str(used) + r""", ceiling: 97, resets_at: 1762929960}}};
      const text = quotaPause().text;
      REM.status.paused = null;
      console.log(JSON.stringify([text, quotaPause()]));
    """)
    assert result == [said, None]


def test_quiet_threads_on_home_show_the_thread_words_even_before_translation():
    function = re.search(r'function quietThreads\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const href = r => '#r=' + r.path, threadWho = () => 'Fern', threadPreview = text => text, alsoOn = () => null, age = () => '3 days';
      const threadRow = () => null, handOff = () => ({tag: 'strip'});  // the row's closes (#2990) are browser-tested
      const staleEntry = () => false, snapshotCloseLine = () => null;
      // The fold draws its rows when it first opens (lazyFold); here it is opened at once.
      const lazyFold = (details, fill) => { fill({querySelector: () => ({after: (...rows) => details.children.push(...rows)})}); return details; };
      const entries = [{r: {path: 'people/fern.md'}, t: {quiet: true, text: 'Still waiting on the slides.', since: '2026-11-01'}}];
      console.log(JSON.stringify(quietThreads(entries, 1, true)));
    ''')
    assert 'Still waiting on the slides.' in json.dumps(result)
    assert 'Gone quiet' in json.dumps(result)


def test_today_keeps_safe_failure_recovery_without_runner_payload():
    from connectonion.rem.reader import _today_data

    shell = _today_data({'records': [], 'drafts': [], 'source_context': {}, 'logs': [
        {'phase': 'init', 'outcome': 'failed', 'error': 'Failed to authenticate: 403 private payload'},
        {'phase': 'init', 'outcome': 'failed', 'error': 'TimeoutError: private payload'},
        {'phase': 'init-translation', 'pages': [{'page': 'people/mara.md', 'outcome': 'failed'}]},
    ]})
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['failureSummary', 'translationNotice'])
    result = _run_reader_js(functions + '\nconst REM = ' + json.dumps(shell) + ';\n' + r'''
      REM.owner = 'people/owner.md';
      const known = () => ({status: 'Investigated'}), listedRecords = () => [{written: true, category: 'people'}];
      const translateAll = () => null;  // the live page's button (#2999)
      const el = (tag, attrs) => attrs;
      const failure = failureSummary({failed: REM.brief_logs.slice(0, 2), changed: []});
      uiLanguage = 'zh'; UI.zh = {};
      console.log(JSON.stringify([failure.text, translationNotice().text]));
    ''')
    assert 'Model access was refused. Restore access before retrying.' in result[0]
    assert 'A request timed out.' in result[0]
    assert 'No memory pages were written' in result[0]
    assert result[1].startswith('1 page could not be translated.')
    assert 'private payload' not in json.dumps(shell)


def test_threads_use_current_original_and_preserve_translated_deadline():
    names = ['threads', 'rawSection', 'listItems', 'isCalm', 'writtenDates', 'writtenDatePattern', 'notebookZone', 'calendarDay', 'daysSince']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      const REM = {as_of: '2026-10-03', source_context: {}}, DAY_MS = 86400000;
      const COMMENT = /<!--[\s\S]*?-->/g, UNKNOWN_TEXT = /^Unknown$/, direction = () => 'mine';
      const r = {path: 'people/mara.md', category: 'people', original: '# Mara\n\n## Open threads\n- You owe Mara the old plan.\n',
        text: '# Mara\n\n## Open threads\n- You owe Mara the draft; requested 2026-10-01; due 2026-10-03 [1].\n'};
      const current = threads(r).items[0];
      r.original = r.text; r.shown = 'zh';
      r.text = '# Mara\n\n## Open threads\n- 请交初稿 [1]。\n';
      const translated = threads(r).items[0];
      r.shown = ''; r.text = '# Mara\n\n## Open threads\nUnknown. Historical requests do not establish pending work.\n';
      console.log(JSON.stringify([current, translated, threads(r).items.length]));
    ''')
    assert result[0]['due'] == result[1]['due'] == '2026-10-03'
    assert result[0]['since'] == result[1]['since'] == '2026-10-01'
    assert result[1]['text'] == '请交初稿 [1]。'
    assert result[2] == 0


def test_reviewed_facts_use_updated_english_instead_of_saved_original():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['parseFacts', 'topLevelParts', 'rawSection'])
    result = _run_reader_js(functions + r'''
      const PARSED_FACTS = new Map(), COMMENT = /<!--[\s\S]*?-->/g;
      const r = {path: 'people/mara.md', original: '# Mara\n\n## Facts\n- Role: Old CEO\n',
        text: '# Mara\n\n## Facts\n- Role: Programme manager (historical current unknown) [1]\n- Company: Unknown\n'};
      console.log(JSON.stringify([...parseFacts(r)]));
    ''')
    assert result == [['Role', [{'value': 'Programme manager', 'qualifier': 'historical current unknown', 'citations': ['1']}]],
                      ['Company', []]]


def test_plain_words_preserves_document_dates_and_a_deadline_not_shown_in_meta():
    function = re.search(r'function withoutDateClutter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      console.log(JSON.stringify([
        withoutDateClutter('You owe Mara the agreement dated (2026-10-03).'),
        withoutDateClutter('Send the plan — due 2026-10-03.', {due: '2026-10-04'}),
        withoutDateClutter('Send the plan — due 2026-10-03.', {due: '2026-10-03'}),
        withoutDateClutter('She asked “Deliver by 2026-10-03 [1]”. [1]')
      ]));
    ''')
    assert result == ['You owe Mara the agreement dated (2026-10-03).',
                      'Send the plan — due 2026-10-03.', 'Send the plan.',
                      'She asked “Deliver by 2026-10-03 [1]”.']


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_undrafted_today_reason_and_action_follow_archived_reply_state(language):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['draftNote', 'primaryAction', 'threadUrl', 'draftNowButton'])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(functions + '\nUI.zh = ' + ui + '; uiLanguage = ' + json.dumps(language) + ';\n' + r'''
      const REM = {live: true, status: {worker: {enabled: true}, mailboxes: {outlook: 'last read failed 2026-11-07'}}, today_queue: []};
      const entry = {r: {path: 'people/fern.md'}, t: {text: 'You promised to watch the demo and send feedback.', since: '2026-11-01', dir: 'mine'}};
      const doneKey = () => 'fern', href = () => '#r=fern';
      const threadContact = () => ({address: 'fern@example.test'}), threadKind = () => ({mail: true, kind: 'outlook', channel: 'Outlook', thread: 'mail:outlook:demo'});
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const mailtoLink = () => ({text: 'compose is not a thread'}), fmtDate = day => day;
      const states = ['queued', 'unarchived', 'task'].map(state => {
        REM.today_queue = [{key: 'fern', keys: ['fern'], reply: {state, provider: 'outlook', thread: 'mail:outlook:demo',
          source: 'outlook:demo', last_word_yours: state === 'task', promise: 'watch the demo and send feedback', since: '2026-11-01'}}];
        return {state, note: draftNote(null, entry), action: primaryAction(entry)};
      });
      console.log(JSON.stringify(states));
    ''')
    queued, missing, task = result
    assert queued['action']['children'][0]['text'] == ('现在起草' if language == 'zh' else 'Draft now')
    assert queued['note'] is None  # never "queued for tonight" beside a live Draft now
    assert 'Outlook' in missing['note']['text']
    assert ('上次读取失败' if language == 'zh' else 'last read failed') in missing['note']['text']
    assert ('尚未归档' if language == 'zh' else 'not archived') in missing['note']['text']
    assert ('这是一件事，不是回信' if language == 'zh' else 'this is a task, not a reply') in task['note']['text']
    assert 'watch the demo and send feedback' in task['note']['text'] and '2026-11-01' in task['note']['text']
    for row in (missing, task):
        assert row['action']['text'] == ('打开 Outlook 原会话' if language == 'zh' else 'Open the Outlook thread')
        assert row['action']['href'].startswith('https://outlook.live.com/')
        assert row['action']['class'] == 'btn-quiet'


@pytest.mark.parametrize('live', [False, True])
def test_reply_card_highlights_slots_and_snapshot_replaces_all_live_controls(live):
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['slotWhat', 'schedulingQuestion', 'calendarSlotChoices', 'schedulingInputs', 'slotChoices', 'slotName', 'chooseHint', 'editableMail', 'replyDraftCard', 'outlookMark', 'gmailMark', 'draftPanel', 'gmailMark', 'replyChannel', 'remDid', 'directSendItem', 'gistTitle', 'textLanguage', 'nativeName'])
    result = _run_reader_js(functions + 'const REM = {live: ' + json.dumps(live) + r''', drafts: []};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children, replaceChildren(...nodes) {this.children = nodes;},
        appendChild(node) {this.children.push(node);}});
      const mailbox = address => ({address, name: 'Fern'}), personByAddress = () => null;
      const icon = () => null;
      const remCommand = args => "co rem --root '/tmp/fictional notebook' " + args;
      const commandChip = command => ({tag: 'div', class: 'cmd', text: command});
      const draft = {id: 'demo', provider: 'gmail', to: 'fern@example.test', subject: 'Demo',
        body: 'Hello Fern. 【需要你：演示意见 — date not agreed】\nSecond 【需要你：时间 — date not agreed】'};
      const card = replyDraftCard(draft);
      const nodes = [];
      function visit(node) { if (node && typeof node === 'object') {nodes.push(node); (node.children || []).forEach(visit);} }
      visit(card);
      console.log(JSON.stringify({card, chips: nodes.filter(node => (node.class || '').split(' ').includes('owner-slot')),
        buttons: nodes.filter(node => node.tag === 'button').map(node => node.text),
        labels: nodes.filter(node => node.tag === 'button').map(node => node['aria-label']),
        actions: nodes.find(node => node.class === 'mail-actions'),
        commands: nodes.filter(node => node.class === 'cmd')}));
    ''')
    assert len(result['chips']) == 2
    # Build 3b: the yellow "需要你填" box became a row to answer in, named by what REM needs.
    assert [chip['aria-label'] for chip in result['chips']] == ['演示意见', '时间']
    assert all(chip['role'] == 'group' and chip['children'][-1]['tag'] == 'input' for chip in result['chips'])
    if live:
        # Full screen is an icon beside Send, named by its label (#3312 B).
        assert 'Send' in result['buttons'] and 'Write full screen' in result['labels']
    else:
        # D-60 (build 3b review): a snapshot shows Send disabled and no command; the page says why once.
        assert result['buttons'] == ['Send'] and result['actions']['children'][0]['disabled'] == ''
        assert result['commands'] == []


def test_writer_refuses_slots_and_allows_send_after_owner_fills_them():
    # Full screen shows REM's open question as a chip in the letter, holds Send until it is answered on the right,
    # then sends the letter with the answer in place and closes after saying so (#3303, #3312 F).
    function = re.search(r'function openWriter\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    split = re.search(r'const SLOT_SPLIT = .*?;\n', TEMPLATE.read_text()).group(0)
    what = re.search(r'function slotWhat\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    did = re.search(r'function remDid\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    channel = re.search(r'function replyChannel\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    evidence = re.search(r'function writerMail\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(split + what + did + channel + evidence + read_part("scripts/dismiss_control.js") + function + r'''
      const nodes = [], sent = [], REM = {}, innerWidth = 1440;
      const el = (tag, attrs = {}, children = []) => {const node = {tag, ...attrs, children, get childNodes() { return this.children; },
        append(child) { this.children.push(child); }, setAttribute(k,v) { this[k] = v; }, removeAttribute(k) { delete this[k]; },
        addEventListener() {}, showModal() {}, focus() {}, close() {this.closed = true;}, remove() {}};
        nodes.push(node); return node;};
      const icon = () => ({}), motionStilled = () => true, setTimeout = f => f();
      let answer = null;
      const slotChoices = (part, fills, i, onChange) => { answer = value => { fills[i] = value; onChange(); };
        return {...el('span', {}, []), getAnswerState: () => [fills[i] || ''], querySelector: () => ({focus() {}})}; };
      const mailbox = address => ({address, name: 'Fern'});
      const document = {body: {appendChild() {}}, createTextNode: text => ({nodeType: 3, nodeValue: text})};
      (async () => {
        openWriter({body: 'Feedback: 【需要你：意见 — date not agreed】', to: 'fern@example.test'}, null, async body => { sent.push(body); return ''; });
        const send = nodes.find(node => node.tag === 'button' && node.text === 'Send');
        const dialog = nodes.find(node => node.tag === 'dialog'), chip = nodes.find(node => node.class === 'slot-chip');
        await send.onclick();
        const notice = nodes.find(node => node.class === 'mail-status writer-notice');
        const blocked = {sent: sent.length, closed: !!dialog.closed, notice: notice.textContent, chip: chip.text};
        answer('looks good');
        await send.onclick();
        console.log(JSON.stringify({blocked, sent, closed: !!dialog.closed, label: send.textContent, chip: chip.textContent}));
      })();
    ''')
    assert result['blocked'] == {'sent': 0, 'closed': False, 'notice': "Answer in Reply assistance first: 意见", 'chip': '意见'}
    assert result['sent'] == ['Feedback: looks good'] and result['chip'] == 'looks good'
    assert result['closed'] and result['label'] == 'Reply sent'


def test_today_reader_preserves_python_ranks_for_similar_requests_in_distinct_mail_threads(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from connectonion.rem import drafts, service
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import retain_message
    from connectonion.rem.reader import snapshot
    from connectonion.rem.store import refresh
    prepare(tmp_path)
    moment = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(service, 'now', lambda: moment)
    monkeypatch.setattr(service, 'mail_available', lambda kind: False)
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'record': 'people/owner.md', 'addresses': ['owner@example.test']}})
    for name, ask in [('Fern', 'the signed permit review'), ('Mara', 'the signed permit review'), ('Avery', 'a separate budget decision')]:
        Notebook(tmp_path).write(f'people/{name.lower()}.md', f'# {name}\n\n## Open threads\n'
                                f'- You owe {name} {ask}; due 2026-11-08. [1]\n\n## Sources\n- [1] gmail:{name.lower()}\n')
        retain_message(tmp_path, 'gmail', {'id': name.lower(), 'from': name.lower() + '@example.test',
                       'to': ['owner@example.test'], 'subject': 'Review', 'thread': name.lower(),
                       'date': '2026-11-07T01:00:00+00:00'}, 'Please review.', fetched_at=moment.isoformat())
    refresh(tmp_path)
    data = snapshot(tmp_path, local=True)
    names = ['writtenDatePattern', 'writtenDates', 'threads', 'listItems', 'isCalm', 'direction', 'owing',
             'rawSection', 'threadEntries', 'obligationWords', 'obligationEvidence', 'sameObligation', 'threadGroups', 'queueEntries', 'todayEntries', 'doneKey', 'shortHash']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in names)
    result = _run_reader_js(functions + '\nconst REM = ' + json.dumps(data) + ';\n' + r'''
      const DAY_MS = 86400000, COMMENT = /<!--[\s\S]*?-->/g;
      let OWING = null;
      const calendarDay = value => value.slice(0, 10), daysSince = () => 0;
      const byPath = path => REM.records.find(row => row.path === path), listedRecords = () => REM.records;
      const plainLine = text => text, threadWords = text => text, isDone = () => false;
      console.log(JSON.stringify(todayEntries(threadEntries()).map(entry => doneKey(entry))));
    ''')
    assert result == [row['key'] for row in data['today_queue'] if row['section'] == 'today']
    assert {item['record'] for row in drafts.queue(tmp_path)[:2] for item in row['obligations']} == {key.split('\n')[0] for key in result[:2]}


def test_unresolved_mail_alias_opens_recorded_source_instead_of_a_guessed_provider_url():
    function = re.search(r'function primaryAction\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const REM = {today_queue: [{key: 'fern', reply: {state: 'unarchived', provider: 'outlook', source: 'outlook:123456789abc'}}]};
      const doneKey = () => 'fern', threadKind = () => ({kind: 'outlook', mail: true}), href = () => '#r=fern';
      const el = (tag, attrs) => ({tag, ...attrs});
      console.log(JSON.stringify(primaryAction({r: {}, t: {text: 'You owe Fern a review. [3]'}})));
    ''')
    assert result['text'] == 'Open the recorded source'
    assert result['href'] == '#r=fern&h=src-3'


APPROVAL_DOM = read_part('scripts/dismiss_control.js') + r'''
let todaySent = null;  // the reply Today just sent; approvalUndoBar leaves its undo to Today's row
class ApprovalNode {
  constructor(tag, attrs = {}, children = []) {
    this.tagName = tag; Object.assign(this, attrs); this.children = []; this.listeners = {};
    this.disabled = !!attrs.disabled; this.checked = false; this._text = attrs.text || '';
    this.classList = {contains: name => (this.class || '').split(' ').includes(name)};
    this.append(...children);
  }
  append(...nodes) { for (const n of nodes.filter(n => n != null)) this.appendChild(n); }
  appendChild(n) { this.children.push(n); if (typeof n === 'object') n.parent = this; return n; }
  get textContent() { return this._text + this.children.map(n => typeof n === 'string' ? n : n.textContent).join(''); }
  set textContent(value) { this._text = value; this.children = []; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(n => n !== this); }
  removeAttribute(key) { delete this[key]; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  showModal() { this.open = true; }
  close() { this.open = false; this.listeners.close?.(); }
  querySelectorAll(selector) {
    const names = selector.split(',').map(s => s.trim());
    const matches = n => names.some(s => s.startsWith('.') ? n.classList.contains(s.slice(1)) : s.startsWith('#') ? n.id === s.slice(1) : n.tagName === s);
    return this.children.filter(n => typeof n === 'object').flatMap(n => [...(matches(n) ? [n] : []), ...n.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0]; }
}
const el = (tag, attrs, children) => new ApprovalNode(tag, attrs, children);
const icon = name => el('span', {'aria-hidden': 'true'});
const document = {body: el('body'), documentElement: {classList: {contains: () => true}},
  getElementById(id) {return this.body.querySelector('#' + id);}};
const remCommand = command => 'co rem ' + command, render = () => {}, threadStates = {}, notebookThreads = {};
const privateFallback = node => node;
let approvalTimer; const setInterval = () => 1, clearInterval = () => {};
const REM = {live: true, drafts: [], approval_pending: [], approval_outcomes: [
  {id: 'reply:fern', kind: 'reply', to: 'fern@example.test', subject: 'Review', body: 'Friday works.', private: true},
  {id: 'reply:elara', kind: 'reply', to: 'elara@example.test', body: '【需要你：日期 — 未约定】', blocked: true},
  {id: 'handled:fern', kind: 'handled', title: 'Fern Vale', text: 'Invite sent.'},
  {id: 'task:fern', kind: 'task', title: 'Fern Vale', text: 'Review pilot.'}]};
const calls = [];
let failUndo = true;
const approvalRequest = async payload => {
  calls.push(payload);
  return {results: payload.ids.map(id => ({id, release_at: new Date(Date.now() + 600000).toISOString(),
    status: payload.action === 'undo' ? (failUndo ? 'error' : 'cancelled') : id.startsWith('handled') ? 'done' : id.startsWith('task') ? 'queued' : 'held',
    ...(payload.action === 'undo' && failUndo ? {error: 'Cancellation failed'} : {})}))};
};
'''


def approval_functions(*names):
    return '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in names)


def test_approval_sheet_blocks_slots_and_freezes_successful_edits():
    result = _run_reader_js(APPROVAL_DOM + approval_functions('approvalStatus', 'readyCount', 'editableMail', 'openApprovalSheet', 'approvalUndoBar') + r'''
(async () => {
  openApprovalSheet(REM.approval_outcomes);
  const sheet = document.getElementById('approval-sheet'), checks = sheet.querySelectorAll('input');
  const initially = checks.map(c => [c.checked, c.disabled]);
  const edits = sheet.querySelectorAll('textarea'), saves = sheet.querySelectorAll('button').filter(b => b.textContent === 'Save reply');
  edits[1].value = 'Tuesday works.'; edits[1].oninput(); saves[1].onclick();
  await document.getElementById('approval-confirm').onclick();
  console.log(JSON.stringify({initially, calls, frozen: [...edits, ...saves].every(node => node.disabled),
    privateRows: sheet.querySelectorAll('.private').length, results: sheet.querySelectorAll('.approval-result').map(n => n.textContent)}));
})();
''')
    assert result['initially'] == [[True, False], [False, True], [True, False], [True, False]]
    assert result['calls'][0]['bodies'] == {'reply:elara': 'Tuesday works.'}
    assert result['frozen'] is True
    assert result['privateRows'] == 1
    assert result['results'] == ['Held for 10 minutes', 'Held for 10 minutes', 'Marked done', 'Task queued']


def test_approval_undo_failure_can_be_retried_before_expiry():
    result = _run_reader_js(APPROVAL_DOM + approval_functions('approvalStatus', 'approvalUndoBar') + r'''
(async () => {
  REM.approval_pending = [{...REM.approval_outcomes[0], status: 'held', release_at: new Date(Date.now() + 600000).toISOString()}];
  approvalUndoBar();
  const bar = document.getElementById('approval-undo'), undo = bar.querySelector('button');
  await undo.onclick(); const retryable = !undo.disabled;
  failUndo = false; await undo.onclick();
  console.log(JSON.stringify({retryable, calls, final: bar.textContent, pending: REM.approval_pending}));
})();
''')
    assert result['retryable'] is True
    assert len(result['calls']) == 2
    assert result['final'].startswith('Cancelled') and result['pending'] == []


def test_static_approval_cta_and_durable_failure_copy():
    result = _run_reader_js(APPROVAL_DOM + approval_functions('approvalHeader', 'readyCount', 'approvalProblems') + r'''
      REM.live = false;
      REM.approval_pending = [{id:'reply:fern', to:'fern@example.test', status:'error', error:'Timed out'}];
      const header = approvalHeader();
      console.log(JSON.stringify({disabled: header.querySelector('button').disabled, instruction: header.querySelector('code'),
        failures: header.querySelector('.approval-problems').textContent}));
    ''')
    assert result['disabled'] is True and result.get('instruction') is None  # D-60: no command to copy
    assert 'Delivery not confirmed' in result['failures'] and 'Timed out' in result['failures']


def test_approval_header_reads_restored_outcomes_when_reopened():
    result = _run_reader_js(APPROVAL_DOM + approval_functions('approvalHeader', 'readyCount', 'approvalProblems') + r'''
      let opened;
      const openApprovalSheet = items => {opened = items.map(item => item.id);};
      const restored = REM.approval_outcomes[0];
      const header = approvalHeader();
      REM.approval_outcomes = [restored]; header.querySelector('button').onclick();
      console.log(JSON.stringify(opened));
    ''')
    assert result == ['reply:fern']


def test_static_snapshot_never_offers_live_undo():
    result = _run_reader_js(APPROVAL_DOM + approval_functions('approvalStatus', 'approvalUndoBar') + r'''
      REM.live = false;
      REM.approval_pending = [{id:'reply:fern', status:'held', release_at:new Date(Date.now() + 600000).toISOString()}];
      approvalUndoBar();
      console.log(JSON.stringify({bar:!!document.getElementById('approval-undo'), calls}));
    ''')
    assert result == {'bar': False, 'calls': []}


def test_approval_request_freezes_all_controls_until_response():
    dom = APPROVAL_DOM.replace('const approvalRequest = async payload =>', 'let approvalRequest = async payload =>')
    result = _run_reader_js(dom + approval_functions('approvalStatus', 'readyCount', 'editableMail', 'openApprovalSheet', 'approvalUndoBar') + r'''
(async () => {
  let settle;
  approvalRequest = payload => new Promise(resolve => {settle = resolve;});
  openApprovalSheet(REM.approval_outcomes);
  const sheet = document.getElementById('approval-sheet');
  const pending = document.getElementById('approval-confirm').onclick();
  const controls = sheet.querySelectorAll('.approval-row').flatMap(row => row.querySelectorAll('input, textarea, button'));
  const frozen = [...controls, document.getElementById('approval-confirm'), sheet.querySelectorAll('button').find(b => b['aria-label'] === 'Close')].every(n => n.disabled);
  settle({results: []}); await pending;
  console.log(JSON.stringify({frozen, restored: !sheet.querySelector('input').disabled}));
})();
''')
    assert result == {'frozen': True, 'restored': True}






def test_session_mentions_skip_regex_scans_for_absent_names(monkeypatch):
    """Large sessions with no candidate name should require no name regex search."""
    from connectonion.rem import sessions
    person = {'path': 'people/fern.md', 'title': 'Fern Vale', 'text': '# Fern Vale'}
    session = {'path': 'sessions/demo.md', 'text': '# Demo\n\n## What you typed\n' + 'cedar implementation details ' * 2000}
    original = sessions.re.search
    compile_original = sessions.re.compile
    scans = []
    class Pattern:
        def __init__(self, compiled):
            self.compiled = compiled
        def search(self, text):
            scans.append(text)
            return self.compiled.search(text)
    def compile_pattern(pattern, *args, **kwargs):
        compiled = compile_original(pattern, *args, **kwargs)
        return Pattern(compiled) if "Fern" in str(pattern) else compiled
    def search(pattern, text, *args, **kwargs):
        if 'Fern' in str(pattern):
            scans.append(pattern)
        return original(pattern, text, *args, **kwargs)
    monkeypatch.setattr(sessions.re, 'search', search)
    monkeypatch.setattr(sessions.re, 'compile', compile_pattern)
    assert sessions.mentions([person], [session]) == {}
    assert scans == []


def test_observed_versions_uses_supplied_records_and_one_metadata_read(tmp_path):
    import hashlib
    import sqlite3
    from connectonion.rem.threads import observed_versions
    state = tmp_path / '.state'
    state.mkdir()
    db = sqlite3.connect(state / 'rem.db')
    db.execute('create table messages (id text, time text, thread text, source text, body_path text)')
    db.executemany('insert into messages values (?,?,?,?,?)', [
        ('gmail:first', '2026-11-01', 't', 'gmail', None),
        ('gmail:last', '2026-11-07', 't', 'gmail', None),
        ('gmail:empty', '', 'u', 'gmail', None),
        ('gmail:null', None, 'u', 'gmail', None)])
    db.commit()
    db.close()
    digest = hashlib.sha256(b'first').hexdigest()[:12]
    rows = [{'path': 'people/fern.md', 'text': f'# Fern\n\n## Sources\n- [1] gmail:{digest}\n- [2] gmail:empty\n'}]
    assert observed_versions(tmp_path, rows) == {'t': 'gmail:last', 'u': 'gmail:empty'}


def test_session_mentions_prefilter_preserves_unicode_case_matching():
    from connectonion.rem.sessions import mentions
    person = {'path': 'people/ipek.md', 'title': 'İpek Vale', 'text': '# İpek Vale'}
    session = {'path': 'sessions/demo.md', 'text': '# Demo\n\n## What you typed\nAsk Ipek Vale for feedback.\n'}
    assert mentions([person], [session]) == {'people/ipek.md': ['sessions/demo.md']}


def test_a_waiting_reply_is_drafted_now_and_answered_inside_its_thread():
    """Live: no "queued for tonight" beside Draft now. Static: say it waits, never with a command (D-60)."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['draftNote', 'draftNowButton'])
    result = _run_reader_js(functions + r'''
      const REM = {live: true, status: {worker: {enabled: true}},
        today_queue: [{key: 'avery', keys: ['avery'], reply: {state: 'queued', provider: 'outlook', thread: 'mail:outlook:pilot'}}]};
      const doneKey = () => 'avery', remCommand = args => 'co rem ' + args;
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: [].concat(children), insertAdjacentHTML() {}});
      const entry = {r: {path: 'people/avery.md'}, t: {text: 'Reply to Avery.'}};
      const liveNote = draftNote(null, entry);
      REM.live = false;
      console.log(JSON.stringify({liveNote, staticNote: draftNote(null, entry)}));
    ''')
    assert result['liveNote'] is None
    assert result['staticNote']['class'] == 'quiet-line draft-reason' and 'co rem' not in json.dumps(result['staticNote'])


def test_today_card_never_answers_an_existing_thread_with_a_new_mail():
    """A mail-app compose has no In-Reply-To; only a person with no mail thread at all gets one,
    even when the thread's subject was never recorded."""
    function = re.search(r'function cardStep\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const REM = {live: false}, threadDraft = () => null, approvalTask = () => null, looksDone = () => false;
      let reply = {state: 'queued', provider: 'outlook', thread: 'mail:outlook:pilot'}, kind = {mail: true};
      const queuedReply = () => reply, threadKind = () => kind;
      const threadContact = () => ({address: 'avery@example.com', subject: '', name: 'Avery'});
      const unrecordedSubject = cardStep({});
      reply = null; kind = null;
      console.log(JSON.stringify({unrecordedSubject, noThread: cardStep({})}));
    ''')
    assert result == {'unrecordedSubject': 'live', 'noThread': 'write'}

HAND = ['todayRow', 'obligationKey', 'rowTask', 'keepTask', 'handed', 'hostPost', 'liveHere', 'handOff', 'oneAction',
        'botName', 'handChoices', 'handButtons', 'handOver', 'handRefusal', 'handFailedNote', 'putOffNote', 'putOffOver', 'clockNow', 'todayStrip', 'moreButton', 'handState', 'taskStep', 'terminalButtons', 'followTask', 'seeResult', 'taskPrimary', 'summaryHere', 'taskStatus', 'taskStatusNode', 'startTaskClock', 'taskElapsed', 'taskFailure', 'confirmHandoff', 'refreshHandoff', 'dotted', 'talkMenu', 'snapshotWhy', 'stripDone']


def _hand_js(body):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in HAND)
    return _run_reader_js('const AGENT_NAMES = { codex: "Codex", claude: "Claude" }, ACTIVE_TASK = ["queued", "starting", "running"], OPEN_TALKS = new Map(), HAND_FAILED = new Map(), PENDING_HANDOFFS = new Map();\n'
                          # A request that never reached the Host shows the lost-Host bar (#3139); the bar is tested in the browser.
                          + 'const HOST_LOST_WORDS = "This page lost touch with REM (it was just restarted).", hostLost = () => {}, hostFound = () => {};\n'
                          + functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        append(...items) { this.children.push(...items); }, replaceChildren(...items) { this.children = items; }});
      const doneKey = entry => entry.key, location = {protocol: 'http:'}, setTimeout = () => {};
      const texts = node => node.children[0].children.filter(child => child.class !== 'sep').map(child => child.text).filter(Boolean);
      const line = node => node.children[0].children.map(child => child.class?.startsWith('talk-menu') ? 'menu' : child.text).filter(Boolean);
      const row = (key, task) => ({key, keys: [key], task});
''' + body)


def test_a_handed_row_says_where_the_work_is_with_stop_take_back_and_see_result():
    result = _hand_js(r'''
      const REM = {live: true, today_queue: [row('run', {id: 'a', by: 'rem', agent: 'codex', result: 'running'}),
        row('done', {id: 'b', agent: 'claude', result: 'completed'}),
        row('fail', {id: 'c', agent: 'codex', result: 'failed', reason: 'codex CLI not found'}),
        row('open', null)]};
      const shown = Object.fromEntries(['run', 'done', 'fail', 'open'].map(key => [key, texts(handOff({key}))]));
      REM.live = false;
      shown.snapshot = texts(handOff({key: 'run'}));
      REM.live = true;
      shown.line = line(handOff({key: 'open'}));
      shown.runLine = line(handOff({key: 'run'}));
      console.log(JSON.stringify(shown));
    ''')
    assert result['run'] == ['Codex is working · 0:00', 'REM started this', 'Stop', 'Take back from Codex']
    # The strip's own closes (stripDone, stubbed here) carry Mark done after a run with no reply to draft (#3147).
    assert result['done'] == ['Claude finished', 'See result', 'Take back from Claude']
    assert result['fail'] == ['Codex 这次未能完成，可以重试', 'Retry', 'Take back from Codex']
    assert result['open'] == ['Hand to Codex', 'Hand to Claude']
    assert result['snapshot'] == ['Codex is working · 0:00', 'REM started this']
    # One line, a dot between each action. The conversation is in the item's second level (Show more, #3072), which
    # only a row of the notebook has: these stand-in rows carry no page, so they end at the hand-offs.
    assert result['line'] == ['Hand to Codex', '·', 'Hand to Claude']
    assert result['runLine'] == ['Codex is working · 0:00', '·', 'REM started this', '·', 'Stop', '·', 'Take back from Codex']


def test_take_back_puts_the_hand_buttons_back_on_the_row_in_place():
    result = _hand_js(r'''
      const REM = {live: true, today_queue: [row('done', {id: 'b', agent: 'codex', result: 'completed'})]};
      globalThis.fetch = async (url, options) => ({ok: true, status: 200, json: async () => ({status: 'cancelled'})});
      const node = handOff({key: 'done'});
      node.children[0].children.find(child => child.text?.startsWith('Take back from')).onclick().then(() =>
        console.log(JSON.stringify({after: texts(node), task: REM.today_queue[0].task})));
    ''')
    assert result == {'after': ['Hand to Codex', 'Hand to Claude'], 'task': None}


def test_a_queued_task_card_says_why_it_waits():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in ['taskResult', 'todayRow', 'rowTask', 'handed'])
    result = _run_reader_js(functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        appendChild(child) { this.children.push(child); }, append(...items) { this.children.push(...items); }});
      const location = {protocol: 'http:'}, doneKey = entry => entry.key, copyToClipboard = () => {};
      const PENDING_HANDOFFS = new Map(), obligationKey = entry => entry.key;
      const task = (wait, reason) => ({id: 'a', result: 'waiting', wait, reason});
      const REM = {live: true, today_queue: [
        {key: 'later', outcome: {kind: 'task', task: task('later', 'Another task is running; this one starts on a later tick tonight.')}},
        {key: 'budget', outcome: {kind: 'task', task: task('budget', '3 tasks already started tonight (limits.tasks_per_night).')}}]};
      console.log(JSON.stringify({later: taskResult({key: 'later'}), budget: taskResult({key: 'budget'})}));
    ''')
    for name, label in (('later', 'Queued: later tonight'), ('budget', 'Queued: budget used up')):
        card = result[name]
        assert card['children'][0]['text'] == label
        assert card['children'][1]['text'].startswith(('Another task', '3 tasks'))
        assert not any(child.get('class') == 'task-controls' for child in card['children'])


def test_no_task_card_says_this_version_does_not_run_it():
    # D-100: tasks run. The rc62 "held" state, its copy and its Copy-the-prompt button are gone.
    page = TEMPLATE.read_text()
    assert 'this version does not run it' not in page and '本版本暂不自动去做' not in page
    assert 'task.result === "held"' not in page


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_the_empty_topic_list_says_rem_files_knowledge_on_its_night_run(language):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S)[0]
                          for name in ['topicList', 'knowledgeHead', 'graphT', 'nightNotice'])
    zh = re.search(r'const GRAPH_UI_ZH = \{.*?\n\};', page, re.S)[0]
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(zh + '\n' + functions + '\nUI.zh = ' + ui + ';\nuiLanguage = ' + json.dumps(language) + ';\n' + r'''
      const el = (tag, attrs, children) => ({tag, ...attrs, children: (children || []).filter(c => c != null)});
      const label = () => t('Knowledge');
      const REM = {status: {}};
      const topicRecords = () => [], remCommand = args => 'co rem ' + args, copyToClipboard = () => {};
      let view = null;
      const main = {set textContent(_) {}, appendChild: node => { view = node; }};
      const document = {getElementById: () => main};
      topicList();
      console.log(JSON.stringify(view));
    ''')
    text = json.dumps(result, ensure_ascii=False)
    # Owner, 2026-11-09: the category is Knowledge (知识), not a new "Tag pages" category.
    assert result['children'][0]['children'][0]['text'] == ('知识' if language == 'zh' else 'Knowledge')
    assert ('还没有知识条目' if language == 'zh' else 'No knowledge yet') not in text
    assert ('REM 会在夜里那一轮从已有记录里整理知识。' if language == 'zh' else 'REM files knowledge from your records on its night run.') in text
    # 标签页 / Tag pages is the knowledge view's own tab now (#3140): no empty-topic lines.
    assert 'No topics' not in text and 'Topics are' not in text
    # D-60 (#2910): the night run files knowledge (daily.py backfill_topics); no command, no copy button.
    assert 'co rem' not in text and '"code"' not in text and '"复制"' not in text and '"Copy"' not in text


def _reader_function(name):
    return re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S)[0]


@pytest.mark.parametrize('language, expected', [('en', 'Knowledge'), ('zh', '知识')])
def test_the_knowledge_category_is_called_knowledge_not_topics(language, expected):
    """Owner, 2026-11-09: "你怎么又新增加了一个 category 呢？" The category keeps its name."""
    page = TEMPLATE.read_text()
    labels = re.search(r'const CATEGORY_LABEL = \{.*?\n\};', page, re.S)[0]
    graph = re.search(r'const GRAPH_UI_ZH = \{.*?\n\};', page, re.S)[0]
    names = re.search(r'const GRAPH_NAME = \{.*?\};', page)[0]
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    script = '\n'.join([labels, graph, names, _reader_function('label'), _reader_function('graphT'),
                        'UI.zh = ' + ui + ';', 'uiLanguage = ' + json.dumps(language) + ';',
                        "console.log(JSON.stringify({rail: label('knowledge'), legend: graphT(GRAPH_NAME.knowledge)}));"])
    assert _run_reader_js(script) == {'rail': expected, 'legend': expected}


def test_the_graph_and_the_old_all_records_address_land_on_knowledge():
    # #2996: one Knowledge place holds the graph; #c=all was All records' address and stays a working bookmark.
    result = _run_reader_js(_reader_function('route') + '\n' + _reader_function('railActive') + r'''
      const ACTIVITY = new Set(['notes', 'logs']), location = {hash: '#view=graph&focus=knowledge%2Fheat.md'};
      const graph = railActive();
      location.hash = '#c=all';
      const all = railActive();
      location.hash = '#view=activity';
      console.log(JSON.stringify({graph, all, activity: railActive()}));
    ''')
    assert result == {'graph': 'knowledge', 'all': 'knowledge', 'activity': 'activity'}


# The drawings the owner could not read (#2953): a rounded square, a triangle, three linked dots, two sliders.
RETIRED_RAIL_DRAWINGS = ['M8.5 4h7A4.5 4.5 0 0 1 20 8.5v7', 'M12 4.5 20.5 19h-17z', 'M8.2 7.2l7.5 0.6', '<circle cx="9" cy="8" r="2.2"/>']
# Three places under the logo (#3669, owner 2026-12-07 and 2026-12-11): the logo is Home, then To-do, Bots, Memory,
# then Settings. #3152: the calendar is part of Today (Home), so it has no place of its own; Keys moved into Settings.
RAIL_LINKS = ['#view=open', '#view=bots', '#view=memory']
RAIL_PICTURES = ['list-todo', 'chat', 'recall', 'settings']
RAIL = {
    'en': {'names': ['To Do', 'Bot', 'Memory', 'Settings'], 'words': ['To Do', 'Bot', 'Memory', 'Settings'],
           'you': 'You · Ada Example', 'tabs': ['To Do', 'Bot', 'Memory']},
    'zh': {'names': ['待办', 'Bot', '记忆', '设置'], 'words': ['待办', 'Bot', '记忆', '设置'],
           'you': '你 · Ada Example', 'tabs': ['待办', 'Bot', '记忆']},
}


def _rail(language, room=2000, active='skills', filled=True):
    """The rail, its foot and the phone tab bar as the reader's own functions build them, over a stand-in DOM.

    The stand-in has no layout, so it measures as the page does: a shown cell is 52 tall with a gap of 4, and
    `room` is the height the rail has between the mark and its foot."""
    page = TEMPLATE.read_text()
    english = re.search(r'\n  en: (\{.*?\}),', page)[1]
    chinese = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    labels = re.search(r'const CATEGORY_LABEL = \{.*?\n\};', page, re.S)[0]
    drawn = page[page.index('const ICONS = {'):page.index('function openSettings() {')]
    return _run_reader_js('\n'.join([
        'Object.assign(UI, {en: ' + english + ', zh: ' + chinese + '}); uiLanguage = ' + json.dumps(language) + ';',
        read_part('scripts/dismiss_control.js'), labels, re.search(r'function label\(.*', page)[0], re.search(r'function memoryCategories\(.*', page)[0],
        _reader_function("todoMarkClosed"),
        _reader_function("connectionTasks"),
        # renderRail names the header's language button too: the page's own function, not a stand-in.
        re.search(r'function renderLangToggle\(.*?\n\}', page, re.S)[0],
        f'const STAND_ROOM = {room}, STAND_ACTIVE = {json.dumps(active)}, STAND_FILLED = {json.dumps(filled)};', r"""
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: (children || []).filter(Boolean)});
      const node = () => ({children: [], replaceChildren(...kids) { this.children = kids.filter(Boolean); },
        querySelector: () => null, querySelectorAll: () => [], setAttribute() {}, removeAttribute() {}, classList: {add() {}}});
      const shown = n => (n.class || '').split(' ').includes('nav') && (n.hidden === undefined || n.hidden === false);
      const nodes = {nav: {...node(), parentNode: {clientHeight: STAND_ROOM}, get offsetHeight() { return this.children.filter(shown).length * 56 - 4; }},
        'rail-end': {...node(), offsetHeight: 0}, tabbar: node(), 'phone-search':node(), 'brand-sub': node(), q: node(),
        'lang-toggle': {...node(), setAttribute(name, value) { this[name] = value; }, getAttribute(name) { return this[name]; }}}, toggle = node();
      nodes.nav.querySelector = selector => selector === '[aria-current="page"]'
        ? nodes.nav.children.find(child => child['aria-current'] === 'page') || null : null;
      nodes.tabbar.querySelector = () => toggle;
      const document = {getElementById: id => nodes[id], querySelector: () => node(), body: {classList: {add() {}}}};
      const ACTIVITY = new Set(['notes', 'logs']), detailReady = true, matchMedia = () => ({matches: false});
      const REM = {owner: 'people/ada.md', categories: ['people', 'orgs', 'projects', 'skills', 'agenda', 'knowledge', 'notes',
        'decisions', 'principles', 'sessions', 'opportunities', 'works']};
      const byPath = () => ({path: 'people/ada.md', title: 'Ada Example'}), href = r => '#r=' + r.path, route = () => ({});
      const face = name => ({tag: 'span', class: 'face', text: name}), threadCounts = () => ({mine: 2}), threadEntries = () => [{}];
      const inCategory = () => STAND_FILLED ? [{}] : [], openSettings = () => {}, renderSettings = () => {};
      const renderPrivacyControl = () => {}, renderDisplayMenu = () => {};
    """, drawn, r"""
      renderRail(STAND_ACTIVE);
      const child = (entry, cls) => entry.children.find(c => (c.class || '').split(' ').includes(cls));
      const picture = entry => Object.keys(ICONS).find(name => entry.children.some(c => c.html && c.html.includes('>' + ICONS[name] + '<'))) || null;
      const cell = entry => ({name: entry['aria-label'], word: child(entry, 'w')?.text ?? null, wordHidden: child(entry, 'w')?.['aria-hidden'] ?? null,
        tip: !!child(entry, 'tip'), title: entry.title ?? null, current: entry['aria-current'] ?? null, group: entry.class.includes('group'), label: child(entry, 'you-name')?.text ?? null, picture: picture(entry), href: entry.href ?? null, active: entry.class.includes('active'),
        badge: child(entry, 'n')?.text ?? null});
      const cells = [...nodes.nav.children, ...nodes['rail-end'].children].filter(shown);
      const menu = nodes.nav.children.find(n => n.id === 'rail-more');
      const tabs = nodes.tabbar.children;
      console.log(JSON.stringify({cells: cells.map(cell), menu: menu.children.map(a => a.href),
        menuCurrent: menu.children.filter(a => a['aria-current'] === 'page').map(a => a.href),
        tabs: tabs.map(tab => [picture(tab), tab.children.find(c => c.tag === 'span' && c.text && !c.class)?.text]),
        drawings: JSON.stringify([cells, tabs])}));
    """]))


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_every_rail_entry_is_a_picture_with_its_word_under_it(language):
    """Owner, #2953: the rail's shapes could not be told apart. Each entry now says its word without a hover."""
    rail, expected = _rail(language), RAIL[language]
    cells, you = rail['cells'][:-1], rail['cells'][-1]
    # The accessible name is the full name, starting with the word you see (#2961, WCAG 2.5.3 label in name).
    assert [cell['name'] for cell in cells] == [name if name.startswith(word) else word + ' · ' + name
                                                for name, word in zip(expected['names'], expected['words'])]
    assert all(cell['name'].startswith(cell['word']) for cell in cells)
    assert [cell['word'] for cell in cells] == expected['words']  # and the word is in the markup, always visible
    assert all(cell['wordHidden'] == 'true' for cell in cells)  # read once: aria-label names the entry, not the word too
    assert not any(cell['tip'] for cell in rail['cells'])  # no name lives only in a hover tip
    # A word shorter than the name keeps the name one hover away; a word that is the name needs no second copy.
    assert [cell['title'] for cell in cells] == [name if name != word else None for name, word in zip(expected['names'], expected['words'])]
    assert you['name'] == you['label'] == expected['you'] and you['word'] is None  # your face is the picture; it has no word
    assert you['title'] is None  # its name shows beside it on hover and keyboard focus (#2961), not in a title
    assert [cell['picture'] for cell in cells] == RAIL_PICTURES
    assert not [drawing for drawing in RETIRED_RAIL_DRAWINGS if drawing in rail['drawings']]
    assert [cell['badge'] for cell in cells] == ['2', None, None, None]  # what waits on you is counted on To-do


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_the_rail_shows_every_place_in_the_order_he_uses_them_and_has_no_more(language):
    """#3669 (owner, 2026-12-07: "我们只需要有三个部分就够了"): Home, Bots and Memory, no More and no hairlines; a
    page inside Memory (here Skills) lights Memory."""
    rail = _rail(language)
    places = rail['cells'][:-2]  # then Settings and you
    assert [cell['href'] for cell in places] == RAIL_LINKS
    assert rail['menu'] == []  # nothing folded, so More is not drawn
    assert [cell['href'] for cell in places if cell['group']] == []
    # The active place is marked and named.
    assert [(cell['href'], cell['current']) for cell in places if cell['active'] or cell['current']] == [('#view=memory', 'page')]


@pytest.mark.parametrize('room', [56 * 12, 56 * 9, 56 * 2, 40])
def test_no_place_is_hidden_on_a_desktop_however_low_the_window(room):
    """#3604 (owner, 2026-12-01): on a computer every category is in the rail; a low window scrolls it. Nothing is
    folded under More at any height, and More itself is not drawn."""
    rail = _rail('en', room=room)
    column = rail['cells'][:-2]
    assert [cell['href'] for cell in column] == RAIL_LINKS and rail['menu'] == []
    assert not [cell for cell in column if cell['word'] == 'More']
    assert [cell['href'] for cell in column if cell['current']] == ['#view=memory']


def test_bots_and_memory_always_show_and_home_once_something_waited():
    """#3707 (owner, 2026-12-10): Bots holds our Bots and is always one of the three places; its empty state says
    how they come. Memory always shows. Home once anything has waited on you (docs/cli/rem.md)."""
    empty = [cell['href'] for cell in _rail('en', filled=False)['cells'][:-2]]
    assert empty == ['#view=open', '#view=bots', '#view=memory']


@pytest.mark.parametrize('shared, waiting, expected', [
    (False, 0, 'open'), (False, 2, 'open'), (True, 2, 'open'),
    # A shared notebook with nothing waiting has no To Do place: a bare address and the logo open Memory,
    # not a page its navigation does not list (#3784 sent every bare address to To Do).
    (True, 0, 'memory'),
])
def test_a_bare_address_opens_a_place_the_rail_shows(shared, waiting, expected):
    script = '\n'.join([_reader_function('route'), _reader_function('homeView'), _reader_function('railHas'), f'''
      const REM = {{shared: {json.dumps(shared)}}}, threadEntries = () => new Array({waiting}).fill({{}});
      const location = {{hash: ''}}, seen = [route().view];
      location.hash = '#'; seen.push(route().view);
      location.hash = '#view=open'; seen.push(route().view);
      console.log(JSON.stringify({{seen, home: homeView(), shown: railHas('open')}}));
    '''])
    result = _run_reader_js(script)
    assert result['seen'] == [expected, expected, 'open']  # an explicit To Do address still opens To Do
    assert result['home'] == expected
    assert result['shown'] == (expected == 'open')


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_the_calendar_has_no_rail_place_it_is_part_of_today(language):
    """#3152 (owner, 2026-11-19): the calendar is a component of Today, not its own category; since #3669 Today and
    Waiting are both Home; since 2026-12-11 Waiting is the To-do place."""
    rail = _rail(language)
    hrefs = [cell['href'] for cell in rail['cells']]
    assert '#c=agenda' not in hrefs and hrefs[:3] == RAIL_LINKS
    # The phone sheet reuses these cells and displays their full data-name in CSS.
    assert '.rail[data-open="true"] .nav::after { content: attr(data-name);' in TEMPLATE.read_text()


@pytest.mark.parametrize('language', ['en', 'zh'])
@pytest.mark.parametrize('saved', [False, True])
def test_empty_agenda_explains_never_read_or_last_read_with_no_events(language, saved):
    page = TEMPLATE.read_text()
    translations = re.search(r'const AG_ZH = \{.*?\n\};', page, re.S)[0]
    data = {'read': [{'name': 'Google Calendar', 'at': '2026-11-15T02:30:00Z'}], 'errors': [], 'events': []} if saved else None
    result = _run_reader_js(translations + _reader_function('agT') + _reader_function('agendaNote')
        + '\nuiLanguage = ' + json.dumps(language) + '; const REM = {calendar: ' + json.dumps(data) + '};'
        + r'''const el = (tag, attrs) => ({tag, ...attrs}), fmtTime = at => at.slice(0, 10);
        console.log(JSON.stringify(agendaNote()));''')
    assert result and result['class'] == 'agenda-note'
    if saved:
        assert '2026-11-15' in result['text']
        assert ('没有找到日程' if language == 'zh' else 'no events found') in result['text']
    else:
        assert ('还没有读过日历' if language == 'zh' else 'No calendar read yet') in result['text']


def test_agenda_counts_the_calendars_it_read_and_left_out_in_a_sentence():
    """#3087: only the owner's own calendars are read; the page says how many, and how many were left out and why."""
    page = TEMPLATE.read_text()
    translations = re.search(r'const AG_ZH = \{.*?\n\};', page, re.S)[0]
    event = {'id': 'e1'}
    read = [{'name': 'Google Calendar', 'at': '2026-11-15T02:30:00Z', 'calendars': 2, 'left_out': {'freeBusyReader': 1, 'unticked': 1}},
            {'name': 'Outlook', 'at': '2026-11-15T02:30:00Z', 'calendars': 0, 'left_out': {'reader': 1}},
            {'name': 'Saved before #3087', 'at': '2026-11-15T02:30:00Z'}]
    result = _run_reader_js(translations + _reader_function('agT') + _reader_function('agendaCalendars') + _reader_function('agendaRead')
        + '\nuiLanguage = "en"; const REM = {calendar: ' + json.dumps({'read': read, 'errors': [], 'events': [event]}) + '};'
        + r'''const el = (tag, attrs, children = []) => ({tag, ...attrs, text: children.filter(child => typeof child === "string").join("")});
        const agendaWeather = () => "";  // no forecast saved: the line is the calendars' alone
        console.log(JSON.stringify(agendaRead()));''')
    assert result['text'] == ('Google Calendar: 2 own calendars read; 2 left out (1 shared as free/busy, 1 not ticked in Google Calendar). '
                              'Outlook: 0 own calendars read; 1 left out (1 shared read-only).')


def _todo_section(todos, shared=False):
    helpers = ''.join(_reader_function(name) for name in
                      ('todoDue', 'todoNotes', 'todoCircle', 'todoDeleteButton', 'bindTodoSwipe', 'dressTodoRow',
                       'todoMarkClosed', 'todoRow', 'todoSection'))
    return _run_reader_js(helpers
        + '\nconst REM = ' + json.dumps({'todos': todos, 'as_of': '2026-11-17T09:00:00Z', 'shared': shared, 'todo_marks': {}}) + ';'
        + r'''const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
        const calendarDay = at => at.slice(0, 10), calendarDate = day => day, fmtTime = at => at.slice(0, 10);
        const words = node => node == null ? [] : typeof node === 'string' ? [node] : [node.text, ...(node.children || []).flatMap(words)].filter(Boolean);
        const section = todoSection();
        console.log(JSON.stringify(section && {label: section['aria-label'], words: words(section)}));''')


def test_today_lists_to_dos_in_words_overdue_first_apart_from_events():
    """#3087: each row says it is a to-do, its list, and its due date; an overdue one says so in words."""
    tasks = [{'id': 'a', 'title': 'Order lantern glass', 'list': 'Workshop', 'due': ''},
             {'id': 'b', 'title': 'Renew the harbour permit', 'list': 'Tasks', 'due': '2026-11-20'},
             {'id': 'c', 'title': 'Post the old invoice', 'list': 'Tasks', 'due': '2026-11-12'},
             {'id': 'd', 'title': 'Call the glazier', 'list': 'Workshop', 'due': '2026-11-17'}]
    section = _todo_section({'tasks': tasks, 'read_at': '2026-11-17T02:30:00Z', 'google': 'reconnect', 'error': None})
    assert section['label'] == 'To-dos'
    assert section['words'] == [
        'To-dos',
        'To-do — overdue since 2026-11-12', 'Post the old invoice', 'List: Tasks', 'Delete',
        'To-do — due today', 'Call the glazier', 'List: Workshop', 'Delete',
        'To-do — due 2026-11-20', 'Renew the harbour permit', 'List: Tasks', 'Delete',
        'To-do — no due date', 'Order lantern glass', 'List: Workshop', 'Delete',
        'Google Tasks are not read: Google must be reconnected with access to tasks.']


def test_the_to_do_section_stays_short_and_says_what_it_could_not_read():
    tasks = [{'id': str(n), 'title': f'Task {n}', 'list': 'Tasks', 'due': f'2026-11-{n + 10}'} for n in range(11)]
    failed = {'at': '2026-11-17T02:30:00Z', 'reason': 'authorization expired', 'error': ''}
    words = _todo_section({'tasks': tasks, 'read_at': '2026-11-16T02:30:00Z', 'google': 'not_read', 'error': failed})['words']
    assert sum(word.startswith('To-do — ') for word in words) == 8 and '3 more to-dos in Microsoft To Do.' in words
    assert 'Microsoft To Do could not be read on 2026-11-17 (authorization expired). These to-dos are from 2026-11-16.' in words
    assert 'Google Tasks are not read yet.' in words
    # Read, and nothing open: said, not left blank. Never read, nothing to say, or a shared page: no section.
    assert _todo_section({'tasks': [], 'read_at': '2026-11-17T02:30:00Z', 'google': None, 'error': None})['words'] == ['To-dos', 'No open to-dos.']
    assert _todo_section({'tasks': [], 'read_at': '', 'google': None, 'error': None}) is None
    assert _todo_section(None) is None and _todo_section({'tasks': tasks, 'read_at': 'x', 'google': None, 'error': None}, shared=True) is None


def test_an_empty_to_do_section_says_one_thing_and_never_no_to_dos_over_an_unread_list():
    """#3085, designer: «No open to-dos» stood over «a task list was not read»: a false empty. The words "No open
    to-dos" are for every connected list read and none holding one; an unread list is named, with why."""
    read = {'tasks': [], 'read_at': '2026-11-17T02:30:00Z', 'error': None}
    assert _todo_section({**read, 'google': 'reconnect'})['words'] == ['To-dos',
        'Microsoft To Do has no open to-dos. Google Tasks are not read: Google must be reconnected with access to tasks.']
    assert _todo_section({**read, 'google': 'not_read'})['words'] == ['To-dos', 'Microsoft To Do has no open to-dos. Google Tasks are not read yet.']
    failed = {'at': '2026-11-17T02:30:00Z', 'reason': 'authorization expired', 'error': ''}
    assert _todo_section({'tasks': [], 'read_at': '2026-11-16T02:30:00Z', 'google': None, 'error': failed})['words'] == ['To-dos',
        'Microsoft To Do could not be read on 2026-11-17 (authorization expired). The last read, on 2026-11-16, found none open.']
    assert _todo_section({'tasks': [], 'read_at': '', 'google': None, 'error': failed})['words'] == ['To-dos',
        'Microsoft To Do could not be read on 2026-11-17 (authorization expired).']
    assert _todo_section({**read, 'google': None})['words'] == ['To-dos', 'No open to-dos.']


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_the_phone_tab_bar_uses_the_rail_pictures_and_keeps_its_words(language):
    assert _rail(language)['tabs'] == list(map(list, zip(['list-todo', 'chat', 'recall'], RAIL[language]['tabs'])))


def test_the_mark_is_the_sleeping_face():
    """Owner, #2953: the circle, square and triangle in the corner said nothing. REM's mark is two closed eyes on an ink tile."""
    brand = re.search(r'<a class="brand".*?</a>', TEMPLATE.read_text(), re.S)[0]
    assert brand.count('A4.8 4.8 0 0 0') == 2  # two eyelids
    assert '<circle' not in brand and 'M5 29 11 20l6 9z' not in brand
    assert 'aria-label="co rem, contents"' in brand  # the mark is a picture; the link keeps its name


def test_the_reader_has_a_tab_icon_that_fetches_nothing_and_follows_the_system_theme(tmp_path):
    head = render(tmp_path).split('</head>')[0]
    icons = re.findall(r'<link\b[^>]*\brel="icon"[^>]*>', head)
    assert len(icons) == 1
    drawing = unquote(re.search(r'href="data:image/svg\+xml,([^"]*)"', icons[0])[1])
    assert drawing.startswith('<svg xmlns="http://www.w3.org/2000/svg"') and drawing.endswith('</svg>')
    assert '@media (prefers-color-scheme:dark)' in drawing  # the tab strip follows the system, not the reader's theme
    assert drawing.count('A4.6 4.6 0 0 0') == 2  # the same sleeping face, drawn for 16 px



@pytest.mark.parametrize('mode', ['entries', 'graph'])
def test_knowledge_switch_uses_bookmarkable_paths_without_storage(mode):
    result = _run_reader_js(_reader_function('knowledgeHead') + r'''
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const label = () => 'Knowledge', graphT = text => text;
      console.log(JSON.stringify(knowledgeHead(''' + json.dumps(mode) + r''')));
    ''')
    title, nav = result['children']
    assert title['text'] == 'Knowledge'
    # #3085: the graph is first; the entries have an address of their own, since the rail's opens the graph.
    assert [(link['text'], link['href']) for link in nav['children']] == [
        ('Knowledge graph', '#view=graph'), ('Tag pages', '#c=knowledge&view=entries')]
    assert [link['text'] for link in nav['children'] if link.get('aria-current') == 'page'] == [
        'Tag pages' if mode == 'entries' else 'Knowledge graph']


# ---------- opening is instant: the last page from disk, rebuilt behind it (owner, 2026-11-09) ----------
# Each open used to rebuild the whole notebook, and the cache key alone listed every
# file: 17 s of stat calls and 35-73 s of rendering on a 31,136-file notebook.

def _cached_reader(tmp_path, monkeypatch):
    from connectonion.rem import reader
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path / "tmp"))
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    monkeypatch.setattr(reader, "_now", lambda: _Clock.seconds, raising=False)
    _Clock.seconds = 1_794_000_000.0
    return reader


class _Clock(datetime):
    """The render time the page shows, set by the test."""
    from datetime import datetime as real
    at = None
    seconds = 0.0     # the reader's own clock (reader._now), for its intervals

    @classmethod
    def now(cls, tz=None):
        return cls.at

    @classmethod
    def fromtimestamp(cls, *args, **kwargs):
        return cls.real.fromtimestamp(*args, **kwargs)


def test_a_second_open_of_a_large_notebook_lists_no_directory_and_is_instant(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    # Retained sources are most of a real notebook's files; the reader never shows them.
    for folder in range(200):
        directory = root / ".state" / "mail" / f"{folder:03}"
        directory.mkdir(parents=True)
        for item in range(100):
            (directory / f"{item}.json").write_text("{}")
    first = reader.open_snapshot(root, launch=False)

    def listed(*args, **kwargs):
        raise AssertionError("an unchanged notebook was listed again")
    for name in ("walk", "scandir", "listdir"):
        monkeypatch.setattr(os, name, listed)
    import glob  # 3.13+: pathlib's rglob bound os.scandir when it was imported; earlier ones call it
    if hasattr(glob, "_StringGlobber"):
        monkeypatch.setattr(glob._StringGlobber, "scandir", staticmethod(listed))
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: pytest.fail("rebuilt an unchanged notebook"),
                        raising=False)
    import time
    started = time.monotonic()
    second = reader.open_snapshot(root, launch=False)
    assert time.monotonic() - started < 1.0
    assert open(second["page"], encoding="utf-8").read() == open(first["page"], encoding="utf-8").read()
    assert "Alice Example" in open(second["page"], encoding="utf-8").read()


def test_a_changed_notebook_opens_the_last_page_at_once_and_rebuilds_it_behind(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    reader = _cached_reader(tmp_path, monkeypatch)
    monkeypatch.setattr(reader, "datetime", _Clock)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    _Clock.at = datetime(2026, 11, 9, 8, 15, tzinfo=timezone.utc)
    _Clock.seconds = _Clock.at.timestamp()
    first = open(reader.open_snapshot(root, launch=False)["page"], encoding="utf-8").read()
    assert '"as_of": "2026-11-09T08:15:00+00:00"' in first

    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    spawned = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: spawned.append(root) or True, raising=False)
    _Clock.seconds += 60
    # An explicit open is the owner acting: a minute after the last render, it still rebuilds now.
    stale = reader.open_snapshot(root, launch=False)
    assert open(stale["page"], encoding="utf-8").read() == reader._updating(first)   # the last page, at once, marked
    assert spawned == [root]                                         # and one rebuild behind it
    assert "being built" in stale["note"]

    _Clock.at = datetime(2026, 11, 9, 9, 40, tzinfo=timezone.utc)
    _Clock.seconds = _Clock.at.timestamp()
    reader.refresh(root, ["file"])                                     # explicit snapshot refresh
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: pytest.fail("a rebuild made itself stale"))
    fresh = open(reader.open_snapshot(root, launch=False)["page"], encoding="utf-8").read()
    assert "Bruno Example" in fresh and '"as_of": "2026-11-09T09:40:00+00:00"' in fresh
    # The page names the time it was rendered: «更新于 HH:MM».
    assert 't("Updated") + " " + fmtTime(REM.as_of)' in fresh and '"Updated": "更新于"' in fresh


def test_the_saved_page_is_private_and_a_planted_link_is_refused(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    page = reader.open_snapshot(root, launch=False)["page"]
    assert tmp_path / "rem" not in __import__("pathlib").Path(page).parents
    if os.name == "nt":
        return
    assert os.stat(page).st_mode & 0o777 == 0o600
    folder = os.path.dirname(page)
    assert os.stat(folder).st_mode & 0o777 == 0o700
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    os.unlink(page)
    os.symlink(victim, page)
    with pytest.raises(OSError):
        reader.open_snapshot(root, launch=False)
    assert victim.read_text() == "keep"


def test_the_rebuild_behind_an_open_runs_in_a_real_detached_process(tmp_path, monkeypatch):
    """The mocks above stand in for this: python -m connectonion.rem.reader ROOT file."""
    import tempfile
    import time
    from connectonion.rem import reader
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))  # the child finds the same cache
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    reader.open_snapshot(root, launch=False)
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    stale = reader.open_snapshot(root, launch=False)       # rendered just now: the rebuild waits
    assert "Bruno Example" not in open(stale["page"], encoding="utf-8").read()
    reader.owner_changed(root, builds=("file",))           # explicitly refresh this offline snapshot
    deadline = time.monotonic() + 90
    while reader.saved(root, "file").get("version") != reader.reader_version(root):
        assert time.monotonic() < deadline, open(reader._cached(root, "build.log")).read()
        time.sleep(0.2)
    assert "Bruno Example" in open(reader.page_path(root, "file.html"), encoding="utf-8").read()


def test_an_owner_action_made_while_a_rebuild_runs_is_rendered_by_that_rebuild(tmp_path, monkeypatch):
    """A request that finds a build running starts no second one, so the running one
    checks again for the owner's own action; other writes wait for the interval."""
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    original, passes = reader._render, []

    def build(root, which, *args):
        passes.append(which)
        rendered = original(root, which, *args)
        if len(passes) == 1:
            Notebook(root).write("people/bruno.md", "# Bruno Example\n")  # lands mid-build
        return rendered
    monkeypatch.setattr(reader, "_render", build)
    reader.refresh(root, ["file"])
    assert passes == ["file"]                                   # a night write: next interval
    Notebook(root).write("people/carla.md", "# Carla Example\n")
    passes.clear()

    def owner_build(root, which, *args):
        passes.append(which)
        rendered = original(root, which, *args)
        if len(passes) == 1:
            Notebook(root).write("people/dara.md", "# Dara Example\n")
            reader.owner_changed(root)                          # the owner, mid-build
        return rendered
    monkeypatch.setattr(reader, "_render", owner_build)
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: None)
    reader.refresh(root, ["file"])
    assert passes == ["file", "file"]
    assert reader.saved(root, "file")["version"] == reader.reader_version(root)
    assert "Dara Example" in open(reader.page_path(root, "file.html"), encoding="utf-8").read()



def test_the_note_says_a_page_is_being_built_only_when_a_build_started(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    assert "being built" not in reader.open_snapshot(root, launch=False)["note"]
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: False)   # refused: a failing build backs off
    assert "being built" not in reader.open_snapshot(root, launch=False)["note"]


def test_a_new_install_changes_the_saved_pages_key_even_with_the_same_template(tmp_path, monkeypatch):
    """The page shows the package version, and a release can change Python without touching reader.html."""
    from connectonion.rem import reader
    root = tmp_path / "rem"
    prepare(root)
    # The version on disk, which is what an install changes: a Host that was
    # running through it keeps the old one in memory (#2937).
    monkeypatch.setattr("connectonion.rem.live_host.version_on_disk", lambda: "1.9.3")
    key = reader.reader_version(root)
    monkeypatch.setattr("connectonion.rem.live_host.version_on_disk", lambda: "1.9.4")
    assert reader.reader_version(root) != key


def test_a_quiet_notebook_still_rebuilds_past_midnight_and_after_the_interval(tmp_path, monkeypatch):
    """The Today queue, dates and "Next pass" depend on the clock, not only on files."""
    from datetime import datetime, timezone
    from connectonion.rem import service
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    from datetime import timedelta
    from connectonion.rem.config import read_config
    midnight = datetime(2026, 11, 10, tzinfo=service.notebook_zone(read_config(root)))
    moment = [midnight - timedelta(minutes=2)]
    monkeypatch.setattr(service, "now", lambda: moment[0])
    reader.open_snapshot(root, launch=False)
    key = reader.reader_version(root)
    moment[0] = midnight + timedelta(minutes=1)
    assert reader.reader_version(root) != key                     # the notebook's day is in the key
    spawned = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: spawned.append(builds) or True)
    reader.cached_page(root, "file.html")
    assert spawned == []                                          # rendered three minutes ago: wait
    reader.refresh(root, ["file"])
    _Clock.seconds += reader.REBUILD_INTERVAL + 1                 # nothing changed, but it is old
    reader.cached_page(root, "file.html")
    assert spawned == [["file"]]


def test_details_and_page_are_published_together(tmp_path, monkeypatch):
    """A reload after an owner action must not get a new page over old details."""
    reader = _cached_reader(tmp_path, monkeypatch)
    # No detached build: one still holding the build lock made this test's refresh a
    # no-op, and the saved page stayed behind the new person (CI 3.11 and 3.12).
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    root = tmp_path / "rem"
    prepare(root)
    reader.cached_page(root, "live.html")
    reader.refresh(root)
    before = reader.saved(root, "live")
    original = reader.snapshot

    def snapshot(root, **options):
        if "today" not in options:  # the details are being built: nothing is published yet
            assert reader.saved(root, "live") == before
        return original(root, **options)
    monkeypatch.setattr(reader, "snapshot", snapshot)
    Notebook(root).write("people/fern-holt.md", "# Fern Holt\n")
    _Clock.seconds += 1
    reader.refresh(root)
    assert reader.saved(root, "live")["version"] == reader.reader_version(root)
    assert reader.saved(root, "full")["version"] == reader.saved(root, "live")["version"]
    assert reader.page_path(root, "file.html") is None
    assert "Fern Holt" in open(reader.page_path(root, "data.json"), encoding="utf-8").read()


def test_owner_actions_after_the_last_pass_are_not_dropped_and_a_corrupt_mark_is_now(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: False)
    original, passes = reader.snapshot, []

    def snapshot(root, **options):
        passes.append(1)
        data = original(root, **options)
        if len(passes) <= 4:                                      # the owner, during four passes
            Notebook(root).write(f"people/action-{len(passes)}.md", f"# Action {len(passes)}\n")
            reader.owner_changed(root)
        return data
    monkeypatch.setattr(reader, "snapshot", snapshot)
    Notebook(root).write("people/start.md", "# Start\n")
    reader.refresh(root, ["file"])
    assert len(passes) == 5
    assert "Action 4" in open(reader.page_path(root, "file.html"), encoding="utf-8").read()
    passes.clear()
    monkeypatch.setattr(reader, "snapshot", lambda root, **options: passes.append(1) or original(root, **options))
    reader._cached(root, "owner").write_text("not a time")
    Notebook(root).write("people/later.md", "# Later\n")
    reader.refresh(root, ["file"])                                # no error: the mark reads as now
    assert len(passes) == 1 and float(reader._cached(root, "owner").read_text()) == _Clock.seconds


def test_a_failed_rebuild_is_recorded_shown_and_backed_off(tmp_path, monkeypatch):
    import subprocess
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    reader._cached(root, "build.log").write_text("".join(f"line {n}\n" for n in range(500)))
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a))
    assert reader._spawn_refresh(root, ["full"]) is True
    assert len(reader._cached(root, "build.log").read_text().splitlines()) <= 200
    monkeypatch.setattr(reader, "snapshot", lambda root, **options: (_ for _ in ()).throw(RuntimeError("fictional failure")))
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    with pytest.raises(RuntimeError):
        reader.main([str(root), "full"])                          # the detached process
    failed = reader.failure(root)
    assert failed and failed["log"] == str(reader._cached(root, "build.log"))
    assert reader._spawn_refresh(root, ["full"]) is False and len(started) == 1   # backed off
    note = reader.open_snapshot(root, launch=False)["note"]
    assert "rebuild failed" in note and str(reader._cached(root, "build.log")) in note
    _Clock.seconds += reader.REBUILD_INTERVAL + 1
    assert reader._spawn_refresh(root, ["full"]) is True and len(started) == 2


def test_a_refused_cache_folder_renders_now_and_says_why(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    if os.name == "nt":
        pytest.skip("POSIX ownership and modes")
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    folder = __import__("pathlib").Path(os.environ["CONNECTONION_REM_CACHE"])
    folder.mkdir(mode=0o777)
    os.chmod(folder, 0o777)                                       # as if someone else made it
    result = reader.open_snapshot(root, launch=False)
    assert "Alice Example" in open(result["page"], encoding="utf-8").read()
    assert "rendered now" in result["note"] and str(folder) in result["note"]
    text, _ = reader.cached_page(root, "live.html")
    assert "Alice Example" in text


def test_the_page_reloads_only_through_one_door_that_keeps_the_owners_place():
    """After an action or a newer render: wait for the new render, keep scroll, open
    details and the view, and never reload over a draft being written."""
    page = TEMPLATE.read_text()
    reloads = [m.start() for m in re.finditer(r"location\.reload\(\)", page)]
    door = re.search(r"function reloadOnto\(.*?\n\}", page, re.S)
    assert door and len(reloads) == 1 and door.start() < reloads[0] < door.end()
    choice = re.search(r"function reloadChoice\(.*?\n\}", page, re.S).group(0)
    result = _run_reader_js(choice + r'''
      const base = {latest: {as_of: "2026-11-09T09:40:00+00:00"}, asOf: "2026-11-09T08:15:00+00:00", typing: false, unsaved: false};
      console.log(JSON.stringify({
        newer: reloadChoice(base),
        same: reloadChoice({...base, asOf: base.latest.as_of}),
        none: reloadChoice({...base, latest: null}),
        typing: reloadChoice({...base, typing: true}),
        draft: reloadChoice({...base, unsaved: true}),
        older: reloadChoice({...base, latest: {as_of: "2026-11-09T07:00:00+00:00"}}),
      }));''')
    assert result == {"newer": "reload", "same": None, "none": None, "typing": None, "draft": "offer", "older": None}
    # Open sections are known by their id, else their summary; never by position.
    key = re.search(r"function detailsKey\(.*?\}\n", page, re.S).group(0)
    keys = _run_reader_js(key + r'''
      const summary = text => ({querySelector: () => ({textContent: text})});
      console.log(JSON.stringify([detailsKey({id: "people-columns", ...summary("Columns")}),
                                  detailsKey({id: "", ...summary("Review reply")})]));''')
    assert keys == ["#people-columns", "Review reply"]
    assert '"Newer page · Reload": "有更新 · 刷新"' in page


def test_a_quiet_visible_page_is_walked_every_interval_and_rebuilt_only_when_needed(tmp_path, monkeypatch):
    """A rebuild is ~100 s of CPU on a real notebook; the walk is ~17 s of stat calls."""
    from datetime import datetime, timedelta, timezone
    from connectonion.rem import service
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    day = [datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr(service, "now", lambda: day[0])
    reader.open_snapshot(root, launch=False)
    walks, renders, original_walk, original = [], [], reader.tree_version, reader.snapshot
    monkeypatch.setattr(reader, "tree_version", lambda root: walks.append(1) or original_walk(root), raising=False)
    monkeypatch.setattr(reader, "snapshot", lambda root, **o: renders.append(1) or original(root, **o))
    # The detached build, run here: what a visible page's poll starts.
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: reader.refresh(root, builds) or True)
    start = _Clock.seconds
    at = lambda minutes: setattr(_Clock, "seconds", start + minutes * 60 + 1) or reader.cached_page(root, "file.html")
    at(10)                                       # the first walk records the tree (the first page was built without one)
    renders.clear(), walks.clear()
    start = _Clock.seconds
    for minutes in (10, 20, 50):
        at(minutes)
    assert len(walks) == 3 and renders == []     # walked, nothing differed: no rebuild
    at(60)
    assert renders == [1]                        # "Next pass" may be at most STALE_SCHEDULE_SECONDS late
    assert reader.STALE_SCHEDULE_SECONDS == 3600
    renders.clear()
    (root / "people/alice.md").write_text("# Alice Example, edited by another tool\n")
    at(65)
    assert renders == []                         # the open never walks; the interval has not passed
    at(71)
    assert renders == [1] and "edited by another tool" in open(reader.page_path(root, "file.html"), encoding="utf-8").read()
    renders.clear()
    day[0] += timedelta(days=1)
    at(82)
    assert renders == [1]                        # the notebook's day changed



def test_a_crash_at_any_write_of_a_publish_leaves_a_consistent_set(tmp_path, monkeypatch):
    """The page served, its details and /rem/version must agree, or the open page
    reloads onto itself every second until the next good build."""
    import json as _json
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    reader.cached_page(root, "live.html")
    reader.refresh(root)
    real, crash_at = reader._replace, 0
    while True:
        crash_at += 1
        _Clock.seconds += 1
        Notebook(root).write(f"people/person-{crash_at}.md", f"# Person {crash_at}\n")
        writes = []

        def failing(path, text):
            writes.append(path)
            if len(writes) == crash_at:
                raise OSError("fictional disk full")
            real(path, text)
        monkeypatch.setattr(reader, "_replace", failing)
        try:
            reader.refresh(root)
            crashed = False
        except OSError:
            crashed = True
        monkeypatch.setattr(reader, "_replace", real)
        page, _ = reader.cached_page(root, "live.html")
        details, _ = reader.cached_page(root, "data.json")
        served = re.search(r'"as_of": "([^"]+)"', page).group(1)
        assert served == reader.latest(root)["as_of"] == _json.loads(details)["as_of"], crash_at
        if not crashed:
            break
    assert crash_at > 2   # every write of a publish was tried



def test_one_refresh_gives_the_page_and_its_details_one_time(tmp_path, monkeypatch):
    """The live page and the snapshot's details are built one after the other; when
    the second build crosses a second, they disagreed and an open page reloaded
    itself every second (seen on a slow CI runner)."""
    import json as _json
    from datetime import datetime as real, timedelta, timezone
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    ticks = [real(2026, 11, 9, 8, 15, tzinfo=timezone.utc)]

    class Ticking(_Clock):
        @classmethod
        def now(cls, tz=None):  # every reading is a second later, as on a slow machine
            ticks.append(ticks[-1] + timedelta(seconds=1))
            return ticks[-1]
    monkeypatch.setattr(reader, "datetime", Ticking)
    reader.refresh(root)
    page, _ = reader.cached_page(root, "live.html")
    details, _ = reader.cached_page(root, "data.json")
    served = re.search(r'"as_of": "([^"]+)"', page).group(1)
    assert served == reader.latest(root)["as_of"] == _json.loads(details)["as_of"]


def test_an_open_tab_reaches_the_newest_render_through_the_link_it_was_given(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    link = reader.open_snapshot(root, launch=False)["link"]
    for n in range(1, 4):                                         # three rebuilds behind it
        Notebook(root).write(f"people/person-{n}.md", f"# Person Number {n}\n")
        _Clock.seconds += 1
        reader.refresh(root, ["file"])
    page = __import__("urllib.parse").parse.unquote(link.removeprefix("file://"))
    assert "Person Number 3" in open(page, encoding="utf-8").read()   # reload: the newest, never a missing file
    assert reader.open_snapshot(root, launch=False)["link"] == link



def test_a_build_rendered_after_its_partner_still_names_the_same_time(tmp_path, monkeypatch):
    """The live page and JSON share one render time; offline HTML is explicit."""
    import json as _json
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    monkeypatch.setattr(reader, "datetime", _Ticking)
    reader.cached_page(root, "live.html")                         # fast shell first, lazy JSON behind it
    reader.refresh(root)                                          # live shell and JSON, no offline HTML
    page, _ = reader.cached_page(root, "live.html")
    details, _ = reader.cached_page(root, "data.json")
    served = re.search(r'"as_of": "([^"]+)"', page).group(1)
    assert served == reader.latest(root)["as_of"] == _json.loads(details)["as_of"]
    assert reader.page_path(root, "file.html") is None


@pytest.mark.parametrize("gone", ["before-open", "during-copy", "both-pages"])
def test_open_recovers_when_the_manifest_names_a_missing_snapshot(tmp_path, monkeypatch, gone):
    from pathlib import Path

    reader = _cached_reader(tmp_path, monkeypatch)
    monkeypatch.setenv("CONNECTONION_REM_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "rem"
    prepare(root)
    notebook = Notebook(root)
    notebook.write("people/alice.md", "# Alice Example\n")
    first = reader.open_snapshot(root, launch=False)
    stable = Path(first["page"])
    generation = reader._cache_dir() / reader._manifest(root)["files"]["file.html"]
    queued = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: queued.extend(builds) or True)

    if gone == "during-copy":
        os.utime(stable, ns=(0, 0))  # force a copy from the generation
        read_text = Path.read_text

        def prune_before_read(path, *args, **kwargs):
            if path == generation:
                generation.unlink()
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", prune_before_read)
    else:
        generation.unlink()
        if gone == "both-pages":
            stable.unlink()
            notebook.write("people/bruno.md", "# Bruno Example\n")

    opened = reader.open_snapshot(root, launch=False)
    assert opened["link"] == first["link"]
    text = stable.read_text(encoding="utf-8")
    assert "Alice Example" in text
    if gone == "both-pages":
        assert "Bruno Example" in text
        assert queued == []
    else:
        assert queued == ["file"]
        assert "being built" in opened["note"]
        assert not generation.exists()
        reader.refresh(root, ["file"])
        rebuilt = reader._cache_dir() / reader._manifest(root)["files"]["file.html"]
        assert rebuilt.is_file() and rebuilt != generation
        assert stable.read_text(encoding="utf-8") == rebuilt.read_text(encoding="utf-8")


def test_a_stop_between_the_manifest_and_the_stable_link_is_repaired_on_read(tmp_path, monkeypatch):
    import json as _json
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    monkeypatch.setattr(reader, "datetime", _Ticking)
    reader.cached_page(root, "live.html")
    reader.refresh(root, ["live", "full", "file"])
    link = reader.page_path(root, "file.html")
    real = reader._replace

    def stops_at_the_link(path, text):
        if path == link:
            raise OSError("fictional stop")
        real(path, text)
    monkeypatch.setattr(reader, "_replace", stops_at_the_link)
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    _Clock.seconds += 1
    with pytest.raises(OSError):
        reader.refresh(root, ["live", "full", "file"])
    monkeypatch.setattr(reader, "_replace", real)
    details, _ = reader.cached_page(root, "data.json")
    offline = open(reader.page_path(root, "file.html"), encoding="utf-8").read()
    assert reader.page_path(root, "file.html") == link
    assert re.search(r'"as_of": "([^"]+)"', offline).group(1) == _json.loads(details)["as_of"]
    assert "Bruno Example" in offline


class _Ticking(datetime):
    """A wall clock that moves a second each time it is read: a loaded CI runner."""
    from datetime import datetime as real, timezone
    at = real(2026, 11, 9, 8, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        from datetime import timedelta
        cls.at += timedelta(seconds=1)
        return cls.at

    @classmethod
    def fromtimestamp(cls, *args, **kwargs):
        return cls.real.fromtimestamp(*args, **kwargs)



def test_a_planted_link_at_the_stable_page_is_neither_followed_nor_returned(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    if os.name == "nt":
        pytest.skip("symlinks need privileges on Windows")
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    link = reader._cached(root, "file.html")
    victim = tmp_path / "victim.html"
    victim.write_text("planted")
    os.utime(victim, ns=(4_000_000_000 * 10**9, 4_000_000_000 * 10**9))   # newer than any build
    link.unlink()
    os.symlink(victim, link)
    with pytest.raises(OSError):
        reader.page_path(root, "file.html")
    assert victim.read_text() == "planted"


def test_co_rem_open_runs_where_there_is_no_fcntl(tmp_path):
    """Windows has no fcntl. The snapshot reads each row's task receipt through
    rem.tasks, whose top-level `import fcntl` made `co rem open` exit 1 there
    (windows-e2e, release/1.9.3). The cached open runs here with fcntl unimportable;
    REM's own lock is stood in for, as on Windows it takes msvcrt instead."""
    import sys
    script = ("import sys; sys.modules['fcntl'] = None\n"
              "from pathlib import Path\n"
              "from connectonion.rem import files, reader, tasks\n"
              "files._try_lock = lambda fd: None\n"
              "root = Path(sys.argv[1])\n"
              "assert tasks.receipt_for(root, 'people/mara.md\\nSend the notes') is None\n"
              "print(reader.open_snapshot(root, launch=False)['page'])\n")
    root = tmp_path / "unstarted notebook"
    result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True,
                            text=True, cwd=os.getcwd(), timeout=50)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "Not started" in open(result.stdout.strip(), encoding="utf-8").read()


# ---------- an open never waits on a build (1.9.4 hotfix) ----------
# The first co rem open after upgrading to 1.9.3 took 1025 s and printed one line.
# 1.9.3rc64 kept the file page out of the saved set's manifest, so 1.9.3 found "no
# page", took the build lock (waiting out the rebuild the upgrade had started) and
# rendered the whole notebook again in the foreground. A small notebook took the
# same road through "the last render took under 2 s".

def _saved_before_change(tmp_path, monkeypatch):
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    reader.refresh(root, ["live", "full", "file"])
    return reader, root


@pytest.mark.parametrize("name", ["live.html", "file.html", "data.json"])
def test_upgrade_serves_the_new_release(tmp_path, monkeypatch, name):
    import connectonion
    reader, root = _saved_before_change(tmp_path, monkeypatch)
    monkeypatch.setattr(reader, "_release", lambda: "1.9.9")
    monkeypatch.setattr(connectonion, "__version__", "1.9.9")
    page, _ = reader.cached_page(root, name)
    assert "1.9.9" in page
    assert reader.saved(root, reader.BUILDS[name])["release"] == "1.9.9"


def test_a_stale_page_says_updating_in_the_readers_language_and_a_current_one_does_not(tmp_path, monkeypatch):
    reader, root = _saved_before_change(tmp_path, monkeypatch)
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    _Clock.seconds += reader.REBUILD_INTERVAL + 1
    served, building = reader.cached_page(root, "live.html")
    assert building and 'id="rem-updating"' in served
    mark = re.search(r'<script>(\(\(\) => \{[^<]*?rem-updating.*?)</script>', served, re.S).group(1)
    shown = {}
    for languages, owner, browser in ((["zh", "en"], "zh", "en-AU"), (["en"], "en", "zh-CN"), (["en"], "en", "en-AU")):
        shown[f"{languages[0]}/{browser}"] = _run_reader_js(
            "const node = {}; const document = {getElementById: () => node};"
            f"const window = {{REM: {json.dumps({'your_languages': languages, 'owner_language': owner})}}};"
            f"const navigator = {{language: {json.dumps(browser)}}};" + mark
            + "\nconsole.log(JSON.stringify(node.textContent));")
    assert shown == {"zh/en-AU": "正在更新…", "en/zh-CN": "正在更新…", "en/en-AU": "Updating…"}
    reader.refresh(root)                                           # the rebuild lands
    fresh, building = reader.cached_page(root, "live.html")
    assert not building and "rem-updating" not in fresh
    reader.refresh(root, ["file"])                                # explicitly refresh the offline snapshot
    opened = reader.open_snapshot(root, launch=False)
    assert "rem-updating" not in open(opened["page"], encoding="utf-8").read()


def test_with_no_saved_page_at_all_open_renders_once_and_says_so_every_few_seconds(tmp_path, monkeypatch):
    import time
    reader = _cached_reader(tmp_path, monkeypatch)
    monkeypatch.setattr(reader, "PROGRESS_SECONDS", 0.05)
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    original = reader._render
    monkeypatch.setattr(reader, "_render", lambda *args: (time.sleep(0.5), original(*args))[1])
    lines = []
    result = reader.open_snapshot(root, launch=False, say=lines.append)
    assert "Alice Example" in open(result["page"], encoding="utf-8").read()
    assert len(lines) >= 4 and "first" in lines[0], lines        # a line at once, then one per tick


def test_no_view_offers_a_command_to_copy():
    """D-60 (#2910): the reader never hands the owner a command; REM or the live reader does the work."""
    page = TEMPLATE.read_text()
    assert 'function commandChip' not in page and 'remCommand(' not in page and 'initCommand(' not in page
    assert not re.search(r'class: "cmd"|\.cmd\b', page)
    assert not re.search(r'run `?co rem |paste (?:it )?in a terminal', page, re.I)
    assert not re.search(r'"Copy (?:the )?(?:\w+ )?(?:command|preview)"', page)


@pytest.mark.parametrize('link', ['http://127.0.0.1:8000/rem?token=fictional', ''])
def test_the_review_snapshot_says_one_sentence_and_links_the_live_reader(link):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S)[0] for name in ['reviewPage', 'liveReaderLine', 'pageWords'])
    result = _run_reader_js(functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(c => c != null),
        appendChild(child) { this.children.push(child); }});
      const nodes = [], main = {set textContent(_) {}, appendChild: node => nodes.push(node)};
      const document = {getElementById: () => main}, byPath = () => null, emptyState = text => ({text});
      const REM = {live: false, live_link: ''' + json.dumps(link) + r''', reviews: [{id: 'a', status: 'pending', kind: 'link',
        question: 'Is Fern Vale at Harbour Studio?', basis: 'two mails', subjects: []}]};
      reviewPage();
      console.log(JSON.stringify(nodes));
    ''')
    text = json.dumps(result)
    line = next(node for node in result if node.get('class') == 'snapshot-line')
    links = [child for child in line['children'] if isinstance(child, dict) and child.get('tag') == 'a']
    assert [a['href'] for a in links] == ([link] if link else [])
    assert 'review-acts' not in text and 'co rem' not in text


INVESTIGATE = HAND + ['investigateRequest', 'liveReaderLine']


def test_ask_codex_to_look_requests_a_private_project_investigation_in_place():
    """#2909: the private project's own page is the key; the same /rem/task run as 交给 Codex, followed in place."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in INVESTIGATE)
    result = _run_reader_js('const AGENT_NAMES = { codex: "Codex", claude: "Claude" }, ACTIVE_TASK = ["queued", "starting", "running"], OPEN_TALKS = new Map(), HAND_FAILED = new Map(), PENDING_HANDOFFS = new Map();\n'
                            + 'const HOST_LOST_WORDS = "This page lost touch with REM (it was just restarted).", hostLost = () => {}, hostFound = () => {};\n'
                            + functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        append(...items) { this.children.push(...items); }, replaceChildren(...items) { this.children = items; }});
      const doneKey = entry => entry.key, location = {protocol: 'http:'}, setTimeout = () => {}, requests = [];
      const words = node => node.children[0].children.map(child => child.text).filter(text => text && text !== '·');
      const REM = {live: true, today_queue: []};
      globalThis.fetch = async (url, options) => { requests.push({url, body: JSON.parse(options.body)});
        return {ok: true, status: 200, json: async () => ({id: 'f'.repeat(32), result: 'starting', agent: 'codex'})}; };
      const r = {path: 'projects/private-notes-ab12.md', private_project: true};
      const node = investigateRequest(r), before = words(node);
      node.children[0].children.find(child => child['data-agent'] === 'codex').onclick().then(() => {
        const after = words(node);
        REM.live = false;
        const snapshot = investigateRequest({path: 'projects/private-notes-ab12.md', private_project: true});
        REM.live = true;
        const reopened = words(investigateRequest({path: 'projects/private-notes-ab12.md', private_project: true,
          task: {id: 'f'.repeat(32), agent: 'codex', result: 'completed'}}));
        console.log(JSON.stringify({before, after, requests, snapshot, reopened, kept: r.codex_look.task.result}));
      });
    ''')
    assert result['before'] == ['Ask Codex to look', 'Ask Claude to look']
    assert result['requests'] == [{'url': '/rem/task', 'body': {'action': 'run', 'key': 'projects/private-notes-ab12.md', 'agent': 'codex'}}]
    assert result['after'] == ['Codex is working · 0:00', 'Stop', 'Take back from Codex'] and result['kept'] == 'starting'
    assert result['reopened'] == ['Codex finished', 'See result', 'Take back from Codex']
    # A snapshot cannot start it: one sentence, never a command.
    assert result['snapshot']['class'] == 'snapshot-line' and 'co rem' not in json.dumps(result['snapshot'])


def test_ask_codex_to_look_reads_in_chinese():
    page = TEMPLATE.read_text()
    assert '"Ask {agent} to look": "让 {agent} 查"' in page
    assert '"This is a snapshot: ask Codex to look from the live reader.": ' in page


STALE = ['redraw', 'drawKeepingView', 'markUpdatesWaiting', 'settleRedraw']


def test_a_skipped_redraw_says_updates_are_waiting_and_draws_them_when_the_draft_is_done():
    """A draft holds Today still; a quiet 有更新 says it is behind, and leaving the field or clicking draws it."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in STALE)
    result = _run_reader_js(re.search(r'^let redrawSkipped = .*;$', page, re.M)[0] + '\n' + functions + r'''
      let typing = true, unsaved = false, renders = 0, restored = [];
      const typingIn = () => typing, unsavedDraft = () => unsaved, unkeptWords = () => false, render = () => { renders++; };
      const viewState = () => ({open: ['#processing']}), restoreView = state => restored.push(state);
      const setTimeout = fn => fn(), shown = {};
      const body = {children: [], appendChild(node) { node.remove = () => { this.children = this.children.filter(n => n !== node); }; this.children.push(node); }};
      const document = {activeElement: {}, body, getElementById: id => body.children.find(n => n.id === id) || null};
      const el = (tag, attrs = {}) => ({tag, ...attrs});
      redraw(); redraw();
      shown.typing = {renders, marks: body.children.map(n => n.text)};
      typing = false; settleRedraw();
      shown.left = {renders, marks: body.children.length, restored: [...restored]};
      unsaved = true; redraw(); settleRedraw();
      shown.draft = {renders, marks: body.children.length};
      body.children[0].onclick();
      shown.clicked = {renders, marks: body.children.length, restored: restored.length};
      unsaved = false; settleRedraw();
      shown.quiet = renders;
      console.log(JSON.stringify(shown));
    ''')
    assert result['typing'] == {'renders': 0, 'marks': ['Updates waiting']}
    assert result['left'] == {'renders': 1, 'marks': 0, 'restored': [{'open': ['#processing']}]}
    assert result['draft'] == {'renders': 1, 'marks': 1}
    assert result['clicked'] == {'renders': 2, 'marks': 0, 'restored': 2}
    assert result['quiet'] == 2           # nothing was skipped since: no extra draw


def test_updates_waiting_reads_in_chinese_and_is_painted_from_the_sheet():
    page = TEMPLATE.read_text()
    assert '"Updates waiting": "有更新"' in page
    assert re.search(r'\.updates-waiting \{[^}]*var\(--grey\)', page)


def test_a_redraw_carries_typed_words_caret_and_focus_by_stable_key_and_waits_for_a_field_without_one():
    """Clicking 有更新 never loses words: keyed fields come back with caret and focus; an unkeyed one holds the mark."""
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['keptFields', 'restoreFields', 'unkeptWords', 'markUpdatesWaiting', 'drawKeepingView'])
    result = _run_reader_js('let redrawSkipped = true, reopenByPosition = false; const editedFields = new Set(), EDITABLE = "textarea";\n' + functions + r"""
      const field = (keep, value) => ({dataset: keep ? {keep} : {}, value, selectionStart: 2, selectionEnd: 4,
        focus() { document.activeElement = this; }, setSelectionRange(a, b) { this.caret = [a, b]; },
        dispatchEvent(event) { this.fired = event.type; }});
      let nodes = [field('slot:d1:1', 'Friday'), field('talk:codex:people/fern.md\nReply', 'Draft it short')];
      nodes.forEach(node => editedFields.add(node));
      const main = {contains: () => true}, body = {children: [], appendChild(node) { node.remove = () => { this.children = []; }; this.children.push(node); }};
      const document = {activeElement: nodes[1], body, querySelectorAll: () => nodes,
        getElementById: id => id === 'main' ? main : body.children.find(n => n.id === id) || null};
      globalThis.Event = class { constructor(type) { this.type = type; } };
      const el = (tag, attrs = {}) => ({tag, ...attrs});
      let renders = 0;
      const viewState = () => ({fields: keptFields()}), restoreView = state => restoreFields(state.fields);
      const render = () => { renders++; nodes = [field('slot:d1:1', ''), field('talk:codex:people/fern.md\nReply', '')]; };
      markUpdatesWaiting();
      body.children[0].onclick();
      const after = nodes.map(node => ({value: node.value, fired: node.fired || null, caret: node.caret || null, kept: editedFields.has(node)}));
      const focused = document.activeElement === nodes[1];
      const loose = field(null, 'Words with no home');
      nodes.push(loose); editedFields.add(loose);
      markUpdatesWaiting();
      body.children[0].onclick();
      console.log(JSON.stringify({after, focused, renders, marks: body.children.length}));
    """)
    assert result['after'] == [{'value': 'Friday', 'fired': 'input', 'caret': None, 'kept': True},
                               {'value': 'Draft it short', 'fired': 'input', 'caret': [2, 4], 'kept': True}]
    # A field with no stable key: the mark stays and nothing more is drawn.
    assert result['focused'] and result['renders'] == 1 and result['marks'] == 1


def _lang_toggle_js(body):
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['setInterfaceLanguage', 'renderLangToggle', 'drawKeepingView'])
    return _run_reader_js(re.search(r'^let redrawSkipped = .*;$', page, re.M)[0] + '\n' + functions + r'''
      const stored = [], posted = [], order = [], marks = [], restored = [];
      const REM = {live: true, records: [{readLanguage: 'en'}]}, location = {protocol: 'http:', hash: '#today'};
      // Choosing 中 starts the Chinese pages in the live reader (#3143); the job itself is tested in the browser.
      const asked = [], translateAllSend = action => asked.push(action), untranslatedPages = () => [];
      globalThis.fetch = (url, options) => { posted.push([url, JSON.parse(options.body)]); };
      const readerStorage = (key, value) => stored.push([key, value]), closeEvidence = () => {};
      const button = {setAttribute(name, value) { this[name] = value; }, getAttribute(name) { return this[name]; }};
      const named = () => [button.textContent, button.lang, button['aria-label'], button.title];
      let sections = [{open: true}, {open: false}, {open: true}], unkept = false, redrawn = 3;
      const document = {getElementById: id => id === 'lang-toggle' ? button : null,
        querySelectorAll: selector => selector === '#main details' ? sections : []};
      const unkeptWords = () => unkept, markUpdatesWaiting = () => marks.push('updates-waiting');
      // What the page held before the click: where it was, the sections open by id, the words in keyed fields.
      const state = {hash: '#today', y: 640, open: ['#processing'], fields: [{key: 'talk:codex:fern', value: 'Draft it short', focused: true, start: 2, end: 4}]};
      const viewState = () => state;
      const render = () => { order.push('render:' + uiLanguage); sections = Array.from({length: redrawn}, () => ({open: false})); };
      const restoreView = given => restored.push({unchanged: given === state, open: given.open, fields: given.fields.length, y: given.y,
        reopened: sections.map(node => node.open), language: uiLanguage});
''' + body)


def test_the_language_button_names_its_target_saves_the_choice_and_redraws_keeping_the_view():
    """One click: the choice is stored and sent like the Settings switch, the button now names the other language,
    and the page is drawn the way a click on 有更新 draws it: sections reopened by position (their summaries change
    language), then restoreView with the state untouched, so id-keyed sections, keyed words and scroll come back."""
    result = _lang_toggle_js(r'''
      renderLangToggle();
      const before = named();
      let prevented = false;
      button.onmousedown({preventDefault() { prevented = true; }});
      button.onclick();
      const after = named(), first = restored.splice(0);
      redrawn = 2;                       // the other language draws a different number of sections
      button.onclick();
      console.log(JSON.stringify({before, after, prevented, uiLanguage, stored, posted, order, first, second: restored,
        readLanguage: REM.records[0].readLanguage ?? null, redrawSkipped, marks}));
    ''')
    assert result['before'] == ['中', 'zh', '切换到中文', '切换到中文']
    assert result['after'] == ['EN', 'en', 'Switch to English', 'Switch to English']
    assert result['prevented'] is True                     # the caret stays in the field being typed in
    assert result['stored'] == [['co-rem-ui-language', 'zh'], ['co-rem-ui-language', 'en']]
    assert result['posted'] == [['/rem/language', {'language': 'zh'}], ['/rem/language', {'language': 'en'}]]
    assert result['order'] == ['render:zh', 'render:en'] and result['uiLanguage'] == 'en'
    assert result['readLanguage'] is None
    assert result['first'] == [{'unchanged': True, 'open': ['#processing'], 'fields': 1, 'y': 640,
                                'reopened': [True, False, True], 'language': 'zh'}]
    # A different count: nothing is reopened by position, and the sections known by id still come back.
    assert result['second'] == [{'unchanged': True, 'open': ['#processing'], 'fields': 1, 'y': 640,
                                 'reopened': [False, False], 'language': 'en'}]
    assert result['redrawSkipped'] is False and result['marks'] == []


def test_the_language_button_never_wipes_words_a_redraw_cannot_put_back():
    """Words in a field with no stable key: the click still saves the choice and the button flips, so it is seen
    to have worked; the page is not drawn, 有更新 shows, and the waiting redraw brings the language."""
    result = _lang_toggle_js(r'''
      renderLangToggle();
      unkept = true;
      button.onclick();
      const waiting = {label: named()[0], uiLanguage, stored, order: order.splice(0), restored: restored.splice(0), redrawSkipped, marks};
      sections[1].open = true;            // opened while the words were still there
      drawKeepingView();                  // what redraw() does once the field is done
      console.log(JSON.stringify({waiting, later: restored, order}));
    ''')
    assert result['waiting'] == {'label': 'EN', 'uiLanguage': 'zh', 'stored': [['co-rem-ui-language', 'zh']], 'order': [], 'restored': [],
                                 'redrawSkipped': True, 'marks': ['updates-waiting']}
    # Re-review of #2955: the waited redraw reopens sections by position too, as they stood when it drew.
    assert result['order'] == ['render:zh']
    assert result['later'] == [{'unchanged': True, 'open': ['#processing'], 'fields': 1, 'y': 640,
                                'reopened': [True, True, True], 'language': 'zh'}]


def test_the_language_button_is_named_before_the_first_render():
    """The first render waits for the saved choices; the button in the header is never an empty, unnamed control."""
    page = TEMPLATE.read_text()
    first_render = page.index('Promise.all([readerStorage("co-rem-ui-language")')
    assert re.search(r'^renderLangToggle\(\);$', page[:first_render], re.M)
    assert page.index('id="lang-toggle"') < page.index('function renderLangToggle()')


def _youify(lines):
    """The reader's own youify over `lines`, as the owner reads them."""
    source = TEMPLATE.read_text()
    parts = [re.search(r"^const " + name + r" = .*?;$", source, re.M).group(0)
             for name in ["YOU_VERBS", "NOT_VERBS", "CLAUSE_START", "ALSO_VERBS"]]
    parts += [re.search(r"function " + name + r"\(.*?\n\}", source, re.S).group(0) for name in ["plural", "youify"]]
    return _run_reader_js("\n".join(parts) + f"\nconsole.log(JSON.stringify({json.dumps(lines)}.map(youify)));")


def test_a_question_to_the_owner_agrees_when_the_verb_comes_first():
    # #2908: "Has the user collected …?" on the page read "Has you collected …?".
    cases = {
        "Has the user collected the replacement card since 2026-10-01? [3]": "Have you collected the replacement card since 2026-10-01? [3]",
        "Does the user have the signed copy?": "Do you have the signed copy?",
        "Is the user still waiting on the quote?": "Are you still waiting on the quote?",
        "Was the user told about the move?": "Were you told about the move?",
        "Hasn't the user replied?": "Haven't you replied?",
        "When does the user expect the deposit?": "When do you expect the deposit?",
        "Did Mara accept, and has the user replied?": "Did Mara accept, and have you replied?",
    }
    assert _youify(list(cases)) == list(cases.values())


def test_a_verb_before_the_user_as_object_or_possessive_is_left_alone():
    cases = {
        "The signer is the user.": "The signer is you.",
        "Mara has the user's deck.": "Mara has your deck.",
        "Did the user send it?": "Did you send it?",
        "Has Mara replied to the user?": "Has Mara replied to you?",
    }
    assert _youify(list(cases)) == list(cases.values())


def test_the_night_chart_window_never_ends_before_it_starts():
    """Review of #2929: run times later than the snapshot's as_of (a clock ahead of it) made start > end, so every
    x position divided by a negative span. The window keeps at least an hour, and a phone keeps thirty hours."""
    page = TEMPLATE.read_text()
    function = re.search(r'function nightWindow\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js(function + r'''
      const DAY_MS = 86400000, REM = {as_of: '2026-11-10T12:00:00Z'}, end = Date.parse(REM.as_of);
      const ahead = nightWindow([end + 2 * 3600000, end + 5 * 3600000], false);
      const phone = nightWindow([end - 4 * DAY_MS], true), desk = nightWindow([end - 4 * DAY_MS], false);
      console.log(JSON.stringify({ahead: [ahead.end - ahead.start], phone: (phone.end - phone.start) / 3600000, desk: (desk.end - desk.start) / DAY_MS}));
    ''')
    assert result['ahead'][0] >= 3600000
    assert result['phone'] == 30 and result['desk'] == 3


def test_an_org_record_never_counts_today_even_with_mixed_obligations():
    """#3036 supersedes the quiet Today count: the organisation stays a record."""
    function = re.search(r'function orgStage\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
    result = _run_reader_js(function + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
      const orgOver = () => 'breadcrumb', orgName = () => 'Fernhill', nameLang = () => 'en';
      const updatedMarker = () => null, orgSub = () => [], translationLine = () => null;
      const orgOpening = () => 'facts', orgTree = () => 'tree', investigateControl = () => null, recordActs = () => null, pageTagRow = () => null;
      const orgTodayLink = () => { throw Error('Organisation requested Today counts'); };
      const owed = ['addendum', 'export', 'quiet', 'stale', 'done', 'held', 'merged copy'];
      console.log(JSON.stringify(orgStage({r: {}, people: [], owed})));
    ''')
    assert 'tree' in str(result) and 'facts' in str(result)
    assert 'Today' not in str(result)


def test_a_record_page_names_a_pending_translation_in_words_and_otherwise_says_nothing():
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0)
                          for name in ['translationLine', 'hasChinese'])
    result = _run_reader_js(functions + r'''
      UI.zh = {'Not translated yet — showing the original': '中文版还没好，先看原文'};
      const translateAll = () => null;  // the live page's button (#2999)
      const el = (tag, attrs) => ({tag, ...attrs});
      let queued = false, REM = {status: {worker: {enabled: true}}};
      const translationQueued = () => queued, page = {path: 'people/mara-ostrowski.md'};
      uiLanguage = 'zh';
      const plain = translationLine(page);
      queued = true;
      const pending = translationLine(page), translated = translationLine({...page, translations: {zh: '#'}});
      const chinese = translationLine({...page, written_in: 'zh-Hans'});
      queued = false; REM.status.translation_coverage = {zh: {requested: true}};
      const nightly = translationLine(page);
      REM.status.worker.enabled = false;
      const off = translationLine(page);  // background updates off and not live: nothing will arrive
      queued = true;
      const offLive = translationLine(page);
      uiLanguage = 'en';
      console.log(JSON.stringify({plain, pending, translated, chinese, nightly, off, offLive, english: translationLine(page)}));
    ''')
    assert result['plain'] is None and result['translated'] is None and result['chinese'] is None and result['english'] is None
    assert result['off'] is None and result['offLive']['text'] == '中文版还没好，先看原文'
    for key in ('pending', 'nightly'):
        assert result[key]['text'] == '中文版还没好，先看原文' and result[key]['class'] == 'translation-line'


def _agenda_items(events, language='en'):
    """Each event's days as the calendar files them: [{day, card}], the card holding its title, its hours in words and its place."""
    page = TEMPLATE.read_text()
    line = lambda name: re.search(r'function ' + name + r'\(.*', page)[0]
    functions = '\n'.join([_reader_function(name) for name in ['agT', 'agDay', 'agLastDay', 'agEvent', 'agendaEntries', 'agSegments', 'agHours', 'notebookZone', 'calendarDay', 'eventTitle']]
                          + [line(name) for name in ['agMinutes', 'agToday', 'agTime', 'agClock', 'agOnStrip']])
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    return _run_reader_js(re.search(r'const AG_ZH = \{.*?\n\};', page, re.S)[0] + functions + '\nUI.zh = ' + ui
        + ';\nuiLanguage = ' + json.dumps(language) + ';\nconst REM = {as_of: "2026-11-16T01:06:00+00:00", status: {timezone: "Australia/Sydney"},'
        + ' today_queue: [], calendar: {events: ' + json.dumps(events) + '}};'
        + r"""const byPath = () => null, inCategory = () => [], href = r => '#', stripCites = s => s, datesInProse = s => s, AG_SOURCE = {};
        const rows = [];
        for (const e of agendaEntries()) for (let day = e.first; day <= e.last; day = agDay(day, 1))
          rows.push({day, card: JSON.stringify(e.allDay ? [e.title, agT("All day")] : agOnStrip(e) ? [e.title, "strip", e.where]
            : agSegments([e], day).map(seg => [e.title, agHours(seg), e.where]))});
        console.log(JSON.stringify(rows));""")


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_agenda_files_a_timed_event_on_every_day_it_covers_and_prints_its_place(language):
    """A week-long timed event that began before this week was on no day of it; one past midnight was on one day only."""
    event = lambda start, end, **extra: dict(title='', all_day=False, start=start, end=end, location='', link='') | extra
    rows = _agenda_items([event('2026-11-15T09:00:00+11:00', '2026-11-18T17:00:00+11:00', title='Harbour sprint'),
                          event('2026-11-16', '2026-11-17', all_day=True),
                          event('2026-11-19T22:00:00+11:00', '2026-11-20T01:00:00+11:00', title='Late call', location='Harbour Cafe'),
                          event('2026-11-20T20:00:00+11:00', '2026-11-21T00:00:00+11:00', title='Ends at midnight'),
                          event('2026-11-21T08:00:00+11:00', '2026-11-21T08:00:00+11:00', title='Reminder')], language)
    zh = language == 'zh'
    days = lambda title: [row['day'] for row in rows if title in row['card']]
    assert days('Harbour sprint') == ['2026-11-15', '2026-11-16', '2026-11-17', '2026-11-18']
    # Four days long, it is one bar in the all-day strip on each of them, not a block from midnight.
    assert all('"strip"' in row['card'] for row in rows if 'Harbour sprint' in row['card'])
    assert days('无标题' if zh else 'No title') == ['2026-11-16']
    assert days('Late call') == ['2026-11-19', '2026-11-20'] and days('Harbour Cafe') == ['2026-11-19', '2026-11-20']
    assert days('Ends at midnight') == ['2026-11-20'] and days('Reminder') == ['2026-11-21']


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_an_untitled_event_says_what_it_is_in_the_calendar(language):
    """Half the owner's saved events read "No title": free/busy copies of a colleague's calendar and Google's own entries."""
    zh = language == 'zh'
    event = lambda start, **extra: dict(title='', all_day=False, start=f'2026-11-16T{start}:00+11:00',
                                        end=f'2026-11-16T{start}:30+11:00', location='', link='', label='', calendar_name='') | extra
    events = [event('09', label='Busy', calendar_name='Ines Calder'), event('10', label='Focus time', calendar_name='Avery'),
              event('11', label='Out of office'), event('12', label='Busy'), event('13', calendar_name='Avery'),
              event('14', title='Pilot call', label='Focus time')]
    expected = (['忙碌（Ines Calder）', '专注时间', '不在办公室', '忙碌', '无标题', 'Pilot call'] if zh else
                ['Busy (Ines Calder)', 'Focus time', 'Out of office', 'Busy', 'No title', 'Pilot call'])
    cards = [row['card'] for row in _agenda_items(events, language)]
    assert all(words in card for words, card in zip(expected, cards, strict=True))
    assert sum(('无标题' if zh else 'No title') in card for card in cards) == 1
    # Today's calendar (#3152) names an untitled event the same way: it reuses eventTitle through agEvent.
    page = TEMPLATE.read_text()
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    shown = _run_reader_js(_reader_function('eventTitle') + '\nUI.zh = ' + ui + ';\nuiLanguage = ' + json.dumps(language)
        + ';\nconsole.log(JSON.stringify(' + json.dumps(events) + '.map(eventTitle)));')
    assert shown == expected


def test_a_suggested_block_is_drawn_apart_from_real_events():
    """#3152: the day plan's proposals sit in the timeline as dashed, unfilled 'suggested' blocks beneath real events,
    with the whole sentence in their title, one click to the card and a × to dismiss (the sentence is never a link)."""
    page = TEMPLATE.read_text()
    block = _reader_function('tcalSuggestion')
    assert 't("Suggested") + " · " + words' in block and 'dealCard(item.record)' in block and 'tcal-drop' in block
    look = re.search(r'\.cal-ev\.cal-suggest \{([^}]*)\}', page)[1]
    assert 'dashed' in look and 'background: transparent' in look and 'z-index: 0' in look
    assert 'yourDay(' not in page and 'day-plan-proposal' not in page  # the old text list is gone


def test_the_day_plans_timed_proposals_are_todays_suggested_blocks():
    """#3152: the day plan is no longer a text list on top of Today; a proposal with a time becomes a dashed
    'suggested' block in the day's timeline, one without a time or already closed does not, and a dismissed one stays gone."""
    page = TEMPLATE.read_text()
    names = ['tcalSuggestions', 'tcalDismissed', 'dayPlanVisible', 'closedMark', 'putOffOver', 'clockNow']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    result = _run_reader_js(functions + r'''
      let threadStates = {}; const store = {};
      const localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
      const calendarDay = value => value.slice(0, 10);
      const timed = {kind: 'proposal', key: 'a', record: 'people/mara.md', time: '10:00', end_time: '10:30'};
      const untimed = {kind: 'proposal', key: 'b', record: 'people/mara.md', time: ''};
      const closed = {kind: 'proposal', key: 'c', record: 'people/theo.md', time: '11:00', end_time: '11:30'};
      const REM = {as_of: '2026-11-16T09:00:00Z', today_queue: [], day_plan: {days: [{date: '2026-11-16', items: [timed, untimed, closed, {kind: 'event', time: '09:00'}]}]}};
      threadStates.c = {state: 'done'};
      const shown = tcalSuggestions('2026-11-16').map(item => item.key);
      store['co-rem-dismissed-suggestions:2026-11-16'] = JSON.stringify(['a']);
      console.log(JSON.stringify({shown, dismissed: tcalSuggestions('2026-11-16').map(item => item.key), other: tcalSuggestions('2026-11-17')}));
    ''')
    assert result == {'shown': ['a'], 'dismissed': [], 'other': []}
    overview = page[page.index('function overview()'):page.index('function scheduleFailure()')]
    assert overview.index('homeMeetings(events, calendar)') < overview.index('class: "home-waiting"')
    assert 'nightCard(' not in overview and 'todoSection(' not in overview
    assert 'yourDay()' not in page


def test_day_plan_reader_hides_closed_grouped_items_and_restores_undo():
    page = TEMPLATE.read_text()
    function = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in ['dayPlanVisible', 'closedMark', 'putOffOver', 'clockNow'])
    result = _run_reader_js(function + r'''
      let threadStates = {};
      const REM = {thread_counts: {mine: 1}, today_queue: [{key: 'one', keys: ['one', 'two'], closed: false, reply: {state: 'queued'}}]};
      const item = {kind: 'proposal', key: 'one', keys: ['one', 'two']};
      const before = dayPlanVisible(item);
      threadStates = {one: {state: 'done'}, two: {state: 'ignored'}};
      const closed = dayPlanVisible(item);
      delete threadStates.two;
      const undo = dayPlanVisible(item);
      REM.today_queue[0].reply.state = 'replied';
      const replied = dayPlanVisible(item);
      REM.today_queue[0].reply = {}; REM.today_queue[0].bucket = 'backlog';
      const backlog = dayPlanVisible(item); REM.today_queue = [];
      console.log(JSON.stringify({before, closed, undo, replied, backlog, removed: dayPlanVisible(item), event: dayPlanVisible({kind: 'event'})}));
    ''')
    assert result == dict(before=True, closed=False, undo=True, replied=False, backlog=False, removed=False, event=True)


def _source_band_js(script):
    names = ['sourceId', 'sourceKind', 'sessionForSource', 'sourceSummary', 'sortSources', 'sourceChannel', 'sourceLabel', 'isWebSource', 'webSource']
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', TEMPLATE.read_text(), re.S).group(0) for name in names)
    return _run_reader_js(functions + '\n' + script)


def test_source_rows_name_what_each_source_is_never_its_hash():
    """#3104: a row says the mail's subject and sender, the session's title, the file's name; the id is only a tooltip."""
    result = _source_band_js(r'''
      const REM = {source_context: {
          'outlook:16b1177e05ce': {source: 'outlook', subject: 'Re: term sheet', time: '2026-08-26T03:00:00+00:00', sender: 'ody@example.test'},
          'gmail:be63d1b297be': {source: 'gmail', subject: 'Company deck', time: '2026-11-02T01:00:00+00:00'}},
        records: [{category: 'sessions', session_id: '01a1a594-aaaa-bbbb-cccc-dddddddddddd', session_title: 'Fix the reader', session_date: '2026-09-24'}]};
      const sourceIdentity = context => context.sender ? 'Ody' : '', calendarDay = v => v.slice(0, 10);
      const rows = [
        {n: '23', text: 'outlook:16b1177e05ce — 2026-08-26'},
        {n: '122', text: 'gmail:be63d1b297be:OpenOnion-deck-v2.pptx — 2026-11-02'},
        {n: '7', text: 'codex:01a1a594-aaaa-bbbb-cccc-dddddddddddd:200924-7da282f4'},
        {n: '9', text: 'file:/Users/someone/notes/plan.md — 2026-10-01'},
        {n: '10', text: 'investigation:facts — signature block'},
        {n: '11', text: 'https://www.example.com/team/'},
        {n: '1', text: 'Business card handed over at the meetup — 2026-11-01', plain: true},
        {n: '2', text: 'file:/repo/CLAUDE.md@be1c3af9dab7a917674720f055f828989896d59d — 2026-09-04'},
        {n: '42', text: '/repo/README.md — observed 2026-09-28; high confidence'}].map(s => sourceSummary({}, s));
      console.log(JSON.stringify(rows.map(({n, kind, title, who, channel, day}) => [n, kind, title, who, channel, day])));
    ''')
    assert result == [
        ['23', 'mail', 'Re: term sheet', 'Ody', 'Outlook', '2026-08-26'],
        ['122', 'mail', 'OpenOnion-deck-v2.pptx — Company deck', '', 'Gmail', '2026-11-02'],
        ['7', 'session', 'Fix the reader', '', 'Codex', '2026-09-24'],
        ['9', 'file', 'plan.md', '', 'File', '2026-10-01'],
        ['10', 'other', 'REM investigation — signature block', '', '', ''],
        ['11', 'other', 'example.com/team', '', 'example.com', ''],  # a link's row names its site (rc35 hunt)
        ['1', 'other', 'Business card handed over at the meetup', '', '', '2026-11-01'],
        ['2', 'file', 'CLAUDE.md', '', 'File', '2026-09-04'],
        ['42', 'file', 'README.md', '', 'File', '2026-09-28']]
    assert not any(re.search(r'[0-9a-f]{12}', row[2]) for row in result)


def test_source_rows_put_the_most_cited_first_then_the_newest():
    result = _source_band_js(r'''
      const rows = [{n: '1', day: '2026-01-01'}, {n: '2', day: '2026-03-01'}, {n: '3', day: '2026-02-01'}, {n: '10', day: ''}, {n: '4', day: ''}];
      console.log(JSON.stringify(sortSources(rows, {'1': 5, '3': 5, '2': 1}).map(row => row.n)));
    ''')
    assert result == ['3', '1', '2', '4', '10']


def test_each_record_page_carries_its_investigate_button_state(tmp_path):
    """#3105: the person, organisation and project heads say Investigate, Update, Dig deeper or Up to date."""
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.write("people/alice.md", "# Alice\n\nInvestigation: mapped 2026-09-01 · not investigated yet\n")
    notebook.write("people/bob.md", "# Bob\n\n## Who they are\n- Bob builds boats. [1]\n\n## Sources\n- [1] gmail:aaaaaaaaaaaa\n\n"
                                    "Investigation: mapped 2026-09-01 · investigated 2026-10-01 (gmail)\n")
    notebook.write("decisions/x.md", "# A decision\n")
    from connectonion.rem.reader import snapshot
    records = {r["path"]: r for r in snapshot(tmp_path, local=True)["records"]}
    assert records["people/alice.md"]["investigation"]["label"] == "investigate"
    assert records["people/bob.md"]["investigation"] | {"run": None} == {
        "last": "2026-10-01", "new_mails": 0, "new_sessions": 0, "leads": 0, "label": "current",
        "cost": {"quick": None, "full": None}, "run": None, "undo": False, "rewrite": None}
    assert "investigation" not in records["decisions/x.md"]


def test_a_failed_rebuild_is_retried_at_once_when_the_install_changes(tmp_path, monkeypatch):
    """2026-11-19 (#3112): a rebuild ran while `uv tool install` was rewriting the package, failed on a missing
    reader.html, and its failure mark blocked every retry, so the reader served the old release's page. A new
    install (release or template) is a new cause: the next request rebuilds without waiting out the backoff."""
    import subprocess
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a))
    monkeypatch.setattr(reader, "snapshot", lambda root, **options: (_ for _ in ()).throw(FileNotFoundError("reader.html")))
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    with pytest.raises(FileNotFoundError):
        reader.main([str(root), "full"])
    assert reader._spawn_refresh(root, ["full"]) is False                # same install: backed off
    monkeypatch.setattr(reader, "_release", lambda: "9.9.9rc1")          # the upgrade finished
    assert reader._spawn_refresh(root, ["full"]) is True and len(started) == 1


def test_a_build_the_upgrade_broke_mid_render_is_not_backed_off(tmp_path, monkeypatch):
    """2026-11-22 (#3295): rc7 and rc8 showed the old page for 10 and 18 minutes after installing. A build was
    rendering when `uv tool install --force` removed the package (FileNotFoundError on _version.py); by the time it
    recorded its failure the new release was fully written, so the failure carried the NEW install's stamp and every
    retry waited out REBUILD_INTERVAL. A failure only counts against the install the build began with."""
    import subprocess
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a))

    def upgraded_underneath(root, **options):
        monkeypatch.setattr(reader, "_release", lambda: "9.9.9rc1")   # uv finished writing the new release meanwhile
        raise FileNotFoundError("connectonion/_version.py")
    monkeypatch.setattr(reader, "snapshot", upgraded_underneath)
    Notebook(root).write("people/bruno.md", "# Bruno Example\n")
    with pytest.raises(FileNotFoundError):
        reader.main([str(root), "full"])
    assert reader.failure(root) is None                                    # not a failure of the new install
    assert reader._spawn_refresh(root, ["full"]) is True and len(started) == 1   # rebuilt now, not in 10 minutes


def test_a_manual_build_says_when_another_build_holds_the_pages(tmp_path, monkeypatch, capsys):
    """2026-11-19 (#3112): `python -m connectonion.rem.reader ROOT live full` printed nothing and changed nothing
    while the Host's own build held the lock. It says so, and that the running build saves the pages."""
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    reader.open_snapshot(root, launch=False)
    monkeypatch.setattr(reader, "renew_idle", lambda: None, raising=False)
    with reader._building(root) as mine:
        assert mine
        reader.main([str(root), "live", "full"])
    assert "Another build is running" in capsys.readouterr().out


def test_rem_version_says_whether_a_newer_page_is_being_built(tmp_path, monkeypatch):
    """Mac review of rc30: the open page kept "正在更新…" on a current render. /rem/version now says building, so the
    page takes the line down once nothing newer is coming (clearUpdating)."""
    reader = _cached_reader(tmp_path, monkeypatch)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice Example\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    reader.cached_page(root, "live.html")
    reader.refresh(root)
    monkeypatch.setattr(reader, "_rebuild_stale", lambda root, name, version, owner=False: False)
    assert reader.latest(root)["building"] is False
    monkeypatch.setattr(reader, "_rebuild_stale", lambda root, name, version, owner=False: True)
    assert reader.latest(root)["building"] is True


def test_two_citations_on_the_same_day_are_one_chip_not_the_date_twice():
    """A fact cited twice on one day printed "11月8日 11月8日" (rc44 hunt); different days stay two chips."""
    page = TEMPLATE.read_text()
    function = re.search(r'function citeChips\(.*?\n\}', page, re.S).group(0)
    result = _run_reader_js(function + r'''
      const dates = {'1': 'Nov 8', '2': 'Nov 8', '3': 'Oct 26'};
      const byPath = path => ({path}), citationDate = (r, n) => dates[n];
      const citeChip = n => '[' + dates[n] + ']', citeRun = ns => '[' + dates[ns[0]] + ' +' + (ns.length - 1) + ']';
      console.log(JSON.stringify({same: citeChips(['1', '2'], 'projects/x.md'), other: citeChips(['1', '3'], 'projects/x.md')}));
    ''')
    assert result['same'] == '[Nov 8 +1]'
    assert result['other'] == '[Nov 8][Oct 26]'


@pytest.mark.parametrize('level, expect', [('cover', 'A sensitive item (covered)'), ('all', 'The user owes Fernhill the evidence')])
def test_a_today_line_whose_every_clause_is_labelled_says_so_and_show_all_keeps_every_word(level, expect):
    """rc44 hunt: at Cover sensitive a fully labelled open line left only "— due 9 Dec." on Today."""
    page = TEMPLATE.read_text()
    names = ['morningWords']  # the privacy helpers come with _run_reader_js
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)
    line = ('The user owes Fernhill the evidence, the answers and the calculation — “We will reply.” (2026-11-13) [sensitive] [3]; '
            '“Records follow.” (2026-11-13) [sensitive] [3] — due 2026-12-09 [sensitive] [4][5].')
    result = _run_reader_js(functions + r'''
      privacyLevel = ''' + json.dumps(level) + r''';
      const threadWords = text => text, withoutDateClutter = text => text, plainLine = text => text, capFirst = text => text;
      console.log(JSON.stringify(morningWords(''' + json.dumps(line) + r''', {path: 'orgs/fernhill.md'}, {due: '2026-12-09'})));
    ''')
    assert expect in result['words']
    assert '[sensitive]' not in result['words']


def test_scheduling_slot_buttons_respect_calendar_evidence_and_remain_editable():
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in ['slotWhat', 'schedulingQuestion', 'calendarSlotChoices', 'schedulingInputs', 'slotChoices'])
    result = _run_reader_js(functions + r"""
      const saved = '2026-10-02T06:00:00Z', read = [{at: saved, calendars: 1}];
      let now = Date.parse(saved);
      Date.now = () => now;
      const calendar = {saved_at: saved, read, errors: [],
        window: {start: '2026-10-01T00:00:00+10:00', end: '2026-10-08T09:30:00+11:00', timezone: 'Australia/Sydney'},
        events: [
          {all_day: true, start: '2026-10-05', end: '2026-10-06'},
          {start: '2026-10-01T23:00:00Z', end: '2026-10-02T07:00:00Z'},
          {start: '2026-10-05T22:15:00Z', end: '2026-10-05T23:00:00Z'}
        ]};
      const REM = {calendar};
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children, value: "", dispatchEvent() {this.oninput()}, appendChild(c) {children.push(c)},
        querySelectorAll(tag) {return children.filter(c => c.tag === tag)}, setAttribute(k,v) {this[k]=v}, focus() {}});
      const fills = {}, received = [];
      const make = what => slotChoices('【需要你：' + what + ' — date not agreed】', fills, 1, () => received.push(fills[1]));
      const row = make('meeting time'), buttons = row.querySelectorAll('button'), input = row.querySelectorAll('input')[0];
      buttons[0].onclick();
      const selected = input.value;
      input.value = 'after lunch'; input.oninput();
      const unknown = [null, {}, {...calendar, window: null}, {...calendar, window: {...calendar.window, timezone: 'Bad/Zone'}},
        {...calendar, errors: [{}]}, {...calendar, read: [{...read[0], capped: 1000}]}, {...calendar, read: []},
        {...calendar, read: [{...read[0], calendars: 0}]}, {...calendar, events: [{start: 'unknown'}]},
        {...calendar, events: undefined}].map(c => calendarSlotChoices(c));
      REM.shared = true;
      const shared = make('时间').querySelectorAll('button').length;
      REM.shared = false;
      const ordinary = ['project feedback', 'product availability', 'meeting time zone'].map(
        question => make(question).querySelectorAll('button').length);
      const alternatives = make('邮件附件 / 共享文件夹').querySelectorAll('button').map(b => b.text);
      now += 86400001; buttons[1].onclick();
      console.log(JSON.stringify({values: buttons.map(b => b.text), selected, received, unknown, shared, ordinary,
        alternatives, expired: make('时间').querySelectorAll('button').length, disabled: buttons[1].disabled}));
    """)
    assert result['values'] == ['6 October 2026 · 10:00–10:30 (Australia/Sydney)',
                                '7 October 2026 · 09:00–09:30 (Australia/Sydney)',
                                '8 October 2026 · 09:00–09:30 (Australia/Sydney)']
    assert result['selected'] == result['values'][0]
    assert result['received'] == [result['selected'], 'after lunch']
    assert all(not choices for choices in result['unknown'])
    assert result['ordinary'] == [0, 0, 0]
    assert result['disabled'] and result['expired'] == result['shared'] == 0
    assert result['alternatives'] == ['邮件附件', '共享文件夹']


def test_recommended_bot_button_names_the_colleague_and_posts_its_record():
    result = _hand_js(r"""
      const REM = {live:true, today_queue:[{key:"row", keys:["row"], recommended_bot:"bots/correspondence"}],
        active_bots:[{record:"bots/code",name:"代码高手"},{record:"bots/correspondence",name:"往来管家"}]};
      const requests = [];
      globalThis.fetch = async (url, opts) => {requests.push(JSON.parse(opts.body)); return {ok:true,json:async()=>({})};};
      const nodes = handButtons({key:"row"}, ()=>{}, el("div"), ()=>{}, "task");
      const button = nodes.find(n => n?.text === "Hand to 往来管家");
      const menu = nodes.find(n => n?.tag === "details");
      button.onclick().then(() => console.log(JSON.stringify([button.text, JSON.stringify(menu), requests[0]])));
    """)
    assert result[0] == "Hand to 往来管家"
    assert "代码高手" in result[1] and "Codex" not in result[1]
    assert result[2] == {"action": "run", "key": "row", "bot": "bots/correspondence"}


def test_a_bot_page_is_its_chat_inside_rem_in_snapshots_and_live():
    """#3726 D8: the Bots beside the conversation, the conversation read from the session, a composer that sends only
    on the live page; no OO Chat link anywhere."""
    page = TEMPLATE.read_text()
    code = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S)[0]
                     for name in ["botTitle", "botSettings", "botHome", "botSearch", "botChat", "botTasks", "botEmpty", "botComposer", "botRemote", "botMemory", "botForget"])
    result = _run_reader_js(code + r"""
      const botDrafts = new Map(), botSending = new Map(), REM = {}, card = {path:"bots/code.md", title:"Rin", text:"Notes", bot:{}};
      const botId = r => r.path.replace(/\.md$/, ""), botAvatar = () => "icon", markdown = s => s, icon = () => "i";
      const botOrder = () => 0, inCategory = () => [card], botCard = r => ({tag:"li", children:[{tag:"a", class:"bot-row",
        setAttribute(k, v) { this[k] = v; }, children:[]}], querySelector() { return this.children[0]; }});
      const el = (tag, attrs, children=[]) => ({tag,...attrs,children:children.flat(Infinity).filter(Boolean),
        replaceChildren(...more) { this.children = more; }});
      function nodes(n) {return typeof n === "object" ? [n,...n.children.flatMap(nodes)] : [];}
      let live = false, asked = [];
      const liveHere = () => live, hostPost = (...args) => { asked.push(args); return new Promise(() => {}); };
      const page = """ + json.dumps(page) + r""";
      // botRefresh is async: take it whole, with its own keyword.
      eval(page.match(/async function botRefresh\([\s\S]*?\n\}/)[0].replace("async function botRefresh", "botRefresh = async function"));
      var botRefresh;
      console.log(JSON.stringify([false,true].map(value => {
        live = value; asked = [];
        const rendered = nodes(botHome(card));
        return [rendered.some(n => n.href && String(n.href).includes("chat.openonion.ai")),
                rendered.find(n => n.tag === "textarea").disabled || false,
                rendered.find(n => n.tag === "nav")?.class, rendered.find(n => n.class === "bot-row")["aria-current"],
                asked.map(([path, body]) => [path, body.action, body.bot])];
      })));
    """)
    assert result == [[False, True, "bot-side", "page", []],
                      [False, False, "bot-side", "page", [["/rem/bots", "session", "bots/code"]]]]


def test_bot_routes_open_in_public_from_shell():
    page = TEMPLATE.read_text()
    code = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S)[0]
                     for name in ("needsDetails", "publicClosedPlace"))
    closed_places = re.search(r"const PUBLIC_CLOSED = .*", page)[0]
    assert _run_reader_js(code + closed_places + """
      const REM = {}, publicClosing = () => true;
      privacyLevel = "public";
      console.log(JSON.stringify([{view:"bots"}, {record:"bots/code.md"}].map(
        state => [!!needsDetails(state), publicClosedPlace(state)])));
    """) == [[False, ""], [False, ""]]


def test_boot_render_failure_offers_reload_and_logs_stack():
    page = TEMPLATE.read_text()
    boot = page.split("redraw: false });")[-1].split("// Offline snapshots")[0]
    result = _run_reader_js("""
      const main = {replaceChildren(node){this.node=node}}, document = {getElementById:()=>main};
      const el = (tag, attrs) => ({tag,...attrs}), reloadOnto = () => {main.reloaded=true};
      console.error = stack => main.logged=String(stack).includes("boom");
      function render(){throw Error("boom")}
      function start(){
    """ + boot + """
      } start(); main.node.onclick();
      console.log(JSON.stringify([main.node.text, main.logged, main.reloaded]));
    """)
    assert result == ["This page could not open · Reload", True, True]


def test_privacy_control_spells_out_current_level():
    page = TEMPLATE.read_text()
    words = page.split("const PRIVACY_WORDS = ")[1].split("let privacyLevel")[0]
    control = re.search(r"function renderPrivacyControl\(.*?\n\}", page, re.S)[0]
    assert _run_reader_js("const PRIVACY_WORDS = " + words + control + """
      const b = {replaceChildren(n){this.text=n.text},setAttribute(){}}, document={getElementById:()=>b};
      const el=(tag,attrs)=>attrs, privacyScope=()=>privacyLevel;
      console.log(JSON.stringify(["all","cover","public"].map(level=>{
        privacyLevel=level;renderPrivacyControl();return b.text;
      })));
    """) == ["Show all", "Cover sensitive", "Public only"]


def test_metadata_edits_add_no_lines():
    from connectonion.rem.page_runs import _added
    assert _added("# Pilot\nTags: kiln\nInvestigation: mapped\n",
                  "# Pilot [personal]\nTags: kiln, new\nInvestigation: investigated\n") == []


def test_week_changes_counts_only_logged_additions_on_visible_pages():
    script = re.search(r'function weekChanges\(\).*?\n\}', TEMPLATE.read_text(), re.S)[0]
    values = _run_reader_js(script + """
      const DAY_MS = 86400000, runTime = r => Date.parse(r.started_at), calendarDay = t => new Date(t).toISOString().slice(0, 10);
      const r = {path:'knowledge/design.md'}, stamp = {path:'knowledge/tags.md', text:'Investigation: updated 2026-12-12'};
      const listedRecords = () => [r, stamp], byPath = path => listedRecords().find(r => r.path === path);
      const byActivity = () => 0, STAMP = /^Investigation:.*$/m;
      const REM = {as_of:'2026-12-12', logs: [
        {started_at:'2026-12-12', changed:[stamp.path]},
        {started_at:'2026-12-11', added_lines:{[r.path]:2,'hidden.md':4}},
        {started_at:'2026-12-10', added_lines:{[r.path]:1}},
        {started_at:'2026-12-04', added_lines:{[r.path]:7}}
      ]};
      console.log(JSON.stringify(weekChanges()));
    """)
    assert values == [{'r': {'path': 'knowledge/design.md'}, 'day': '2026-12-11', 'count': 3}]


def test_home_keeps_this_weeks_additions_beyond_latest_twenty_reports(tmp_path):
    from datetime import timedelta, timezone
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot

    prepare(tmp_path)
    path = "knowledge/kiln.md"
    Notebook(tmp_path).write(path, "# Kiln\n\n## Findings\n- Shared the test results. [1]\n")
    now = datetime.now(timezone.utc)
    for hour in range(24):
        run = {"id": f"run_{hour:032x}", "phase": "tag", "outcome": "completed",
               "started_at": (now - timedelta(hours=hour + 1)).isoformat(), "changed": [path]}
        if hour == 22:
            run.update(phase="investigate", added_lines={path: 1})
        write_json(state_path(tmp_path, f"runs/{run['id']}.json"), run)
    for brief in (True, False):
        data = snapshot(tmp_path, today=brief)
        [record] = data["week_additions"]
        assert record["added_lines"] == {path: 1}
        assert len(data["brief_logs" if brief else "logs"]) == 20


def test_on_the_remote_link_a_bot_chat_goes_through_o_chat():
    """#3726 D8: the remote reader is a sandboxed frame in O Chat with no network. Opening a Bot asks O Chat to follow
    its session with O Chat's own chat hook, and sending hands the words to O Chat — no Host call from the frame."""
    page = TEMPLATE.read_text()
    code = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S)[0]
                     for name in ["botSettings", "botChat", "botTasks", "botEmpty", "botComposer", "botRemote",
                                  "botDraw", "botMessage", "botStepsLine", "botMemory", "botForget"])   # botRemote's match runs on through botFollow
    result = _run_reader_js(code + r"""
      const botDrafts = new Map(), botSending = new Map(), REM = {page_query: true}, card = {path:"bots/code.md", title:"Rin", text:"Notes", bot:{}};
      const posted = [], parent = {postMessage: message => posted.push(message)}, window = {addEventListener() {}};
      const botId = r => r.path.replace(/\.md$/, ""), botAvatar = () => "icon", markdown = s => s, icon = () => "i";
      const el = (tag, attrs, children=[]) => ({tag,...attrs,children:children.flat(Infinity).filter(Boolean), style: {},
        append(...more) { this.children.push(...more); }, querySelector() { return null; }, querySelectorAll() { return []; },
        replaceChildren(...more) { this.children = more; }, set oninput(f) { this._in = f; }, get oninput() { return this._in || (() => {}); }});
      function nodes(n) {return typeof n === "object" ? [n,...n.children.flatMap(nodes)] : [];}
      const liveHere = () => false, hostPost = () => { throw Error("the frame has no network"); };
      const chat = botChat(card, "Rin"), all = nodes(chat);
      const box = all.find(n => n.tag === "textarea"), send = all.find(n => n.class === "bot-send");
      box.value = "  明天下午有空吗  ";
      send.onclick().then(() => console.log(JSON.stringify([box.disabled || false, posted])));
    """)
    assert result == [False, [{"type": "oo-rem-bot", "bot": "bots/code"},
                              {"type": "oo-rem-bot-say", "bot": "bots/code", "text": "明天下午有空吗"}]]


@pytest.mark.parametrize('public', [True, False])
def test_night_outcome_keeps_details_local(tmp_path, public):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    prepare(tmp_path)
    file = state_path(tmp_path, "last-turn.json")
    write_json(file, dict(started_at="2026-12-22T01:00:00Z", result="failed", exit_code=1,
                          reason="PRIVATE_EXAMPLE", route_retry=True))
    assert 'PRIVATE_EXAMPLE' in snapshot(tmp_path, local=True)['status']['schedule_failure']['evidence']
    for live in (False, True):
        page = render(tmp_path, public_only=public, live=live)
        assert 'PRIVATE_EXAMPLE' not in page
    status = snapshot(tmp_path, public_only=public)['status']
    assert ('schedule_failure' in status) == (not public)
    assert status.get('night_outcome') == (None if public else 'failed')


@pytest.mark.parametrize('receipt,expected', [
    (dict(result='running', route_retry=True), 'retrying'),
    (dict(result='failed', failure_code='workspace_routing', route_retry=True, exit_code=1), 'route_failed_again'),
    (dict(result='failed', failure_code='workspace_routing', exit_code=1), 'route_failed'),
    (dict(result='completed', reason='No co rem next was recorded in this turn'), 'unconfirmed'),
    (dict(result='completed', accepted=1), None),
    (dict(result='timed-out', accepted=1), None),
])
def test_night_outcome_from_receipt(tmp_path, receipt, expected):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    prepare(tmp_path)
    write_json(state_path(tmp_path, "last-turn.json"), dict(receipt, started_at="2026-12-22T01:00:00Z"))
    assert snapshot(tmp_path)['status'].get('night_outcome') == expected
