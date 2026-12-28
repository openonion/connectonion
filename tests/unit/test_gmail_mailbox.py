"""Mailbox semantics and attachment acceptance with synthetic provider data."""
import base64
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.discovery import build

from connectonion.useful_tools.gmail import Gmail
from connectonion.useful_tools.gmail_mailbox import MailboxError


@pytest.fixture
def gmail(monkeypatch):
    client = Gmail.__new__(Gmail)
    monkeypatch.setattr(client, 'get_account_email', lambda: 'me@example.test')
    return client


def message(id, sender, timestamp, labels=(), **headers):
    return {'id': id, 'threadId': 'thread', 'internalDate': str(int(time.time() * 1000) + timestamp), 'labelIds': list(labels),
            'payload': {'headers': [{'name': k, 'value': v} for k,v in {'From': sender, **headers}.items()]}}


def test_unanswered_includes_user_started_support_threads_and_ignores_drafts(gmail, monkeypatch):
    calls = MagicMock(side_effect=[{'threads': [{'id': 'thread'}]}, {'messages': [
        message('draft', 'me@example.test', 300, ['DRAFT']),
        message('incoming', 'Support <support@example.test>', 200),
        message('original', 'me@example.test', 100, ['SENT'])]}])
    monkeypatch.setattr(gmail, '_mailbox_get', calls, raising=False)
    page = gmail.list_unanswered(within_days=30, last=20)
    assert [row['id'] for row in page['items']] == ['incoming']
    assert page['filters']['exclude_automated'] is False


@pytest.mark.parametrize('sender,labels,expected', [
    ('Name <ME@example.test>', [], []), ('notme@example.test', [], ['latest']),
    ('alias@example.test', ['SENT'], []), ('billing@example.test', [], ['latest'])])
def test_unanswered_uses_exact_mailbox_and_provider_sent_evidence(gmail, monkeypatch, sender, labels, expected):
    monkeypatch.setattr(gmail, '_mailbox_get', MagicMock(side_effect=[{'threads':[{'id':'thread'}]},
        {'messages':[message('latest', sender, 100, labels)]}]), raising=False)
    assert [row['id'] for row in gmail.list_unanswered()['items']] == expected


def test_automated_filter_is_opt_in_and_visible(gmail, monkeypatch):
    def read(path, **kwargs):
        return {'threads':[{'id':'thread'}]} if path == 'threads' else {
            'messages':[message('latest', 'billing@example.test', 100, **{'Auto-Submitted':'auto-generated'})]}
    monkeypatch.setattr(gmail, '_mailbox_get', read, raising=False)
    assert len(gmail.list_unanswered()['items']) == 1
    assert gmail.list_unanswered(exclude_automated=True)['items'] == []


def part(name, data=b'hello', id='1', **extra):
    return {'partId': id, 'filename':name, 'mimeType':'text/plain',
            'body':{'size':len(data), 'data':base64.urlsafe_b64encode(data).decode()}, **extra}


def test_nested_and_inline_attachments_have_stable_ids(gmail, monkeypatch):
    payload = {'parts':[{'parts':[part('a.txt', id='1.0'), part('', id='1.1',
        headers=[{'name':'Content-Disposition','value':'inline'}])]}]}
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':payload}, raising=False)
    rows = gmail.list_attachments('message')
    assert [row['id'] for row in rows] == ['part:1.0', 'part:1.1']
    assert rows[1]['inline'] is True
    assert 'data' not in str(rows)


def test_download_sanitizes_names_and_never_overwrites(gmail, monkeypatch, tmp_path):
    (tmp_path / 'report.txt').write_bytes(b'old')
    payload = {'parts':[part('../../report.txt', b'one', '1'), part('report.txt', b'two', '2')]}
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':payload}, raising=False)
    result = gmail.download_attachments('message', tmp_path, all_attachments=True)
    assert result['complete'] is True
    assert (tmp_path/'report.txt').read_bytes() == b'old'
    assert {Path(row['path']).read_bytes() for row in result['items']} == {b'one', b'two'}
    assert all(Path(row['path']).parent == tmp_path for row in result['items'])


