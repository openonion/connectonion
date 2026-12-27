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
    assert approval['draft'] == {'id': DRAFT, 'version': 'v1', 'revision': drafts.mail_revision(saved), 'cc': '',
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


def test_pending_owner_dates_use_the_notebook_calendar(night, monkeypatch):
    from datetime import date
    from connectonion.rem import service

    monkeypatch.setattr(service, 'notebook_today', lambda root: date(2026, 12, 20))
    body = ('Quoted 2022-03-05. 【需要你：确认 — 2026-12-20】 【需要你：确认 — 2026-12-21】'
            '【需要你：确认 — 2026-02-31】 【需要你：确认 — next week】')
    _draft(night, body=body)
    assert 'past_due' not in _card(night, 'approval')['draft']
    body += '【需要你：确认 — 2026-12-18】【需要你：确认 — 2026-12-16】'
    _draft(night, body=body)
    view = _card(night, 'approval')['draft']
    assert view['past_due'] == '2026-12-16'
    assert view['body'] == body
    _draft(night, body="We met on 2026-12-16.")
    assert 'past_due' not in _card(night, 'approval')['draft']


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
