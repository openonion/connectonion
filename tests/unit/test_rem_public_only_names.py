"""Both privacy buttons name the level that was chosen, and 只看公开 is safe to show someone (#4008, #4006).

隐藏标注内容 and 只看公开 share one internal level. The button read that level, so it said 只看公开 while People was
still open. At 只看公开 a chat or mail source is its channel and its date, in the row, in the mark's label and in the source
search. A place that is closed stays closed from every side: a day's page by address or by search, the questions page,
the pages connected to a person, the command palette, last night's changes and REM's own runs. Everything here is invented.
"""
import json
import re
import shutil
import subprocess

import pytest

from connectonion.rem.reader_template import read_part

SCRIPTS = {name: read_part(f"scripts/{name}.js") for name in (
    "privacy_and_theme", "i18n_and_boot", "markdown_and_tags", "page_facts_and_threads", "record_and_search", "knowledge_graph",
    "router_evidence_palette", "rail_and_settings", "orgs_skills_sessions", "waiting_and_desk", "people_and_keys")}
NAMED = {
    "privacy_and_theme": ["publicClosing", "publicClosedPlace", "publicClosedRecord", "privacyScope", "closedPagesLine", "renderPrivacyControl"],
    "i18n_and_boot": ["renderDisplayMenu"],
    "markdown_and_tags": ["sourceChannel", "sourceSender", "sourceUnnamed", "chipLabel", "citeChip", "citationId", "isWebSource"],
    "page_facts_and_threads": ["sourceId", "sourceKind", "sourceSummary", "sourceRow", "sourcesBlock", "sortSources"],
    "record_and_search": ["sectionBody", "connectedContext", "search"],
    "router_evidence_palette": ["paletteItems"],
    "knowledge_graph": ["entrySourceWords", "entrySourceRow"],
}
STUBS = r"""
const uiLanguage = 'en', t = (words, values = {}) => words.replace(/\{(\w+)\}/g, (_, key) => values[key]), entryT = t;
class Node {
  constructor(tag, attrs = {}, children = []) {
    this.tag = tag; this.attrs = { ...attrs }; this.children = []; this.dataset = { kind: attrs['data-kind'] };
    const classes = new Set((attrs.class || '').split(' '));
    this.classList = { add: (...names) => names.forEach(name => classes.add(name)),
      remove: name => classes.delete(name), contains: name => classes.has(name) }; this.hidden = false; this.append(...children);
  }
  appendChild(node) { this.append(node); return node; }
  append(...nodes) { this.children.push(...nodes.filter(node => node !== null && node !== undefined && node !== '')); }
  replaceChildren(...nodes) { this.children = []; delete this.attrs.text; this.append(...nodes); }
  setAttribute(name, value) { this.attrs[name] = value; }
  removeAttribute(name) { delete this.attrs[name]; }
  remove() {}
  querySelector() { return new Node('i'); }
  querySelectorAll() { return []; }
  get firstChild() { return new Node('a', { html: this.attrs.html }); }
  get everything() { return JSON.stringify([this.attrs, this.children.map(child => child.everything ?? child)]); }
}
const el = (tag, attrs, children) => new Node(tag, attrs, [].concat(children ?? []));
const buttons = { 'privacy-level': el('button'), 'display-menu': el('button') };
const document = { getElementById: id => buttons[id] };
const page = { path: 'projects/harbour.md', category: 'projects' };
let byPath = path => path === page.path ? page : null;
const mailbox = name => ({ name, address: name.toLowerCase() }), personByAddress = () => null, esc = String, href = () => '#', safeHref = () => null;
const fmtDate = day => day, fmtTime = fmtDate, calendarDate = fmtDate, calendarDay = time => time.slice(0, 10);
const sourceIdentity = context => sourceSender(context), sourceLabel = id => id, openEvidence = () => {};
const SOURCE_KINDS = ['mail', 'session', 'file', 'other'], SOURCE_FIRST = 10, SOURCE_FILTER_AT = 1;
const SOURCES = [{ n: '1', text: 'wechat:000000000001 — 2026-12-20 Tangerine studio visit' }, { n: '2', text: 'gmail:abc123:quillon-lease.pdf — 2026-12-19 Persimmon draft' },
  { n: '3', text: 'wechat:000000000003 — 2026-12-18 Marmalade asked for the keys' },
  { n: '4', text: 'whatsapp:61400000000@s.whatsapp.net/AB12 — 2026-12-17 Clementine sent the plan' }];
const sourceList = () => SOURCES, citationSource = (r, n) => SOURCES.find(s => s.n === n)?.text || '';
const citationDate = (r, n) => ({ 1: '2026-12-20', 2: '2026-12-19', 3: '2026-12-18', 4: '2026-12-17' })[n];
const REM = { records: [], conversations: { chat: { subject: 'Zephyrine (kiln)' } }, source_context: {
  'wechat:000000000001': { source: 'wechat', sender: 'Zephyrine', thread: 'chat', time: '2026-12-20T03:00:00Z', excerpt: 'Meet at the kiln.' },
  'whatsapp:61400000000@s.whatsapp.net/AB12': { source: 'whatsapp', sender: 'Isolde', subject: '61400000000@s.whatsapp.net', time: '2026-12-17T03:00:00Z', excerpt: 'Plan attached.' },
  'gmail:abc123:quillon-lease.pdf': { source: 'attachment', sender: 'Quillon', subject: 'Harbour maps', time: '2026-12-19T03:00:00Z', excerpt: 'Maps attached.' } } };
let privacyLevel = 'cover', privacyStarted = false;
const choose = scope => { privacyLevel = scope === 'passages' ? 'public' : scope; privacyStarted = scope === 'passages'; };
"""


