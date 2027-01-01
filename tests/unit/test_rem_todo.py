"""#3765, #3767: To Do holds only what waits on the owner; an answer moves it to History.

Every person, mail and Bot here is invented. Mail is a Gmail draft, so approving it only holds it locally.
"""

import asyncio

import pytest

from connectonion.rem import approvals, drafts, reader_api, task_questions, task_records, tasks, todo
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, RemError, read_json, state_path, write_json

SARAH = 'people/sarah-lin.md'
DRAFT = 'a' * 32


def _draft(root, **fields):
    write_json(state_path(root, f'drafts/{DRAFT}.json'), {
        'id': DRAFT, 'version': 'v1', 'provider': 'gmail', 'channel': 'mail', 'thread': 'thread-sarah',
        'to': 'sarah@fernhill.example', 'subject': 'Re: Next week', 'status': 'prepared',
        'body': 'Hi Sarah, Tuesday online works for me.', 'why': 'Sarah asked when you can talk next week.',
        **fields})


ROW = {'id': DRAFT, 'version': 'v1', 'provider': 'gmail', 'thread': 'thread-sarah', 'to': 'sarah@fernhill.example',
       'private': False, 'obligations': [{'record': SARAH, 'text': 'When can we talk next week?'}],
       'material': [{'source': 'gmail:latest'}]}


@pytest.fixture
def notebook(tmp_path, rem_clock, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr(drafts, 'candidates', lambda *a, **kw: [ROW])
    Notebook(tmp_path).stub_person(SARAH, 'Sarah Lin', ['sarah@fernhill.example'], email='sarah@fernhill.example')
    return tmp_path


@pytest.fixture
def night(notebook):
    """A night draft, an open Bot decision, a running Task; a handled thread has no Task at all."""
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    decision = task_questions.new_task('Pick a venue', 'Which room for Friday?', ['Oak', 'Elm'],
                                       who='bots/planner', source=['bot:planner'])
    with task_records.maintenance_lock(notebook):
        task_records._save(notebook, decision)
    work = dict(key='message:hello', keys=['message:hello'], title='Research pricing', text='Research pricing')
    task_records.record_hand(notebook, tasks.reserve(notebook, work, bot='bots/research'))
    return notebook


def _card(root, kind):
    return next(card for card in todo.todo(root) if card['kind'] == kind)


def test_todo_is_the_draft_and_the_decision_each_with_a_reason(night):
    cards = todo.todo(night)
    assert sorted(card['kind'] for card in cards) == ['approval', 'decision']
    assert all(card['reason'] and card['title'] and card['revision'] and card['asked_at'] for card in cards)
    approval = _card(night, 'approval')
    assert approval['bot'] == todo.CORRESPONDENCE
    assert approval['reason'] == 'Sarah asked when you can talk next week.'
    saved = read_json(drafts.path(night, DRAFT), {})
    assert approval['draft'] == {'type':'email','action':'reply','provider':'gmail','thread':'thread-sarah',
                                 'in_reply_to':'','from':'','bcc':'','attachments':[], 'id': DRAFT, 'version': 'v1', 'revision': drafts.mail_revision(saved), 'cc': '',
                                 'to': 'sarah@fernhill.example', 'subject': 'Re: Next week',
                                 'body': 'Hi Sarah, Tuesday online works for me.'}
    assert set(approval) >= {'id', 'kind', 'title', 'reason', 'bot', 'task', 'revision', 'asked_at', 'message'}


def test_a_night_draft_gets_one_task_however_often_the_night_runs(night):
    todo.ensure_draft_asks(night)
    todo.ensure_draft_asks(night)
    assert [card['kind'] for card in todo.todo(night)].count('approval') == 1


def test_approving_the_draft_moves_it_to_history_with_device_and_time(night):
    card = _card(night, 'approval')
    draft = card['draft']
    result = todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                                idempotency_key='k-1', device='iPhone')
    assert result['status'] == 'held' and result['release_at']
    assert [c['kind'] for c in todo.todo(night)] == ['decision']
    [entry] = todo.history(night)
    assert entry['card'] == card['id'] and entry['kind'] == 'approval' and entry['answer'] == 'approved'
    assert entry['answered_by'] == 'owner' and entry['device'] == 'iPhone' and entry['answered_at']
    assert entry['task'] == card['task'] and entry['title'] == card['title']


