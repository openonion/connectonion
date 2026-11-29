"""Organisation records with mapped placeholders and sparse mail, using invented data."""
import json
import re

import pytest

from test_rem_org_ui_integration import TEMPLATE, run_js


DOM = r'''
const el = (tag, attrs = {}, children = []) => ({tag, ...attrs,
  children: children.filter(child => child != null),
  append(...nodes) { this.children.push(...nodes); }});
let uiLanguage = 'en';
const orgT = (text, values={}) => text.replace(/\{(\w+)\}/g, (_,key)=>values[key]);
const t = orgT;
const pageName = page => page.title;  // course/team codes: tested in the browser
const singular = category => ({orgs: 'Organisation', projects: 'Project', knowledge: 'Topic'})[category] || category;
const orgProse = text => text || null;
'''

PLACEHOLDERS = ['Unknown — not investigated yet.', '未知 — 尚未调查。',
                'Unknown — 尚未调查', '未知  ——  尚未 调查；［W2］']


def org_js(names, script):
    declarations = '\n'.join(re.search(r'^const ' + name + r' = .*?;$', TEMPLATE.read_text(), re.M)[0]
                             for name in ['UNFILLED_LEAD', 'UNFILLED_LINE'])
    return run_js(['orgSummary', *names], declarations + script)


@pytest.mark.parametrize('summary', PLACEHOLDERS)
def test_mapped_org_opening_says_nothing_rather_than_a_placeholder(summary):
    # #3090: the opening is one sentence of state. A mapped page with only a placeholder has none, so the page
    # opens on its name; the people and the dates are said once below (facts and the people rows), not recited here.
    result = org_js(['orgOpening', 'orgSentence', 'stripStaleOrgPeopleCount', 'orgRelation', 'orgFactRows'], DOM + r'''
      const known = () => ({summary: SUMMARY, intro: SUMMARY, kept: [], last: '2026-03-04'});
      const facts = () => ({first: '2025-02-03'}), orgWebsite = () => null;
      const orgFact = () => '', parseFacts = () => new Map();
      const plainLine = x => x, privatePassages = x => x, firstSentence = x => x;
      const calendarDate = x => x, MECHANICAL = new Set();
      const v = {r:{}, events:[], people:[{title:'Fern Vale'}], first:'2025-02-03', last:'2026-03-04'};
      console.log(JSON.stringify({opening:orgOpening(v), rows:orgFactRows(v, new Set())}));
    '''.replace('SUMMARY', json.dumps(summary)))
    assert result['opening'] is None
    assert [(label, node['text'], node['class']) for label, node in result['rows']] == [
        ('First contact', '2025-02-03', 'val derived'), ('Last contact', '2026-03-04', 'val derived')]
    assert summary not in str(result)


def test_org_opening_is_one_sentence_and_recites_no_counts_names_or_dates():
    result = org_js(['orgOpening', 'orgSentence', 'stripStaleOrgPeopleCount', 'orgRelation', 'firstSentence'], DOM + r'''
      const known = () => ({summary: 'Cedar Works builds survey instruments (3 people). It moved to Harbour in 2024.', intro: '', kept: [], last: '2026-03-04'});
      const facts = () => ({first: '2025-02-03'}), orgFact = () => '', parseFacts = () => new Map();
      const plainLine = x => x, privatePassages = x => x, MECHANICAL = new Set();
      console.log(JSON.stringify(orgOpening({r:{}, events:[], people:[{title:'Fern Vale'}], first:'2025-02-03', last:'2026-03-04'})));
    ''')
    assert result['class'] == 'ov-sub ov-opening'
    assert result['children'] == ['Cedar Works builds survey instruments.']


