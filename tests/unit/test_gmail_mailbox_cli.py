"""Public parser, JSON, account context, scopes and partial mutation outcomes."""
import json
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.cli.commands import gmail_commands as gm
from connectonion.useful_tools.gmail_mailbox import MailboxError


@pytest.fixture
def client(tmp_path, monkeypatch):
    client = MagicMock()
    client.get_account_email.return_value = 'me@example.test'
    client._credentials.scopes = {'gmail.modify'}
    client.message_page.return_value = {'items':[], 'truncated':False, 'next_cursor':None, 'total_estimate':0, 'complete':True}
    client.read_message.return_value = {'id':'message-id', 'body':'Hello', 'headers':{}, 'body_truncated':False}
    monkeypatch.setattr(gm, '_gmail', lambda:client)
    monkeypatch.setattr(gm, 'INBOX_CACHE', tmp_path/'legacy.json')
    return client


@pytest.mark.parametrize('args,method', [
    (['mark','message-id','--read'],'mark_read'), (['mark','message-id','--unread'],'mark_unread'),
    (['star','message-id'],'star_email'), (['star','message-id','--remove'],'unstar_email'),
    (['archive','message-id'],'archive_email'),
    (['move','message-id','--to','Projects'],'move_email'), (['trash','message-id'],'trash_email'),
    (['label','add','message-id','Projects'],'add_label'), (['label','remove','message-id','Projects'],'remove_label')])
def test_actions_route_and_emit_one_complete_envelope(client, args, method):
    getattr(client, method).return_value = 'done'
    result = CliRunner().invoke(app, ['gmail', *args, '--json'])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data['schema_version'] == 1 and data['account'] == 'me@example.test'
    assert data['complete'] is True and data['data']['id'] == 'message-id'
    assert result.stderr == ''
    assert getattr(client, method).call_args.args == ('message-id',)


@pytest.mark.parametrize('args,method,call', [
    (['create','Work/2026'],'create_label',{'name':'Work/2026'}),
    (['rename','Work','Job'],'rename_label',{'label':'Work', 'name':'Job'}),
    (['delete','Work'],'delete_label',{'label':'Work'})])
def test_label_changes_report_the_label_and_need_no_message(client, args, method, call):
    getattr(client, method).return_value = {'id':'Label_1', 'name':'Job'}
    result = CliRunner().invoke(app, ['gmail','label',*args,'--json'])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data['data'] == {'id':'Label_1', 'name':'Job', 'action':f'label.{args[0]}', 'complete':True}
    getattr(client, method).assert_called_once_with(**call)


@pytest.mark.parametrize('args', [['label','create','Work'], ['label','delete','Work'], ['move','id','--to','inbox'], ['trash','id']])
def test_a_readonly_grant_cannot_reorganise_the_mailbox(client, args):
    client._credentials.scopes = {'gmail.readonly'}
    result = CliRunner().invoke(app, ['gmail',*args,'--json'])
    assert result.exit_code == 1
    assert json.loads(result.stdout)['next_command'] == 'co auth google'
    assert not (client.create_label.called or client.delete_label.called or client.move_email.called or client.trash_email.called)


def test_a_refusal_prints_the_command_the_tool_named(client):
    client.move_email.side_effect = MailboxError('label_not_found', 'No label.', 'co gmail label create Tax')
    result = CliRunner().invoke(app, ['gmail','move','message-id','--to','Tax','--json'])
    assert result.exit_code == 1
    assert json.loads(result.stdout)['next_command'] == 'co gmail label create Tax'


@pytest.mark.parametrize('args', [['mark','id'], ['move','id'], ['mark','id','--read','--unread'],
    ['download','id','--to','.'], ['download','id','--to','.','--all','--attachment','a'],
    ['inbox','--last','501'], ['read']])
def test_json_usage_failures_are_exit_two_without_provider_access(client, args):
    result = CliRunner().invoke(app, ['gmail', *args, '--json'])
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)['error']['code'] == 'usage_error'
    client.get_account_email.assert_not_called()


def test_read_json_does_not_mutate_unless_requested(client):
    result = CliRunner().invoke(app, ['gmail','read','message-id','--json'])
    assert result.exit_code == 0
    assert json.loads(result.stdout)['data']['body'] == 'Hello'
    client.mark_read.assert_not_called()


def test_read_thread_json_is_one_envelope_and_marks_only_what_was_unread(client):
    client.read_thread.return_value = {'thread_id':'T1', 'items':[
        {'id':'one', 'body':'First', 'unread':False}, {'id':'two', 'body':'Second', 'unread':True}]}
    result = CliRunner().invoke(app, ['gmail','read','one','--thread','--mark-read','--json'])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data['operation'] == 'read' and data['data']['thread_id'] == 'T1'
    assert [row['body'] for row in data['data']['items']] == ['First', 'Second']
    assert data['next_command'] == 'co gmail reply two <message>'
    client.mark_read.assert_called_once_with('two')