def test_a_repeated_key_returns_the_first_result_and_sends_nothing_twice(night):
    card = _card(night, 'approval')
    draft = card['draft']
    args = (night, card['id'], draft['id'], draft['version'], draft['revision'])
    first = todo.approve_draft(*args, idempotency_key='k-1', device='iPhone')
    again = todo.approve_draft(*args, idempotency_key='k-1', device='Mac')
    assert again == first
    assert len(todo.history(night)) == 1
    assert len(read_json(state_path(night, 'approvals.json'), {})) == 1


@pytest.mark.parametrize('field', ['version', 'revision'])
def test_a_stale_draft_is_refused_with_stale(night, field):
    card = _card(night, 'approval')
    draft = {**card['draft'], field: 'old'}
    with pytest.raises(RemError, match='stale'):
        todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                           idempotency_key='k-1', device='iPhone')
    assert read_json(state_path(night, 'approvals.json'), {}) == {}
    assert _card(night, 'approval')


def test_undo_during_the_hold_puts_the_card_back(night):
    card = _card(night, 'approval')
    draft = card['draft']
    todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                       idempotency_key='k-1', device='iPhone')
    result = todo.undo_draft(night, card['id'], idempotency_key='k-2', device='iPhone')
    assert result['status'] == 'cancelled'
    back = _card(night, 'approval')
    assert back['task'] == card['task'] and back['draft']['id'] == DRAFT
    assert [entry['answer'] for entry in todo.history(night)] == ['undone', 'approved']
    assert todo.undo_draft(night, card['id'], idempotency_key='k-2', device='Mac') == result


def test_sending_the_held_draft_closes_its_task(night):
    card = _card(night, 'approval')
    draft = card['draft']
    todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                       idempotency_key='k-1', device='Mac')
    saved = read_json(drafts.path(night, DRAFT), {})
    task_questions.sent_draft(night, saved)
    assert task_records.read(night, card['task'])['status'] == 'done'


def test_answering_a_decision_records_the_device(night):
    card = _card(night, 'decision')
    task_questions.answer(night, card['task'], card['revision'], 'Oak', device='iPhone',
                          bot_turn=lambda *args: True)
    assert [c['kind'] for c in todo.todo(night)] == ['approval']
    [entry] = todo.history(night)
    assert (entry['answer'], entry['device'], entry['kind']) == ('Oak', 'iPhone', 'decision')


def test_history_pages_newest_first(night):
    card = _card(night, 'decision')
    task_questions.answer(night, card['task'], card['revision'], 'Oak', bot_turn=lambda *args: True)
    card = _card(night, 'approval')
    draft = card['draft']
    todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                       idempotency_key='k-1', device='Mac')
    newest, older = todo.history(night)
    assert newest['answered_at'] >= older['answered_at']
    assert todo.history(night, limit=1) == [newest]
    assert todo.history(night, before=newest['answered_at']) in ([older], [])


def test_sarahs_page_lists_the_task_while_open_and_after_done(night):
    card = _card(night, 'approval')
    [row] = todo.tasks_about(night, SARAH)
    assert row == {'id': card['task'], 'title': card['title'], 'status': 'waiting on you',
                   'asking': card['id'], 'reason': card['reason']}
    draft = card['draft']
    todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                       idempotency_key='k-1', device='Mac')
    task_questions.sent_draft(night, read_json(drafts.path(night, DRAFT), {}))
    [row] = todo.tasks_about(night, SARAH)
    assert row['status'] == 'done' and row['asking'] is None


def test_reader_api_serves_todo_and_history_remote_and_local(night):
    for remote in (False, True):
        cards = reader_api.read(night, 'todo', {}, remote=remote)['cards']
        assert sorted(card['kind'] for card in cards) == ['approval', 'decision']
        assert reader_api.read(night, 'history', {}, remote=remote)['items'] == []
        assert reader_api.read(night, 'todo', {}, remote=remote)['generation']
    capabilities = reader_api.read(night, 'capabilities', {}, remote=True)
    assert {'todo', 'history'} <= set(capabilities['resources'])