@pytest.mark.parametrize('source', ['org', 'person', 'mail', 'index', 'none'])
def test_mapped_org_first_contact_uses_what_is_recorded_without_history(source):
    result = org_js(['orgFirstContact', 'orgFactRows', 'orgFact', 'facts', 'parseFacts', 'topLevelParts', 'rawSection'], DOM + r'''
      const SOURCE = __SOURCE__, COMMENT = /<!--[\s\S]*?-->/g;
      const FACTS = new Map(), PARSED_FACTS = new Map();
      const org = {path:'orgs/cedar.md', text:'# Cedar Works\n\n## Facts\n- Website: Unknown'};
      const person = {path:'people/fern.md', title:'Fern Vale', text:'# Fern Vale\n\n## Facts\n- Email: fern@cedar.example'};
      if (SOURCE === 'org') org.text += '\n- First contact: 2024-01-01';
      if (SOURCE === 'person') person.text += '\n- First contact: 2024-01-01';
      if (SOURCE === 'mail') person.mail = {first:'2024-01-01'};
      if (SOURCE === 'index') person.index = {first_contact:'2024-01-01'};
      const known = () => ({summary:'', last:''}), section = () => null;
      const historyItems = () => [], listItems = () => [], threads = () => ({items:[],calm:false});
      const plainLine = x => x, plainValue = x => x, orgRelation = () => '', orgLast = () => '';
      const calendarDate = x => x, orgWebsite = () => null;
      const v = {r:org, events:[], people:[person]};
      v.first = orgFirstContact(v);
      console.log(JSON.stringify({first:v.first, rows:orgFactRows(v, new Set())}));
    '''.replace('__SOURCE__', json.dumps(source)))
    assert result['first'] == ('' if source == 'none' else '2024-01-01')
    # The date is a fact row, marked as read from the people there; with none recorded there is no row.
    assert [(label, node['text']) for label, node in result['rows']] == ([] if source == 'none' else [('First contact', '2024-01-01')])


@pytest.mark.parametrize('summary', PLACEHOLDERS)
def test_mapped_connection_is_just_its_linked_name(summary):
    result = org_js(['orgConnections'], DOM + r'''
      const known = () => ({summary: SUMMARY}), href = r => '#' + r.path;
      const unit = {path:'orgs/field.md',title:'Field studio',category:'orgs'};
      const byPath = () => unit, orgHidden = () => false;
      console.log(JSON.stringify(orgConnections({r:{path:'orgs/root.md',organisations:[unit.path]}})));
    '''.replace('SUMMARY', json.dumps(summary)))
    # #3397: a connection with no written reason says only how the pages meet, never a placeholder or another page's summary.
    row = result['children'][1]['children']
    assert row[0] == {'tag': 'a', 'href': '#orgs/field.md', 'text': 'Field studio', 'children': []}
    assert row[2]['class'] == 'ov-conn-kind' and row[2]['text'] == 'Organisation · Mentioned on this page'
    assert summary not in str(row)


@pytest.mark.parametrize('summary', PLACEHOLDERS)
def test_org_list_sentence_and_fact_rows_skip_placeholder_summaries(summary):
    result = org_js(['orgListRow', 'orgFactRows'], DOM + r'''
      const orgHidden = () => false, orgName = r => r.title, orgActivity = () => null;
      const orgFact = (r,key) => key === 'What they do' ? SUMMARY : '';
      const orgRelation = () => SUMMARY, orgWebsite = () => null, href = () => '#org';
      const plainLine = x => x, calendarDate = x => x;
      const parseFacts = () => new Map([['What they do',[{value:SUMMARY}]]]);
      const row = orgListRow({r:{title:'Cedar Works'},people:[],last:'',pages:[]});
      console.log(JSON.stringify({summary:row.summary,rows:orgFactRows({r:{},people:[]}, new Set())}));
    '''.replace('SUMMARY', json.dumps(summary)))
    assert result['summary'] == ''
    assert result['rows'] == [], result


def record_js(script, functions=()):
    """Use the actual page, translation and fact adapters rather than summary stubs."""
    page = TEMPLATE.read_text()
    constants = '\n'.join(re.search(r'^const ' + name + r' = .*?;$', page, re.M)[0]
                          for name in ['UNKNOWN_LINE', 'MECHANICAL', 'PLACEHOLDER', 'STAMP', 'COMMENT'])
    return org_js(['known', 'facts', 'section', 'plainLine', 'pageWords', 'rawSection', 'parseFacts', 'topLevelParts',
                   'swapLanguage', 'orgFact', 'orgRelation', 'firstSentence', 'orgListRow',
                   'orgOpening', 'orgSentence', 'stripStaleOrgPeopleCount', 'orgConnections', 'orgFactRows', 'orgWebsite',
                   'privatePassages', 'unlabelled', 'mendCuts', 'hasPrivacy', *functions],
                  constants + DOM + r'''
      const KNOWN = new Map(), FACTS = new Map(), PARSED_FACTS = new Map(), SESSION_TEXT = new Map();
      const splitTrailers = text => ({body:text}), youify = text => text;
      const historyItems = () => [], listItems = () => [], threads = () => ({items:[],calm:false});
      const plainValue = text => plainLine(text);
      const privateFallback = node => node;
      const inline = text => text, orgHidden = () => false, orgActivity = () => null;
      const orgName = r => r.title, orgLast = () => '', href = r => '#' + r.path;
      const calendarDate = text => text;
    ''' + script)


