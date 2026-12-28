import json
import shlex
from pathlib import Path
from unittest.mock import patch
from typer.testing import CliRunner
from connectonion.cli.main import app
from connectonion.rem.config import prepare, set_config
from connectonion.rem.files import Notebook
from connectonion.rem.map import build_map
from connectonion.rem.scan import canonical_origin
from connectonion.rem.skill_map import map_skills


def test_selected_mail_failures_report_partial_and_preserve_maps(tmp_path):
    skills = tmp_path/'skills';skills.mkdir()
    class Broken:
        def my_addresses(self): raise RuntimeError('secret error details')
    for error in (None, RuntimeError('secret client details')):
        root=tmp_path/('account' if error is None else 'client')
        with patch('connectonion.rem.service.mail_client', return_value=Broken(), side_effect=error):
            result=CliRunner().invoke(app,['rem','--root',str(root),'--json','init','--mail','outlook','--skills-dir',str(skills)])
        assert result.exit_code == 1
        data=json.loads(result.stdout)
        assert data['ok'] is False and data['data']['phase']=='partial'
        assert data['data']['errors'][0]['source']=='outlook'
        assert 'secret' not in result.stdout
        assert (root/'logs/projects-map.md').exists()


def test_setup_commands_keep_custom_root(tmp_path):
    root=tmp_path/"someone's notes"
    with patch('connectonion.rem.map.build_map',return_value={}), patch('connectonion.rem.service.mail_available', return_value=False):
        result=CliRunner().invoke(app,['rem','--root',str(root),'--json','init'])
    import shlex
    tips=json.loads(result.stdout)['data']['tips']
    assert any('co auth google' in tip for tip in tips)
    assert all('then run ' not in tip for tip in tips)
    # The approval tip (#2443) names the same root, quoted.
    approve=next(tip for tip in tips if 'Approve with ' in tip).split('Approve with ',1)[1].removesuffix('.')
    assert shlex.split(approve)==['co','rem','--root',str(root),'init','--yes']


def test_init_keeps_five_day_window_in_next_steps_and_partial_retry(tmp_path):
    root = tmp_path / 'rem'
    prepare(root)
    set_config(root, ['runner', 'codex', 'model', 'gpt-6-luna'])
    with patch('connectonion.rem.map.build_map', return_value={
        'owner': {'addresses': ['me@example.org']}, 'possible_own_addresses': []
    }), patch('connectonion.rem.service.mail_available', return_value=False):
        result = CliRunner().invoke(app, ['rem', '--root', str(root), '--json',
                                          'init', '--days', '5'])
    payload = json.loads(result.stdout)
    assert result.exit_code == 0
    # No schedule was approved in this noninteractive fixture; retain the window on the retry.
    assert payload['data']['background']['started'] is False
    assert shlex.split(payload['next']) == ['co', 'rem', '--root', str(root), 'investigate', 'me', '--days', '5']
    assert 'background updates' in payload['data']['investigate_me']['reason']
    assert payload['data']['first_run']['pages'] == 0
    assert all('then run ' not in tip for tip in payload['data']['tips'])
    assert all('init --days 5' in tip for tip in payload['data']['tips'] if 'Approve with ' in tip)

    with patch('connectonion.rem.map.build_map', return_value={
        'errors': [{'source': 'gmail'}, {'source': 'outlook'}]
    }), patch('connectonion.rem.service.mail_available', return_value=True), \
            patch('connectonion.rem.service.mail_client', side_effect=ConnectionError):
        result = CliRunner().invoke(app, ['rem', '--root', str(root), '--json',
                                          'init', '--days', '5', '--mail', 'gmail', '--mail', 'outlook'])
    payload = json.loads(result.stdout)
    assert result.exit_code == 1
    assert shlex.split(payload['next']) == ['co', 'rem', '--root', str(root), 'init', '--days', '5',
                                           '--mail', 'gmail', '--mail', 'outlook']
    assert payload['data']['errors']