def test_partial_download_preserves_success_and_reports_bad_data(gmail, monkeypatch, tmp_path):
    bad = part('bad.txt', id='2'); bad['body']['data'] = '!!!'
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':{'parts':[part('good.txt'),bad]}}, raising=False)
    result = gmail.download_attachments('message', tmp_path, all_attachments=True)
    assert result['complete'] is False
    assert [row['status'] for row in result['items']] == ['saved','failed']
    assert not (tmp_path/'bad.txt').exists()


def test_attachment_length_mismatch_is_failure(gmail, monkeypatch, tmp_path):
    payload = part('wrong.txt'); payload['body']['size'] = 99
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':payload}, raising=False)
    result = gmail.download_attachments('message', tmp_path, all_attachments=True)
    assert result['items'][0]['error']['code'] == 'size_mismatch'
    assert list(tmp_path.iterdir()) == []


def test_page_cursor_cannot_cross_account_or_query(gmail, monkeypatch):
    from connectonion.useful_tools.gmail_mailbox import MailboxError
    monkeypatch.setattr(gmail, '_mailbox_get', MagicMock(return_value={'messages':[], 'nextPageToken':'provider-next', 'resultSizeEstimate':123}), raising=False)
    page = gmail.message_page('in:inbox', last=10)
    assert page['total_estimate'] == 123 and page['truncated'] is True
    with pytest.raises(MailboxError, match='cursor'):
        gmail.message_page('in:sent', last=10, cursor=page['next_cursor'])
    monkeypatch.setattr(gmail, 'get_account_email', lambda:'other@example.test')
    with pytest.raises(MailboxError, match='cursor'):
        gmail.message_page('in:inbox', last=10, cursor=page['next_cursor'])


def test_response_stream_is_bounded_before_json_decode(gmail, monkeypatch):
    from connectonion.useful_tools import gmail_mailbox as module
    from connectonion.provider_credentials import resolve_provider_credentials
    gmail._credentials = resolve_provider_credentials('google')
    monkeypatch.setattr(gmail, '_get_service', lambda:None)
    monkeypatch.setattr(module, 'RESPONSE_LIMIT', 10)
    response = MagicMock(status_code=200)
    response.iter_content.return_value = [b'123456', b'789012']
    response.__enter__.return_value = response
    monkeypatch.setattr(module.requests, 'get', MagicMock(return_value=response))
    with pytest.raises(module.MailboxError, match='limit'):
        gmail._mailbox_get('messages/id')
    response.__exit__.assert_called_once()
    assert module.requests.get.call_args.kwargs['allow_redirects'] is False


def test_rem_parallel_read_reuses_the_authenticated_list_call(gmail, monkeypatch):
    from connectonion.useful_tools import gmail_mailbox as module

    class Credentials:
        def get(self, name):
            return 'token' if name == 'ACCESS_TOKEN' else None

    gmail._credentials = Credentials()
    service = MagicMock()
    monkeypatch.setattr(gmail, '_get_service', service)
    response = MagicMock(status_code=200)
    response.iter_content.return_value = [b'{"messages":[]}']
    response.__enter__.return_value = response
    monkeypatch.setattr(module.requests, 'get', MagicMock(return_value=response))

    gmail._mailbox_get('messages')
    gmail._mailbox_get('messages/id', ensure_service=False)
    service.assert_called_once()


def test_recent_draft_does_not_make_old_incoming_message_unanswered(gmail, monkeypatch):
    old = message('old', 'other@example.test', -60 * 86400 * 1000)
    draft = message('draft', 'me@example.test', 0, ['DRAFT'])
    monkeypatch.setattr(gmail, '_mailbox_get', MagicMock(side_effect=[{'threads':[{'id':'thread'}]},
        {'messages':[old, draft]}]), raising=False)
    assert gmail.list_unanswered(within_days=30)['items'] == []


def test_symlink_collision_cannot_replace_or_modify_target(gmail, monkeypatch, tmp_path):
    outside = tmp_path/'outside'; outside.write_bytes(b'private')
    directory = tmp_path/'downloads'; directory.mkdir()
    (directory/'file.txt').symlink_to(outside)
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':part('file.txt')}, raising=False)
    result = gmail.download_attachments('message', directory, all_attachments=True)
    assert result['complete'] is True and outside.read_bytes() == b'private'
    assert Path(result['items'][0]['path']).name == 'file (1).txt'