def browser_script(function):
    """Execute the browser's setup verbatim so Node checks the same records and mutations."""
    import ast

    directory = TEMPLATE.parents[2] / 'tests/e2e/cli'
    if function == 'SETUP':
        tree = ast.parse((directory / 'test_rem_org_list_browser.py').read_text())
        return next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == 'SETUP' for target in node.targets))
    tree = ast.parse((directory / 'test_rem_org_real_browser.py').read_text())
    test = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == function)
    return next(node.args[0].value for node in ast.walk(test) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute) and node.func.attr == 'evaluate')


@pytest.mark.parametrize('source', ['lead', 'who', 'relationship', 'what', 'to-you', 'model-to-you', 'model-what'])
@pytest.mark.parametrize('stored', [False, True], ids=['page-en', 'cached-zh'])
def test_org_placeholder_browser_fixture_keeps_only_known_website(source, stored):
    result = record_js(r'''
      const REM = {records:[]}, byPath = path => REM.records.find(r => r.path === path);
      const readerStorage = () => {}, closeEvidence = () => {};
      const render = () => { for (const r of REM.records) swapLanguage(r, uiLanguage === 'en' ? '' : uiLanguage); };
      (SETUP)();
      (INJECT)({source:SOURCE,stored:STORED});
      const r = byPath('orgs/cedar.md'), people = r.people.map(byPath);
      console.log(JSON.stringify({summary:orgListRow({r,people}).summary,rows:orgFactRows({r,people}, new Set())}));
    '''.replace('SETUP', browser_script('SETUP'))
       .replace('INJECT', browser_script('test_org_placeholder_paths_say_nothing_in_source_and_cached_translation'))
       .replace('SOURCE', json.dumps(source)).replace('STORED', json.dumps(stored)), ['setInterfaceLanguage'])
    assert result['summary'] == ''
    assert [label for label, _ in result['rows']] == ['Website']
    assert result['rows'][0][1]['href'] == 'https://cedar.example'


@pytest.mark.parametrize('summary', PLACEHOLDERS)
@pytest.mark.parametrize('source', ['lead', 'who', 'relationship', 'what', 'to-you', 'model-to-you', 'model-what'])
@pytest.mark.parametrize('stored', [False, True], ids=['page', 'translation-store'])
def test_org_summary_paths_reject_placeholders_before_rendering(summary, source, stored):
    result = record_js(r'''
      const summary = SUMMARY, source = SOURCE;
      const sections = {who:'Who they are', relationship:'Our relationship'};
      const fields = {what:'What they do', 'to-you':'To you'};
      const text = '# Field team\n\n' + (source === 'lead' ? summary
        : sections[source] ? '## ' + sections[source] + '\n- ' + summary
        : fields[source] ? '## Facts\n- ' + fields[source] + ': ' + summary : '');
      const r = {path:'orgs/field.md',title:'Field team',category:'orgs',written:false,
        text:STORED ? '# Field team\n\nSource-only description.' : text};
      if (source === 'model-to-you') r.to_you = summary;
      if (source === 'model-what') r.facts = {'What they do':[{value:summary}]};
      if (STORED) { r.translations = {zh:text}; swapLanguage(r,'zh'); }
      const row = orgListRow({r,people:[],pages:[]}), byPath = () => r;
      console.log(JSON.stringify({summary:row.summary,
        opening:orgOpening({r,people:[],events:[]}), rows:orgFactRows({r,people:[]}, new Set()),
        connections:orgConnections({r:{path:'orgs/root.md',organisations:[r.path]}})}));
    '''.replace('SUMMARY', json.dumps(summary)).replace('SOURCE', json.dumps(source))
       .replace('STORED', json.dumps(stored)))
    # The list row has no sentence (a row with nothing known says nothing: no dash stands in), the page
    # opens on its name alone, and no fact row is made from the placeholder.
    assert result['summary'] == '', result
    assert result['opening'] is None
    assert result['rows'] == []
    row = result['connections']['children'][1]['children']
    assert row[0]['tag'] == 'a' and row[2]['class'] == 'ov-conn-kind' and summary not in str(row)


