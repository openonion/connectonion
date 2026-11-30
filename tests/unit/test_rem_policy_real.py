"""What the first run on a real notebook showed was missing (#3542): the record did not know the owner's own
mail, nobody made the agents and devices, and a machine with no known owner counted as his."""

from datetime import datetime, timezone

import pytest

from connectonion.network.trust import flow, nodes, record
from connectonion.rem import policy, service
from connectonion.rem.files import Notebook, read_json, state_path, write_json
from connectonion.rem.config import prepare

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


@pytest.fixture
def notebook(tmp_path, rem_clock):
    prepare(tmp_path)
    Notebook(tmp_path).write('people/fern.md', '# Fern Vale\n\n## Facts\n- Email: fern@example.test\n\nInvestigation: 2026-11-01\n')
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'record': 'people/me.md', 'addresses': ['owner@example.test']}})
    return tmp_path


def sent(root, key, to, subject, date, sender='owner@example.test'):
    from connectonion.rem.mail_archive import retain_message
    retain_message(root, 'gmail', {'id': key, 'from': sender, 'to': to, 'cc': [], 'subject': subject, 'date': date,
                                   'thread': key}, 'body', fetched_at=service.now().isoformat())


def archive(root):
    from connectonion.rem.store import refresh
    sent(root, 'a', ['fern@example.test'], 'Pilot pricing', '2026-11-20T01:00:00+00:00')
    sent(root, 'b', ['fern@example.test', 'nobody@example.test'], 'Usage export', '2026-11-21T01:00:00+00:00')
    sent(root, 'old', ['fern@example.test'], 'Two years ago', '2024-01-01T01:00:00+00:00')
    sent(root, 'self', ['owner@example.test'], 'Note to self', '2026-11-22T01:00:00+00:00')
    sent(root, 'a-copy', ['fern@example.test'], 'Pilot pricing', '2026-11-20T01:00:20+00:00')   # the Sent copy of 'a'
    sent(root, 'theirs', ['owner@example.test'], 'From Fern', '2026-11-23T01:00:00+00:00', sender='fern@example.test')
    refresh(root)


def test_the_owners_own_sent_mail_is_in_the_record_once_with_what_was_left_out(notebook):
    archive(notebook)

    first, second = policy.backfill_sent(notebook, NOW), policy.backfill_sent(notebook, NOW)

    rows = record.rows(notebook)
    assert [(row['ref'], row['what'][0]['title'], row['to'], row['decided_by'], row['source'], row['via']) for row in rows] == [
        ('sent:gmail:a', 'Pilot pricing', ['people/fern'], 'owner', 'observed', 'gmail'),
        ('sent:gmail:b', 'Usage export', ['people/fern', 'mail:nobody@example.test'], 'owner', 'observed', 'gmail')]
    assert rows[0]['at'] == '2026-11-20T01:00:00Z'
    assert {key: first[key] for key in ('sent', 'added', 'already', 'second_copies', 'no_recipient_or_date', 'recipients', 'recipients_with_page')} == {
        'sent': 4, 'added': 2, 'already': 0, 'second_copies': 1, 'no_recipient_or_date': 1, 'recipients': 2, 'recipients_with_page': 1}
    assert (second['added'], second['already'], second['second_copies']) == (0, 2, 1)
    assert read_json(state_path(notebook, policy.COVERAGE), {})['sent'] == 4
    assert 'chat' in first['not_read']


def test_a_send_found_in_the_archive_is_evidence_and_shows_as_what_they_know(notebook):
    archive(notebook)
    policy.backfill(notebook)
    pricing = next(row for row in record.rows(notebook) if row['ref'] == 'sent:gmail:a')

    nodes.add_open(notebook, 'people/fern', 'pilot pricing', ['pricing'], 'personal', pricing['id'])

    assert [told['what'][0]['title'] for told in policy.told(notebook)['people/fern.md']] == ['Usage export', 'Pilot pricing']