def test_bot_events_follow_approval_and_undo(night):
    card = _card(night, 'approval')
    draft = card['draft']
    assert card['message'] == card['id']
    assert SARAH in card['about']
    result = todo.approve_draft(night, card['id'], draft['id'], draft['version'], draft['revision'],
                                idempotency_key='yes')
    events = todo.bot_events(night, 'bots/correspondence')
    assert [e['event'] for e in events] == ['ask', 'approved']
    assert events[-1]['delivery'] == 'held' and events[-1]['message'] == result['message']
    todo.undo_draft(night, card['id'], idempotency_key='no')
    events = todo.bot_events(night, 'bots/correspondence')
    assert [e['event'] for e in events] == ['ask', 'approved', 'undone', 'ask']
    assert events[1]['delivery'] != 'held'
    assert not todo.bot_events(night, 'bots/other')
    assert len({e['message'] for e in events}) == 4


def test_draft_envelope_is_revision_bound(night):
    _draft(night, bcc='pat@example.org', files=[{'name':'agenda.txt','size':42,'id':'hidden'}])
    card = _card(night, 'approval')
    assert card['draft']['bcc'] == 'pat@example.org'
    assert card['draft']['files'] == [{'name':'agenda.txt','size':42}]
    _draft(night, version='v2')
    assert not any(c.get('draft') for c in todo.todo(night))


def test_overview_keeps_the_mail_and_binds_a_label_to_one_revision(night):
    card = _card(night, 'approval')
    assert card['overview_title'] == 'Reply to Sarah'
    revision = card['draft']['revision']
    todo.save_overview_titles(night, {revision: '确认下周的线上会议'})
    current = _card(night, 'approval')
    assert current.pop('overview_title') == '确认下周的线上会议'
    card.pop('overview_title')
    assert current == card
    assert all(c.get('overview_title') != '确认下周的线上会议' for c in todo.todo(night) if c['kind'] != 'approval')
    assert todo._short_title('Subject ' * 20) == ''
    assert todo._short_title('person@example.org') == ''
    assert todo._short_title('确认会议时间') == '确认会议时间'


def test_writer_title_and_private_fallback(night):
    _draft(night, overview_title='Confirm Tuesday with Sarah')
    assert _card(night, 'approval')['overview_title'] == 'Confirm Tuesday with Sarah'
    _draft(night, private=True, overview_title='Confirm Tuesday with Sarah')
    assert _card(night, 'approval')['overview_title'] == 'Review reply'


def test_compound_mail_choices_are_revision_bound_and_never_approve(notebook):
    import json
    from connectonion.rem import work
    body = '【需要你：确认是否承诺完成清理、另行安排工作地点，并把通知转给团队 — 2001-12-16】'
    _draft(notebook, body=body)
    todo.ensure_draft_asks(notebook)
    card = todo.todo(notebook)[0]
    mail = card['draft']
    plan = mail['decision']
    assert [len(g['options']) for g in plan['groups']] == [3, 3, 3]
    assert plan['groups'][0]['expired']
    sent = []
    def send(sid, message):
        sent.append((sid, message))
        return True
    req = dict(action='revise_mail', card=card['id'], draft_id=mail['id'], revision=mail['revision'],
               decision=plan['revision'], answers=json.dumps([0, 1, 2]), bot='bots/other')
    for change in [dict(answers='[0]'), dict(answers='[0,1,4]'), dict(decision='old'), dict(revision='old')]:
        with pytest.raises(RemError):
            work.command(notebook, req | change, send)
    assert not sent
    for _ in range(2):
        assert work.command(notebook, req, send)['sent']
    assert len(sent) == 1
    assert sent[0][0] == 'bot-correspondence'
    assert '暂不转发' in sent[0][1] and '另行安排地点' in sent[0][1]
    assert todo.todo(notebook)[0]['draft']['body'] == body
    assert work.command(notebook, req | dict(answers='[]', voice='只确认收到'), send)['sent']
    assert '只确认收到' in sent[-1][1]
    _draft(notebook, body='New draft')
    with pytest.raises(RemError):
        work.command(notebook, req, send)
    assert len(sent) == 2