@pytest.mark.parametrize('summary', ['Unknown — not verified. The team supports field research.',
                                     '未知 — 尚未调查。团队已经提供场地。'])
def test_org_summary_keeps_findings_after_an_unknown(summary):
    assert org_js([], 'console.log(JSON.stringify(orgSummary(' + json.dumps(summary) + ')));') == summary


def test_org_relation_reads_the_translated_to_you_fact_before_the_source_adapter():
    result = record_js(r'''
      const r = {path:'orgs/field.md',title:'Field team',category:'orgs',
        text:'# Field team',to_you:'Your research partner',
        translations:{zh:'# Field team\n\n## Facts\n- To you: 你的研究伙伴'}};
      swapLanguage(r,'zh');
      console.log(JSON.stringify(orgListRow({r,people:[],pages:[]}).summary));
    ''')
    assert result == '你的研究伙伴'


def test_org_relation_keeps_labelled_passages_when_reading_the_to_you_fact():
    summary = 'Research partner; acquisition discussion [sensitive]; supports field studies'
    result = record_js(r'''
      const r = {path:'orgs/field.md',title:'Field team',category:'orgs',
        text:'# Field team\n\n## Facts\n- To you: ' + SUMMARY, to_you:SUMMARY};
      console.log(JSON.stringify(orgRelation(r)));
    '''.replace('SUMMARY', json.dumps(summary)))
    assert result == summary


def test_org_summary_filters_each_fact_before_joining_supported_values():
    result = record_js(r'''
      const r = {path:'orgs/field.md',title:'Field team',category:'orgs',
        text:'# Field team\n\n## Facts\n- What they do: 未知 — 尚未调查; Supports field research'};
      console.log(JSON.stringify({row:orgListRow({r,people:[],pages:[]}).summary,opening:orgOpening({r,people:[],events:[]})}));
    ''')
    assert result['row'] == 'Supports field research'
    assert '尚未调查' not in str(result['opening'])


@pytest.mark.parametrize('location', ['47 Lantern Avenue, Suite 820, Port Alder, OR 97000, Fictionland（邮件签名）。',
                                     'Port Alder (mail footer)'])
def test_org_location_keeps_free_text_and_qualifiers_on_the_page(location):
    # The list no longer has a location column (#3090); the page's Location fact is the whole written text.
    # The browser test of the same injection reads it from the page's fact list.
    result = record_js(r'''
      const REM = {records:[]}, byPath = path => REM.records.find(r => r.path === path);
      const readerStorage = () => {}, closeEvidence = () => {};
      const render = () => { for (const r of REM.records) swapLanguage(r, uiLanguage === 'en' ? '' : uiLanguage); };
      (SETUP)();
      (INJECT)(LOCATION);
      console.log(JSON.stringify(orgFact(byPath('orgs/cedar.md'), 'Location')));
    '''.replace('SETUP', browser_script('SETUP'))
       .replace('INJECT', browser_script('test_long_org_location_is_whole_on_the_page'))
       .replace('LOCATION', json.dumps(location)), ['setInterfaceLanguage'])
    assert result == location


def test_org_list_sentence_is_two_lines_at_most_at_every_width():
    css = re.sub(r'/\*.*?\*/', '', TEMPLATE.read_text(), flags=re.S)
    rule = re.search(r'^\s*\.org-say \{([^}]*)\}', css, re.M)[1]
    assert '-webkit-line-clamp: 2' in rule and 'overflow: hidden' in rule
    # one rule for both widths: no media query restyles the sentence
    assert len(re.findall(r'\.org-say\b[^{]*\{', css)) == 1


LIST = r'''
  const REM = {as_of:'2026-10-01T12:00:00+00:00'}, DAY_MS = 86400000;
  const calendarDay = iso => iso.slice(0, 10), calendarDate = day => day, uiLocale = () => 'en-US';
  const daysSince = day => Math.floor((Date.parse('2026-10-01') - Date.parse(day)) / DAY_MS);
  const orgHidden = r => !!r.hidden, orgName = r => r.title, href = r => '#' + r.path;
  const row = (title, last, people = 0, more = {}) => ({r:{title, path:'orgs/' + title}, last, people:Array(people).fill({}),
    summary:'', units:[], rel:null, text:title.toLowerCase(), ...more});
'''


