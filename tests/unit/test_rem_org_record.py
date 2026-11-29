"""Organisation records never project the owner's task queue (#3036)."""
import json

import pytest

from test_rem_org_ui_integration import run_js


DOM = r'''
const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children,
  append(...nodes) { this.children.push(...nodes); },
  appendChild(node) { this.children.push(node); },
  get childElementCount() { return this.children.length; }});
const pageName = page => page.title;  // course/team codes: tested in the browser
const orgT = text => text, t = text => text;
const orgSummary = text => text || '';
'''


def test_org_list_is_one_contact_order_without_waiting_groups():
    result = run_js(['peopleOrder'], r'''
      const uiLanguage = 'en', byTwoWay = () => 0;
      const rows = [{r: {}, keys:{last:'2026-01-01'}}, {r:{}, keys:{last:'2026-11-01'}}, {r:{},keys:{last:null}}];
      rows.sort(peopleOrder({key:'last'}, true));
      console.log(JSON.stringify(rows.map(d=>d.keys.last)));
    ''')
    assert result == ['2026-11-01', '2026-01-01', None]


def test_org_row_shows_relationship_instead_of_an_overdue_task():
    result = run_js(['orgListRow', 'orgMetaWords'], r'''
      const orgHidden = () => false, orgFact = () => '', orgRelation = () => 'Research partner';
      const orgSummary = text => text || '', calendarDate = day => day;
      const orgT = (key, values = {}) => key.replace(/\{(\w+)\}/g, (_, k) => values[k]);
      const orgActivity = () => null, orgWebsite = () => null, orgName = r => r.title;
      const row = orgListRow({r:{title:'Fernhill', obligations:[{text:'Send the report', due:'2026-01-01'}]}, people:[], last:'2026-11-01', pages:[]});
      console.log(JSON.stringify({...row, words:orgMetaWords(row)}));
    ''')
    assert result['summary'] == 'Research partner'
    assert result['words'] == 'last contact 2026-11-01'
    assert 'Overdue' not in str(result) and 'You owe' not in str(result) and 'owed' not in result


def test_org_stage_has_no_today_projection():
    result = run_js(['orgStage'], DOM + r'''
      const orgOver = () => 'breadcrumb', orgName = () => 'Fernhill', nameLang = () => 'en';
      const updatedMarker = () => null, orgSub = () => [], translationLine = () => null;
      const orgOpening = () => 'one sentence', orgTodayLink = () => 'Today count', investigateControl = () => null, recordActs = () => 'acts';
      console.log(JSON.stringify(orgStage({r: {}, people: []})));
    ''')
    assert 'Today count' not in str(result)
    # the head is the breadcrumb, the name, one sentence, and the page's existing actions: nothing else
    assert result['children'][0] == 'breadcrumb'
    assert [child if isinstance(child, str) else child and child['tag'] for child in result['children'][1]['children']] == ['h1', None, 'one sentence', 'acts']


def test_org_record_says_each_part_once_in_reading_order():
    result = run_js(['orgPage'], DOM + r'''
      let orgCurrent;
      const orgHidden = () => false, orgView = () => ({}), orgStage = () => 'head', orgFacts = () => 'facts', orgRhythm = () => null;
      const orgPeople = () => 'people', orgTree = () => 'duplicate tree', orgKeyPeople = () => 'duplicate roster';
      const orgMilestones = () => 'history', orgConnections = () => 'connections', orgCoda = () => 'second fact list';
      console.log(JSON.stringify(orgPage({})));
    ''')
    # A part with nothing to say (no mail on record: no strip) is left out, not drawn empty.
    assert result['children'] == ['head', 'facts', 'people', 'history', 'connections']