def _run(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed; it runs the reader's JavaScript")
    words = SCRIPTS["privacy_and_theme"].split("const PRIVACY_WORDS = ")[1].split("let privacyLevel")[0]
    # A function is one line, or ends at a brace in the first column.
    functions = [re.search(rf"^function {name}\((?:[^\n]*\}}$|.*?^\}})", SCRIPTS[part], re.S | re.M)[0]
                 for part, names in NAMED.items() for name in names]
    closed = re.search(r"^const PUBLIC_CLOSED = .*$", SCRIPTS["privacy_and_theme"], re.M)[0]
    source = "const PRIVACY_WORDS = " + words + closed + STUBS + "\n".join(functions) + "\n"
    result = subprocess.run([node], input=source + script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_both_buttons_name_the_scope_that_was_chosen():
    seen = _run("""
      console.log(JSON.stringify(['all', 'cover', 'passages', 'public'].map(scope => {
        choose(scope); renderPrivacyControl(); renderDisplayMenu();
        const bar = buttons['privacy-level'], menu = buttons['display-menu'];
        return [bar.children[0].attrs.text, bar.attrs['aria-label'], menu.textContent, menu.attrs['aria-label']];
      })));""")
    for row, word in zip(seen, ("Show all", "Cover sensitive", "Hide labelled passages", "Public only")):
        assert row == [word, f"Privacy: {word}", word, f"Display · {word}"]


SOURCE_VIEW = """
  const view = scope => {
    choose(scope);
    const summaries = SOURCES.map(source => sourceSummary(page, source)), rows = summaries.map(summary => sourceRow(page, summary));
    return { marks: SOURCES.map(source => citeChip(source.n, page.path)), rows: rows.map(row => row.everything),
      search: rows.map(row => row.search), plain: sectionBody(page, { title: 'Sources', text: '' }).everything,
      entry: SOURCES.map(source => entrySourceRow(page, source, new Map()).everything) };
  };
"""
PRIVATE = ("Zephyrine", "Tangerine", "Marmalade", "Meet at the kiln", "Quillon", "Harbour maps", "Persimmon", "Maps attached",
           "Isolde", "61400000000", "Clementine")


def test_public_only_shows_a_message_source_as_its_channel_and_date():
    seen = _run(SOURCE_VIEW + "console.log(JSON.stringify(view('public')));")
    everything = json.dumps(seen)
    for words in PRIVATE:
        assert words.lower() not in everything.lower(), f"{words!r} is still reachable at Public only"
    assert 'aria-label="Source: WeChat, 2026-12-20"' in seen["marks"][0] and 'title="Source: WeChat, 2026-12-20"' in seen["marks"][0]
    assert "WeChat" in seen["rows"][0] and "2026-12-20" in seen["rows"][0]
    assert "WeChat" in seen["rows"][2] and "2026-12-18" in seen["rows"][2]
    assert "wechat" in seen["search"][0] and "2026-12-20" in seen["search"][0]
    assert 'aria-label="Source: Gmail, 2026-12-19"' in seen["marks"][1]
    assert 'aria-label="Source: WhatsApp, 2026-12-17"' in seen["marks"][3] and "whatsapp" in seen["search"][3]
    assert "WhatsApp" in seen["rows"][3] and "WhatsApp" in seen["entry"][3] and "2026-12-17" in seen["entry"][3]
    assert "Gmail" in seen["rows"][1] and "2026-12-19" in seen["rows"][1] and "gmail" in seen["search"][1]


@pytest.mark.parametrize("scope", ["all", "cover", "passages"])
def test_the_other_levels_still_name_the_sender_and_search_the_note(scope):
    seen = _run(SOURCE_VIEW + f"console.log(JSON.stringify(view('{scope}')));")
    if scope == "passages":
        # The private WeChat preview also disappears from titles, search and accessible labels.
        for word in ("Zephyrine", "Tangerine", "Marmalade", "Meet at the kiln", "000000000001"):
            assert word.lower() not in json.dumps(seen).lower()
        assert "Source: WeChat, 2026-12-20" in seen["marks"][0]
    else:
        assert "Source: Zephyrine, WeChat, 2026-12-20" in seen["marks"][0] and "Zephyrine" in seen["rows"][0]
        assert "tangerine" in seen["search"][0] and "marmalade" in seen["search"][2]
    assert "Isolde" in seen["marks"][3] and "clementine" in seen["search"][3]
    assert "Quillon" in seen["marks"][1] and "Harbour maps" in seen["marks"][1] and "quillon" in seen["search"][1]


def test_a_source_card_left_open_closes_when_public_only_is_chosen():
    """The card is outside the page that is redrawn; its source menu was built with the names."""
    setter = re.search(r"^function setPrivacy\(.*?^\}", SCRIPTS["privacy_and_theme"], re.S | re.M)[0]
    assert _run("""
      const PRIVACY_LEVELS = ['all', 'cover', 'passages', 'public'];
      let closed = 0, revealedPage = '';
      document.documentElement = { classList: { contains: name => name === 'hide-private' && privacyLevel === 'public' } };
      const closeEvidence = () => { closed += 1; }, applyPrivacyClasses = () => {}, privacyDefault = () => 'cover';
      """ + setter + """
      const steps = ['passages', 'public', 'public', 'cover'].map(scope => {
        setPrivacy(scope, { save: false, redraw: false });
        return closed;
      });
      console.log(JSON.stringify(steps));""") == [1, 2, 2, 3]


PLACES = """
  const OTHERS = [{ path: 'people/zephyrine.md', category: 'people', title: 'Zephyrine Marlow' }, { path: 'agenda/2026-12-24.md', category: 'agenda', title: '24 December' },
    { path: 'sessions/one.md', category: 'sessions', title: 'Rehearse the tangerine pitch' }, { path: 'keys/lab.md', category: 'keys', title: 'Persimmon lab key' },
    { path: 'devices/loft.md', category: 'devices', title: 'Loft machine' }, { path: 'orgs/tarnwick.md', category: 'orgs', title: 'Tarnwick Works' }];
  const PAGES = [page, ...OTHERS], listedRecords = () => PAGES;
  page.title = 'Harbour';
"""


def test_every_way_into_a_closed_place_is_closed_at_public_only():
    ways = [{"record": "agenda/2026-12-24.md"}, {"category": "agenda"}, {"view": "agenda"}, {"reviews": True}, {"record": "people/zephyrine.md"},
            {"record": "projects/harbour.md"}, {"query": "harbour"}, {"view": "graph"}]
    seen = _run(PLACES + f"const ways = {json.dumps(ways)};" + """
      console.log(JSON.stringify([['public', 'passages', 'cover'].map(scope => { choose(scope); return ways.map(publicClosedPlace); }),
        ['public', 'cover'].map(scope => { choose(scope); return PAGES.filter(publicClosedRecord).map(record => record.category); })]));""")
    assert seen[0] == [["today", "today", "today", "reviews", "people", "", "", ""], [""] * 8, [""] * 8]
    # What the search and the graph leave out.
    assert seen[1] == [["people", "agenda", "sessions", "keys", "devices"], []]


def test_the_command_palette_leaves_out_closed_places():
    seen = _run(PLACES + """
      const memoryCategories = () => [], graphT = t, label = t, singular = t, privacyLevels = () => [];
      const todayActions = () => [{ label: 'Draft a reply to Zephyrine' }];
      const labels = scope => { choose(scope); return paletteItems().map(item => item.label); };
      console.log(JSON.stringify([labels('public'), labels('cover')]));""")
    for title in ("Zephyrine", "tangerine", "Persimmon", "Loft"):
        assert title not in json.dumps(seen[0]) and title in json.dumps(seen[1])
    assert {"Harbour", "Tarnwick Works"} <= set(seen[0])


def test_pages_connected_to_a_name_leave_out_closed_places():
    seen = _run(PLACES + """
      const pageOf = path => PAGES.find(record => record.path === path) || null;
      byPath = pageOf;
      page.relations = OTHERS.map(other => ({ path: other.path, via: page.path, kind: 'linked' }));
      OTHERS[0].relations = [{ path: page.path, via: page.path, kind: 'linked' }];
      const nameMatches = (records, name) => records.filter(record => record.title.toLowerCase().includes(name.toLowerCase()));
      const privateTopicHidden = () => false, pageCovered = () => false, tagResolve = () => null, label = t;
      const localizedRelation = link => link, dedupeRelationSnippets = links => links;
      const names = links => links.map(link => pageOf(link.path).title).join();
      const relationCard = link => el('p', { text: names([link]) }), relationDisclosure = links => links.length ? el('p', { text: names(links) }) : null;
      const emptyState = text => el('p', { text }), identityChoices = records => el('p', { text: records.map(record => record.title).join() });
      document.documentElement = { classList: { contains: () => privacyLevel === 'public' } };
      const find = (scope, query) => {
        choose(scope);
        buttons.main = el('main');
        buttons.main.appendChild = node => buttons.main.append(node);
        search(query);
        return buttons.main.everything;
      };
      console.log(JSON.stringify(['public', 'cover'].flatMap(scope => ['connected to Zephyrine', 'connected to Harbour'].map(query => find(scope, query)))));""")
    person, project, person_before, project_before = seen
    assert "Zephyrine Marlow" not in person and "Related pages" not in person
    assert "Tarnwick Works" in project
    for title in ("Zephyrine", "24 December", "Persimmon", "Loft"):
        assert title not in project and title in project_before
    assert "Zephyrine Marlow" in person_before and "Harbour" in person_before


# The page as it is drawn: a later script replaces lastPass and the Memory changes view, so those are what is run here.
CHANGES = PLACES + """
  const pageOf = path => PAGES.find(record => record.path === path) || null;
  byPath = pageOf;
  const HOUR = 3600e3, STAMP = /updated [^\\n]*/, FAILED = /^failed/, clockNow = () => Date.parse('2026-12-22T08:00:00Z');
  const runTime = run => Date.parse(run.started_at), sourceName = String, byActivity = () => 0, sameClaim = () => false;
  const localNightDay = ms => new Date(ms).toISOString().slice(0, 10), pageName = record => record?.title || '', num = String;
  const localDatesIn = node => node, sectionHead = title => el('h2', { text: title }), emptyState = text => el('p', { text }), label = t, singular = t;
  const row = record => el('li', { text: record.title }), claimValue = (claim, record, after) => el('span', { text: after ? claim.after : claim.before });
  const refusalReason = t, runTraceOf = run => run.report ? el('pre', { text: run.report }) : null;
  let first = false, RUNS = [];
  const passRuns = () => RUNS, firstBuild = () => first;
  let lastPass = () => null, taskView = () => {};
  const say = (record, before, after) => ({ record, field: 'Status', kind: 'revised', before, after, sources: ['1'] });
  const PERSON_RUN = { started_at: '2026-12-22T01:00:00Z', outcome: 'completed', phase: 'maintain', items: 3, changed: ['people/zephyrine.md'],
    claim_changes: [say('people/zephyrine.md', 'Moving house', 'Moved to the coast')], refusals: [{ record: 'people/zephyrine.md', errors: ['Quote about the divorce'] }],
    report: 'Zephyrine wrote about the coast' };
  const PROJECT_RUN = { started_at: '2026-12-22T02:00:00Z', outcome: 'completed', phase: 'maintain', items: 1, changed: ['projects/harbour.md'],
    claim_changes: [say('projects/harbour.md', 'Planned', 'Under way')] };
  OTHERS[4].text = 'updated 2026-12-22';  // a device page with only a new date stamp
  PAGES.forEach(record => { record.text ||= ''; });
  REM.policy_changes = { policies: [{ page: 'people/zephyrine.md', flows_by_itself: ['the coast'], waits_for_you: [], waits_for_others: [] },
    { page: 'projects/harbour.md', flows_by_itself: ['the opening day'], waits_for_you: [], waits_for_others: [] }], projects: [] };
"""


def _changes(script):
    def block(part, start):
        return re.search(rf"^{re.escape(start)}\n.*?^\}}", SCRIPTS[part], re.S | re.M)[0]

    def function(part, name):
        return re.search(rf"^function {name}\(.*?^\}}", SCRIPTS[part], re.S | re.M)[0]
    live = [block("rail_and_settings", 'if (typeof lastPass === "function") {'), function("rail_and_settings", "changeCard"),
            function("waiting_and_desk", "policyChanges"), block("orgs_skills_sessions", 'if (typeof taskView === "function") {'),
            function("people_and_keys", "pageLink"), function("people_and_keys", "unwritten"), function("people_and_keys", "runItem")]
    return _run(CHANGES + "const runTrace = runTraceOf;\n" + "\n".join(live) + """
      const draw = (scope, runs) => {
        choose(scope); RUNS = runs;
        buttons.main = el('main');
        buttons.main.appendChild = node => buttons.main.append(node);
        taskView('changes');
        return buttons.main.everything;
      };
    """ + script)


def test_memory_changes_leaves_out_pages_of_closed_places():
    public, cover = _changes("console.log(JSON.stringify(['public', 'cover'].map(scope => draw(scope, [PERSON_RUN, PROJECT_RUN]))));")
    for words in ("Zephyrine", "Moved to the coast", "Moving house", "Loft machine", "the coast"):
        assert words not in public and words in cover, words
    for words in ("Harbour", "Under way", "Planned", "the opening day"):
        assert words in public and words in cover, words
    assert "2 changed pages are in sections that are closed at Public only." in public and "closed at Public only" not in cover


def test_a_night_that_only_changed_closed_places_says_so_and_not_that_nothing_changed():
    person, nothing = _changes("OTHERS[4].text = ''; console.log(JSON.stringify([[PERSON_RUN], [{ ...PROJECT_RUN, changed: [], claim_changes: [] }]]"
                               ".map(runs => draw('public', runs))));")
    assert "1 changed page is in a section that is closed at Public only." in person and "No page content changed" not in person
    assert "No page content changed last night" in nothing


def test_a_run_names_no_page_of_a_closed_place_at_public_only():
    public, cover, project = _changes("""console.log(JSON.stringify([['public', PERSON_RUN], ['cover', PERSON_RUN], ['public', PROJECT_RUN]]
      .map(([scope, run]) => { choose(scope); return runItem(run).everything; })));""")
    for words in ("Zephyrine", "zephyrine", "divorce", "coast"):
        assert words not in public and words in cover, words
    assert "Harbour" in project and "maintain" in public