def test_container_without_own_bytes_is_not_a_fake_empty_attachment(gmail, monkeypatch):
    payload = {'filename':'attached.eml', 'mimeType':'message/rfc822', 'body':{'size':0},
               'parts':[part('inner.txt', id='1.0')]}
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':payload}, raising=False)
    assert [row['filename'] for row in gmail.list_attachments('message')] == ['inner.txt']


def test_total_budget_stops_later_files_without_losing_saved_files(gmail, monkeypatch, tmp_path):
    from connectonion.useful_tools import gmail_mailbox as module
    monkeypatch.setattr(module, 'DOWNLOAD_LIMIT', 7)
    monkeypatch.setattr(gmail, '_mailbox_get', lambda *a,**kw:{'payload':{'parts':[
        part('first.txt', b'1234','1'),part('second.txt',b'5678','2')]}}, raising=False)
    result = gmail.download_attachments('message', tmp_path, all_attachments=True)
    assert [row['status'] for row in result['items']] == ['saved','failed']
    assert result['decoded_bytes'] == 4
    assert result['items'][1]['error']['code'] == 'attachment_too_large'


class FakeGoogle:
    """Answers the real Gmail client over HTTP, so a test sees the exact request Google would."""

    def __init__(self, labels=(), message_labels=()):
        self.labels, self.message_labels, self.writes = list(labels), list(message_labels), []

    def request(self, uri, method='GET', body=None, headers=None, **_):
        path = uri.split('/users/me/', 1)[1].split('?')[0]
        if method != 'GET':
            self.writes.append((method, path, json.loads(body) if body else None))
        if path == 'labels' and method == 'GET':
            answer = {'labels': self.labels}
        elif path.startswith('labels'):
            answer = {'id': 'Label_9', **(json.loads(body) if body else {})}
        else:
            answer = {'id': 'message-id', 'labelIds': self.message_labels}
        return httplib2.Response({'status': '200'}), json.dumps(answer).encode()


LABELS = [{'id': 'INBOX', 'name': 'INBOX', 'type': 'system'}, {'id': 'TRASH', 'name': 'TRASH', 'type': 'system'},
          {'id': 'Label_1', 'name': 'Work', 'type': 'user'}, {'id': 'Label_2', 'name': 'Work/2026', 'type': 'user'},
          {'id': 'Label_3', 'name': 'Workshop', 'type': 'user'}, {'id': 'Label_4', 'name': 'Job/2026', 'type': 'user'}]


def google(gmail, monkeypatch, message_labels=()):
    fake = FakeGoogle(LABELS, message_labels)
    service = build('gmail', 'v1', http=fake, static_discovery=True)
    monkeypatch.setattr(gmail, '_get_service', lambda: service)
    return fake


def test_create_label_sends_the_name_and_shows_it_in_gmail(gmail, monkeypatch):
    fake = google(gmail, monkeypatch)
    assert gmail.create_label(' Receipts/2026 ') == {'id': 'Label_9', 'name': 'Receipts/2026'}
    assert fake.writes == [('POST', 'labels', {
        'name': 'Receipts/2026', 'labelListVisibility': 'labelShow', 'messageListVisibility': 'show'})]


@pytest.mark.parametrize('name', ['work', 'Inbox', ''])
def test_create_label_refuses_a_name_that_is_taken_or_empty(gmail, monkeypatch, name):
    fake = google(gmail, monkeypatch)
    with pytest.raises(MailboxError):
        gmail.create_label(name)
    assert fake.writes == []


def test_rename_label_takes_the_labels_nested_under_it_along(gmail, monkeypatch):
    fake = google(gmail, monkeypatch)
    assert gmail.rename_label('work', 'Clients') == {'id': 'Label_1', 'name': 'Clients', 'nested': ['Clients/2026']}
    assert fake.writes == [('PATCH', 'labels/Label_1', {'name': 'Clients'}),
                           ('PATCH', 'labels/Label_2', {'name': 'Clients/2026'})]


def test_rename_label_can_change_only_the_letter_case(gmail, monkeypatch):
    fake = google(gmail, monkeypatch)
    gmail.rename_label('Label_3', 'workshop')
    assert fake.writes == [('PATCH', 'labels/Label_3', {'name': 'workshop'})]


@pytest.mark.parametrize('label,new,code', [
    ('INBOX', 'Mail', 'system_label'), ('Nowhere', 'Mail', 'label_not_found'),
    ('Workshop', 'WORK', 'label_exists'),
    ('Work', 'Job', 'label_exists')])  # Work/2026 would become Job/2026, which is there already