def test_zero_mail_activity_draws_no_strip_and_never_reorders_the_list():
    # The old table drew a dash for no mail and let a column sort push it last. Now nothing is drawn, and the
    # one order is last contact, then people: mail volume is the strip's to say, not the order's.
    result = run_js(['orgStrip', 'orgMonths', 'orgHeat', 'orgListOrder'], DOM + LIST + r'''
      const quiet = {weekly_messages:Array(52).fill(0), messages_90d:0};
      const rows = [row('Quiet unit', '2026-09-01', 1, {rel:quiet}), row('Busy', '2026-08-01', 1, {rel:{weekly_messages:Array(52).fill(7)}}),
        row('Mapped', '', 9), row('Active', '2026-09-01', 4)];
      console.log(JSON.stringify({quiet:orgStrip(quiet, 0, 'Quiet unit'), mapped:orgStrip(null, 0, 'Mapped'),
        order:[...rows].sort(orgListOrder).map(d => d.r.title)}));
    ''')
    assert result['quiet'] is None and result['mapped'] is None
    assert result['order'] == ['Active', 'Quiet unit', 'Busy', 'Mapped']


def test_contact_strip_is_twelve_months_on_the_shared_scale_and_says_each_count_in_words():
    result = run_js(['orgStrip', 'orgMonths', 'orgHeat', 'orgScale'], DOM + LIST + r'''
      const busy = {weekly_messages:Array(52).fill(0).map((_, i) => i === 51 ? 40 : 0)};
      const calm = {weekly_messages:Array(52).fill(0).map((_, i) => i === 51 ? 10 : i === 0 ? 1 : 0)};
      const scale = orgScale([{rel:busy}, {rel:calm}, {rel:null}]);
      console.log(JSON.stringify({scale, busy:orgStrip(busy, scale, 'Busy'), calm:orgStrip(calm, scale, 'Calm'), alone:orgStrip(calm, 0, 'Calm')}));
    ''')
    assert result['scale'] == 40
    heat = lambda strip: [cell['data-heat'] for cell in strip['children']]
    assert len(result['busy']['children']) == 12
    assert heat(result['busy']) == ['0'] * 11 + ['4']
    # 10 of the page's busiest 40 is the lightest step that still says "some"; drawn alone it would be the darkest.
    assert heat(result['calm']) == ['1'] + ['0'] * 10 + ['1']
    assert heat(result['alone'])[-1] == '4'
    assert result['calm']['aria-label'] == 'Messages with Calm over the last 12 months: 11'
    last, first, empty = result['calm']['children'][-1], result['calm']['children'][0], result['calm']['children'][5]
    assert last['title'] == last['aria-label'] and last['title'].endswith(': 10 messages') and last['data-count'] == '10'
    assert first['title'].endswith(': 1 message') and empty['title'].endswith(': no messages')
    assert '2026' in last['title'] and '2025' in first['title']


def test_list_has_three_worded_bands_newest_first_and_folds_bare_names_into_a_run():
    result = run_js(['orgListPlan', 'orgBand', 'orgThin', 'orgListOrder'], DOM + LIST + r'''
      const ORG_BANDS = [["recent"], ["year"], ["older"]];
      const rows = [row('Old', '2024-03-01', 2), row('Week', '2026-09-28', 1), row('Edge', '2026-09-01', 1), row('Edge crowd', '2026-09-01', 5),
        row('Spring', '2026-03-01', 3), row('Year edge', '2025-10-01', 1), row('Year past', '2025-09-30', 1), row('Mapped', '', 4),
        row('Zeta bare', ''), row('Alpha bare', ''), row('Said', '', 0, {summary:'Makes kilns.'}), row('Parent', '', 0, {units:[{}]}),
        row('Private', '', 0, {r:{title:'Private', path:'orgs/p', hidden:true}})];
      const plan = orgListPlan(rows, '');
      console.log(JSON.stringify({shown:plan.shown, bands:plan.bands.map(([band, inBand]) => [band[0], inBand.map(d => d.r.title)]),
        thin:plan.thin.map(d => d.r.title), found:orgListPlan(rows, '  EDGE ').bands.map(([, inBand]) => inBand.map(d => d.r.title)),
        none:orgListPlan(rows, 'no-such-name').shown}));
    ''')
    assert result['shown'] == 13
    assert result['bands'] == [
        ['recent', ['Week', 'Edge crowd', 'Edge']],                      # 30 days ago is still inside; more people first on a tie
        ['year', ['Spring', 'Year edge']],                               # 365 days ago is the edge
        ['older', ['Year past', 'Old', 'Mapped', 'Parent', 'Private', 'Said']]]  # dated first, then no contact on record
    # Only a name: no people, no sentence, no contact, no units. A private page is never folded away.
    assert result['thin'] == ['Alpha bare', 'Zeta bare']
    assert result['found'] == [['Edge crowd', 'Edge'], ['Year edge'], []]
    assert result['none'] == 0