def test_equivalent_remotes_and_metadata_refresh_preserve_prose(tmp_path):
    assert canonical_origin('git@Example.org:team/Demo.git')==canonical_origin('https://example.org/team/Demo.git')
    assert canonical_origin('https://example.org/team/demo.git')!=canonical_origin('https://example.org/team/Demo.git')
    rows=[dict(repo='/repo/demo',origin='git@example.org:team/demo.git',path='/repo/demo',sessions=1,first='2026-09-01',last='2026-09-01')]
    skills=tmp_path/'installed';skills.mkdir();root=tmp_path/'rem';prepare(root)
    with patch('connectonion.rem.map.scan_projects',return_value=rows):
        first=build_map(root,{}, {},skill_directories=[skills]);record=first['projects'][0]['record']
        nb=Notebook(root);nb.write(record,nb.read(record)+'\nHuman decision: keep this.\n')
        rows.append({**rows[0],'path':'/clone/demo','repo':'/clone/demo','origin':'https://example.org/team/demo.git','sessions':9,'last':'2026-09-20'})
        second=build_map(root,{}, {},skill_directories=[skills]);assert len(second['projects'])==1
        page=nb.read(record);assert '- Sessions: 10' in page and '- Last seen: 2026-09-20' in page
        assert 'Human decision: keep this.' in page


def test_skill_source_refresh_retains_authored_description(tmp_path):
    source=tmp_path/'installed/demo/SKILL.md';source.parent.mkdir(parents=True)
    source.write_text('---\nname: Demo\ndescription: First\n---\n')
    nb=Notebook(tmp_path/'rem');res=map_skills(nb,[source.parent.parent]);record=res['created'][0]
    nb.write(record,nb.read(record).replace('First','My own explanation'))
    source.write_text(source.read_text().replace('First','Second'))
    map_skills(nb,[source.parent.parent]);page=nb.read(record)
    assert 'My own explanation' in page and '- Installed description: Second' in page
    map_skills(nb,[source.parent.parent]);assert nb.read(record)==page


def test_show_me_shows_the_owners_page(tmp_path):
    # 1.8.8b11: `investigate me` worked and `show me` said "expected a Markdown
    # record inside a co rem category".
    from connectonion.rem.files import state_path, write_json
    root=tmp_path/'rem';prepare(root)
    Notebook(root).write('people/ada.md','# Ada Lovelace\n\n- Email: ada@example.com\n')
    write_json(state_path(root,'map.json'),{'owner':{'record':'people/ada.md','addresses':['ada@example.com']}})
    result=CliRunner().invoke(app,['rem','--root',str(root),'show','me'])
    assert result.exit_code==0, result.output
    assert '# Ada Lovelace' in result.output


def test_show_me_before_init_says_how_to_get_a_page(tmp_path):
    root=tmp_path/'rem';prepare(root)
    result=CliRunner().invoke(app,['rem','--root',str(root),'show','me'])
    assert result.exit_code!=0
    assert 'co rem init' in result.output and 'expected a Markdown record' not in result.output


def _people(root):
    nb=Notebook(root)
    nb.write('people/corin-a.md','# Corin Marsh\n\n## Facts\n- Email: corin@example.com\n- Also known as: Corin; Zekai Marsh\n')
    nb.write('people/corin-b.md','# Corin Marsh\n\n## Facts\n- Email: corin.work@example.org\n- Also known as: Corin\n')
    nb.write('people/mia.md','# Mia Chen\n\n## Facts\n- Email: mia@harbour.example\n- Also known as: Mimi\n')
    return nb


def test_show_finds_a_person_by_name_alias_or_email(tmp_path):
    # A command that sends mail or hands off work names a person, not a path:
    # `co rem show corin` said "expected a Markdown record inside a co rem category".
    root=tmp_path/'rem';prepare(root);_people(root)
    for query in ('Mia Chen','mimi','MIA@harbour.example'):
        result=CliRunner().invoke(app,['rem','--root',str(root),'show',query])
        assert result.exit_code==0, (query, result.output)
        assert '# Mia Chen' in result.output


