"""Cross-region organisation action contracts in the integrated reader."""
import json
import re
import shutil
import subprocess

import pytest

from connectonion.rem.reader import TEMPLATE


def run_js(names, script):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node runs the reader JavaScript')
    page = TEMPLATE.read_text()
    functions = []
    for name in names:
        match = re.search(r'^function ' + name + r'\(.*', page, re.M)
        assert match, f'reader function {name} is missing'
        function = match[0] if match[0].endswith('}') else re.search(r'function ' + name + r'\(.*?\n\}', page, re.S)[0]
        functions.append(function)
    functions = '\n'.join(functions)
    # #3160: org rows leave out role-titled pages; the helper and its pattern come with any function that uses it.
    if 'personAsOrg(' in functions and 'personAsOrg' not in names:
        functions += '\n' + re.search(r'^const ROLE_TITLE = .*$', page, re.M)[0] + '\n' + re.search(r'^function personAsOrg\(.*$', page, re.M)[0]
    # #3140: record heads carry their tag row; these tests are about the org head's other parts.
    if 'pageTagRow(' in functions and 'pageTagRow' not in names and 'function pageTagRow' not in script:
        functions += '\nfunction pageTagRow() { return null; }'
    result = subprocess.run([node], input=functions + '\n' + script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# Lists read their tag filter from the route since #3093; these tests are about the org rows themselves.
TAG_ROUTE = 'const route = () => ({}), TAG_LISTS = [];\n'


# The people directory of an organisation's page (#3090, #3307): flat rows under unit headings.
PEOPLE_FUNCTIONS = ['orgPeople', 'orgOtherUnits', 'orgPeopleGroups', 'orgPeopleGroup', 'orgPersonRow', 'orgYourSide', 'orgPersonLabel', 'orgPersonNote',
                    'orgPersonTip', 'addressTitle', 'addressName', 'orgLoose', 'orgByLast', 'orgByActivity', 'orgBranchLast', 'unitPeople']
PEOPLE_DOM = r'''
  const uiLanguage = 'en';
  const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children});
  const orgT = (key, v = {}) => key.replace(/\{(\w+)\}/g, (m, k) => v[k]), t = text => text;
  const orgUnitRole = (p, path) => (p.units || []).find(e => e.path === path)?.role;
  const orgLast = p => p.last || '', orgRole = () => null, unlabelled = t => t, ourRole = text => text, calendarDate = day => day;
  const said = n => n == null ? '' : typeof n === 'string' ? n : (n.text || '') + (n.children || []).map(said).join('');
  const rowsOf = n => !n || typeof n !== 'object' ? [] : [...(n.class === 'ov-prow' ? [n] : []), ...(n.children || []).flatMap(rowsOf)];
  // What the directory says: each group's heading, where the heading leads, and its people in reading order.
  const directory = v => orgPeople(v).children.filter(c => c && c.class === 'ov-group').map(group => {
    const head = group.children[0];
    return {head: said(head), kind: head?.['data-kind'] || '', link: (head?.children || []).find(c => c && c.tag === 'a')?.href || '',
      people: rowsOf(group).map(row => ({name: row.children[0].text, href: row.children[0].href, role: said(row.children[1]), last: said(row.children[2])}))};
  });
'''


def test_same_name_private_org_does_not_join_public_people_or_project_tasks():
    result = run_js(['orgRows', 'listRows', 'tagged'], TAG_ROUTE + r'''
      const orgUnitNames = () => [];
      const publicOrg = {path: 'orgs/public.md', title: 'Fernhill', people: ['people/public.md']};
      const privateOrg = {path: 'orgs/private.md', title: 'Fernhill', private: true, people: ['people/private.md']};
      const inCategory = () => [publicOrg, privateOrg], orgName = r => r.title;
      const orgHidden = r => !!r.private, byPath = path => path ? ({path}) : null;
      const orgMembers = r => r.people.map(byPath);
      const orgOwed = () => { throw new Error('The directory must not collect tasks'); };
      const owedFirst = () => 0, known = () => ({last: '2026-11-08'}), orgLast = () => '';
      console.log(JSON.stringify(orgRows().map(row => ({path: row.r.path, tasks: 'owed' in row, people: row.people.map(p => p.path)}))));
    ''')
    assert result == [
        {'path': 'orgs/public.md', 'tasks': False, 'people': ['people/public.md']},
        {'path': 'orgs/private.md', 'tasks': False, 'people': ['people/private.md']},
    ]


def test_org_wording_does_not_overwrite_today_translation():
    page = TEMPLATE.read_text()
    org_labels = re.search(r'const ORG_UI_ZH = .*?^};', page, re.S | re.M)[0]
    result = run_js(['orgT'], org_labels + r'''
      const uiLanguage = 'zh', t = key => ({'Waiting on you': '等你处理'})[key] || key;
      console.log(JSON.stringify([t('Waiting on you'), orgT('Waiting on you')]));
    ''')
    assert result == ['等你处理', '在等你']


def test_explicit_unit_tree_keeps_nested_members_roles_and_unique_rollups():
    result = run_js(['orgMembers', 'orgUnitTree', 'unitOwed', *PEOPLE_FUNCTIONS], PEOPLE_DOM + r'''
      const mara = {path: 'people/mara.md', title: 'Mara', units: [{path: 'orgs/team.md', role: 'Product Owner'}]};
      const avery = {path: 'people/avery.md', title: 'Avery'};
      const team = {path: 'orgs/team.md', title: 'Pilot squad', people: [mara.path], children: []};
      const course = {path: 'orgs/course.md', title: 'Pilot course', people: [], children: [team.path]};
      const org = {path: 'orgs/org.md', title: 'Fernhill', people: [mara.path, avery.path], children: [course.path]};
      const rows = [org, course, team, mara, avery], byPath = path => rows.find(row => row.path === path);
      const REM = {owner: ''}, orgHidden = () => false, orgName = r => r.title, orgTeamLabel = p => p.team || '';
      const entry = {row: {key: 'one', units: [team.path]}, t: {}};
      const owedPerson = () => mara, overdue = () => false;
      const href = r => '#' + r.path;
      const people = orgMembers(org), {tree} = orgUnitTree(org, people, [entry]);
      const v = {r: org, people, tree};
      console.log(JSON.stringify({people: people.map(p => p.path), loose: tree.people.map(p => p.path),
        course: tree.units[0].name, team: tree.units[0].units[0].name,
        rolledPeople: unitPeople(tree).map(p => p.path), owed: unitOwed(tree).length,
        groups: directory(v), headed: [...v.headed], card: orgPeople(v)}));
    ''')
    assert result['people'] == ['people/mara.md', 'people/avery.md']
    assert result['loose'] == ['people/avery.md']
    assert result['course'] == 'Pilot course' and result['team'] == 'Pilot squad'
    assert set(result['rolledPeople']) == {'people/mara.md', 'people/avery.md'}
    assert result['owed'] == 1
    text = json.dumps(result['card'])
    assert '#orgs/team.md' in text and '#people/mara.md' in text and 'Product Owner' in text
    # the directory: the unit heading says where it sits and opens the unit; whoever is not placed comes last
    assert [(group['head'], group['kind'], group['link']) for group in result['groups']] == [
        ('Pilot course › Pilot squad', 'unit', '#orgs/team.md'), ('Department not known yet', 'loose', '')]
    assert [[p['name'] for p in group['people']] for group in result['groups']] == [['Mara'], ['Avery']]
    assert result['groups'][0]['people'][0] == {'name': 'Mara', 'href': '#people/mara.md', 'role': 'Product Owner', 'last': 'no contact on record yet'}
    assert set(result['headed']) == {'orgs/team.md', 'orgs/course.md'}
    assert 'owed' not in text and 'Overdue' not in text


def test_old_free_text_team_remains_a_group_without_inventing_a_unit_link():
    result = run_js(['orgUnitTree', 'unitPeople'], r'''
      const person = {path: 'people/mara.md', title: 'Mara', team: 'Pilot squad'};
      const org = {path: 'orgs/org.md', title: 'Fernhill', people: [person.path]};
      const byPath = path => path === person.path ? person : org;
      const orgName = r => r.title, owedPerson = () => null, orgTeamLabel = p => p.team || '';
      console.log(JSON.stringify(orgUnitTree(org, [person], []).tree));
    ''')
    assert result['people'] == []
    assert result['units'][0]['name'] == 'Pilot squad'
    assert 'path' not in result['units'][0]
    assert result['units'][0]['people'][0]['path'] == 'people/mara.md'


def test_hidden_unit_members_and_obligations_do_not_roll_into_public_org_ui():
    result = run_js(['orgMembers', 'orgEntries'], r'''
      const person = {path: 'people/private.md'}, privateUnit = {path: 'orgs/private.md', private: true, people: [person.path]};
      const org = {path: 'orgs/public.md', people: [], children: [privateUnit.path], obligations: [
        {record: person.path, units: [privateUnit.path], keys: [], text: 'Private promise'}]};
      const rows = [org, privateUnit, person], byPath = path => rows.find(row => row.path === path);
      const REM = {owner: ''}, orgHidden = r => !!r.private;
      console.log(JSON.stringify({people: orgMembers(org), owed: orgEntries(org)}));
    ''')
    assert result == {'people': [], 'owed': []}


def test_hidden_parent_also_hides_obligations_of_an_unmarked_child():
    result = run_js(['orgHidden', 'orgEntries'], r'''
      const parent = {path: 'orgs/private.md', private: true};
      const child = {path: 'orgs/child.md', parent: parent.path};
      const rows = [parent, child], byPath = path => rows.find(row => row.path === path);
      const revealedOrgs = new Set();
      const root = {obligations: [{units: [child.path], record: 'people/private.md'}]};
      console.log(JSON.stringify({hidden: orgHidden(child), owed: orgEntries(root)}));
    ''')
    assert result == {'hidden': True, 'owed': []}


def test_explicit_parent_and_child_memberships_keep_both_scoped_roles():
    result = run_js(['orgUnitTree', 'unitOwed', *PEOPLE_FUNCTIONS], PEOPLE_DOM + r'''
      const parent = {path: 'orgs/course.md', title: 'Course', people: ['people/mara.md'], children: ['orgs/team.md']};
      const child = {path: 'orgs/team.md', title: 'Squad', people: ['people/mara.md'], children: []};
      const mara = {path: 'people/mara.md', title: 'Mara', units: [
        {path: parent.path, role: 'Tutor'}, {path: child.path, role: 'Product Owner'}]};
      const rows = [parent, child, mara], byPath = path => rows.find(row => row.path === path);
      const orgName = r => r.title, orgHidden = () => false, owedPerson = () => null;
      const href = r => '#' + r.path;
      const {tree} = orgUnitTree(parent, [mara], []);
      console.log(JSON.stringify({parentMembers: tree.people.length, total: unitPeople(tree).length, groups: directory({r: parent, people: [mara], tree})}));
    ''')
    assert result['parentMembers'] == result['total'] == 1
    rows = [person for group in result['groups'] for person in group['people']]
    assert len(rows) == 1 and 'Tutor' in rows[0]['role'] and 'Product Owner' in rows[0]['role']


def test_parent_unit_page_renders_direct_members_in_their_known_unit():
    result = run_js(PEOPLE_FUNCTIONS, PEOPLE_DOM + r'''
      const mara = {path: 'people/mara.md', title: 'Mara', units: [{path: 'orgs/course.md', role: 'Tutor'}]};
      const child = {name: 'Squad', people: [], units: [], owed: []};
      const tree = {people: [mara], units: [child]};
      const orgName = r => r.path, href = r => r.path, byPath = path => ({path});
      console.log(JSON.stringify(directory({r: {path: 'orgs/course.md', unit_kind: 'course'}, people: [mara], tree})));
    ''')
    # A member of the unit whose page this is sits directly under it: no heading above, never "not known yet".
    assert len(result) == 1 and result[0]['head'] == '' and result[0]['kind'] == ''
    assert result[0]['people'] == [{'name': 'Mara', 'href': 'people/mara.md', 'role': 'Tutor', 'last': 'no contact on record yet'}]


@pytest.mark.parametrize('unit_kind', ['team', ''])
def test_org_page_does_not_prompt_for_missing_organisation_kind(unit_kind):
    # The page used to end in a coda with a "Read full memory" link; the memory now follows the page itself.
    # What this guarded stays: no part of the organisation's page asks the reader a question about its kind.
    result = run_js(['orgPage', 'orgStage', 'orgOver'], r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children, append(...nodes) { this.children.push(...nodes); }});
      const orgHidden = () => false, orgView = r => ({r, people: []}), orgCrumb = () => 'crumb', orgName = () => 'Field desk', nameLang = () => 'en';
      const orgOpening = () => null, recordActs = () => null, orgFacts = () => null, orgRhythm = () => null, orgPeople = () => null;
      const orgMilestones = () => null, orgConnections = () => null;
      const orgQuestions = () => ['What kind of organisation this is'];
      console.log(JSON.stringify(orgPage({unit_kind: ''' + json.dumps(unit_kind) + r'''})));
    ''')
    text = json.dumps(result, ensure_ascii=False)
    assert 'questions' not in text and 'What kind of organisation' not in text, 'organisation page still asks questions'
    assert 'Field desk' in text
    assert 'function orgQuestions' not in TEMPLATE.read_text() and 'function orgCoda' not in TEMPLATE.read_text()


ROLLUP = r'''
  const org = {path: 'orgs/fernhill.md', title: 'Fernhill', people: ['people/mara.md', 'people/avery.md']};
  const days = {'orgs/fernhill.md': '2026-10-10', 'people/mara.md': '2026-11-07', 'people/avery.md': '2026-09-02'};
  const byPath = path => path ? ({path, title: path}) : null;
  const known = r => ({last: days[r.path] || ''}), orgLast = p => days[p.path] || '';
  const orgMembers = r => r.people.map(byPath);