def test_org_article_milestones_use_only_the_organisations_dated_story():
    result = run_js(['orgMilestones'], DOM + r'''
      const uiLanguage = 'en', calendarDate = day => 'Date ' + day, orgProse = text => text;
      const orgHistory = (r, people) => { if (people.length) throw Error('activity feed entered article');
        return [{day:'2026-11-14', words:'The studio opened.'}, {day:'2026-01-02', words:'The partnership began.'}]; };
      console.log(JSON.stringify(orgMilestones({r: {}, people: [{title: 'Fern'}]})));
    ''')
    heading, listing = result['children']
    assert heading['tag'] == 'h2' and listing['tag'] == 'ol'
    rows = listing['children']
    # each entry is its date, then what happened: the date hangs in its own column
    assert [row['children'][0]['tag'] for row in rows] == ['time', 'time']
    assert [row['children'][0]['datetime'] for row in rows] == ['2026-01-02', '2026-11-14']
    assert 'Date 2026-11-14' in str(result) and 'Today' not in str(result)
    assert 'The partnership began.' in str(rows[0])


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_org_page_says_summary_once_and_contacts_and_dates_where_they_belong(language):
    # The opening used to recite the summary, the relation, a head count, names and two dates in one paragraph.
    # It is now one sentence of state (#3090); the dates are fact rows and each person is a row that opens them.
    result = run_js(['orgOpening', 'orgSentence', 'stripStaleOrgPeopleCount', 'orgFactRows', 'orgFirstContact', 'orgLastContact',
                     'orgPersonRow', 'orgPersonLabel', 'orgPersonNote', 'orgPersonTip', 'addressTitle', 'addressName'],
                    DOM.replace('const orgT = text => text, t = text => text;', '') + r'''
      const uiLanguage = __LANG__, t = text => text, orgT = (key, v = {}) => key.replace('{date}', v.date);
      const privatePassages = (text, hold) => text, firstSentence = text => /^.*?[.。]/.exec(text)?.[0] || text;
      const known = r => r.org ? ({summary: 'A teaching university. It has three campuses.', last: '2026-10-01'}) : ({});
      const facts = r => r.org ? ({first: '2025-01-02'}) : ({}), orgRelation = () => 'Your research partner.';
      const orgFact = () => '', orgWebsite = () => null, unlabelled = x => x, orgUnitRole = () => '', orgRole = () => null, ourRole = x => x;
      const orgLast = p => p.last, calendarDate = day => day, orgProse = text => text, href = p => '#' + p.path;
      const v = {r: {org: true}, people: [{title: 'Fern', path: 'people/fern.md', last:'2026-11-14'}], events: [{day:'2026-01-03'}]};
      v.first = orgFirstContact(v); v.last = orgLastContact(v);
      const row = orgPersonRow(v.people[0], 'orgs/x.md', new Map());
      console.log(JSON.stringify({opening: orgOpening(v).children, rows: orgFactRows(v, new Set()).map(([label, node]) => [label, node.text, node.class]),
        person: [row.children[0].text, row.children[0].href, row.children[2].tag, row.children[2].datetime]}));
    '''.replace('__LANG__', json.dumps(language)))
    assert result['opening'] == ['A teaching university.']
    assert result['rows'] == [['First contact', '2025-01-02', 'val derived'], ['Last contact', '2026-11-14', 'val derived']]
    assert result['person'] == ['Fern', '#people/fern.md', 'time', '2026-11-14']
    assert 'Today' not in str(result)


def test_org_article_stage_has_no_state_only_elements():
    result = run_js(['orgStage'], DOM + r'''
      const orgOver = () => 'breadcrumb', orgName = () => 'Fernhill', nameLang = () => 'en';
      const orgOpening = () => 'Opening sentences', orgTree = () => 'tree', translationLine = () => null, investigateControl = () => null, recordActs = () => null;
      const updatedMarker = () => ({class: 'updated-label'}), orgSub = () => [], orgFacts = () => 'facts';
      const orgKeyPeople = () => null, orgTodayLink = () => null, orgXray = () => null;
      console.log(JSON.stringify(orgStage({r: {}, people: []})));
    ''')
    assert 'updated-label' not in str(result) and 'ov-time' not in str(result), 'state-only badges/charts remain'
    assert 'Opening sentences' in str(result)


