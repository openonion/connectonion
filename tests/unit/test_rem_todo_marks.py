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


@pytest.mark.parametrize("state", ["done", "ignored"])
def test_owner_can_close_a_reply_without_sending_over_rem_work(night, state):
    import asyncio
    from types import SimpleNamespace
    from connectonion.network.host.ws_router import rem
    from connectonion.rem import drafts
    card = _card(night, 'approval')
    path = drafts.path(night, card["draft"]["id"])
    replies = []

    async def capture(frame):
        replies.append(frame)

    def mark(who, action, revision):
        routes = dict(rem_root=night, trust_agent=SimpleNamespace(is_admin=lambda a: a == "owner"))
        conn = dict(authenticated=True, signed_commands=True, agent_address=who)
        msg = dict(request_id="1", type="REM_WORK", action="mark", task=card["task"],
                   revision=revision, state=action, draft_revision=card["draft"]["revision"])
        asyncio.run(rem.handle_rem_answer(msg, capture, conn, routes))
        return replies[-1]

    assert not mark("guest", state, card["revision"])["ok"]
    assert not mark("owner", state, "old")["ok"]
    assert read_json(path, {})["status"] == "prepared"
    reply = mark("owner", state, card["revision"])
    assert reply["ok"]
    result = reply["result"]
    assert result["status"] == state and result["revision"] == card["revision"]
    assert read_json(path, {})["status"] == "skipped"
    assert not mark("owner", state, card["revision"])["ok"]
    assert not mark("owner", "open", "wrong")["ok"]
    assert mark("owner", "open", result["receipt"])["ok"]
    assert read_json(path, {})["status"] == "prepared"
    assert _card(night, "approval")["task"] == card["task"]


def test_rem_work_rejects_replaced_draft_and_wrong_state(night):
    from connectonion.rem import drafts, work
    card = _card(night, "approval")
    path = drafts.path(night, card["draft"]["id"])
    write_json(path, {**read_json(path, {}), "version": "different"})
    for state in ("done", "ignored", "deleted", "approved"):
        with pytest.raises(RemError):
            work.command(night, dict(action="mark", task=card["task"], revision=card["revision"],
                                     draft_revision=card["draft"]["revision"], state=state))
    assert read_json(path, {})["status"] == "prepared"
    assert task_records.read(night, card["task"])["status"] == "open"


@pytest.mark.parametrize("replaced", [False, True])
def test_undo_restores_only_the_draft_on_the_original_bot_question(notebook, replaced):
    from connectonion.rem import drafts, work
    from test_rem_todo import DRAFT, _draft
    _draft(notebook)
    task = task_records.create(notebook, "Reply later")["id"]
    task_records.ask(notebook, task, "bots/mail", "Send?", draft_id=DRAFT)
    path = drafts.path(notebook, DRAFT)
    card = task_questions.pending(notebook)[0]
    mark = work.command(notebook, dict(action="mark", state="ignored", task=task, revision=card["revision"],
                                       draft_revision=drafts.mail_revision(read_json(path, {}))))
    assert read_json(path, {})["status"] == "skipped"
    undo = dict(action="mark", state="open", task=task, revision=mark["receipt"])
    if replaced:
        write_json(path, {**read_json(path, {}), "version": "new"})
        with pytest.raises(RemError):
            work.command(notebook, undo)
        assert read_json(path, {})["status"] == "skipped"
    else:
        assert work.command(notebook, undo)["status"] == "open"
        assert read_json(path, {})["status"] == "prepared"


@pytest.mark.parametrize("state", ["done", "ignored"])
def test_other_device_saved_new_text_before_mark(night, state):
    from connectonion.rem import drafts, work
    card = _card(night, "approval")
    mail = card["draft"]
    request = dict(action="mark", task=card["task"], revision=card["revision"], state=state)
    changed = drafts.save_mail(night, mail["id"], dict(
        revision=mail["revision"], subject="Update", body="New text", to="alice@example.test"))
    assert changed["version"] == mail["version"]
    for stale in (request, dict(request, draft_revision=mail["revision"])):
        with pytest.raises(RemError, match="draft has changed"):
            work.command(night, stale)
        assert _card(night, "approval")["draft"]["body"] == "New text"
    result = work.command(night, dict(request, draft_revision=changed["revision"]))
    assert result["status"] == state