def test_known_readonly_grant_blocks_mutation_and_returns_typed_error(client):
    client._credentials.scopes = {'gmail.readonly'}
    result = CliRunner().invoke(app, ['gmail','read','message-id','--mark-read','--json'])
    assert result.exit_code == 1
    assert json.loads(result.stdout)['error']['code'] == 'permission_denied'
    client.mark_read.assert_not_called()


def test_unknown_scope_metadata_allows_provider_authority(client):
    client._credentials.scopes = set()
    client.mark_read.return_value = 'done'
    result = CliRunner().invoke(app, ['gmail','mark','message-id','--read','--json'])
    assert result.exit_code == 0
    client.mark_read.assert_called_once_with('message-id')


def test_partial_download_is_nonzero_with_successes_preserved(client):
    client.download_attachments.return_value = {'complete':False, 'items':[
        {'id':'one', 'status':'saved', 'path':'/tmp/one'},
        {'id':'two', 'status':'failed', 'error':{'code':'size_mismatch'}}]}
    result = CliRunner().invoke(app, ['gmail','download','message-id','--all','--to','.', '--json'])
    assert result.exit_code == 1
    data = json.loads(result.stdout)
    assert data['status'] == 'partial'
    assert len(data['data']['items']) == 2


def test_inbox_json_exposes_pagination_and_full_ids(client):
    client.message_page.return_value['items'] = [{'id':'full-very-long-message-id'}]
    result = CliRunner().invoke(app, ['gmail','inbox','--json'])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data['data']['items'][0]['id'] == 'full-very-long-message-id'
    assert data['next_command'] == 'co gmail read full-very-long-message-id'


def test_a_window_narrows_the_query_the_cursor_is_bound_to(client):
    # Composing this way is what keeps the envelope's promises: the cursor is
    # derived from the query, so a different window is a different query and an
    # old one stops matching without a second rule for it.
    result = CliRunner().invoke(app, ['gmail','inbox','--since','2026-06-01','--until','2026-07-01','--json'])
    assert result.exit_code == 0, result.output
    query = client.message_page.call_args.args[0]
    assert query == 'in:inbox after:1780272000 before:1782864000'


def test_a_window_without_a_count_pages_the_whole_window(client):
    # #4048: no -n with --since is the whole window. The envelope pages, so
    # that is its largest page, and next_cursor carries the rest.
    CliRunner().invoke(app, ['gmail','inbox','--since','2026-06-01','--json'])

    assert client.message_page.call_args.kwargs['last'] == 500


def test_a_count_still_caps_a_window_and_no_window_keeps_ten(client):
    CliRunner().invoke(app, ['gmail','inbox','--since','2026-06-01','-n','25','--json'])
    assert client.message_page.call_args.kwargs['last'] == 25

    CliRunner().invoke(app, ['gmail','inbox','--json'])
    assert client.message_page.call_args.kwargs['last'] == 10


def test_a_window_composes_with_unread_rather_than_replacing_it(client):
    CliRunner().invoke(app, ['gmail','inbox','--unread','--since','2026-06-01','--json'])

    assert client.message_page.call_args.args[0] == 'is:unread in:inbox after:1780272000'


def test_no_window_leaves_the_query_exactly_as_it_was(client):
    # The flag is opt-in; a caller who never passes it must see the same bytes
    # as before.
    CliRunner().invoke(app, ['gmail','inbox','--json'])

    assert client.message_page.call_args.args[0] == 'in:inbox'


def test_an_unreadable_window_is_a_typed_error_not_a_traceback(client):
    result = CliRunner().invoke(app, ['gmail','inbox','--since','last week','--json'])

    data = json.loads(result.stdout)
    assert data['status'] == 'error' and data['error']['code'] == 'invalid_window'
    assert '30d' in data['error']['message']
    client.message_page.assert_not_called()


def test_a_backwards_window_is_refused_inside_the_envelope(client):
    result = CliRunner().invoke(app, ['gmail','inbox','--since','2026-09-01','--until','2026-06-01','--json'])

    data = json.loads(result.stdout)
    assert data['error']['code'] == 'invalid_window'
    assert 'earlier' in data['error']['message']
    client.message_page.assert_not_called()


def test_cursor_is_forwarded_with_original_search(client):
    result = CliRunner().invoke(app, ['gmail','search','in:sent','--last','4','--cursor','cursor', '--json'])
    assert result.exit_code == 0, result.output
    client.message_page.assert_called_once_with('in:sent', last=4, cursor='cursor')