def test_rewrite_completed_draft_is_bound_to_current_content(notebook):
    from connectonion.rem import work
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card = todo.todo(notebook)[0]
    messages = []
    def submit(sid, prompt):
        messages.append(prompt)
        return True
    packet = dict(action='revise_mail', card=card['id'], draft_id=DRAFT, revision=card['draft']['revision'],
                  decision='rewrite-v1', answers='[0]')
    assert work.command(notebook, packet, submit)['sent']
    assert 'Make it shorter' in messages[0]
    _draft(notebook, body='Replacement')
    with pytest.raises(RemError):
        work.command(notebook, packet, submit)
    packet['revision'] = todo.todo(notebook)[0]['draft']['revision']
    assert work.command(notebook, packet, submit)['sent']
    assert len(messages) == 2


def test_legacy_mail_choices_preserve_original_ask(notebook):
    from connectonion.rem import task_records
    _draft(notebook, **{'from': 'sender@example.test'})
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    before = task_records.read(notebook, card['task'])
    again, = todo.todo(notebook)
    assert again['choices'] == card['choices']
    assert [o['action'] for o in card['choices'][0]['options']] == [
        'review_draft', 'request_changes', 'complete', 'ignore']
    assert task_records.read(notebook, card['task']) == before


def test_recreated_bot_cannot_receive_previous_draft(notebook):
    from connectonion.rem import bots, work
    _draft(notebook)
    bots.provision(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    request = dict(action='revise_mail', card=card['id'], draft_id=DRAFT, revision=card['draft']['revision'],
                   decision='rewrite-v1', answers='[1]', bot_binding=card['bot_binding'])
    bots.update_bot(notebook, 'correspondence', lambda current: dict(current, delivery_instance='replacement'))
    with pytest.raises(RemError, match='Bot changed'):
        work.command(notebook, request, lambda *_: pytest.fail('Wrong Bot'))


def test_draft_revision_is_text_only_and_bound_to_the_original_owner(notebook):
    import json
    from connectonion.rem import bots, work, task_db
    task_db.migrate(notebook, write=True)
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    packet = dict(action='revise_mail', card=card['id'], draft_id=DRAFT, revision=card['draft']['revision'],
                  decision='rewrite-v1', answers='[0]', bot_binding=card['bot_binding'])
    active = ['owner']
    turns = []

    def submit(sid, turn, verify):
        assert sid == 'bot-correspondence' and verify('host', active.__contains__)
        turns.append(turn)
        return True

    def send():
        return work.command(notebook, packet, work.InitialSender(submit), host='host', requester='owner')

    receipt = send()
    assert receipt == send()
    assert receipt["tracking"]
    query = dict(action="mail_status", revision=packet["revision"], attempt=receipt["attempt"])
    assert work.command(notebook, query) == {"status": "running"}
    assert work.command(notebook, dict(query, attempt="b"*32)) == {"status": "refresh"}
    with pytest.raises(RemError):
        work.command(notebook, dict(query, revision="../bad"))
    assert todo.todo(notebook)[0]["running_revision"] == receipt["attempt"]
    with pytest.raises(RemError, match="revision is in progress"):
        todo.approve_draft(notebook, card["id"], DRAFT, card["draft"]["version"], packet["revision"],
                           idempotency_key="blocked-while-revising")
    first, = turns
    assert 'Tuesday online' in first.instruction and 'Tuesday online' not in first.message
    bots.update_bot(notebook, 'correspondence', lambda data: dict(data, session={'messages': []}))
    reply = json.dumps({'body': 'Tuesday works.'})
    active.clear()
    with pytest.raises(RemError):
        first.save(reply)
    active.append('owner')
    for invalid in ('', '{}', 'null', '{"body":"Hi", "to":"other"}', '{"body":"[任意] 中文"}'):
        with pytest.raises(RemError):
            first.save(invalid)
    first.failed(connection_failed=True)
    assert work.command(notebook, query) == {"status": "refresh"}
    same, = todo.todo(notebook)
    assert same['failed_revision'] == receipt['attempt'] and same['revision_connection_failed']
    assert same['revision_answers'] == [0]
    recovery_group, = [g for g in same["choices"] if g["active"]]
    assert recovery_group["id"] == "recovery"
    assert recovery_group["attempt"] == receipt["attempt"]
    assert [o["action"] for o in recovery_group["options"]] == ["retry_revision", "complete", "ignore"]
    assert same["options"] == card["options"]
    assert same["choices"] == todo.todo(notebook)[0]["choices"]
    assert same['draft'] == card['draft']
    second = send()["attempt"]
    assert second != receipt["attempt"]
    first.failed()
    running = todo.todo(notebook)[0]
    assert running["running_revision"] == second
    assert not any(g["active"] for g in running["choices"])
    turns[-1].save(reply)
    revised, = todo.todo(notebook)
    assert revised['id'] == card['id'] and revised['draft']['body'] == 'Tuesday works.'
    assert revised['draft']['revision'] != card['draft']['revision']
    assert revised['revised_by'] == second and 'failed_revision' not in revised
    saved = read_json(drafts.path(notebook, DRAFT), {})
    assert saved['status'] == 'prepared' and saved['send'] == 'owner' and not saved.get('reviewed')
    assert saved['to'] == card['draft']['to']
    with pytest.raises(RemError):
        turns[-1].save('{"body":"Stale"}')


def test_remote_draft_edit_wins_over_running_revision(notebook):
    from connectonion.rem import bots, work
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    packet = dict(action='revise_mail', card=card['id'], draft_id=DRAFT, revision=card['draft']['revision'],
                  decision='rewrite-v1', answers='[0]', bot_binding=card['bot_binding'])
    turns = []

    def submit(sid, turn, verify):
        turns.append(turn)
        return True

    work.command(notebook, packet, work.InitialSender(submit))
    _draft(notebook, body='Edited on another device')
    with pytest.raises(RemError):
        turns[0].save('{"body":"Late result"}')
    assert todo.todo(notebook)[0]['draft']['body'] == 'Edited on another device'


def test_bot_preserves_owner_edited_envelope(notebook):
    from connectonion.rem import bots, work
    bots.provision(notebook)
    _draft(notebook, reviewed=True, cc="copy@example.org")
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    packet = dict(action='revise_mail', card=card['id'], draft_id=DRAFT, revision=card['draft']['revision'],
                  decision='rewrite-v1', answers='[0]', bot_binding=card['bot_binding'])
    turns = []
    before = drafts.envelope(notebook, read_json(drafts.path(notebook, DRAFT), {}))
    work.command(notebook, packet, work.InitialSender(lambda sid, turn, verify: turns.append(turn) or True))
    turns[0].save('{"body":"Tuesday works."}')
    assert drafts.envelope(notebook, read_json(drafts.path(notebook, DRAFT), {})) == before


@pytest.mark.parametrize("voice", ["", "keep this voice note private"])
def test_revision_resume_is_bound_to_owner_choices(notebook, voice):
    from connectonion.rem import bots, work
    from connectonion.rem.files import state_path
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    revision = card["draft"]["revision"]
    packet = dict(action="revise_mail", card=card["id"], draft_id=DRAFT, revision=revision,
                  decision="rewrite-v1", answers="[1]", bot_binding=card["bot_binding"], voice=voice)
    turns = []
    work.command(notebook, packet, work.InitialSender(lambda sid, turn, verify: turns.append(turn) or True))
    if not voice:
        assert todo.todo(notebook)[0]["revision_answers"] == [1]
    turns[0].failed()
    progress = state_path(notebook, f"mail-revisions/{revision}.json")
    def recovery():
        return any(g["id"] == "recovery" for g in todo.todo(notebook)[0]["choices"])
    assert recovery() == (not voice)
    if voice:
        assert voice not in progress.read_text()
        assert "revision_answers" not in todo.todo(notebook)[0]
    else:
        assert todo.todo(notebook)[0]["revision_answers"] == [1]
        for field in ["card", "decision", "bot_binding"]:
            original = read_json(progress, {})
            write_json(progress, dict(original, **{field: "changed"}))
            assert "revision_answers" not in todo.todo(notebook)[0]
            assert not recovery()
            write_json(progress, original)
        for invalid in [[True], [-1], [4], [0, 1], []]:
            write_json(progress, dict(original, answers=invalid))
            assert not recovery()
            assert "revision_answers" not in todo.todo(notebook)[0]
        write_json(progress, original)


@pytest.mark.parametrize("success", [True, False])
def test_fast_revision_result_waits_for_receipt_writer(notebook, success):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from connectonion.rem import bots, work
    from connectonion.rem.files import maintenance_lock
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    packet = dict(action="revise_mail", card=card["id"], draft_id=DRAFT, revision=card["draft"]["revision"],
                  decision="rewrite-v1", answers="[1]", bot_binding=card["bot_binding"])
    turns = []
    receipt = work.command(notebook, packet, work.InitialSender(lambda sid, turn, verify: turns.append(turn) or True))
    ready = Event()

    def complete():
        ready.set()
        if success:
            turns[0].save('{"body":"Thanks for your message."}')
        else:
            turns[0].failed()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with maintenance_lock(notebook):
            future = pool.submit(complete)
            assert ready.wait(1)
            with pytest.raises(TimeoutError):
                future.result(timeout=0.08)
        future.result(timeout=2)
    updated, = todo.todo(notebook)
    assert updated["revised_by" if success else "failed_revision"] == receipt["attempt"]


def test_expired_attempt_cannot_acknowledge_another_retry(notebook):
    from connectonion.rem import bots, work
    from connectonion.rem.files import state_path
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    revision = card["draft"]["revision"]
    packet = dict(action="revise_mail", card=card["id"], draft_id=DRAFT, revision=revision,
                  decision="rewrite-v1", answers="[0]", bot_binding=card["bot_binding"])
    turns = []
    sender = work.InitialSender(lambda sid, turn, verify: turns.append(turn) or True)
    first = work.command(notebook, packet, sender)
    progress = state_path(notebook, f"mail-revisions/{revision}.json")
    write_json(progress, dict(read_json(progress, {}), until=0))
    work.command(notebook, dict(packet, answers="[1]"), sender)
    turns[-1].failed()
    retry = work.command(notebook, packet, sender)
    assert retry["attempt"] != first["attempt"] and len(turns) == 3
    turns[0].failed()
    assert todo.todo(notebook)[0]["running_revision"] == retry["attempt"]


def test_revision_progress_requires_exact_running_bot_and_root(notebook):
    from types import SimpleNamespace
    from dataclasses import replace
    from connectonion.rem import bots, work
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO
    bots.provision(notebook)
    _draft(notebook)
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    revision = card["draft"]["revision"]
    request = dict(action="revise_mail", card=card["id"], draft_id=DRAFT, revision=revision,
                   decision="rewrite-v1", answers="[0]", bot_binding=card["bot_binding"])
    registry = {}
    sid = 'bot-correspondence'
    io = BotApprovalIO(notebook, sid)

    def submit(session, turn, verify):
        assert session == sid
        io.draft_revision = turn
        registry[sid] = SimpleNamespace(status='running', io=io)
        return True

    receipt = work.command(notebook, request, work.InitialSender(submit))
    query = dict(action='mail_status', revision=revision, attempt=receipt['attempt'])

    def read():
        return work.command(notebook, query, registry=registry)

    for phase in ("connecting", "working", "tool"):
        io.set_bot_phase(phase)
        response = read()
        assert response["status"] == "running"
        progress = response["progress"]
        assert set(progress) == {"phase", "elapsed_seconds"}
        assert progress["phase"] == phase and progress["elapsed_seconds"] >= 0
    io.root = notebook / 'other'
    assert "progress" not in read()
    io.root = notebook
    io.session_id = "bot-other"
    assert "progress" not in read()
    io.session_id = sid
    io.draft_revision = replace(io.draft_revision, attempt="other")
    assert "progress" not in read()


def test_email_contract_and_inline_close_actions(notebook):
    from connectonion.rem import bots
    bots.provision(notebook)
    _draft(notebook, in_reply_to="m-one", cc="copy@example.org", bcc="blind@example.org",
           body="Hello 【需要你：确认是否同意 — 2027-01-21】", **{"from":"me@example.org"})
    todo.ensure_draft_asks(notebook)
    card, = todo.todo(notebook)
    mail = card["draft"]
    assert mail["type"] == "email" and mail["action"] == "reply"
    assert (mail["provider"], mail["thread"], mail["in_reply_to"]) == ("gmail","thread-sarah","m-one")
    assert mail["cc"] == "copy@example.org" and mail["bcc"] == "blind@example.org"
    assert mail["attachments"] == []
    assert mail["decision"]["groups"]
    for group in card["choices"]:
        assert [o["action"] for o in group["options"]][-2:] == ["complete","ignore"]
    saved = read_json(drafts.path(notebook,DRAFT),{})
    assert drafts.mail_revision(dict(saved,in_reply_to="m-two")) != mail["revision"]


@pytest.mark.parametrize("zh", [True, False])
def test_live_reply_titles_do_not_collide_or_disclose_content(zh):
    import copy
    cards = []
    for n, stamp in enumerate(["2026-12-01T12:00:00+00:00", "2026-12-05T12:00:00+00:00",
                               None, None, "invalid", "invalid", None, None]):
        cards.append({"id": str(n), "draft": {
            "revision": str(n), "to": "sarah@example.org" if n < 2 else "support@example.org",
            "private": n >= 6, "original": {"time": stamp, "subject": "Secret"},
            "subject": "Secret", "body": "Private"}})
    original = copy.deepcopy(cards)
    todo._label_overview(cards, {"4": "Review invoice", "5": "Review invoice"}, zh)
    titles = [card.pop("overview_title") for card in cards]
    assert cards == original
    assert len(set(titles[:6])) == 6
    assert all("Sarah" in title and "12" in title for title in titles[:2])
    assert all("Review invoice" in title for title in titles[4:6])
    assert titles[6:] == ["确认回信草稿" if zh else "Review reply"] * 2
    assert all(todo._short_title(title) == title for title in titles)
    assert not any(x in title for title in titles for x in ("Secret", "Private", "@", "support", "invalid"))


@pytest.mark.parametrize(("zh","marker"), [(True, "来信"), (False, "Received")])
def test_overview_distinguishes_incoming_mail_from_deadlines(zh, marker):
    cards = [{"draft": {"revision": str(i), "to": "sarah@example.org",
                        "original": {"time": f"2026-12-01T{hour}:00:00"}}}
             for i, hour in enumerate(("10", "11"))]
    todo._label_overview(cards, {}, zh)
    titles = [c["overview_title"] for c in cards]
    assert titles[0] != titles[1]
    assert all(marker in title and ":" in title and "Sarah" in title for title in titles)


def test_reply_previews_require_classified_mail(night, monkeypatch):
    from connectonion.rem import writer_mail
    seen = []
    level = 'personal'

    def classify(root, rows, records=None, *, preview_only=False):
        assert preview_only == (records is not None)
        seen.append(records is None)
        for item in rows:
            item['writer_mail'] = {'original': {'level': level, 'subject': 'Hidden'}}

    monkeypatch.setattr(writer_mail, 'attach_writer_mail', classify)
    live = reader_api.read(night, 'todo', {}, remote=True)
    assert seen == [False]
    assert live['reply_previews'] is True
    card = next(c for c in live['cards'] if c.get('draft'))
    result = reader_api.read(night, 'reply_previews', {}, remote=True)
    assert seen == [False, True]
    assert result['items'] == [dict(id=card['id'], revision=card['revision'],
                                    mail=card['draft']['revision'], title=card['overview_title'])]
    for level in ('sensitive', '', None):
        assert not reader_api.read(night, 'reply_previews', {}, remote=True)['items']
    level = 'personal'
    _draft(night, private=True)
    assert not reader_api.read(night, 'reply_previews', {}, remote=True)['items']
