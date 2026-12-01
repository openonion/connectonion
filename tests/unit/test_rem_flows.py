"""#3547: who was told what, derived read-only from the files that already record it; invented people only."""
import json

import pytest

from connectonion.rem import direct_send, flows, owner_today, reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json

MIA, QUINN = 'people/mia-chen.md', 'people/quinn-alder.md'
DRAFT = 'a' * 32


@pytest.fixture
def notebook(tmp_path, rem_clock):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_person(MIA, 'Mia Chen', ['mia@harbour.example'], email='mia@harbour.example')
    book.stub_person(QUINN, 'Quinn Alder', ['quinn@fernhill.example'], email='quinn@fernhill.example')
    return tmp_path


def _draft(root, status='sent', body='Thanks Mia, the pilot review is attached.', **fields):
    write_json(state_path(root, f'drafts/{DRAFT}.json'), {
        'id': DRAFT, 'version': 'v1', 'provider': 'outlook', 'to': 'mia@harbour.example', 'subject': 'Re: Pilot review',
        'body': body, 'status': status, **({'sent_at': '2026-11-20T09:00:00+00:00'} if status == 'sent' else {}), **fields})


def _approval(root, status='sent', by='owner', body='Thanks Mia, the pilot review is attached.', **fields):
    item = {'id': 'reply:' + 'b' * 32, 'kind': 'reply', 'draft_id': DRAFT, 'version': 'v1', 'keys': [MIA + '\nPilot review'],
            'title': 'Mia asked for the pilot review', 'to': 'mia@harbour.example', 'subject': 'Re: Pilot review',
            'provider': 'outlook', 'body': body, 'status': status, 'by': by,
            'release_at': '2026-11-20T09:00:00+00:00', **fields}
    queue = json.loads(state_path(root, 'approvals.json').read_text()) if state_path(root, 'approvals.json').is_file() else {}
    write_json(state_path(root, 'approvals.json'), {**queue, item['id']: item})


def test_a_sent_reply_is_a_tell_to_the_person_whose_page_holds_the_address(notebook):
    _draft(notebook)
    _approval(notebook)
    assert flows.rows(notebook) == [{
        'at': '2026-11-20T09:00:00+00:00', 'flow': 'tell', 'what': [{'title': 'Re: Pilot review', 'page': MIA}],
        'to': [MIA], 'via': 'outlook', 'decided_by': 'owner', 'source': 'approvals', 'ref': 'approvals:reply:' + 'b' * 32}]
    told = flows.told(notebook)
    assert [row['ref'] for row in told[MIA]] == ['approvals:reply:' + 'b' * 32] and QUINN not in told


def test_a_reply_rem_sent_on_its_own_is_decided_by_rem(notebook):
    _draft(notebook)
    _approval(notebook, by='rem')
    assert [row['decided_by'] for row in flows.rows(notebook)] == ['rem']


def test_a_reply_the_owner_sent_from_its_draft_is_his_own(notebook):
    """The reader's Send is the approval itself (drafts.send) and leaves no approvals row."""
    _draft(notebook)
    [row] = flows.rows(notebook)
    assert (row['source'], row['decided_by'], row['ref'], row['to']) == ('drafts', 'owner', 'drafts:' + DRAFT, [MIA])


def test_a_reply_not_yet_sent_or_undone_has_told_nobody(notebook):
    _draft(notebook, status='held')
    _approval(notebook, status='held')
    assert flows.rows(notebook) == []
    _draft(notebook, status='prepared')
    _approval(notebook, status='cancelled')
    assert flows.rows(notebook) == [] and flows.told(notebook) == {}


def test_two_files_that_disagree_about_one_send_keep_both_rows_and_say_so(notebook):
    _draft(notebook, body='Thanks Mia, the pilot review and the invoice are attached.')
    _approval(notebook)
    rows = flows.rows(notebook)
    assert sorted(row['source'] for row in rows) == ['approvals', 'drafts']
    by_source = {row['source']: row for row in rows}
    assert by_source['approvals']['disagrees'] == {'ref': 'drafts:' + DRAFT, 'says': 'sent other words'}
    assert by_source['drafts']['disagrees'] == {'ref': 'approvals:reply:' + 'b' * 32, 'says': 'sent other words'}
    assert len(flows.told(notebook)[MIA]) == 2


def test_a_send_the_outbox_says_failed_is_kept_with_what_the_outbox_says(notebook):
    _draft(notebook)
    _approval(notebook, status='error', error='Outlook timed out')
    [row] = flows.rows(notebook)
    assert row['source'] == 'drafts' and row['disagrees'] == {'ref': 'approvals:reply:' + 'b' * 32, 'says': 'error'}


def test_an_address_on_no_page_is_kept_as_the_address(notebook):
    _draft(notebook, to='sam@acme.example')
    assert flows.rows(notebook)[0]['to'] == ['mail:sam@acme.example'] and flows.told(notebook) == {}