def test_list_row_words_say_people_and_last_contact_and_never_a_dash():
    result = run_js(['orgMetaWords', 'orgUnitLine'], DOM + LIST + r'''
      const units = n => Array.from({length:n}, (_, i) => ({title:'Unit ' + (i + 1), path:'orgs/u' + (i + 1)}));
      console.log(JSON.stringify({words:[row('A', '2026-09-30', 12), row('B', '2026-09-30', 1), row('C', '', 3), row('D', '2026-09-30'), row('E', '')].map(orgMetaWords),
        none:orgUnitLine(row('A', '')), few:orgUnitLine(row('A', '', 0, {units:units(2)})), many:orgUnitLine(row('A', '', 0, {units:units(8)}))}));
    ''')
    assert result['words'] == ['12 people · last contact 2026-09-30', '1 person · last contact 2026-09-30',
                               '3 people · no contact on record', 'last contact 2026-09-30', 'no contact on record']
    assert result['none'] is None
    few = result['few']['children']
    assert [c for c in few if isinstance(c, str)] == ['Includes ', '', ', ', '']
    assert [(c['text'], c['href']) for c in few if not isinstance(c, str)] == [('Unit 1', '#orgs/u1'), ('Unit 2', '#orgs/u2')]
    many = result['many']['children']
    assert [c['text'] for c in many if not isinstance(c, str)] == ['Unit %d' % n for n in range(1, 7)]
    assert many[-1] == ', and 2 more'
    assert '—' not in str(result)


def test_the_one_filter_matches_name_people_units_and_domain_and_no_kind_is_invented():
    # The kind chips are gone with the table (#3090). What they guarded stays true: a page with no kind is
    # given none, and it is still found by the one filter field.
    result = run_js(['orgListRow', 'orgListPlan', 'orgBand', 'orgThin', 'orgListOrder'], DOM + LIST + r'''
      const ORG_BANDS = [["recent"], ["year"], ["older"]];
      const orgActivity = () => null, orgFact = () => '', orgRelation = () => 'your survey partner';
      const orgSummary = text => text, orgWebsite = (r, people) => r.site ? {url:'https://www.' + r.site + '/about'} : null;
      const cedar = {title:'Cedar Works', path:'orgs/cedar', domain:'cedar.example', site:'cedarworks.example'};
      const rows = [orgListRow({r:cedar, people:[{title:'Fern Vale'}], units:['Field team'], last:'2026-09-30', pages:[cedar]}),
        orgListRow({r:{title:'Hidden Co', path:'orgs/h', hidden:true, domain:'secret.example', site:'secret.example'}, people:[{title:'Ivy Stone'}], units:[], last:'2026-09-30', pages:[]})];
      for (const d of rows) d.units = [];
      const names = query => orgListPlan(rows, query).bands.flatMap(([, inBand]) => inBand.map(d => d.r.title));
      console.log(JSON.stringify({kind:'kind' in cedar, found:['cedar', 'fern', 'field team', 'cedar.example', 'survey', 'cedarworks.example/about', 'hidden', 'ivy', 'secret'].map(names)}));
    ''')
    assert result['kind'] is False
    assert result['found'][:6] == [['Cedar Works']] * 6
    # A private page is found by its name only: nothing behind the lock is searchable.
    assert result['found'][6:] == [['Hidden Co'], [], []]