def test_rename_label_refuses_before_changing_anything(gmail, monkeypatch, label, new, code):
    fake = google(gmail, monkeypatch)
    with pytest.raises(MailboxError) as refusal:
        gmail.rename_label(label, new)
    assert refusal.value.code == code
    assert fake.writes == []


def test_delete_label_deletes_that_label_and_nothing_else(gmail, monkeypatch):
    fake = google(gmail, monkeypatch)
    assert gmail.delete_label('Work') == {'id': 'Label_1', 'name': 'Work'}
    assert fake.writes == [('DELETE', 'labels/Label_1', None)]


@pytest.mark.parametrize('label,code', [('trash', 'system_label'), ('Nowhere', 'label_not_found')])
def test_delete_label_refuses_gmails_own_and_unknown_labels(gmail, monkeypatch, label, code):
    fake = google(gmail, monkeypatch)
    with pytest.raises(MailboxError) as refusal:
        gmail.delete_label(label)
    assert refusal.value.code == code
    assert fake.writes == []


@pytest.mark.parametrize('held,to,writes', [
    (['INBOX'], 'Work/2026', [('POST', 'messages/message-id/modify',
                               {'addLabelIds': ['Label_2'], 'removeLabelIds': ['INBOX', 'SPAM']})]),
    ([], 'Inbox', [('POST', 'messages/message-id/modify',
                    {'addLabelIds': ['INBOX'], 'removeLabelIds': ['SPAM']})]),
    (['TRASH'], 'inbox', [('POST', 'messages/message-id/untrash', None),
                          ('POST', 'messages/message-id/modify',
                           {'addLabelIds': ['INBOX'], 'removeLabelIds': ['SPAM']})])])
def test_move_email_leaves_the_inbox_and_comes_back_from_archive_and_trash(gmail, monkeypatch, held, to, writes):
    fake = google(gmail, monkeypatch, held)
    gmail.move_email('message-id', to)
    assert fake.writes == writes


def test_move_email_to_an_unknown_label_names_the_create_command(gmail, monkeypatch):
    fake = google(gmail, monkeypatch, ['INBOX'])
    with pytest.raises(MailboxError) as refusal:
        gmail.move_email('message-id', "Tax '26")
    assert refusal.value.next_command == """co gmail label create 'Tax '"'"'26'"""
    assert fake.writes == []


def test_move_email_to_trash_points_at_the_trash_command(gmail, monkeypatch):
    fake = google(gmail, monkeypatch, ['INBOX'])
    with pytest.raises(MailboxError) as refusal:
        gmail.move_email('message-id', 'Trash')
    assert refusal.value.next_command == 'co gmail trash message-id'
    assert fake.writes == []


def test_trash_email_uses_gmails_trash_and_not_delete(gmail, monkeypatch):
    fake = google(gmail, monkeypatch, ['INBOX'])
    gmail.trash_email('message-id')
    assert fake.writes == [('POST', 'messages/message-id/trash', None)]


def text_part(words, kind='plain'):
    return {'mimeType':f'text/{kind}', 'body':{'data':base64.urlsafe_b64encode(words.encode()).decode()}}


def picture(name, disposition='inline'):
    return {'filename':name, 'mimeType':'image/png', 'body':{'attachmentId':name, 'size':9}, 'headers':[
        {'name':'Content-Disposition', 'value':f'{disposition}; filename="{name}"'},
        {'name':'Content-ID', 'value':f'<{name}@mail>'}]}


def mail(id, sender, words, sent, labels=(), parts=(), **headers):
    # This thread is built out of order. Never let wall-clock drift reorder its messages.
    return {**message(id, sender, sent, labels, **{'To':'me@example.test', 'Date':f'day {sent}', **headers}),
            "internalDate": str(1700000000000 + sent),
            'payload':{'mimeType':'multipart/mixed', 'body':{'size':0}, 'parts':[text_part(words), *parts],
                       'headers':[{'name':k, 'value':v} for k, v in
                                  {'From':sender, 'To':'me@example.test', 'Date':f'day {sent}', **headers}.items()]}}