def test_many_rows_written_at_once_keep_their_own_time_and_count_on(tmp_path):
    record.append(tmp_path, flow='tell', what=[], to=[], via='x')
    two = record.extend(tmp_path, [{'at': '2026-01-02T00:00:00Z', 'flow': 'tell'}, {'at': '2026-01-03T00:00:00Z', 'flow': 'tell'}])

    assert [row['id'] for row in two] == ['f-20260102-2', 'f-20260103-3']
    assert [row['source'] for row in record.rows(tmp_path)] == ['system'] * 3
    assert record.extend(tmp_path, []) == []


# Agents and devices exist without anyone writing them

def test_code_makes_the_agents_it_can_hand_to_this_machine_and_each_registered_server(notebook, monkeypatch):
    from connectonion.rem import policy_own
    from connectonion.rem import policy_view
    monkeypatch.setattr(policy_own.socket, 'gethostname', lambda: 'Owners-MacBook.local')
    record.append(notebook, flow='hand', what=[{'title': 'fix the build'}], to=['agents/gemini'], via='task',
                  decided_by='rule', outcome='allow')
    registry = notebook / 'servers.yaml'
    registry.write_text('servers:\n  dmg-orders:\n    ssh: deploy@staging.example\n    last_check: ok\n')

    made = policy_own.ensure(notebook, registry)
    again = policy_own.ensure(notebook, registry)
    compiled = nodes.compile(notebook)

    # The configured runner and its fallback, whether or not anything was handed to them yet, and the one that was.
    assert (sorted(made), again) == (['agents/claude-code', 'agents/codex', 'agents/gemini', 'devices/dmg-orders',
                                      'devices/owners-macbook'], [])
    assert compiled['nodes']['agents/codex']['audience'] == 'private'
    assert ('agents/codex', 'runs_on', 'devices/owners-macbook') in {(edge['from'], edge['rel'], edge['to']) for edge in compiled['edges']}
    assert ('devices/owners-macbook', 'belongs_to', 'me') in {(edge['from'], edge['rel'], edge['to']) for edge in compiled['edges']}
    assert compiled['nodes']['devices/dmg-orders']['reach'] == ['ssh deploy@staging.example']
    assert compiled['problems'] == []
    # A name is shown as it was given: the server's as typed, this machine's without the network's `.local`.
    titles = {stub['path']: stub['title'] for stub in policy_view.stubs(notebook, set())}
    assert (titles['devices/dmg-orders.md'], titles['devices/owners-macbook.md'], titles['agents/claude-code.md']) == (
        'dmg-orders', 'Owners-MacBook', 'claude-code')
    assert policy_view.policies(notebook)['devices/owners-macbook.md']['this_machine'] is True


def test_a_file_the_owner_or_the_night_wrote_is_never_rewritten(tmp_path, monkeypatch):
    from connectonion.rem import policy_own
    monkeypatch.setattr(policy_own.socket, 'gethostname', lambda: 'mac')
    monkeypatch.setattr(policy_own, 'runners', lambda root: [])
    nodes.set_never(tmp_path, 'devices/mac', 'payroll')
    before = (tmp_path / 'devices/mac.policy.md').read_text()

    assert policy_own.ensure(tmp_path, tmp_path / 'none.yaml') == []
    assert (tmp_path / 'devices/mac.policy.md').read_text() == before


def test_a_server_nobody_claimed_asks_until_the_owner_says_whose_it_is(tmp_path, monkeypatch):
    from connectonion.rem import policy_own
    monkeypatch.setattr(policy_own.socket, 'gethostname', lambda: 'mac')
    monkeypatch.setattr(policy_own, 'runners', lambda root: [])
    registry = tmp_path / 'servers.yaml'
    registry.write_text('servers:\n  staging:\n    ssh: deploy@staging.example\n')
    policy_own.ensure(tmp_path, registry)
    nodes.compile(tmp_path)
    notes = [{'title': 'deploy notes', 'level': 'personal'}]

    assert flow.should_flow(tmp_path, notes, ['devices/mac'], 'ssh', flow='store').outcome == 'allow'
    assert flow.should_flow(tmp_path, notes, ['devices/staging'], 'ssh', flow='store').outcome == 'ask'

    nodes.set_owner(tmp_path, 'devices/staging', mine=True)
    nodes.compile(tmp_path)
    assert flow.should_flow(tmp_path, notes, ['devices/staging'], 'ssh', flow='store').outcome == 'allow'

    nodes.set_owner(tmp_path, 'devices/staging', mine=False)
    nodes.compile(tmp_path)
    theirs = flow.should_flow(tmp_path, notes, ['devices/staging'], 'ssh', flow='store')
    assert theirs.outcome == 'ask' and nodes.SOMEONE_ELSE in theirs.reached
    assert [row['flow'] for row in record.rows(tmp_path) if row['decided_by'] == 'owner'] == ['edge', 'edge']


