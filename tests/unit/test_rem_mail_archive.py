"""The first pass stores mail once and investigation can read it locally."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from connectonion.rem.config import prepare
from connectonion.rem.investigate import gather
from connectonion.rem.mail_archive import archive_init, person_index_path, project_index_path
from connectonion.rem.map import build_map


def test_mail_metadata_memo_tracks_observations_and_inventory(tmp_path, monkeypatch):
    from connectonion.rem import mail_archive as archive
    from connectonion.rem.files import state_path, write_json

    prepare(tmp_path)
    observed = state_path(tmp_path, 'mail/observed-metadata/gmail/one.json')
    observed.parent.mkdir(parents=True)
    row = {'type': 'mail', 'source': 'gmail', 'id': 'one', 'subject': 'Observed'}
    write_json(observed, row)
    inventory = state_path(tmp_path, 'source-inventory.jsonl')
    inventory.write_text(json.dumps({**row, 'subject': 'Initial'}) + '\n')
    reads = []
    original = Path.read_text

    def read(path, *args, **kwargs):
        reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)
    first = archive.mail_metadata(tmp_path)
    second = archive.mail_metadata(tmp_path)
    assert reads == [observed, inventory]
    assert first == second == [{**row, 'subject': 'Initial'}]
    assert first is not second and first[0] is second[0]
    first.clear()
    assert archive.mail_metadata(tmp_path) == second

    stat = observed.stat()
    os.utime(observed, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
    assert archive.mail_metadata(tmp_path) == second
    assert reads == [observed, inventory] * 2

    added = observed.with_name('two.json')
    write_json(added, {**row, 'id': 'two'})
    assert len(archive.mail_metadata(tmp_path)) == 2
    assert reads[-3:] == [observed, added, inventory]

    with inventory.open('a') as output:
        output.write(json.dumps({**row, 'id': 'three'}) + '\n')
    assert len(archive.mail_metadata(tmp_path)) == 3
    assert reads[-3:] == [observed, added, inventory]
    assert len(reads) == 10


def test_mail_metadata_memo_tracks_missing_inventory(tmp_path):
    from connectonion.rem.mail_archive import mail_metadata
    from connectonion.rem.files import state_path

    prepare(tmp_path)
    assert mail_metadata(tmp_path) == []
    inventory = state_path(tmp_path, 'source-inventory.jsonl')
    inventory.write_text(json.dumps({'type': 'mail', 'source': 'gmail', 'id': 'one'}) + '\n')
    assert len(mail_metadata(tmp_path)) == 1
    inventory.unlink()
    assert mail_metadata(tmp_path) == []



def test_org_mail_excludes_owner_and_notice_membership_in_archive_and_observations(tmp_path):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import domain_material, message_path, retain_message

    prepare(tmp_path)
    now = datetime.now(timezone.utc)
    write_json(state_path(tmp_path, 'mail/archive.json'), {
        'phase': 'complete', 'providers': ['gmail'], 'owner_addresses': ['owner@example.ai'],
        'range_start': (now - timedelta(days=30)).isoformat(), 'range_end': now.isoformat()})
    write_json(state_path(tmp_path, 'map.json'), {
        'people': [{'name': 'Owner', 'addresses': ['owner@example.ai']},
                   {'name': 'Mara', 'addresses': ['mara@example.ai']}],
        'automated_correspondents': [
            {'address': 'billing@service.example.net', 'addresses': ['alerts@example.ai']}]})
    rows = [
        ('billing', 'billing@service.example.net', ['owner@example.ai'], []),
        ('owner', 'owner@example.ai', ['Avery Lin <avery@partner.example.org>'], []),
        ('notice-member', 'avery@partner.example.org', ['alerts@example.ai'], []),
        ('notice-sender', 'alerts@example.ai', ['staff@example.ai'], []),
        ('mara', 'Mara <mara@example.ai>', ['owner@example.ai'], []),
        ('notice-with-person', 'billing@service.example.net', ['owner@example.ai'], ['mara@example.ai']),
        ('staff', 'staff@example.edu.au', ['owner@example.ai'], []),
    ]
    for storage in ('initial', 'observed'):
        for native, sender, recipients, cc in rows:
            row = {'id': f'{storage}-{native}', 'from': sender, 'to': recipients, 'cc': cc,
                   'date': (now - timedelta(days=1)).isoformat(), 'subject': 'Pilot'}
            retain_message(tmp_path, 'gmail', row, native, fetched_at=now.isoformat())
            if storage == 'initial':
                write_json(message_path(tmp_path, 'gmail', row['id']), {'provider': 'gmail', **row, 'body': native})

    for observed in (False, True):
        material, _, _ = domain_material(tmp_path, ['mail.example.ai', 'example.ai'], include_observed=observed)
        expected = {'initial-mara', 'initial-notice-with-person'}
        if observed:
            expected |= {'observed-mara', 'observed-notice-with-person'}
        assert {item['_mail_id'] for item in material['gmail']} == expected
    material, _, _ = domain_material(tmp_path, ['example.edu.au'], include_observed=True)
    assert {item['_mail_id'] for item in material['gmail']} == {'initial-staff', 'observed-staff'}
    items, coverage = gather('Example', ['mail.example.ai', 'example.ai'], days=20,
                             clients={}, subscriptions={}, archive_root=tmp_path, record='orgs/example.md')
    assert len(items) == 4
    assert [line for line in coverage if 'notice or owner-only messages' in line] == [
        '10 notice or owner-only messages on the domain left out']


def test_org_archive_exclusion_coverage_uses_the_requested_window_and_subscriptions(tmp_path):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import message_path

    prepare(tmp_path)
    now = datetime.now(timezone.utc)
    write_json(state_path(tmp_path, 'mail/archive.json'), {
        'phase': 'complete', 'providers': ['gmail', 'outlook'], 'owner_addresses': ['owner@example.ai'],
        'range_start': (now - timedelta(days=100)).isoformat(), 'range_end': now.isoformat()})
    write_json(state_path(tmp_path, 'map.json'), {
        'automated_correspondents': [{'address': 'billing@service.example.net'}]})
    for provider, native, age in [('gmail', 'current', 1), ('gmail', 'old', 90), ('outlook', 'unsubscribed', 1)]:
        write_json(message_path(tmp_path, provider, native), {
            'provider': provider, 'id': native, 'from': 'billing@service.example.net',
            'to': ['owner@example.ai'], 'date': (now - timedelta(days=age)).isoformat(), 'body': 'Invoice'})
    items, coverage = gather('Example', ['example.ai'], days=20, clients={},
                             subscriptions={'outlook': {'unsubscribed': True}},
                             archive_root=tmp_path, record='orgs/example.md')
    assert items == []
    assert [line for line in coverage if 'notice or owner-only messages' in line] == [
        '1 notice or owner-only messages on the domain left out']
    assert 'outlook: unsubscribed by the user; not searched' in coverage

def test_retained_domain_and_shared_contact_mail_reach_org_gather_without_extending_init(tmp_path):
    import hashlib
    from connectonion.rem.files import read_json, state_path, write_json
    from connectonion.rem.mail_archive import retain_message, saved_share, domain_material
    from connectonion.rem.mail import RELATED_ORG_SCOPE

    prepare(tmp_path)
    end = datetime.now(timezone.utc)
    manifest = {'phase': 'complete', 'providers': ['outlook'], 'target': 0,
                'owner_addresses': ['me@owner.example'],
                'range_start': (end - timedelta(days=30)).isoformat(),
                'range_end': (end - timedelta(days=1)).isoformat()}
    write_json(state_path(tmp_path, 'mail/archive.json'), manifest)
    inventory = state_path(tmp_path, 'source-inventory.jsonl')
    inventory.write_text('')
    rows = [
        ('outlook', 'staff', 'Staff <staff@sub.school.example>', ['me@owner.example']),
        ('outlook', 'owner', 'Me <me@owner.example>', ['Staff <staff@school.example>']),
        ('outlook', 'related', 'Alex <alex@related.example>', ['me@owner.example']),
        ('outlook', 'prefix', 'Staff <staff@not-school.example>', ['me@owner.example']),
        ('gmail', 'extra-provider', 'Staff <staff@school.example>', ['me@owner.example']),
    ]
    for provider, native, sender, recipients in rows:
        row = {'id': native, 'thread_id': 'same-subject', 'from': sender, 'to': recipients,
               'subject': 'Terms', 'date': (end - timedelta(days=5)).isoformat()}
        retain_message(tmp_path, provider, row, native + ' original', fetched_at=end.isoformat())

    items, coverage = gather('School', ['school.example', 'alex@related.example'], days=20,
                             clients={}, subscriptions={}, archive_root=tmp_path, record='orgs/school.md')
    short = lambda provider, native: provider + ':' + hashlib.sha256(native.encode()).hexdigest()[:12]
    by_source = {item['source']: item for item in items}
    assert set(by_source) == {short(provider, native) for provider, native, _, _ in rows if native != 'prefix'}
    assert by_source[short('outlook', 'owner')]['role'] == 'user'
    assert by_source[short('outlook', 'related')]['relationship_scope'] == RELATED_ORG_SCOPE
    assert not by_source[short('outlook', 'staff')].get('relationship_scope')
    assert by_source[short('outlook', 'staff')]['thread'] == 'mail:outlook:same-subject'
    assert by_source[short('gmail', 'extra-provider')]['captured_at'] == end.isoformat()
    assert any(note.startswith('gmail:') and '1 uncovered interval(s)' in note for note in coverage)
    assert all('requested body interval covered' not in note for note in coverage if note.startswith('gmail:'))
    assert domain_material(tmp_path, ['school.example'])[0]['outlook'] == []
    assert saved_share(tmp_path) == (0, 0)
    assert read_json(state_path(tmp_path, 'mail/archive.json'), {}) == manifest
    assert inventory.read_text() == ''
    intervals = []

    class Gmail:
        def my_addresses(self): return {'me@owner.example'}
        def list_with(self, domain, start, finish, max_results=1000):
            intervals.append((start, finish))
            return []

    gather('School', ['school.example'], days=20, clients={'gmail': Gmail()}, subscriptions={},
           archive_root=tmp_path, record='orgs/school.md')
    assert len(intervals) == 1
    assert datetime.fromisoformat(intervals[0][0]) < end - timedelta(days=19)
    withheld, _ = gather('School', ['school.example'], days=20, clients={},
                         subscriptions={'gmail': {'unsubscribed': True}}, archive_root=tmp_path,
                         record='orgs/school.md')
    assert all(not item['source'].startswith('gmail:') for item in withheld)


def test_observed_reply_reaches_next_person_gather_without_extending_init_coverage(tmp_path):
    import hashlib
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import retain_message, saved_share
    from connectonion.rem.fact_extract import extract

    prepare(tmp_path)
    end = datetime.now(timezone.utc)
    record = 'people/member.md'
    manifest = {'phase': 'complete', 'providers': ['outlook', 'gmail'], 'target': 0,
                'owner_addresses': ['me@example.org'],
                'range_start': (end - timedelta(days=2)).isoformat(),
                'range_end': (end - timedelta(days=1)).isoformat()}
    write_json(state_path(tmp_path, 'mail/archive.json'), manifest)
    inventory = state_path(tmp_path, 'source-inventory.jsonl')
    inventory.write_text('')
    rows = [
        ('outlook', 'ask', 'scope', ['Member <member@school.example>'], 'Please approve.'),
        ('outlook', 'reply', 'scope', [], 'Approved with additions.'),
        ('outlook', 'same-subject', 'other-scope', [], 'Different decision.'),
        ('gmail', 'provider-collision', 'scope', [], 'Different provider.'),
        ('outlook', 'no-thread', '', [], 'No conversation ID.'),
        ('outlook', 'address-prefix', 'scope-prefix', ['member-extra@school.example'], 'Other person.'),
    ]
    for number, (provider, native, thread, cc, body) in enumerate(rows):
        row = {'id': native, 'thread_id': thread, 'from': 'Lead <lead@school.example>',
               'to': ['Me <me@example.org>'], 'cc': cc, 'subject': 'Scope approval',
               'date': (end - timedelta(days=40-number)).isoformat()}
        retain_message(tmp_path, provider, row, body, fetched_at=end.isoformat())

    items, coverage = gather('Member', ['member@school.example'], days=60, clients={}, subscriptions={},
                             archive_root=tmp_path, record=record)
    expected = ['outlook:' + hashlib.sha256(native.encode()).hexdigest()[:12] for native in ('ask', 'reply')]
    assert [item['source'] for item in items] == expected
    assert not items[0].get('relationship_scope')
    assert 'not addressed to this person' in items[1]['relationship_scope']
    assert items[1]['text'] == 'Approved with additions.'
    facts = extract([item for item in items if not item.get('relationship_scope')], ['member@school.example'])
    reply_day = (end - timedelta(days=39)).date().isoformat()
    assert all(row['value'] != reply_day for row in facts if row['field'] == 'Last contact')
    assert any('2 loaded from private mail archive' in note and '2 uncovered interval(s)' in note for note in coverage)
    assert saved_share(tmp_path) == (0, 0)
    assert inventory.read_text() == ''
    assert not person_index_path(tmp_path, record).exists()
    assert json.loads(state_path(tmp_path, 'mail/archive.json').read_text()) == manifest
    from connectonion.rem.mail_archive import mail_metadata, participants

    class ListedArchive:
        def my_addresses(self): return {'me@example.org'}
        def list_with(self, address, start, finish):
            return [row for row in mail_metadata(tmp_path) if row['source'] == 'outlook'
                    and address in participants(row) and start <= row['date'] < finish]
        def get_email_body(self, native):
            raise AssertionError('Retained observations must not be fetched again')

    again, online_coverage = gather('Member', ['member@school.example'], days=60,
                                    clients={'outlook': ListedArchive()}, subscriptions={},
                                    archive_root=tmp_path, record=record)
    assert [item['source'] for item in again] == expected
    assert any('2 of them from the private mail archive' in note for note in online_coverage)
    assert not any('private init archive' in note for note in online_coverage)
    unsubscribed, _ = gather('Member', ['member@school.example'], days=60, clients={},
                            subscriptions={'outlook': {'unsubscribed': True}}, archive_root=tmp_path, record=record)
    assert unsubscribed == []


def test_org_new_exact_thread_reply_keeps_the_cited_older_original(tmp_path):
    import hashlib
    from connectonion.rem.files import Notebook, state_path, write_json
    from connectonion.rem.investigate import _mail_comparison
    from connectonion.rem.mail_archive import retain_message

    prepare(tmp_path)
    end = datetime.now(timezone.utc)
    write_json(state_path(tmp_path, 'mail/archive.json'), {
        'phase': 'complete', 'providers': ['outlook'], 'owner_addresses': ['me@owner.example'],
        'range_start': (end - timedelta(days=2)).isoformat(), 'range_end': (end - timedelta(days=1)).isoformat()})
    for native, days, thread in [('old-ask', 40, 'terms'), ('new-reply', 5, 'terms'), ('other-ask', 45, 'other')]:
        row = {'id': native, 'thread_id': thread, 'from': 'staff@school.example', 'to': ['me@owner.example'],
               'subject': 'Same subject', 'date': (end - timedelta(days=days)).isoformat()}
        retain_message(tmp_path, 'outlook', row, native + ' original', fetched_at=end.isoformat())
    source = lambda native: 'outlook:' + hashlib.sha256(native.encode()).hexdigest()[:12]
    book = Notebook(tmp_path)
    book.stub_org('orgs/school.md', 'School', ['school.example'])
    page = book.read('orgs/school.md').replace('- (none yet)', '- [1] ' + source('old-ask'))
    book.write('orgs/school.md', page)
    items, _ = gather('School', ['school.example'], days=20, clients={}, subscriptions={},
                      archive_root=tmp_path, record='orgs/school.md')
    compared = _mail_comparison(tmp_path, 'orgs/school.md', ['school.example'], items, items,
                                {source('old-ask'), source('other-ask')}, {})
    assert [item['source'] for item in compared] == [source('old-ask')]
    assert compared[0]['text'] == 'old-ask original'
    assert 'may predate the requested window' in compared[0]['comparison_scope']


def test_live_gather_retains_full_mail_and_recipients_outside_init_inventory(tmp_path):
    from connectonion.rem.files import read_json, state_path
    from connectonion.rem.mail_archive import observed_message_path
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh
    prepare(tmp_path)
    raw = 'From: Mentor\n--- Email Body ---\nAccepted.\n\nOn Tuesday wrote:\nPrevious proposal.'
    row = {'id': 'live-native', 'from': 'Mentor <mentor@example.org>',
           'to': ['Me <me@owner.example>'], 'cc': ['Guest <guest@example.org>'],
           'date': '2026-09-30T10:00:00Z', 'subject': 'Re: offer', 'thread_id': 'provider-thread'}

    class Mail:
        def my_addresses(self): return {'me@owner.example'}
        def list_with(self, *args): return [row]
        def get_email_body(self, message_id): return raw

    items, _ = gather('Mentor', ['mentor@example.org'], days=30, clients={'outlook': Mail()},
                      subscriptions={}, archive_root=tmp_path, record='people/mentor.md')
    assert len(items) == 1 and 'Previous proposal.' not in items[0]['text']
    assert items[0]['participants'] == {key: row[key] for key in ('from', 'to', 'cc')}
    saved = read_json(observed_message_path(tmp_path, 'outlook', row['id']), {})
    assert saved['body'] == raw and saved['fetched_at'] and saved['retained_at']
    assert items[0]['captured_at'] == saved['fetched_at']
    assert items[0]['retained_at'] == saved['retained_at']
    assert items[0]['input_scope'] == saved['input_scope']
    assert items[0]['body_format'] == saved['body_format']
    assert items[0]['thread'] == 'mail:outlook:provider-thread'
    assert not state_path(tmp_path, 'source-inventory.jsonl').exists()
    refresh(tmp_path)
    context = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + items[0]['source']}])[items[0]['source']]
    assert context['excerpt'].startswith('Accepted.') and 'Previous proposal.' in context['excerpt']
    assert context['thread'] == 'mail:outlook:provider-thread'
    assert context['participants'] == items[0]['participants']
    assert context['captured_at'] == saved['fetched_at']
    raw = 'Later provider rendering; different headers.'
    row['cc'] = ['a-new-recipient@example.org']
    again, _ = gather('Mentor', ['mentor@example.org'], days=30, clients={'outlook': Mail()},
                      subscriptions={}, archive_root=tmp_path, record='people/mentor.md')
    assert again[0]['text'] == items[0]['text']
    assert again[0]['participants'] == items[0]['participants']
    assert again[0]['captured_at'] == items[0]['captured_at']


def test_recovered_citation_keeps_unknown_retrieval_and_initial_coverage(tmp_path):
    import hashlib
    from connectonion.rem.files import atomic_write, read_json, state_path, write_json
    from connectonion.rem.mail_archive import observed_message_path, retain_message, saved_share, domain_material
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.store import refresh
    prepare(tmp_path)
    inventory = '{"type":"session","path":"original-window"}\n'
    atomic_write(state_path(tmp_path, 'source-inventory.jsonl'), inventory)
    manifest = {'phase': 'complete', 'target': 10, 'saved': 10, 'providers': ['outlook'],
                'range_start': '2026-07-01T00:00:00+00:00', 'range_end': '2026-10-01T00:00:00+00:00'}
    write_json(state_path(tmp_path, 'mail/archive.json'), manifest)
    row = {'id': 'older-native', 'from': 'Mentor <mentor@example.org>', 'to': ['me@owner.example'],
           'cc': ['guest@example.org'], 'date': '2025-01-01T10:00:00Z', 'subject': 'Terms'}
    raw = 'Long provider header ' * 60 + '\n--- Email Body ---\nOne occasion only.'
    scope = 'Historical citation recovery. Original retrieval time unknown; initial window unchanged.'
    retain_message(tmp_path, 'outlook', row, raw, fetched_at='', input_scope=scope)
    assert saved_share(tmp_path) == (0, 10)
    assert domain_material(tmp_path, ['example.org'])[0]['outlook'] == []
    first = read_json(observed_message_path(tmp_path, 'outlook', row['id']), {})
    retain_message(tmp_path, 'outlook', row, 'Later provider rendering', fetched_at='2026-10-03T10:00:00Z')
    assert read_json(observed_message_path(tmp_path, 'outlook', row['id']), {}) == first
    assert first['body'] == raw and first['fetched_at'] == '' and first['retained_at']
    assert state_path(tmp_path, 'source-inventory.jsonl').read_text() == inventory
    assert read_json(state_path(tmp_path, 'mail/archive.json'), {}) == manifest
    refresh(tmp_path)
    source = 'outlook:' + hashlib.sha256(row['id'].encode()).hexdigest()[:12]
    context = cited_context(tmp_path, [{'text': '## Sources\n- [1] ' + source}])[source]
    assert context['excerpt'] == 'One occasion only.'
    assert not context['truncated'] and not context['captured_at']
    assert context['retained_at'] == first['retained_at']
    assert context['input_scope'] == scope and context['body_format'] == first['body_format']
    assert cited_context(tmp_path, [{'text': 'No citations'}]) == {}
    assert os.stat(observed_message_path(tmp_path, 'outlook', row['id'])).st_mode & 0o777 == 0o600
    assert os.stat(state_path(tmp_path, 'mail/observed/outlook')).st_mode & 0o777 == 0o700
    index = person_index_path(tmp_path, 'people/mentor.md')
    index.parent.mkdir(parents=True)
    index.write_text('')
    items, _ = gather('Mentor', ['mentor@example.org'], days=36500, clients={}, subscriptions={},
                      archive_root=tmp_path, record='people/mentor.md')
    assert len(items) == 1 and items[0]['input_scope'] == scope
    assert items[0]['retained_at'] == first['retained_at'] and not items[0].get('captured_at')
    from connectonion.rem.evidence import write_evidence
    evidence = tmp_path / 'evidence'
    write_evidence(evidence, items)
    supplied = '\n'.join(path.read_text() for path in evidence.rglob('*.md'))
    assert 'Input scope: ' + scope in supplied
    assert 'Retained at: ' + first['retained_at'] in supplied and 'Captured at:' not in supplied


def test_initial_metadata_and_body_win_while_new_exact_thread_replies_are_added(tmp_path):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import mail_metadata, message_path, person_material, retain_message
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'mail/archive.json'), {
        'phase': 'complete', 'providers': ['outlook'], 'owner_addresses': ['me@example.org'],
        'range_start': '2026-10-01T00:00:00+00:00', 'range_end': '2026-10-03T00:00:00+00:00'})
    original = {'type': 'mail', 'source': 'outlook', 'id': 'shared', 'thread': 'original-thread',
                'from': 'lead@school.example', 'to': ['member@school.example'], 'cc': [],
                'date': '2026-10-01T00:00:00Z', 'subject': 'Scope'}
    inventory = state_path(tmp_path, 'source-inventory.jsonl')
    inventory.write_text(json.dumps(original) + '\n')
    path = message_path(tmp_path, 'outlook', 'shared')
    snapshot = {**original, 'provider': 'outlook', 'body': 'Original request.'}
    write_json(path, snapshot)
    index = person_index_path(tmp_path, 'people/member.md')
    index.parent.mkdir(parents=True)
    index.write_text(json.dumps({'provider': 'outlook', 'id': 'shared', 'message': str(path.relative_to(tmp_path))}) + '\n')
    retain_message(tmp_path, 'outlook', {**original, 'thread_id': 'later-thread'},
                   'Changed rendering.', fetched_at='2026-10-03T12:00:00Z')
    for native, thread in [('correct-reply', 'original-thread'), ('wrong-reply', 'later-thread')]:
        row = {'id': native, 'thread_id': thread, 'from': 'me@example.org', 'to': ['lead@school.example'],
               'cc': [], 'date': '2026-10-02T00:00:00Z', 'subject': 'Scope'}
        retain_message(tmp_path, 'outlook', row, native, fetched_at='2026-10-03T12:00:00Z')
    assert next(row for row in mail_metadata(tmp_path) if row['id'] == 'shared') == original
    material, start, end = person_material(tmp_path, 'people/member.md', handles=['member@school.example'])
    assert [item['_mail_id'] for item in material['outlook']] == ['shared', 'correct-reply']
    assert material['outlook'][0]['text'] == 'Original request.'
    assert {item['thread'] for item in material['outlook']} == {'mail:outlook:original-thread'}
    assert material['outlook'][1]['relationship_scope'] and material['outlook'][1]['role'] == 'user'
    assert (start.isoformat(), end.isoformat()) == ('2026-10-01T00:00:00+00:00', '2026-10-03T00:00:00+00:00')
    assert json.loads(path.read_text()) == snapshot


def test_observed_direct_membership_uses_saved_headers_not_only_metadata(tmp_path):
    from connectonion.rem.files import read_json, state_path, write_json
    from connectonion.rem.mail_archive import person_material, retain_message
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'mail/archive.json'), {
        'phase': 'complete', 'providers': ['outlook'], 'owner_addresses': ['me@example.org'],
        'range_start': '2026-10-01T00:00:00+00:00', 'range_end': '2026-10-03T00:00:00+00:00'})
    index = person_index_path(tmp_path, 'people/member.md')
    index.parent.mkdir(parents=True)
    index.write_text('')
    row = {'id': 'unrelated', 'thread_id': 'scope', 'from': 'lead@school.example',
           'to': ['other@school.example'], 'cc': [], 'date': '2026-10-01T00:00:00Z', 'subject': 'Scope'}
    retain_message(tmp_path, 'outlook', row, 'Mentions member@school.example in body only.', fetched_at='')
    metadata = next(state_path(tmp_path, 'mail/observed-metadata/outlook').glob('*.json'))
    write_json(metadata, {**read_json(metadata, {}), 'cc': ['member@school.example']})
    material, _, _ = person_material(tmp_path, 'people/member.md', handles=['member@school.example'])
    assert material['outlook'] == []


def test_mail_metadata_rejects_linked_provider_directory(tmp_path):
    import pytest
    from connectonion.rem.files import RemError, state_path
    from connectonion.rem.mail_archive import mail_metadata
    prepare(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'mail.json').write_text('{}')
    folder = state_path(tmp_path, 'mail/observed-metadata')
    folder.mkdir(parents=True)
    (folder / 'outlook').symlink_to(outside, target_is_directory=True)
    with pytest.raises(RemError, match='Symlinks'):
        mail_metadata(tmp_path)


def test_material_keeps_named_corecipients_separate_from_the_reply_author():
    from connectonion.rem.mail_archive import _material_item
    from connectonion.rem.runner import readable_material
    snapshot = {"provider": "outlook", "id": "group-reply", "from": "Mentor <mentor@school.example>",
                "to": ["Me <me@example.org>", "Alex Chen <a@school.example>"],
                "cc": ["Guest <guest@school.example>"], "date": "2026-09-11T12:00:00Z",
                "body": "--- Email Body ---\nIt is not too late to submit.\nMentor", "subject": "Re: project"}
    item = _material_item(snapshot, {"me@example.org"})
    assert item["role"] == "other" and item["speaker"] == snapshot["from"]
    assert item["participants"] == {key: snapshot[key] for key in ("from", "to", "cc")}
    supplied = readable_material([item])
    assert 'Alex Chen <a@school.example>' in supplied and 'Guest <guest@school.example>' in supplied
    assert item["text"] == snapshot["body"]


def test_person_archive_keeps_exact_thread_replies_after_cc_member_is_dropped(tmp_path):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.mail_archive import message_path, person_material
    from connectonion.rem.fact_extract import extract
    prepare(tmp_path)
    record = "people/member.md"
    rows = [
        {"source": "outlook", "id": "request", "thread": "scope", "from": "lead@school.example",
         "to": ["me@example.org"], "cc": ["member@school.example"], "date": "2026-10-01T00:00:00Z"},
        {"source": "outlook", "id": "approval", "thread": "scope", "from": "me@example.org",
         "to": ["lead@school.example"], "cc": [], "date": "2026-10-02T00:00:00Z"},
        {"source": "outlook", "id": "other-team", "thread": "other", "from": "lead@school.example",
         "to": ["me@example.org"], "cc": [], "date": "2026-10-02T01:00:00Z"},
        {"source": "gmail", "id": "collision", "thread": "scope", "from": "lead@school.example",
         "to": ["me@example.org"], "cc": [], "date": "2026-10-02T02:00:00Z"},
        {"source": "outlook", "id": "unthreaded", "thread": "", "from": "lead@school.example",
         "to": ["me@example.org"], "cc": [], "date": "2026-10-02T03:00:00Z"},
    ]
    write_json(state_path(tmp_path, "mail/archive.json"), {
        "phase": "complete", "providers": ["outlook", "gmail"], "owner_addresses": ["me@example.org"],
        "range_start": "2026-10-01T00:00:00+00:00", "range_end": "2026-10-03T00:00:00+00:00"})
    state_path(tmp_path, "source-inventory.jsonl").write_text("".join(
        json.dumps({"type": "mail", "subject": "Scope approval", **r}) + "\n" for r in rows))
    for row in rows:
        write_json(message_path(tmp_path, row["source"], row["id"]), {
            **row, "provider": row["source"], "subject": "Scope approval",
            "body": "Approved with additions." if row["id"] == "approval" else "Please approve."})
    index = person_index_path(tmp_path, record)
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps({"provider": "outlook", "id": "request", "roles": ["cc"],
        "message": str(message_path(tmp_path, "outlook", "request").relative_to(tmp_path))}) + "\n")
    material, _, _ = person_material(tmp_path, record)
    items = material["outlook"]
    assert len(items) == 2 and not material["gmail"]
    request, approval = items
    assert "relationship_scope" not in request
    assert "not addressed to this person" in approval["relationship_scope"]
    assert approval["role"] == "user" and approval["text"] == "Approved with additions."
    facts = extract([i for i in items if not i.get("relationship_scope")], ["member@school.example"])
    assert all(r["value"] != "2026-10-02" for r in facts if r["field"] == "Last contact")


def test_init_archive_is_private_resumable_and_people_read_it_without_listing(tmp_path):
    prepare(tmp_path)
    skills = tmp_path / "source-skills"
    skills.mkdir()
    when = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    rows = [{"id": "shared", "date": when, "from": "me@example.org",
             "to": ["a@example.org", "b@example.org"], "cc": [], "subject": "Plan"},
            {"id": "reply", "date": (datetime.fromisoformat(when) + timedelta(minutes=1)).isoformat(),
             "from": "a@example.org",
             "to": ["me@example.org"], "cc": [], "subject": "Re: Plan"},
            # b answers too: someone who only ever got one mail has no page to index (#2057).
            {"id": "b-reply", "date": (datetime.fromisoformat(when) + timedelta(minutes=2)).isoformat(),
             "from": "b@example.org",
             "to": ["me@example.org"], "cc": [], "subject": "Re: Plan"}]

    class Mail:
        reads = 0

        def my_addresses(self):
            return {"me@example.org"}

        def list_between(self, start, end, limit):
            return [row for row in rows if start <= row["date"] < end]

        def get_email_body(self, message_id):
            self.reads += 1
            return f"--- Email Body ---\nbody {message_id}"

        def list_with(self, address, start, end):
            raise AssertionError("A fresh init archive should cover existing mail")

    mail = Mail()
    report = build_map(tmp_path, {}, {"gmail": mail}, days=1, skill_directories=[skills],
                       capture_sources=True)
    archive = archive_init(tmp_path, report, {"gmail": mail})
    assert archive["phase"] == "complete" and archive["saved"] == 3
    assert mail.reads == 3
    again = archive_init(tmp_path, report, {"gmail": mail})
    assert again["reused"] == 3 and mail.reads == 3
    by_address = {row.get("address"): row["record"] for row in report["people"]}
    a, b = by_address["a@example.org"], by_address["b@example.org"]
    assert len(person_index_path(tmp_path, a).read_text().splitlines()) == 2
    assert len(person_index_path(tmp_path, b).read_text().splitlines()) == 2
    stored = list((tmp_path / ".state/mail/messages/gmail").glob("*.json"))
    assert len(stored) == 3  # shared message is indexed twice, stored once
    assert all(os.stat(path).st_mode & 0o777 == 0o600 for path in stored)
    assert "body shared" not in (tmp_path / a).read_text()
    # Other people's mail is owner-only at every level, and no page outside
    # .state carries a body.
    for folder in ("mail", "mail/messages", "mail/messages/gmail", "mail/people", "mail/projects"):
        assert os.stat(tmp_path / ".state" / folder).st_mode & 0o777 == 0o700
    pages = [path for path in tmp_path.rglob("*") if path.is_file() and ".state" not in path.parts]
    assert pages and not [path for path in pages if "body shared" in path.read_text(errors="ignore")]
    # Map metadata is persisted by the CLI after archiving; mimic that handoff.
    from connectonion.rem.files import state_path, write_json
    write_json(state_path(tmp_path, "map.json"), {**report, "mail_archive": archive})
    items, coverage = gather("A", ["a@example.org"], days=1, clients={}, subscriptions={},
                             archive_root=tmp_path, record=a)
    assert [item["text"] for item in items] == ["--- Email Body ---\nbody shared",
                                                 "--- Email Body ---\nbody reply"]
    assert any("loaded from private mail archive" in note for note in coverage)
    # An org is read from the same archive by domain: no provider, no listing (#1963).
    items, coverage = gather("Example", ["example.org"], days=1, clients={}, subscriptions={},
                             archive_root=tmp_path, record="orgs/example.md")
    assert [item["text"] for item in items] == ["--- Email Body ---\nbody shared",
                                                 "--- Email Body ---\nbody reply",
                                                 "--- Email Body ---\nbody b-reply"]
    assert any("3 loaded from private mail archive" in note for note in coverage)
    items, _ = gather("Other", ["other.org"], days=1, clients={}, subscriptions={},
                      archive_root=tmp_path, record="orgs/other.md")
    assert items == []


    class DeltaMail:
        calls = []
        attachments = []
        def my_addresses(self): return {"me@example.org"}
        def list_with(self, address, start, end):
            self.calls.append((address, start, end))
            return []
        def list_attachments(self, message_id):
            self.attachments.append(message_id)
            if message_id != "shared":
                return []
            return [{"id": "decision", "filename": "decision.txt",
                     "mime_type": "text/plain", "size": 17}]
        def download_attachments(self, message_id, folder):
            raise AssertionError("Gather indexes attachments; the investigator selects downloads")
    delta = DeltaMail()
    items, _ = gather("A", ["a@example.org"], days=1, clients={"gmail": delta}, subscriptions={},
                      archive_root=tmp_path, record=a, attachments_dir=tmp_path / ".state/attachments")
    assert len(delta.calls) == 1
    assert delta.calls[0][1] >= archive["range_end"]
    assert sorted(delta.attachments) == ["reply", "shared"]
    indexes = [item for item in items if item["role"] == "attachments-index"]
    assert len(indexes) == 1 and indexes[0]["reference"] == "gmail:shared"
    assert indexes[0]["attachments"] == [{"id": "decision", "filename": "decision.txt",
                                          "mime_type": "text/plain", "size": 17}]


def test_all_history_map_archives_recent_bodies_only(tmp_path):
    prepare(tmp_path)
    skills = tmp_path / "source-skills"
    skills.mkdir()
    recent = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    old = "1998-06-01T00:00:00+00:00"
    rows = [{"id": "old", "date": old, "from": "old@example.org", "to": ["me@example.org"]},
            {"id": "recent", "date": recent, "from": "recent@example.org", "to": ["me@example.org"]}]

    class Mail:
        read = []
        def my_addresses(self): return {"me@example.org"}
        def list_between(self, start, end, limit):
            return [row for row in rows if start <= row["date"] < end][:limit]
        def get_email_body(self, message_id):
            self.read.append(message_id)
            return "body"

    mail = Mail()
    report = build_map(tmp_path, {}, {"gmail": mail}, days=36500,
                       all_history=True, skill_directories=[skills], capture_sources=True)
    assert report["all_history"] and report["source_inventory"]["mail_observed"] == 2
    archive = archive_init(tmp_path, report, {"gmail": mail}, archive_days=90)
    assert archive["target"] == archive["saved"] == 1
    assert mail.read == ["recent"]
    assert "1998" not in (tmp_path / ".state/mail/summary.md").read_text()


def test_init_archive_builds_project_source_file(tmp_path, monkeypatch):
    rem = tmp_path / "notebook"
    prepare(rem)
    skills = tmp_path / "source-skills"
    skills.mkdir()
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    source = sessions / "rollout-one.jsonl"
    source.write_text(json.dumps({"type": "session_meta", "payload": {"id": "one", "cwd": "/repo/project",
                                                                     "originator": "codex_cli_rs"}}) + "\n")
    subscription = {"codex": {"kind": "codex", "root": str(sessions), "enabled": True}}
    def scan(subscriptions, days, root, on_session=None):
        if on_session:
            on_session("codex", source, datetime.now(timezone.utc), "/repo/project")
        return [{"path": "/repo/project", "repo": "/repo/project", "origin": "",
                 "first": "2026-09-26", "last": "2026-09-26", "sessions": 1}]
    monkeypatch.setattr("connectonion.rem.map.scan_projects", scan)
    report = build_map(rem, subscription, {}, days=1, skill_directories=[skills],
                       capture_sources=True)
    archive = archive_init(rem, report, {})
    assert archive["project_indexes"] == 1
    index = project_index_path(rem, report["projects"][0]["record"])
    assert json.loads(index.read_text().splitlines()[0])["path"] == str(source)


def test_failed_body_fetch_resumes_without_refetching_successful_mail(tmp_path):
    prepare(tmp_path)
    skills = tmp_path / "source-skills"
    skills.mkdir()
    when = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

    class Mail:
        calls = []
        fail_once = True
        def my_addresses(self): return {"me@example.org"}
        def list_between(self, start, end, limit):
            return [{"id": item, "date": when, "from": "a@example.org", "to": ["me@example.org"]}
                    for item in ("one", "two")] if start <= when < end else []
        def get_email_body(self, message_id):
            self.calls.append(message_id)
            if message_id == "two" and self.fail_once:
                self.fail_once = False
                raise TimeoutError("temporary")
            return f"body {message_id}"

    mail = Mail()
    report = build_map(tmp_path, {}, {"gmail": mail}, days=1, skill_directories=[skills],
                       capture_sources=True)
    first = archive_init(tmp_path, report, {"gmail": mail})
    assert first["phase"] == "partial" and (first["saved"], first["failed"]) == (1, 1)
    second = archive_init(tmp_path, report, {"gmail": mail})
    assert second["phase"] == "complete" and (second["reused"], second["saved"]) == (1, 1)
    assert sorted(mail.calls[:2]) == ["one", "two"] and mail.calls[2:] == ["two"]


# ------------------------------------------- the 1.9.0a6 acceptance run (#2035)

T0 = datetime(2026, 9, 30, 9, 0, tzinfo=timezone.utc)


class Bodies:
    def __init__(self):
        self.calls = []

    def get_email_body(self, message_id):
        self.calls.append(message_id)
        return f"--- Email Body ---\nbody {message_id}"


class Clock:
    """A monotonic clock that moves 10 seconds a reading."""
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        self.value += 10
        return self.value


def _inventory(root, count=6):
    from connectonion.rem.files import atomic_write, state_path, write_json
    rows = [{"type": "mail", "source": "gmail", "id": f"m{n}", "date": (T0 - timedelta(days=n)).isoformat(),
             "from": "a@example.org", "to": ["me@example.org"], "cc": [], "subject": f"S{n}"} for n in range(count)]
    atomic_write(state_path(root, "source-inventory.jsonl"), "".join(json.dumps(row) + "\n" for row in rows))
    report = {"started": T0.isoformat(), "days": 90, "people": [], "projects": [], "errors": [],
              "owner": {"record": "people/me.md", "addresses": ["me@example.org"]}}
    write_json(state_path(root, "map.json"), report)
    return report


def test_first_archive_fetches_bodies_concurrently_and_reuses_them(tmp_path):
    import threading

    prepare(tmp_path)
    report = _inventory(tmp_path, count=10)
    together = threading.Barrier(10, timeout=5)

    class Mail:
        def get_email_body(self, message_id):
            together.wait()
            return message_id

    archived = archive_init(tmp_path, report, {"gmail": Mail()})
    assert archived["phase"] == "complete" and archived["saved"] == 10
    reused = archive_init(tmp_path, report, {"gmail": Mail()})
    assert reused["reused"] == 10 and reused["saved"] == 0


def test_a_stalled_archive_reports_automatic_scheduled_resumption(tmp_path):
    """#2035: archive.json sat at `phase: running` (550 of 3,152) for a day and status said nothing."""
    from connectonion.rem.files import read_json, state_path, write_json
    from connectonion.rem.mail_archive import archive_state
    prepare(tmp_path)
    report = _inventory(tmp_path)
    paused = archive_init(tmp_path, report, {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    assert paused["phase"] == "paused" and paused["saved"] == 2
    manifest = read_json(state_path(tmp_path, "mail/archive.json"), {})
    assert manifest["updated"] == T0.isoformat()
    write_json(state_path(tmp_path, "mail/archive.json"), {**manifest, "phase": "running"})   # the process died

    fresh = archive_state(tmp_path, now=T0 + timedelta(minutes=2))
    assert fresh["phase"] == "running" and not fresh["stalled"]
    stalled = archive_state(tmp_path, now=T0 + timedelta(hours=20))
    assert stalled["stalled"] and (stalled["on_disk"], stalled["target"]) == (2, 6)
    assert "no progress since 2026-09-30T09:00" in stalled["summary"]
    assert "next scheduled run resumes it" in stalled["summary"]
    assert "co rem sync" not in stalled["summary"]
    write_json(state_path(tmp_path, "mail/archive.json"), {**manifest, "phase": "complete"})
    assert archive_state(tmp_path, now=T0) is None                       # nothing to say


def test_the_next_sync_resumes_from_the_bodies_already_saved(tmp_path):
    from connectonion.rem.mail_archive import archive_state, resume_stalled
    prepare(tmp_path)
    report = _inventory(tmp_path)
    archive_init(tmp_path, report, {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    mail = Bodies()

    later = T0 + timedelta(hours=20)
    first = resume_stalled(tmp_path, {"gmail": mail}, seconds=25, clock=Clock(), now=lambda: later)
    assert first["phase"] == "paused" and first["reused"] == 2 and mail.calls == ["m2", "m3"]
    assert resume_stalled(tmp_path, {"gmail": mail}, now=lambda: later) is None   # paused just now: not stalled
    done = resume_stalled(tmp_path, {"gmail": mail}, now=lambda: later + timedelta(hours=1))
    assert done["phase"] == "complete" and done["reused"] == 4 and mail.calls == ["m2", "m3", "m4", "m5"]
    assert archive_state(tmp_path, now=later + timedelta(hours=9)) is None
    assert resume_stalled(tmp_path, {"gmail": mail}, now=lambda: later + timedelta(hours=9)) is None


def test_a_stalled_archive_waits_when_its_mailbox_cannot_be_read(tmp_path):
    from connectonion.rem.mail_archive import resume_stalled
    prepare(tmp_path)
    archive_init(tmp_path, _inventory(tmp_path), {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    left = resume_stalled(tmp_path, {}, now=lambda: T0 + timedelta(hours=20))
    assert left == {"phase": "paused", "resumed": False, "reason": "gmail unavailable"}


def test_status_shows_an_incomplete_archive(tmp_path):
    from connectonion.rem.service import status
    prepare(tmp_path)
    archive_init(tmp_path, _inventory(tmp_path), {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    shown = status(tmp_path)["mail_archive"]
    assert shown["phase"] == "paused" and (shown["on_disk"], shown["target"]) == (2, 6)


# ------------------------------------------- the 1.9.0a7 acceptance run (#2042)


def _with_person(root):
    from connectonion.rem.files import state_path, write_json
    report = _inventory(root)
    report["people"] = [{"record": "people/a.md", "addresses": ["a@example.org"]}]
    write_json(state_path(root, "map.json"), report)
    return report


class Listing(Bodies):
    """A mailbox that lists the six inventory messages and serves their bodies."""

    def my_addresses(self):
        return {"me@example.org"}

    def list_with(self, address, start, end):
        return [{"id": f"m{n}", "date": (T0 - timedelta(days=n)).isoformat(), "from": "a@example.org",
                 "to": ["me@example.org"], "subject": f"S{n}"} for n in range(6)]


def test_an_investigation_reads_the_bodies_a_paused_archive_saved_and_fetches_only_the_rest(tmp_path):
    """#2042: 2,693 of 3,152 bodies were saved and every investigation said
    "0 loaded from private mail archive" and fetched all of them again."""
    prepare(tmp_path)
    report = _with_person(tmp_path)
    paused = archive_init(tmp_path, report, {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    assert paused["phase"] == "paused" and paused["people_indexes"] == 2   # indexed at the pause, not only at the end
    mail = Listing()
    items, coverage = gather("A", ["a@example.org"], days=36500, clients={"gmail": mail}, subscriptions={},
                             archive_root=tmp_path, record="people/a.md")
    assert sorted(mail.calls) == ["m2", "m3", "m4", "m5"]          # m0 and m1 came from disk
    assert len(items) == 6
    note = next(line for line in coverage if line.startswith("gmail"))
    assert "2 loaded from private mail archive (2 of 6 bodies saved so far)" in note
    assert "searched on the server for a@example.org" in note     # the rest still asked the mailbox


def test_an_org_reads_a_paused_archive_too(tmp_path):
    prepare(tmp_path)
    archive_init(tmp_path, _with_person(tmp_path), {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    items, coverage = gather("Example", ["example.org"], days=36500, clients={}, subscriptions={},
                             archive_root=tmp_path, record="orgs/example.md")
    assert [item["subject"] for item in items] == ["S1", "S0"]
    assert any("2 loaded from private mail archive (2 of 6 bodies saved so far)" in line for line in coverage)


def test_a_sync_that_resumes_the_archive_says_how_far_it_has_got(tmp_path):
    """#2042: a sync spent 5 minutes saving bodies under "Reading new material…" and said nothing else."""
    from connectonion.rem.mail_archive import resume_stalled
    prepare(tmp_path)
    archive_init(tmp_path, _inventory(tmp_path), {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    said = []
    resume_stalled(tmp_path, {"gmail": Bodies()}, now=lambda: T0 + timedelta(hours=20), say=said.append)
    assert said[0] == "Saving mail bodies: 2 of 6 saved by init; resuming for at most 5 minutes"
    assert said[-1] == "Saving mail bodies: 6 of 6, done"
    assert len(said) <= 12

def test_one_missing_body_does_not_take_the_whole_archive_away(tmp_path):
    """A real first run (2026-10-01): 1 of 1,883 bodies timed out, the archive
    was 'partial', and every person and organisation page skipped it for server
    searches -- 62 pages found nothing under 16 parallel searches. Only a page
    that needs the missing message falls back."""
    from connectonion.rem.mail_archive import domain_material, person_material
    prepare(tmp_path)
    skills = tmp_path / "source-skills"
    skills.mkdir()
    when = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    rows = [{"id": "one", "date": when, "from": "Alice Alpha <a@alpha.example>", "to": ["me@example.org"], "subject": "Plan"},
            {"id": "two", "date": when, "from": "Bob Beta <b@beta.example>", "to": ["me@example.org"], "subject": "Plan"},
            {"id": "three", "date": when, "from": "me@example.org", "to": ["a@alpha.example"], "subject": "Re: Plan"},
            {"id": "four", "date": when, "from": "me@example.org", "to": ["b@beta.example"], "subject": "Re: Plan"}]

    class Mail:
        def my_addresses(self): return {"me@example.org"}
        def list_between(self, start, end, limit): return [r for r in rows if start <= r["date"] < end]
        def get_email_body(self, message_id):
            if message_id == "two":
                raise TimeoutError("read timed out")
            return f"body {message_id}"

    report = build_map(tmp_path, {}, {"gmail": Mail()}, days=1, skill_directories=[skills], capture_sources=True)
    archive = archive_init(tmp_path, report, {"gmail": Mail()})
    assert archive["phase"] == "partial" and archive["failed"] == 1
    by_address = {row.get("address"): row["record"] for row in report["people"]}
    assert person_material(tmp_path, by_address["a@alpha.example"]) is not None
    beta = person_material(tmp_path, by_address["b@beta.example"])
    assert beta is not None  # the sent reply remains available despite one missing incoming body
    assert "body four" in str(beta) and "body two" not in str(beta)
    assert domain_material(tmp_path, ["alpha.example"]) is not None


def test_keeping_a_fetched_mail_waits_for_a_busy_notebook_instead_of_failing_the_page(tmp_path, monkeypatch):
    """A 30-second wait lost UNSW's page while a promotion held the lock (1.9.1b5 first run)."""
    from contextlib import contextmanager
    from connectonion.rem import mail_archive
    from connectonion.rem.files import WRITE_WAIT_SECONDS
    waits = []

    @contextmanager
    def lock(root, wait=0):
        waits.append(wait)
        yield

    monkeypatch.setattr(mail_archive, "maintenance_lock", lock)
    mail_archive.retain_message(tmp_path, "gmail", {"id": "m1", "date": "2026-10-01", "from": "a@x.y"}, "body",
                                fetched_at="2026-10-09T00:00:00Z")
    assert waits == [WRITE_WAIT_SECONDS] and WRITE_WAIT_SECONDS >= 300


def test_the_header_ledger_extends_while_contiguous_and_restarts_after_a_gap(tmp_path):
    """#3693: what the collect listed, by provider, and the one window it covers without a hole."""
    from datetime import datetime
    from connectonion.rem.mail_archive import header_rows, header_window, record_headers
    t = datetime.fromisoformat
    first = {"id": "a", "date": "2026-11-02T09:00:00+00:00", "from": "Rowan <rowan@example.org>",
             "to": ["me@example.org"], "cc": [], "subject": "Pilot", "thread_id": "t1"}
    later = {**first, "id": "b", "date": "2026-12-01T09:00:00+00:00", "thread_id": "t2"}
    record_headers(tmp_path, "gmail", [first], t("2026-11-01T00:00:00+00:00"), t("2026-11-03T00:00:00+00:00"))
    record_headers(tmp_path, "gmail", [first, later], t("2026-11-03T00:00:00+00:00"), t("2026-12-02T00:00:00+00:00"))
    assert header_window(tmp_path, "gmail") == (t("2026-11-01T00:00:00+00:00"), t("2026-12-02T00:00:00+00:00"))
    rows = header_rows(tmp_path, "gmail", t("2026-11-01T00:00:00+00:00"), t("2026-12-02T00:00:00+00:00"))
    assert [row["id"] for row in rows] == ["a", "b"]                  # listed twice, kept once
    assert rows[0]["thread"] == "t1" and rows[0]["source"] == "gmail" and rows[0]["to"] == ["me@example.org"]
    assert [row["id"] for row in header_rows(tmp_path, "gmail", t("2026-11-10T00:00:00+00:00"),
                                             t("2026-12-02T00:00:00+00:00"))] == ["b"]
    assert header_window(tmp_path, "outlook") is None
    # A scan that starts after the ledger ends leaves a hole: the window starts again.
    record_headers(tmp_path, "gmail", [], t("2026-12-05T00:00:00+00:00"), t("2026-12-06T00:00:00+00:00"))
    assert header_window(tmp_path, "gmail") == (t("2026-12-05T00:00:00+00:00"), t("2026-12-06T00:00:00+00:00"))