def test_a_dispatched_task_is_handed_to_its_agent_and_tells_no_person(notebook):
    write_json(state_path(notebook, 'approvals.json'), {'task:' + 'c' * 32: {
        'id': 'task:' + 'c' * 32, 'kind': 'task', 'keys': [MIA + '\nPrepare the pilot review'], 'title': 'Prepare the pilot review',
        'text': 'Prepare the pilot review', 'status': 'dispatched', 'by': 'rem', 'receipt_id': 'd' * 32,
        'dispatched_at': '2026-11-21T02:00:00+00:00', 'result': {'id': 'd' * 32}}})
    write_json(state_path(notebook, f'tasks/do-{"d" * 32}/receipt.json'), {'id': 'd' * 32, 'agent': 'claude'})
    assert flows.rows(notebook) == [{
        'at': '2026-11-21T02:00:00+00:00', 'flow': 'hand', 'what': [{'title': 'Prepare the pilot review', 'page': MIA}],
        'to': ['agents/claude'], 'via': 'task', 'decided_by': 'rem', 'source': 'approvals', 'ref': 'approvals:task:' + 'c' * 32}]
    assert flows.told(notebook) == {}


def test_a_tier_change_a_consent_and_a_mark_are_not_flows(notebook):
    direct_send._record(notebook, MIA, 'partner', 'owner', 'my co-founder')
    owner_today.record(notebook, 'mark', key=MIA + '\nPilot review', state='done')
    write_json(state_path(notebook, 'consent.json'), {'authorized_at': '2026-11-01T00:00:00+00:00', 'summary': 'mail'})
    assert flows.rows(notebook) == []


def test_newest_first(notebook):
    _draft(notebook)
    write_json(state_path(notebook, f'drafts/{"e" * 32}.json'), {
        'id': 'e' * 32, 'version': 'v1', 'provider': 'gmail', 'to': 'mia@harbour.example', 'subject': 'Re: Dinner',
        'body': 'See you at seven.', 'status': 'sent', 'sent_at': '2026-11-25T09:00:00+00:00'})
    assert [row['what'][0]['title'] for row in flows.told(notebook)[MIA]] == ['Re: Dinner', 'Re: Pilot review']


def test_the_owners_reader_carries_a_persons_flows_and_a_shared_one_does_not(notebook):
    _draft(notebook)
    records = {row['path']: row for row in reader.snapshot(notebook, local=True)['records']}
    assert [row['what'][0]['title'] for row in records[MIA]['told']] == ['Re: Pilot review']
    assert 'told' not in records[QUINN], 'a person with no flows carries nothing, so the page draws no section'
    shared = {row['path']: row for row in reader.snapshot(notebook)['records']}
    assert 'told' not in shared[MIA]


def test_a_chat_reply_whose_to_is_no_address_is_kept_as_its_channel_and_id(notebook):
    """A row must not vanish because its recipient is not an email address."""
    _draft(notebook, channel='whatsapp', to='Mia Chen', phone='64215550142')
    [row] = flows.rows(notebook)
    assert (row['via'], row['to']) == ('whatsapp', ['whatsapp:Mia Chen'])


def test_a_chat_reply_on_a_mail_thread_is_told_to_the_person_with_that_address(notebook):
    """drafts.redraft keeps the thread's address in `to` and sends by chat: the person is still found."""
    _draft(notebook, channel='lark')
    assert flows.rows(notebook)[0]['to'] == [MIA] and flows.rows(notebook)[0]['via'] == 'lark'


def test_an_outlook_reply_tells_its_cc_too(notebook):
    """drafts._send_locked passes cc only to an Outlook mail reply: those are the people who read it."""
    _draft(notebook, cc='quinn@fernhill.example, sam@acme.example')
    assert flows.rows(notebook)[0]['to'] == [MIA, QUINN, 'mail:sam@acme.example']
    assert set(flows.told(notebook)) == {MIA, QUINN}
    _draft(notebook, provider='gmail', cc='quinn@fernhill.example')
    assert flows.rows(notebook)[0]['to'] == [MIA], 'a Gmail reply is sent without its cc'


def test_an_outbox_item_saved_on_the_error_path_has_no_by_and_does_not_break_the_record(notebook):
    """approvals._approve saves `by` only on success; an error claim carries none. The reader must still open."""
    _draft(notebook)
    _approval(notebook, status='error', error='Outlook timed out')
    queue = json.loads(state_path(notebook, 'approvals.json').read_text())
    for item in queue.values():
        item.pop('by')
    write_json(state_path(notebook, 'approvals.json'), queue)
    [row] = flows.rows(notebook)
    assert row['source'] == 'drafts' and row['decided_by'] == 'owner' and row['disagrees']['says'] == 'error'


def test_the_record_reads_page_texts_it_is_given_instead_of_the_notebook(notebook):
    """The reader already holds every page's text; the record must not read 1,350 pages again."""
    _draft(notebook)
    texts = {MIA: Notebook(notebook).read(MIA), QUINN: Notebook(notebook).read(QUINN)}
    Notebook(notebook).write(MIA, texts[MIA].replace('mia@harbour.example', 'mia@elsewhere.example'))
    assert flows.told(notebook, texts=texts)[MIA][0]['to'] == [MIA]


def test_a_public_snapshot_of_the_owners_own_reader_carries_no_flows(notebook):
    _draft(notebook)
    public = {row['path']: row for row in reader.snapshot(notebook, local=True, public_only=True)['records']}
    assert 'told' not in public[MIA]
