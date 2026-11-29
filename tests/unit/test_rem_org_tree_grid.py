"""An organisation's units are said inside its own row; the list keeps no tree, no flat mode and no collapse state (#3090)."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from connectonion.rem.reader import TEMPLATE
from test_rem_org_ui_integration import run_js

LIST = r'''
  const byPath = path => REM.records.find(r => r.path === path), orgHidden = r => !!r.private;
  const orgName = r => r.title, href = r => '#' + r.path, uiLanguage = 'en';
  const orgT = (key, values = {}) => key.replace(/\{(\w+)\}/g, (_, k) => values[k]);
  const calendarDate = day => day;
  const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(c => c != null && c !== '')});
  const said = n => typeof n === 'string' ? n : n.text || (n.children || []).map(said).join('');
'''


def test_units_are_direct_children_said_once_and_a_private_or_person_page_is_never_one():
    # The table expanded units recursively into rows of their own. Now only the units directly inside an
    # organisation are named, in its row; deeper ones are reached through the unit's own page.
    result = run_js(['orgListUnits', 'orgUnitLine'], r'''
      const page = (path, title, more = {}) => ({path, title, category:'orgs', ...more});
      const REM = {records:[page('root', 'Cedar', {children:['course', 'course-copy', 'locked', 'dean', 'gone']}),
        page('course', 'Field course', {children:['squad']}), page('course-copy', 'field course'), page('squad', 'Squad'),
        page('locked', 'Private lab', {private:true}), page('dean', 'Dean of Studies')]};
    ''' + LIST + r'''
      const root = byPath('root'), d = {r:root, pages:[root]};
      d.units = orgListUnits(d);
      const line = orgUnitLine(d);
      const many = {units:Array.from({length:9}, (_, i) => ({path:'u' + i, title:'Unit ' + i}))};
      console.log(JSON.stringify({units:d.units.map(r => r.path), line:said(line), links:line.children.filter(c => c.tag === 'a').map(a => a.href),
        hidden:orgListUnits({r:{...root, private:true}, pages:[root]}).length, none:orgUnitLine({units:[]}),
        many:said(orgUnitLine(many))}));
    ''')
    assert result['units'] == ['course']
    assert result['line'] == 'Includes Field course' and result['links'] == ['#course']
    assert result['hidden'] == 0 and result['none'] is None
    assert result['many'] == 'Includes Unit 0, Unit 1, Unit 2, Unit 3, Unit 4, Unit 5, and 3 more'


def test_a_search_for_a_unit_finds_its_organisation_and_no_kind_or_mode_narrows_the_list():
    # The flat projection and the kind tabs are gone: one filter, and a unit's name leads to its parent's row.
    result = run_js(['orgListPlan', 'orgBand', 'orgThin', 'orgListOrder'], r'''
      const ORG_BANDS = [["recent"], ["year"], ["older"]], orgHidden = () => false, orgName = r => r.title;
      const daysSince = day => Math.floor((Date.parse('2026-10-01') - Date.parse(day)) / 86400000);
      const row = (title, text, last, units = []) => ({r:{title}, text, last, people:[{}], summary:'', units});
      const rows = [row('Other', 'other', '2026-09-01'), row('Root', 'root course squad', '2026-09-20', [{}, {}])];
      const names = query => orgListPlan(rows, query).bands.flatMap(([, inBand]) => inBand.map(d => d.r.title));
      console.log(JSON.stringify({all:names(''), squad:names('squad'), course:names(' COURSE '), none:orgListPlan(rows, 'zzz').shown}));
    ''')
    assert result == {'all': ['Root', 'Other'], 'squad': ['Root'], 'course': ['Root'], 'none': 0}


def test_org_fixture_row_names_its_units_counts_distinct_people_and_nothing_is_stored(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures'))
    from rem_org_tree_notebook import build
    from connectonion.rem.reader import snapshot

    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    data = snapshot(build(tmp_path / 'rem', datetime(2026, 10, 1, 12, tzinfo=timezone.utc)))
    result = run_js(['orgMembers', 'orgListUnits', 'orgUnitLine', 'orgMetaWords'], 'const REM = ' + json.dumps(data) + ';\n' + LIST + r'''
      const r = byPath('orgs/fernhill-university.md');
      const d = {r, pages:[r], people:orgMembers(r), last:''};
      d.units = orgListUnits(d);
      console.log(JSON.stringify({units:d.units.map(orgName), line:said(orgUnitLine(d)), words:orgMetaWords(d),
        distinct:new Set(d.people.map(p => p.path)).size}));
    ''')
    assert result['distinct'] == 12 and result['words'] == '12 people · no contact on record'
    assert result['units'] and result['line'] == 'Includes ' + ', '.join(result['units'])
    # every unit named is a page directly under the university
    children = next(r for r in data['records'] if r['path'] == 'orgs/fernhill-university.md')['children']
    titles = {r['title'] for r in data['records'] if r['path'] in children}
    assert set(result['units']) <= titles
    # the list has nothing to expand, so it remembers nothing
    page = TEMPLATE.read_text()
    for gone in ('co-rem-org-collapsed', 'co-rem-org-columns', 'orgCollapsed', 'orgListMode', 'orgVisibleRows', 'orgFilterRows', 'org-disclosure'):
        assert gone not in page, gone
    assert not re.search(r'\.org-table\b', page)
