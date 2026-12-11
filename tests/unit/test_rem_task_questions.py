import pytest

from connectonion.rem import bots, tasks, task_records, task_questions
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError, read_json, write_json


@pytest.fixture
def asking(tmp_path):
    prepare(tmp_path)
    work = dict(key='message:hello', keys=['message:hello'], title='Hello', text='Hello')
    receipt = tasks.reserve(tmp_path, work, bot='bots/code')
    task = task_records.record_hand(tmp_path, receipt)
    receipt.update(decision_task=task, result='running', cwd=str(tmp_path), session_id='session-fern')
    write_json(tasks.directory(tmp_path, receipt['id']) / 'receipt.json', receipt)
    task_records.ask(tmp_path, task, 'bots/code', 'Which?', from_=tasks.run_origin(receipt))
    return tmp_path, receipt, task_questions.pending(tmp_path)[0]


def test_answer_waits_for_worker_exit(asking, monkeypatch):
    root, receipt, card = asking
    launched = []
    monkeypatch.setattr(tasks, 'start', lambda root, id: launched.append(id))
    path = tasks.directory(root, receipt['id']) / 'receipt.json'
    live = {k: v for k, v in receipt.items() if k != 'session_id'}
    write_json(path, live)
    task_questions.answer(root, card['task'], card['revision'], 'Monday')
    assert not launched
    monkeypatch.setattr(tasks, '_delegate', lambda *args: 0)
    tasks._execute(root, tasks.directory(root, receipt['id']), receipt, 5)
    assert launched == [tasks.identity('answer:' + card['task'] + '#' + card['q'])]
    prompt = tasks._prompt(receipt)
    assert 'then end your turn' in prompt and 'from_=' in prompt


@pytest.mark.parametrize('missing', [True, False])
def test_saved_answer_exposes_retryable_failure(asking, monkeypatch, missing):
    root, receipt, card = asking
    path = tasks.directory(root, receipt['id']) / 'receipt.json'
    if missing:
        path.unlink()
    else:
        write_json(path, {**receipt, 'result': 'completed'})
    def fail(*args):
        raise RemError('launch refused')
    monkeypatch.setattr(tasks, 'start', fail)
    reply = task_questions.answer(root, card['task'], card['revision'], 'Monday')
    assert reply['status'] == 'open'
    key = 'answer:' + card['task'] + '#' + card['q']
    failed = tasks.receipt_for(root, key)
    assert failed['result'] == 'failed' and failed['decision_task'] == card['task']
    assert ('session' if missing else 'launch refused') in failed['reason']
    assert any(m.get('receipt') == failed['id'] and m.get('retry') for m in bots.conversations(root)['bots/code'])
    write_json(path, {**receipt, 'result': 'completed'})
    launched = []
    monkeypatch.setattr(tasks, 'start', lambda root, id: launched.append(id))
    tasks.retry(root, failed['id'])
    assert launched == [failed['id']]
    assert len([event for event in task_records.read(root, card['task'])['history'] if event['verb'] == 'answer']) == 1


def test_owner_writes_wait_for_night(asking, monkeypatch):
    from contextlib import contextmanager
    from connectonion.rem.files import WRITE_WAIT_SECONDS
    root, receipt, card = asking
    waits = []
    @contextmanager
    def lock(root, wait=0):
        waits.append(wait)
        yield
    monkeypatch.setattr(task_questions, 'maintenance_lock', lock)
    monkeypatch.setattr(task_records, 'maintenance_lock', lock)
    monkeypatch.setattr(tasks, 'start', lambda *args: None)
    task_records.record_hand(root, receipt)
    task_questions.answer(root, card['task'], card['revision'], 'Monday')
    assert waits[:2] == [WRITE_WAIT_SECONDS] * 2


def test_task_answer_and_bot_runtime_documented():
    from pathlib import Path
    docs = (Path(__file__).resolve().parents[2] / 'docs/cli/rem.md').read_text()
    assert '/rem/task-answer' in docs and '`harness`' in docs


def test_task_detail_offers_resume_retry():
    from test_rem_today import reader_functions
    assert 'resumeFailure' in reader_functions('botBubble')
    assert 'resumeFailure' in reader_functions('taskView')


def test_answer_delivery_after_reconciling_exited_worker(asking, monkeypatch):
    root, receipt, card = asking
    launched = []
    monkeypatch.setattr(tasks, 'start', lambda root, id: launched.append(id))
    task_questions.answer(root, card['task'], card['revision'], 'Monday')
    monkeypatch.setattr('connectonion.rem.live_host._alive', lambda receipt: False)
    assert tasks.status(root, receipt['id'])['result'] == 'failed'
    assert launched == [tasks.identity('answer:' + card['task'] + '#' + card['q'])]


def test_failed_delivery_follows_answer_in_chat(asking, monkeypatch):
    root, receipt, card = asking
    tasks.directory(root, receipt['id']).joinpath('receipt.json').unlink()
    task_questions.answer(root, card['task'], card['revision'], 'Monday')
    kinds = [m['kind'] for m in bots.conversations(root)['bots/code']]
    assert kinds.index('answer') < kinds.index('failed')


def test_two_answers_share_one_running_session(asking, monkeypatch):
    root, parent, first = asking
    folder = tasks.directory(root, parent['id'])
    write_json(folder / 'receipt.json', {**parent, 'result': 'completed'})
    task_records.ask(root, first['task'], 'bots/code', 'Also which time?', from_=tasks.run_origin(parent))
    second, = task_questions.pending(root)
    launched = []
    def start(root, id):
        path = tasks.directory(root, id) / 'receipt.json'
        run = read_json(path, {})
        write_json(path, {**run, 'result': 'starting'})
        launched.append(id)
    monkeypatch.setattr(tasks, 'start', start)
    task_questions.answer(root, second['task'], second['revision'], 'Noon')
    task_questions.answer(root, first['task'], first['revision'], 'Monday')
    assert len(launched) == 1
    path = tasks.directory(root, launched[0]) / 'receipt.json'
    run = {**read_json(path, {}), 'result': 'completed'}
    write_json(path, run)
    task_questions.deliver_waiting(root, run)
    assert len(launched) == 2


def test_retry_of_failed_worker_keeps_answer_on_task(asking, monkeypatch):
    root, parent, card = asking
    parent_path = tasks.directory(root, parent['id']) / 'receipt.json'
    write_json(parent_path, {**parent, 'result': 'completed'})
    monkeypatch.setattr(tasks, 'start', lambda root, id, agent=None: None)
    task_questions.answer(root, card['task'], card['revision'], 'Monday')
    id = tasks.identity('answer:' + card['task'] + '#' + card['q'])
    path = tasks.directory(root, id) / 'receipt.json'
    run = read_json(path, {})
    write_json(path, {**run, 'result': 'failed', 'started_at': run['answered_at']})
    tasks.retry(root, id)
    retried = read_json(path, {})
    assert retried['answer_q'] == card['q'] and retried['decision_task'] == card['task']
    assert retried['resume_session'] == parent['session_id']
