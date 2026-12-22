"""Both privacy buttons name the level that was chosen, and 只看公开 shows no WeChat names (#4008, #4006).

隐藏标注内容 and 只看公开 share one internal level. The button read that level, so it said 只看公开 while People was
still open. REM knows a WeChat contact by the owner's own remark or a nickname; at 只看公开 a WeChat source is its
channel and its date, in the row, in the mark's label and in the source search. Everything here is invented.
"""
import json
import re
import shutil
import subprocess

import pytest

from connectonion.rem.reader_template import read_part

SCRIPTS = {name: read_part(f"scripts/{name}.js") for name in (
    "privacy_and_theme", "i18n_and_boot", "markdown_and_tags", "page_facts_and_threads", "record_and_search", "knowledge_graph")}
NAMED = {
    "privacy_and_theme": ["publicClosing", "privacyScope", "renderPrivacyControl"],
    "i18n_and_boot": ["renderDisplayMenu"],
    "markdown_and_tags": ["sourceChannel", "sourceSender", "chipLabel", "citeChip", "citationId", "isWebSource"],
    "page_facts_and_threads": ["sourceId", "sourceKind", "sourceSummary", "sourceRow", "sourcesBlock", "sortSources"],
    "record_and_search": ["sectionBody"],
    "knowledge_graph": ["entrySourceWords", "entrySourceRow"],
}
STUBS = r"""
const uiLanguage = 'en', t = (words, values = {}) => words.replace(/\{(\w+)\}/g, (_, key) => values[key]), entryT = t;
class Node {
  constructor(tag, attrs = {}, children = []) {
    this.tag = tag; this.attrs = { ...attrs }; this.children = []; this.dataset = { kind: attrs['data-kind'] };
    this.classList = { add: () => {}, contains: () => false }; this.hidden = false; this.append(...children);
  }
  append(...nodes) { this.children.push(...nodes.filter(node => node !== null && node !== undefined && node !== '')); }
  replaceChildren(...nodes) { this.children = []; delete this.attrs.text; this.append(...nodes); }
  setAttribute(name, value) { this.attrs[name] = value; }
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
const byPath = path => path === page.path ? page : null, mailbox = name => ({ name, address: name.toLowerCase() }), personByAddress = () => null, esc = String, href = () => '#', safeHref = () => null;
const fmtDate = day => day, fmtTime = fmtDate, calendarDate = fmtDate, calendarDay = time => time.slice(0, 10);
const sourceIdentity = context => sourceSender(context), sourceLabel = id => id, openEvidence = () => {};
const SOURCE_KINDS = ['mail', 'session', 'file', 'other'], SOURCE_FIRST = 10, SOURCE_FILTER_AT = 1;
const SOURCES = [{ n: '1', text: 'wechat:000000000001 — 2026-12-20 Tangerine studio visit' }, { n: '2', text: 'gmail:abc123 — 2026-12-19' },
  { n: '3', text: 'wechat:000000000003 — 2026-12-18 Marmalade asked for the keys' }];
const sourceList = () => SOURCES, citationSource = (r, n) => SOURCES.find(s => s.n === n)?.text || '';
const citationDate = (r, n) => ({ 1: '2026-12-20', 2: '2026-12-19', 3: '2026-12-18' })[n];
const REM = { records: [], conversations: { chat: { subject: 'Zephyrine (kiln)' } }, source_context: {
  'wechat:000000000001': { source: 'wechat', sender: 'Zephyrine', thread: 'chat', time: '2026-12-20T03:00:00Z', excerpt: 'Meet at the kiln.' },
  'gmail:abc123': { source: 'gmail', sender: 'Quillon', subject: 'Harbour maps', time: '2026-12-19T03:00:00Z', excerpt: 'Maps attached.' } } };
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
    source = "const PRIVACY_WORDS = " + words + STUBS + "\n".join(functions) + "\n"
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
PRIVATE = ("Zephyrine", "Tangerine", "Marmalade", "Meet at the kiln")


def test_public_only_shows_a_wechat_source_as_its_channel_and_date():
    seen = _run(SOURCE_VIEW + "console.log(JSON.stringify(view('public')));")
    everything = json.dumps(seen)
    for words in PRIVATE:
        assert words.lower() not in everything.lower(), f"{words!r} is still reachable at Public only"
    assert 'aria-label="Source: WeChat, 2026-12-20"' in seen["marks"][0] and 'title="Source: WeChat, 2026-12-20"' in seen["marks"][0]
    assert "WeChat" in seen["rows"][0] and "2026-12-20" in seen["rows"][0]
    assert "WeChat" in seen["rows"][2] and "2026-12-18" in seen["rows"][2]
    assert "wechat" in seen["search"][0] and "2026-12-20" in seen["search"][0]
    # A mail source is not part of this: it still says who and what.
    assert "Source: Quillon, Gmail, 2026-12-19" in seen["marks"][1] and "harbour maps" in seen["search"][1]


@pytest.mark.parametrize("scope", ["all", "cover", "passages"])
def test_the_other_levels_still_name_the_sender_and_search_the_note(scope):
    seen = _run(SOURCE_VIEW + f"console.log(JSON.stringify(view('{scope}')));")
    assert "Source: Zephyrine, WeChat, 2026-12-20" in seen["marks"][0] and "Zephyrine" in seen["rows"][0]
    assert "tangerine" in seen["search"][0] and "marmalade" in seen["search"][2]


def test_a_source_card_left_open_closes_when_public_only_is_chosen():
    """The card is outside the page that is redrawn; its source menu was built with the names."""
    setter = re.search(r"^function setPrivacy\(.*?^\}", SCRIPTS["privacy_and_theme"], re.S | re.M)[0]
    assert _run("""
      const PRIVACY_LEVELS = ['all', 'cover', 'passages', 'public'];
      let closed = 0, revealedPage = '';
      const closeEvidence = () => { closed += 1; }, applyPrivacyClasses = () => {}, privacyDefault = () => 'cover';
      """ + setter + """
      const steps = ['passages', 'public', 'public', 'cover'].map(scope => {
        setPrivacy(scope, { save: false, redraw: false });
        return closed;
      });
      console.log(JSON.stringify(steps));""") == [0, 1, 1, 1]