def test_a_thread_answered_twice_in_a_day_is_one_line_with_its_count_and_the_record_keeps_both(notebook):
    from connectonion.rem.store import refresh
    sent(notebook, 'r1', ['fern@example.test'], 'RE: Pilot pricing', '2026-11-20T01:00:00+00:00')
    sent(notebook, 'r2', ['fern@example.test'], 'Re: Pilot pricing', '2026-11-20T05:00:00+00:00')
    sent(notebook, 'r3', ['fern@example.test'], '回复：Pilot pricing', '2026-11-20T07:00:00+00:00')
    sent(notebook, 'r4', ['fern@example.test'], 'Re: Pilot pricing', '2026-11-21T01:00:00+00:00')
    sent(notebook, 'other', ['fern@example.test'], 'Usage export', '2026-11-20T02:00:00+00:00')
    refresh(notebook)
    policy.backfill(notebook)

    shown = [(told['what'][0]['title'], told['at'][:10], told.get('count', 1)) for told in policy.told(notebook)['people/fern.md']]

    assert shown == [('Re: Pilot pricing', '2026-11-21', 1), ('回复：Pilot pricing', '2026-11-20', 3), ('Usage export', '2026-11-20', 1)]
    assert len([row for row in record.rows(notebook) if row['ref'].startswith('sent:')]) == 5


# A project whose repository is public is suggested as a public project; nothing is decided

def projects(root):
    book = Notebook(root)
    book.write('projects/onion.md', '# Onion\n\n## Facts\n- Repository: github.com/example/onion\n')
    book.write('projects/secret.md', '# Secret\n\n## Facts\n- Repository: github.com/example/secret\n')
    book.write('projects/zine.md', '# Zine\n\n## Facts\n- What it is: an open source art zine\n')
    book.write('projects/plain.md', '# Plain\n\n## Facts\n- What it is: a client engagement\n')


def test_code_suggests_a_project_whose_repository_is_public_and_asks_github_once_a_week(notebook):
    from connectonion.rem import policy_own
    projects(notebook)
    asked = []

    def check(repo):
        asked.append(repo)
        return 'PUBLIC' if repo == 'example/onion' else 'PRIVATE'

    first = policy_own.suggest_public_projects(notebook, check)
    second = policy_own.suggest_public_projects(notebook, check)
    compiled = nodes.compile(notebook)

    assert (first, second) == ({'suggested': ['projects/onion', 'projects/zine'], 'unchecked': []}, {'suggested': [], 'unchecked': []})
    assert sorted(asked) == ['example/onion', 'example/secret']   # each once: the answer is kept
    assert compiled['nodes']['projects/onion']['public_suggested'] == {'repo': 'example/onion'}
    assert compiled['nodes']['projects/zine']['public_suggested'] == {'page': 'open source'}
    assert not any('public' in node for node in compiled['nodes'].values())
    assert set(compiled['nodes']) == {'projects/onion', 'projects/zine'}


def test_a_check_that_cannot_be_made_suggests_nothing_and_says_why(notebook):
    from connectonion.rem import policy_own
    projects(notebook)

    def no_gh(repo):
        raise FileNotFoundError('gh')

    found = policy_own.suggest_public_projects(notebook, no_gh)

    assert found['suggested'] == ['projects/zine']
    assert [(row['project'], row['why']) for row in found['unchecked']] == [
        ('projects/onion', 'FileNotFoundError: could not ask GitHub'), ('projects/secret', 'FileNotFoundError: could not ask GitHub')]
    assert not (notebook / 'projects/onion.policy.md').exists()
