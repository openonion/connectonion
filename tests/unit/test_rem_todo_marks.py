"""Human complete and delete marks on every To Do row persist for later AI rounds."""

import json

import pytest

from connectonion.rem import microsoft_todo, owner_today, task_questions, task_records, todo_marks
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError, read_json, state_path, write_json
from connectonion.rem.live_host import reader_token
from test_rem_live_reader import call
from test_rem_todo import _card, night, notebook  # noqa: F401


def test_todo_marks_round_trip_and_hide_microsoft_tasks(tmp_path):
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'todos.json'), {
        'tasks': [{'id': 't1', 'title': 'Renew the harbour permit', 'list': 'Tasks', 'due': '', 'provider': 'microsoft'},
                  {'id': 't2', 'title': 'Order lantern glass', 'list': 'Workshop', 'due': '', 'provider': 'microsoft'}],
        'read_at': '2026-10-01T02:30:00+00:00', 'google': None, 'error': None})
    todo_marks.set_mark(tmp_path, 'ms:t1', 'done', device='iPhone', title='Renew the harbour permit')
    todo_marks.set_mark(tmp_path, 'ms:t2', 'deleted', device='Mac', title='Order lantern glass')
    assert microsoft_todo.read(tmp_path)['tasks'] == []
    saved = read_json(state_path(tmp_path, 'todo-marks.json'), {})
    assert saved['ms:t1']['state'] == 'done' and saved['ms:t2']['state'] == 'deleted'
    todo_marks.set_mark(tmp_path, 'ms:t1', 'open')
    assert [task['id'] for task in microsoft_todo.read(tmp_path)['tasks']] == ['t1']
    digest = owner_today.refresh(tmp_path)
    assert 'deleted: Order lantern glass' in digest
    assert 'undid the mark on: Renew the harbour permit' in digest


def test_todo_marks_refuse_an_unknown_key_or_state(tmp_path):
    prepare(tmp_path)
    with pytest.raises(RemError):
        todo_marks.set_mark(tmp_path, 'thread:x', 'done')
    with pytest.raises(RemError):
        todo_marks.set_mark(tmp_path, 'ms:t1', 'skipped')


def test_completing_or_deleting_a_question_closes_the_task_without_answering(night):
    card = _card(night, 'decision')
    result = task_questions.mark(night, card['task'], card['revision'], 'done', device='iPhone')
    assert result['status'] == 'done' and result['question'] is None
    assert task_questions.pending(night) == [row for row in task_questions.pending(night) if row['task'] != card['task']]
    history = task_records.read(night, card['task'])['history']
    assert history[-1]['verb'] == 'done' and dict(history[-1]['keys']).get('mark') == 'done'
    restored = task_questions.mark(night, card['task'], card['revision'], 'open', device='iPhone')
    assert restored['status'] == 'open' and restored['question']['task'] == card['task']

    card = _card(night, 'decision')
    task_questions.mark(night, card['task'], card['revision'], 'deleted', device='Mac')
    assert task_records.read(night, card['task'])['status'] == 'ignored'
    assert 'deleted:' in owner_today.refresh(night)


def test_marking_an_approval_skips_the_draft_and_undo_restores_it(night):
    from connectonion.rem import drafts
    card = _card(night, 'approval')
    task_questions.mark(night, card['task'], card['revision'], 'deleted', device='iPhone')
    saved = read_json(drafts.path(night, card['draft']['id']), {})
    assert saved['status'] == 'skipped' and saved['skipped_by_todo_mark'] == 'deleted'
    assert all(row['kind'] != 'approval' for row in todo_cards(night))
    task_questions.mark(night, card['task'], card['revision'], 'open')
    assert read_json(drafts.path(night, card['draft']['id']), {})['status'] == 'prepared'
    assert _card(night, 'approval')['draft']['id'] == card['draft']['id']


def todo_cards(root):
    from connectonion.rem.todo import todo
    return todo(root)


def test_live_host_records_todo_and_task_marks(night):
    identity = night / 'co'
    identity.mkdir()
    routes = {'rem_root': night, 'identity_dir': identity}
    token = reader_token(identity)
    cookie = f'co_rem={token}'
    card = _card(night, 'decision')
    status, _, body = call(routes, 'POST', '/rem/task-mark', cookie=cookie,
                           body=json.dumps({'task': card['task'], 'revision': card['revision'],
                                            'state': 'done', 'device': 'iPhone'}).encode())
    assert status == 200 and json.loads(body)['state'] == 'done'
    write_json(state_path(night, 'todos.json'), {
        'tasks': [{'id': 't9', 'title': 'Call the glazier', 'list': 'Workshop', 'due': '', 'provider': 'microsoft'}],
        'read_at': '2026-10-01T02:30:00+00:00', 'google': None, 'error': None})
    status, _, body = call(routes, 'POST', '/rem/todo-mark', cookie=cookie,
                           body=json.dumps({'key': 'ms:t9', 'state': 'deleted', 'title': 'Call the glazier',
                                            'device': 'iPhone'}).encode())
    assert status == 200 and json.loads(body)['state'] == 'deleted'
    assert microsoft_todo.read(night)['tasks'] == []
    status, _, body = call(routes, 'POST', '/rem/todo-mark', cookie=cookie,
                           body=json.dumps({'key': 'ms:t9', 'state': 'skipped'}).encode())
    assert status == 400


def test_task_mark_refuses_a_stale_revision(night):
    card = _card(night, 'decision')
    with pytest.raises(RemError, match='changed'):
        task_questions.mark(night, card['task'], 'old', 'done')