@pytest.mark.parametrize("first_role", ["Tutor", ""])
def test_org_people_show_a_multi_unit_person_once_and_keep_both_roles(first_role):
    from test_rem_org_ui_integration import PEOPLE_DOM, PEOPLE_FUNCTIONS
    result = run_js(PEOPLE_FUNCTIONS, PEOPLE_DOM + r'''
      const p = {path: 'people/fern.md', title: 'Fern', units: [
        {path: 'orgs/course.md', role: 'Tutor'}, {path: 'orgs/team.md', role: 'Product Owner'}]};
      const team = {path: 'orgs/team.md', name: 'Squad', people: [p], units: []};
      const course = {path: 'orgs/course.md', name: 'Course', people: [p], units: [team]};
      const tree = {path: 'orgs/root.md', name: 'Fernhill', people: [], units: [course]};
      const href = p => '#' + p.path, orgName = r => r.title;
      const byPath = path => ({path, title: path === team.path ? team.name : course.name});
      console.log(JSON.stringify(directory({r: {path: tree.path, title: tree.name}, people: [p], tree})));
    '''.replace("role: 'Tutor'", 'role: ' + json.dumps(first_role)))
    rows = [person for group in result for person in group['people']]
    assert len(rows) == 1 and result[0]['head'] == 'Course'
    assert 'Product Owner' in rows[0]['role']
    if first_role:
        assert first_role in rows[0]['role']
    else:
        assert 'Squad' in rows[0]['role']


def test_org_full_memory_date_is_a_calendar_date_without_state_counts():
    result = run_js(['memoryHint'], r'''
      const t = x => x, calendarDay = x => x.slice(0,10), calendarDate = x => 'Date ' + x, fmtDate = () => 'Today';
      console.log(JSON.stringify(memoryHint({category:'orgs',updated:'2026-11-14T12:00:00Z'},true,8,3)));
    ''')
    assert result == 'File updated Date 2026-11-14'


def test_org_connections_are_distinct_public_project_org_and_topic_links():
    result = run_js(['orgConnections'], DOM + r'''
      const uiLanguage = 'en', orgProse = x => x, href = p => '#' + p.path, known = () => ({summary:'Recorded connection.'});
      const singular = category => category;
      const rows = [{path:'projects/studio.md',category:'projects',title:'Studio'},
        {path:'orgs/partner.md',category:'orgs',title:'Partner'},
        {path:'knowledge/teaching.md',category:'knowledge',title:'Teaching'},
        {path:'orgs/private.md',category:'orgs',title:'Private',private:true}];
      const byPath = path => rows.find(p => p.path === path), orgHidden = p => !!p.private;
      console.log(JSON.stringify(orgConnections({r:{path:'orgs/root.md',projects:['projects/studio.md'],
        relations: rows.map(p => ({path:p.path})),topics:['knowledge/teaching.md']}})));
    ''')
    links = [row['children'][0]['href'] for row in result['children'][1:]]
    assert links == ['#projects/studio.md', '#knowledge/teaching.md', '#orgs/partner.md']
    assert 'Private' not in str(result)


def test_org_opening_says_the_relationship_once_and_every_contact_is_a_row():
    from test_rem_org_ui_integration import PEOPLE_DOM, PEOPLE_FUNCTIONS
    result = run_js(['orgOpening', 'orgSentence', 'stripStaleOrgPeopleCount', *PEOPLE_FUNCTIONS], PEOPLE_DOM + r'''
      const known = () => ({summary:'Climate research; your first paying pilot.',last:''});
      const orgRelation = () => 'Your first paying pilot', orgSummary = text => text || '', orgProse = x => x;
      const privatePassages = (text, hold) => text, firstSentence = text => /^.*?[.。]/.exec(text)?.[0] || text;
      const href = p => '#' + p.title, byPath = () => null;
      const people = [{title:'Fern',path:'f',last:'2026-01-01'}, {title:'Elm',path:'e',last:'2026-03-01'}, {title:'Ash',path:'a',last:'2026-02-01'}];
      const v = {r:{}, events:[], people, tree:{people, units:[]}};
      console.log(JSON.stringify({opening:said(orgOpening(v)), groups:directory(v), note:said(orgPeople(v).children[1])}));
    ''')
    assert result['opening'].lower().count('your first paying pilot') == 1
    # all three are there, newest contact first, under no invented unit heading
    assert [group['head'] for group in result['groups']] == ['']
    assert [p['name'] for p in result['groups'][0]['people']] == ['Elm', 'Ash', 'Fern']
    assert result['note'] == '3 people, by last contact'