def test_show_lists_every_match_instead_of_guessing(tmp_path):
    # Three Corin pages in a real notebook: picking one would send to the wrong address.
    root=tmp_path/'rem';prepare(root);_people(root)
    result=CliRunner().invoke(app,['rem','--root',str(root),'show','corin'])
    assert result.exit_code!=0
    assert 'people/corin-a.md' in result.output and 'people/corin-b.md' in result.output
    assert 'corin@example.com' in result.output and 'corin.work@example.org' in result.output
    one=CliRunner().invoke(app,['rem','--root',str(root),'show','corin.work@example.org'])
    assert one.exit_code==0 and 'corin.work@example.org' in one.output


def test_show_names_searched_page_kinds_when_nobody_matches(tmp_path):
    root=tmp_path/'rem';prepare(root);_people(root)
    result=CliRunner().invoke(app,['rem','--root',str(root),'show','nobody'])
    assert result.exit_code!=0
    assert 'No page matches "nobody" in people, projects, orgs, skills or topics' in result.output


def test_a_name_in_the_title_brackets_is_a_name_too(tmp_path):
    # "Zia Tanaka (子亚)" and a second page aliased 子亚: `show 子亚` picked one.
    root=tmp_path/'rem';prepare(root);nb=Notebook(root)
    nb.write('people/a.md','# Zia Tanaka (子亚)\n\n## Facts\n- Email: z@unsw.example\n')
    nb.write('people/b.md','# Zia Tanaka\n\n## Facts\n- Email: z@hotmail.example\n- Also known as: 子亚\n')
    result=CliRunner().invoke(app,['rem','--root',str(root),'show','子亚'])
    assert result.exit_code!=0 and 'people/a.md' in result.output and 'people/b.md' in result.output


def test_a_page_opens_by_its_path_without_the_id(tmp_path):
    """`show projects/orchard` said no page matches while the listing showed the page (#1989)."""
    root = tmp_path / 'rem'; prepare(root); nb = Notebook(root)
    nb.write('projects/orchard-0a1b2c3d4e.md', '# Orchard Planner\n\nTree map.\n- Owner: Unknown\n')
    nb.write('projects/orchard-react-1b2c3d4e5f.md', '# Orchard React\n\nWidgets.\n')
    one = CliRunner().invoke(app, ['rem', '--root', str(root), 'show', 'projects/orchard'])
    assert one.exit_code == 0 and 'Tree map.' in one.output and 'Widgets.' not in one.output
    assert one.output.rstrip().endswith('investigate projects/orchard-0a1b2c3d4e.md')   # the next step names the real page
    nb.write('projects/orchard-2c3d4e5f6a.md', '# Orchard Budget\n\nCosts.\n')
    two = CliRunner().invoke(app, ['rem', '--root', str(root), 'show', 'projects/orchard'])
    assert two.exit_code != 0
    assert 'projects/orchard-0a1b2c3d4e.md' in two.output and 'projects/orchard-2c3d4e5f6a.md' in two.output


def test_nobody_to_review_is_not_an_empty_notebook(tmp_path):
    root = tmp_path / 'rem'; prepare(root); _people(root)
    said = CliRunner().invoke(app, ['rem', '--root', str(root), 'search', '--in', 'people', '--review'])
    assert said.exit_code == 0 and 'No people are waiting for review.' in said.output
    assert 'Run init' not in said.output
    data = CliRunner().invoke(app, ['rem', '--root', str(root), '--json', 'search', '--in', 'people', '--review'])
    assert json.loads(data.stdout)['data'] == []


def test_a_dry_run_with_no_attempts_left_does_not_name_a_sync_that_would_be_refused(tmp_path):
    root = tmp_path / 'rem'; prepare(root)
    def next_after(remaining):
        with patch('connectonion.rem.service.run_sync', return_value={'dry_run': True, 'daily_cap': {'remaining': remaining}}):
            return CliRunner().invoke(app, ['rem', '--root', str(root), 'sync', '--dry-run']).output.split('Next:')[-1]
    assert next_after(3).strip().endswith('sync')
    assert next_after(0).strip().endswith('status')