'''


def test_an_org_row_takes_its_last_contact_from_the_newest_exchange_of_anyone_there():
    result = run_js(['orgRows', 'listRows', 'tagged'], TAG_ROUTE + ROLLUP + r'''
      const orgUnitNames = () => [];
      const inCategory = () => [org], orgName = r => r.title, orgHidden = () => false;
      const orgOwed = () => [], owedFirst = () => 0;
      console.log(JSON.stringify(orgRows().map(row => row.last)));
    ''')
    assert result == ['2026-11-07']


def test_an_org_page_says_last_contact_from_its_people_not_the_page_date():
    result = run_js(['orgLastContact', 'orgFactRows'], ROLLUP + r'''
      const t = x => x, calendarDate = day => day, orgWebsite = () => null;
      const el = (tag, attrs = {}, children = []) => attrs.text;
      const v = {r: org, people: org.people.map(byPath), events: [{day: '2026-03-01'}], first: ''};
      v.last = orgLastContact(v);
      console.log(JSON.stringify(orgFactRows(v, new Set())));
    ''')
    assert result == [['Last contact', '2026-11-07']]


def test_org_list_folds_only_resolved_units_and_keeps_orphans_findable():
    result = run_js(['orgRows', 'listRows', 'tagged'], TAG_ROUTE + r'''
      const orgUnitNames = r => (r.children || []).map(path => byPath(path).title);
      const root = {path: 'orgs/root.md', title: 'Fernhill', children: ['orgs/course.md']};
      const unit = {path: 'orgs/course.md', title: 'Fieldwork', parent: root.path};
      const orphan = {path: 'orgs/orphan.md', title: 'Unplaced squad', parent: 'orgs/missing.md'};
      const rows = [root, unit, orphan], inCategory = () => rows;
      const byPath = path => rows.find(r => r.path === path), orgName = r => r.title;
      const orgHidden = () => false, orgOwed = () => [], orgMembers = () => [];
      const owedFirst = () => 0, known = () => ({last: ''}), orgLast = () => '';
      console.log(JSON.stringify(orgRows().map(o => ({title: o.r.title, units: o.units}))));
    ''')
    assert result == [{'title': 'Fernhill', 'units': ['Fieldwork']}, {'title': 'Unplaced squad', 'units': []}]


def test_org_people_list_each_person_once_newest_branch_first_and_unplaced_last():
    result = run_js(PEOPLE_FUNCTIONS, PEOPLE_DOM + r'''
      const old = {path: 'people/old.md', title: 'Aster', last: '2026-01-01'};
      const recent = {path: 'people/new.md', title: 'Birch', last: '2026-11-01'};
      const loose = {path: 'people/loose.md', title: 'Cedar'};
      const deep = {path: 'people/deep.md', title: 'Dill', last: '2026-05-01'};
      const squad = {name: 'Squad', path: 'orgs/squad.md', people: [recent, deep], units: []};
      const older = {name: 'Older branch', path: 'orgs/older.md', people: [old], units: []};
      const newer = {name: 'Newer branch', path: 'orgs/newer.md', people: [recent], units: [squad]};
      const tree = {people: [loose], units: [older, newer]};
      const r = {path: 'orgs/root.md', title: 'Fernhill'};
      const orgName = r => r.title, href = r => '#' + r.path, byPath = path => ({path});
      const section = orgPeople({r, tree, people: [old, recent, loose, deep]});
      console.log(JSON.stringify({groups: directory({r, tree, people: [old, recent, loose, deep]}), heading: section.children[0].text, note: section.children[1].text}));
    ''')
    groups = result['groups']
    # the branch with the newest contact first; every level is kept and says where it sits; unplaced people last
    assert [group['head'] for group in groups] == ['Newer branch', 'Newer branch › Squad', 'Older branch', 'Department not known yet']
    assert [group['kind'] for group in groups] == ['unit', 'unit', 'unit', 'loose']
    assert [group['link'] for group in groups[:3]] == ['#orgs/newer.md', '#orgs/squad.md', '#orgs/older.md']
    # Birch is in two units and is listed once, under the first that names them
    assert [[p['name'] for p in group['people']] for group in groups] == [['Birch'], ['Dill'], ['Aster'], ['Cedar']]
    # the count is said once, in words, under the heading: never as a badge on a branch
    assert result['heading'] == 'People' and result['note'] == '4 people in 3 units, by last contact'
    assert not any(ch.isdigit() for group in groups for ch in group['head'])


def test_org_unit_search_never_exposes_private_branch_names():
    result = run_js(['orgUnitNames'], r'''
      const root = {path: 'orgs/root.md', children: ['orgs/private.md', 'orgs/public.md']};
      const secret = {path: 'orgs/private.md', title: 'Hidden branch', private: true};
      const publicUnit = {path: 'orgs/public.md', title: 'Visible branch', children: [root.path]};
      const rows = [root, secret, publicUnit], byPath = path => rows.find(r => r.path === path);
      const orgHidden = r => !!r.private;
      console.log(JSON.stringify(orgUnitNames(root)));
    ''')
    assert result == ['Visible branch']


def test_org_people_are_plain_links_so_the_keyboard_needs_no_tree_widget():
    # The tree was an ARIA tree with its own arrow-key handling. The directory is rows of ordinary links
    # (#3090, #3307): Tab reaches every person and every unit, Enter opens it, and nothing has to be expanded
    # except the native <details> that holds the people beyond the first eight.
    result = run_js(PEOPLE_FUNCTIONS, PEOPLE_DOM + r'''
      const href = r => '#' + r.path, byPath = path => ({path});
      const people = Array.from({length:10}, (_, i) => ({title:'Person ' + i, path:'people/p' + i + '.md', last:'2026-02-' + String(i + 1).padStart(2, '0')}));
      const unit = {name: 'Branch', path: 'orgs/branch.md', people, units: []};
      const section = orgPeople({r: {path: 'orgs/root.md'}, people, tree: {people: [], units: [unit]}});
      const all = n => !n || typeof n !== 'object' ? [] : [n, ...(n.children || []).flatMap(all)];
      const nodes = all(section);
      console.log(JSON.stringify({links: nodes.filter(n => n.tag === 'a').map(n => n.href), handlers: nodes.filter(n => Object.keys(n).some(k => /^on|^role$|^tabindex$|^aria-expanded$/i.test(k))).length,
        folds: nodes.filter(n => n.tag === 'details').length, summary: nodes.filter(n => n.tag === 'summary').map(n => n.text)}));
    ''')
    assert result['links'] == ['#orgs/branch.md'] + ['#people/p' + str(i) + '.md' for i in range(9, -1, -1)]
    assert result['handlers'] == 0
    assert result['folds'] == 1 and result['summary'] == ['2 more people']
    page = TEMPLATE.read_text()
    assert 'orgTreeKey' not in page and 'ov-trow' not in page