def test_org_people_show_the_most_recent_first_and_fold_the_rest_without_losing_anyone():
    # The opening named "the most recent 4" of many. The directory now lists the eight most recent and
    # says in words how many more are one press away; nobody is dropped.
    from test_rem_org_ui_integration import PEOPLE_DOM, PEOPLE_FUNCTIONS
    result = run_js(PEOPLE_FUNCTIONS, PEOPLE_DOM + r'''
      const href = p => '#' + p.path, byPath = () => null;
      const people = Array.from({length:11}, (_, i) => ({title:'Contact ' + i, path:'p' + i, last:'2026-01-' + String(i + 1).padStart(2, '0')}));
      const group = orgPeople({r:{}, people, tree:{people, units:[]}}).children.find(c => c && c.class === 'ov-group');
      const [head, first, more] = group.children;
      console.log(JSON.stringify({head, first:rowsOf(first).map(r => r.children[0].text), tag:more.tag, words:more.children[0].text,
        rest:rowsOf(more).map(r => r.children[0].text)}));
    ''')
    assert result['head'] is None
    assert result['first'] == ['Contact ' + str(i) for i in range(10, 2, -1)]
    assert result['tag'] == 'details' and result['words'] == '3 more people'
    assert result['rest'] == ['Contact 2', 'Contact 1', 'Contact 0']


def test_org_facts_have_individual_labels_and_a_clickable_website():
    result = run_js(['orgFactRows', 'orgOver'], DOM + r'''
      const orgCrumb = () => 'breadcrumb', orgHidden = () => false;
      const orgWebsite = () => ({url:'https://cedar.example/',derived:false}), calendarDate = day => 'Date ' + day;
      const v = {r:{}, people:[], first:'2025-01-02', last:'2026-11-14'};
      console.log(JSON.stringify({rows: orgFactRows(v, new Set()), stated: orgFactRows(v, new Set(['Website', 'Last contact'])).map(([label]) => label),
        bare: orgFactRows({r:{}, people:[], first:'', last:''}, new Set()).map(([label]) => label), header: orgOver({})}));
    ''')
    # #3131 one header: View sources lives in the shared action slot (recordActs), not floating in the org header.
    assert result['header']['children'] == ['breadcrumb']
    assert [label for label, _ in result['rows']] == ['Website', 'First contact', 'Last contact']
    link = result['rows'][0][1]
    assert link['tag'] == 'a' and link['href'] == 'https://cedar.example/' and link['text'] == 'cedar.example'
    assert link['target'] == '_blank' and link['rel'] == 'noopener'
    # a fact the page itself states is not said a second time, and one REM does not know is not a row
    assert result['stated'] == ['First contact']
    assert result['bare'] == ['Website']


@pytest.mark.parametrize('domain', ['cedar.example', 'javascript:alert(1)'])
def test_org_facts_keep_a_known_domain_as_a_safe_link(domain):
    result = run_js(['orgFactRows'], DOM + r'''
      const orgWebsite = () => null, calendarDate = day => day;
      console.log(JSON.stringify(orgFactRows({r:{domain:__DOMAIN__},people:[],first:'',last:''}, new Set())));
    '''.replace('__DOMAIN__', json.dumps(domain)))
    if domain == 'cedar.example':
        assert [label for label, _ in result] == ['Website'] and result[0][1]['href'] == 'https://cedar.example'
    else:
        assert result == []


def test_org_kind_labels_localise_known_kinds_and_preserve_unknown_words():
    import re
    import test_rem_org_ui_integration as harness
    page = harness.TEMPLATE.read_text()
    labels = re.search(r'const ORG_UI_ZH = .*?^};', page, re.M | re.S)[0] + '\n' + re.search(r'^Object\.assign\(ORG_UI_ZH, .*?^}\);', page, re.M | re.S)[0]
    labels += '\n' + re.search(r'^const ORG_KINDS = .*?;$', page, re.M | re.S)[0]
    result = run_js(['orgT', 'orgCrumb'], DOM.replace('const orgT = text => text, t = text => text;', '') + labels + r'''
      const uiLanguage = 'zh', t = x => x;
      const document = {createTextNode: text => ({text})}, byPath = () => null;
      const categoryHref = () => '#c=orgs', label = () => '组织';
      const kinds = ['event','company','team','programme','venue','unclassified-kind'];
      console.log(JSON.stringify({labels:kinds.map(kind => orgT(ORG_KINDS[kind] || kind)),
        crumbs:kinds.map(kind => orgCrumb({path:'orgs/field.md',kind}).children.at(-1).text)}));
    ''')
    assert result['labels'] == result['crumbs'] == ['活动', '公司', '团队', '项目组', '场所', 'unclassified-kind']