def stored(gmail, monkeypatch, *messages):
    service = MagicMock()
    messages = {row['id']:row for row in messages}
    service.users().messages().get.side_effect = lambda **kw: MagicMock(execute=lambda: messages[kw['id']])
    service.users().threads().get.side_effect = lambda **kw: MagicMock(
        execute=lambda: {'id':kw['id'], 'messages':list(messages.values())})
    monkeypatch.setattr(gmail, '_get_service', lambda: service)
    monkeypatch.setattr(gmail, '_mailbox_get', lambda path, **kw: messages[path.split('/')[1]], raising=False)
    return service


# The logo is shown inside the text. The photo is marked inline too, as a phone sends it, but nothing in
# the text shows it, so to a reader it is a file.
ILLUSTRATED = [text_part('<p>Hi <img src="cid:logo.png@mail"></p>', 'html'), picture('logo.png'), picture('photo.png'),
               {'filename':'Quote 12.pdf', 'mimeType':'application/pdf', 'body':{'attachmentId':'q', 'size':9}}]


def test_read_shows_who_was_copied_and_the_files_but_not_the_logo(gmail, monkeypatch):
    stored(gmail, monkeypatch, mail('m1', 'alice@example.test', 'See attached.', 1, parts=ILLUSTRATED, CC='Bob <bob@example.test>'))
    head, _, body = gmail.get_email_body('m1').partition('\n--- Email Body ---\n')
    assert head.splitlines() == ['From: alice@example.test', 'To: me@example.test', 'Cc: Bob <bob@example.test>',
                                 'Subject: No Subject', 'Date: day 1', 'Attachments: photo.png, Quote 12.pdf']
    assert body.strip() == 'See attached.'


def test_read_says_nothing_about_a_cc_or_files_that_are_not_there(gmail, monkeypatch):
    stored(gmail, monkeypatch, mail('m1', 'alice@example.test', 'Hello', 1))
    assert 'Cc:' not in gmail.get_email_body('m1') and 'Attachments:' not in gmail.get_email_body('m1')
    assert gmail.read_message('m1')['attachments'] == []


def test_a_mail_with_more_files_than_download_takes_can_still_be_read(gmail, monkeypatch):
    many = [{'filename':f'{i}.txt', 'body':{'attachmentId':str(i), 'size':1}} for i in range(101)]
    stored(gmail, monkeypatch, mail('m1', 'alice@example.test', 'Hello', 1, parts=many))
    assert 'Hello' in gmail.get_email_body('m1') and 'Attachments: too many to list' in gmail.get_email_body('m1')
    assert gmail.read_message('m1')['attachments'] is None


def test_json_read_grows_the_files_a_reader_sees(gmail, monkeypatch):
    stored(gmail, monkeypatch, mail('m1', 'alice@example.test', 'See attached.', 1, parts=ILLUSTRATED))
    assert [(row['id'], row['filename']) for row in gmail.read_message('m1')['attachments']] == [
        ('photo.png', 'photo.png'), ('q', 'Quote 12.pdf')]


CONVERSATION = [mail('m3', 'bob@example.test', 'Third', 3, Cc='carol@example.test'), mail('m1', 'alice@example.test', 'First', 1),
                mail('d1', 'me@example.test', 'Not sent yet', 4, ['DRAFT']), mail('m2', 'me@example.test', 'Second', 2, ['SENT'])]


def test_a_thread_reads_oldest_first_and_leaves_out_the_unsent_draft(gmail, monkeypatch):
    service = stored(gmail, monkeypatch, *CONVERSATION)
    text = gmail.get_email_thread('m2')
    service.users().threads().get.assert_called_once_with(userId='me', id='thread', format='full')
    places = [text.index(words) for words in ('1 of 3 (ID: m1)', 'First', '2 of 3 (ID: m2)', 'Second', '3 of 3 (ID: m3)',
              'From: bob@example.test', 'Cc: carol@example.test', 'Date: day 3', 'Third')]
    assert places == sorted(places)
    assert 'Not sent yet' not in text

    data = gmail.read_thread('m2')
    assert data['thread_id'] == 'thread'
    assert [(row['id'], row['body']) for row in data['items']] == [('m1', 'First'), ('m2', 'Second'), ('m3', 'Third')]


def test_a_thread_that_is_only_a_draft_shows_the_draft(gmail, monkeypatch):
    stored(gmail, monkeypatch, CONVERSATION[2])
    assert [row['id'] for row in gmail.read_thread('d1')['items']] == ['d1']
