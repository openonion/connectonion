"""A task is a file of its own, and its history is the truth (#3636)."""
import hashlib
import json

from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import task_records as tasks
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json
from connectonion.rem.threads import done_key
from connectonion.network.trust import flow, record


def _book(tmp_path):
    root = tmp_path / 'rem'
    prepare(root)
    return root


def test_a_new_task_is_one_file_whose_summary_comes_from_its_history(tmp_path):
    root = _book(tmp_path)
    task = tasks.create(root, 'Reply to Mara · about the pilot', about=['people/mara.md'],
                        source=['mail:m-1'], who='night', at='2026-12-07T10:20:00Z')
    assert task['id'].startswith('t-') and len(task['id']) == 28
    text = (root / 'tasks' / f"{task['id']}.md").read_text(encoding='utf-8')
    assert '## History' in text and '· night · create ·' in text
    read = tasks.read(root, task['id'])
    assert read['title'] == 'Reply to Mara · about the pilot'
    assert read['about'] == ['people/mara.md'] and read['source'] == ['mail:m-1']
    assert read['status'] == 'open' and read['bot'] is None and read['asking'] is None


def test_every_verb_moves_the_summary_and_a_hand_edited_summary_loses(tmp_path):
    root = _book(tmp_path)
    task_id = tasks.create(root, 'Pick a slot', who='owner', at='2026-12-07T10:00:00Z')['id']
    tasks.append(root, task_id, 'owner', 'hand', bot='bots/correspondence', at='2026-12-07T10:01:00Z')
    first = tasks.ask(root, task_id, 'bots/correspondence', 'Which slot?', options=['Tue', 'Thu 3 pm'],
                      from_='0xabc/s-91', at='2026-12-07T10:02:00Z')
    assert first == f'{task_id}#q1'
    asked = tasks.read(root, task_id)
    assert asked['bot'] == 'bots/correspondence'
    assert asked['asking'] == {'id': first, 'q': 'q1', 'from': '0xabc/s-91', 'text': 'Which slot?',
                               'options': ['Tue', 'Thu 3 pm']}
    assert tasks.display(asked) == 'waiting on you'
    # Stored once, in the history: the summary at the top carries no copy.
    text = (root / 'tasks' / f'{task_id}.md').read_text(encoding='utf-8')
    assert 'asking' not in text.split('## History')[0] and text.count('Which slot?') == 1

    second = tasks.ask(root, task_id, 'bots/correspondence', 'Say "yes" · or no?',
                       options=['yes', 'a "quoted", spaced · option'], from_='0xabc/s-92', at='2026-12-07T10:02:30Z')
    assert tasks.read(root, task_id)['asking'] == {
        'id': second, 'q': 'q2', 'from': '0xabc/s-92', 'text': 'Say "yes" · or no?',
        'options': ['yes', 'a "quoted", spaced · option']}
    tasks.append(root, task_id, 'owner', 'answer', q='q2', at='2026-12-07T10:02:40Z')
    assert tasks.read(root, task_id)['asking']['id'] == first   # the earlier question is still open
    tasks.append(root, task_id, 'owner', 'answer', q='q1', at='2026-12-07T10:03:00Z')
    assert tasks.read(root, task_id)['asking'] is None
    assert tasks.display(tasks.read(root, task_id)) == 'with a Bot'
    tasks.append(root, task_id, 'bots/correspondence', 'done', draft='d-42', at='2026-12-07T10:04:00Z')
    done = tasks.read(root, task_id)
    assert (done['status'], done['draft'], tasks.display(done)) == ('done', 'd-42', 'done')
    tasks.append(root, task_id, 'owner', 'reopen', at='2026-12-07T10:05:00Z')
    tasks.append(root, task_id, 'owner', 'ignore', at='2026-12-07T10:06:00Z')
    assert tasks.read(root, task_id)['status'] == 'ignored'

    path = root / 'tasks' / f'{task_id}.md'
    path.write_text(path.read_text(encoding='utf-8').replace('status: ignored', 'status: done'), encoding='utf-8')
    assert tasks.read(root, task_id)['status'] == 'ignored'


def test_a_verb_the_history_does_not_know_is_refused(tmp_path):
    root = _book(tmp_path)
    task_id = tasks.create(root, 'x', who='owner')['id']
    try:
        tasks.append(root, task_id, 'owner', 'finish')
    except tasks.RemError as error:
        assert 'finish' in str(error)
    else:
        raise AssertionError('an unknown verb was written')


def test_a_context_block_cites_the_page_by_its_hash_and_is_never_rewritten(tmp_path):
    root = _book(tmp_path)
    book = Notebook(root)
    book.stub_project('projects/pilot.md', 'Pilot', [])
    page = book.read('projects/pilot.md')
    task_id = tasks.create(root, 'Review the pilot', who='owner', at='2026-12-07T09:59:00Z')['id']
    first = tasks.add_context(root, task_id, for_='bots/code', by='0xabc', items=[
        {'page': 'projects/pilot.md', 'sections': 'Facts, Where it stands'},
        {'note': 'Reply in Chinese, formally'},
        {'withheld': 'orgs/acme.md', 'why': 'sensitive for this Bot'},
        {'rule': 'devices/mac: code may read personal'}], at='2026-12-07T10:00:00Z')
    second = tasks.add_context(root, task_id, for_='bots/code', by='0xabc',
                               items=[{'source': 'mail:m-2', 'quote': 'paragraph 2'}], at='2026-12-07T11:00:00Z')
    assert (first, second) == ('c1', 'c2')
    read = tasks.read(root, task_id)
    block = read['context'][0]
    assert block['name'] == 'c1' and block['for'] == 'bots/code' and block['by'] == '0xabc'
    assert block['items'][0] == {'page': 'projects/pilot.md', 'sections': 'Facts, Where it stands',
                                 'rev': hashlib.sha256(page.encode('utf-8')).hexdigest()[:12]}
    assert block['items'][2] == {'withheld': 'orgs/acme.md', 'why': 'sensitive for this Bot'}
    assert [line['verb'] for line in read['history']] == ['create', 'context', 'context']
    assert read['history'][2]['keys'] == [('c', 'c2')]


def test_two_copies_merge_into_the_union_and_a_clashing_block_name_moves(tmp_path):
    root = _book(tmp_path)
    task_id = tasks.create(root, 'Shared', who='owner', at='2026-12-07T09:00:00Z')['id']
    path = root / 'tasks' / f'{task_id}.md'
    base = path.read_text(encoding='utf-8')
    tasks.append(root, task_id, 'owner', 'hand', bot='bots/a', at='2026-12-07T10:00:00Z')
    tasks.add_context(root, task_id, for_='bots/a', by='0xmac', items=[{'note': 'from the mac'}],
                      at='2026-12-07T10:00:01Z')
    mine = path.read_text(encoding='utf-8')
    path.write_text(base, encoding='utf-8')
    tasks.add_context(root, task_id, for_='bots/a', by='0xlaptop', items=[{'note': 'from the laptop'}],
                      at='2026-12-07T09:30:00Z')
    tasks.append(root, task_id, 'owner', 'done', at='2026-12-07T11:00:00Z')
    theirs = path.read_text(encoding='utf-8')

    merged = tasks.merge(mine, theirs)
    assert tasks.merge(merged, mine) == merged and tasks.merge(theirs, mine) == merged
    task = tasks.parse(merged)
    assert [line['verb'] for line in task['history']] == ['create', 'context', 'hand', 'context', 'done']
    assert [(block['name'], block['by']) for block in task['context']] == [('c1', '0xlaptop'), ('c2', '0xmac')]
    assert [dict(line['keys'])['c'] for line in task['history'] if line['verb'] == 'context'] == ['c1', 'c2']
    assert (task['status'], task['bot']) == ('done', 'bots/a')


def _migration_notebook(tmp_path):
    root = _book(tmp_path)
    book = Notebook(root)
    book.stub_project('projects/pilot.md', 'Pilot', [])
    book.write('projects/pilot.md', book.read('projects/pilot.md').replace(
        '## Open threads\n', '## Open threads\n- You owe Mara a pilot review.\n- Mara asked for the deck.\n'))
    reviewed = done_key('projects/pilot.md', 'You owe Mara a pilot review.')
    deck = done_key('projects/pilot.md', 'Mara asked for the deck.')
    write_json(state_path(root, 'threads.json'), {
        reviewed: {'state': 'done', 'at': '2026-12-01T08:00:00Z', 'device': 'mac'},
        done_key('projects/pilot.md', 'A line the night reworded since.'):
            {'state': 'ignored', 'at': '2026-12-02T08:00:00Z', 'device': 'mac'}})
    write_json(state_path(root, 'approvals.json'), {
        'a1': {'id': 'a1', 'kind': 'reply', 'keys': [deck], 'status': 'sent', 'by': 'owner', 'title': 'deck'},
        'a2': {'id': 'a2', 'kind': 'flow', 'keys': [deck], 'status': 'cancelled', 'by': 'owner', 'title': 'flow'}})
    receipt = state_path(root, 'tasks') / 'do-r1' / 'receipt.json'
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps({'id': 'r1', 'key': reviewed, 'keys': [reviewed], 'agent': 'codex',
                                   'result': 'completed', 'queued_at': '2026-11-30T08:00:00Z'}))
    write_json(state_path(root, 'reviews.json'), [
        {'id': 'q1', 'kind': 'question', 'subjects': ['people/mara.md'], 'question': 'Is Mara at Fernhill?',
         'status': 'pending', 'created_at': '2026-12-03T08:00:00Z'},
        {'id': 'l1', 'kind': 'link', 'subjects': ['people/mara.md'], 'question': 'link?', 'status': 'pending',
         'created_at': '2026-12-03T08:00:00Z'}])
    waiting = record.append(root, flow='tell', what=[{'title': 'Pilot dates'}], to=['people/mara.md'], via='mail',
                            outcome='ask', decided_by='rule', rule='ask first', at='2026-12-04T08:00:00Z')
    settled = record.append(root, flow='tell', what=[{'title': 'Old news'}], to=['people/mara.md'], via='mail',
                            outcome='ask', decided_by='rule', rule='ask first', at='2026-12-04T08:00:00Z')
    flow.answer(root, settled['id'], True)
    assert [row['id'] for row in flow.pending(root)] == [waiting['id']]
    return root


def test_the_migration_dry_run_counts_and_writes_nothing(tmp_path):
    root = _migration_notebook(tmp_path)
    page = Notebook(root).read('projects/pilot.md')
    report = tasks.migrate(root, write=False)
    assert report == {'write': False, 'created': 5, 'existing': 0, 'lines_added': 11,
                      'from': {'open_threads': 2, 'marks': 2, 'approvals': 1, 'receipts': 1, 'questions': 1,
                               'policy_asks': 1}}
    assert not (root / 'tasks').exists()
    assert Notebook(root).read('projects/pilot.md') == page


def test_the_migration_writes_tasks_once_and_leaves_pages_alone(tmp_path, monkeypatch):
    root = _migration_notebook(tmp_path)
    page = Notebook(root).read('projects/pilot.md')
    first = tasks.migrate(root, write=True)
    assert (first['created'], first['lines_added']) == (5, 11)
    found = {task['title']: task for task in tasks.listing(root)}
    assert found['You owe Mara a pilot review.']['status'] == 'done'
    assert found['You owe Mara a pilot review.']['bot'] == 'bots/codex'
    assert found['Mara asked for the deck.']['status'] == 'done'
    assert found['A line the night reworded since.']['status'] == 'ignored'
    question = found['Is Mara at Fernhill?']
    assert question['asking'] == {'id': question['id'] + '#q1', 'q': 'q1', 'from': 'review:q1',
                                  'text': 'Is Mara at Fernhill?', 'options': []}
    assert question['about'] == ['people/mara.md']
    policy = found['Pilot dates']
    assert policy['asking']['from'].startswith('flow:f-') and policy['asking']['options'] == ['allow', 'deny']
    assert 'Old news' not in found
    line = hashlib.sha256('You owe Mara a pilot review.'.encode('utf-8')).hexdigest()[:12]
    assert f'line:projects/pilot.md#{line}' in found['You owe Mara a pilot review.']['source']

    # A record with no time of its own (the approved reply here) must not take "now": later, it would be new.
    monkeypatch.setattr(tasks, '_at', lambda: '2030-01-01T00:00:00Z')
    again = tasks.migrate(root, write=True)
    assert (again['created'], again['existing'], again['lines_added']) == (0, 5, 0)
    assert len(tasks.listing(root)) == 5
    assert Notebook(root).read('projects/pilot.md') == page
    assert 'tasks/' not in ' '.join(Notebook(root).list())


def test_co_rem_task_migrate_is_a_dry_run_until_write(tmp_path):
    root = _migration_notebook(tmp_path)
    cli = CliRunner()
    dry = cli.invoke(app, ['rem', '--root', str(root), '--json', 'task', 'migrate'])
    assert dry.exit_code == 0, dry.output
    assert json.loads(dry.output)['data']['created'] == 5 and not (root / 'tasks').exists()
    wrote = cli.invoke(app, ['rem', '--root', str(root), 'task', 'migrate', '--write'])
    assert wrote.exit_code == 0, wrote.output
    assert 'Created 5 tasks' in wrote.output
    assert len(list((root / 'tasks').glob('t-*.md'))) == 5


def _policy_request(root):
    return record.append(root, flow='tell', what=[{'title': 'Pilot dates'}], to=['people/mara.md'],
                         via='mail', outcome='ask', decided_by='rule', rule='ask first')


def test_migrated_policy_receipt_settles_only_its_question(tmp_path):
    from connectonion.rem import task_db, task_questions

    for sqlite in (False, True):
        for allow in (False, True):
            root = _book(tmp_path / f'{sqlite}-{allow}')
            waiting = _policy_request(root)
            unrelated = _policy_request(root)
            tasks.migrate(root, write=True)
            if sqlite:
                task_db.migrate(root, write=True)
            source = 'flow:' + waiting['id']
            original, = tasks.listing(root, source_prefix=source)
            assert tasks.display(original) == 'waiting on you'
            flow.answer(root, unrelated['id'], not allow)
            assert tasks.read(root, original['id']) == original
            flow.answer(root, waiting['id'], allow)
            ledger = record.rows(root)
            for _ in range(2):
                current = tasks.read(root, original['id'])
                assert current['asking'] is None
                assert tasks.display(current) == 'done'
                assert current['history'] == original['history']
                assert tasks.listing(root, source_prefix=source) == [current]
                assert task_questions.bot_choices(root) == []
            assert record.rows(root) == ledger
            if sqlite:
                assert task_db.verify(root)['tasks'] == 2


def test_policy_receipt_preserves_other_work_and_questions(tmp_path):
    root = _book(tmp_path)
    task = tasks.create(root, 'Prepare the report', source=['mail:report'])
    key = task['id']
    earlier = tasks.ask(root, key, 'owner', 'Which version?', options=['A', 'B'], at='2026-01-01T01:00:00Z')
    waiting = _policy_request(root)
    tasks.ask(root, key, 'policy', 'Share this?', from_='flow:' + waiting['id'],
              options=['allow', 'deny'], at=waiting['at'])
    assert tasks.read(root, key)['asking']['from'].startswith('flow:')
    flow.answer(root, waiting['id'], False)
    current = tasks.read(root, key)
    assert current['status'] == 'open'
    assert current['asking']['id'] == earlier
    later = tasks.ask(root, key, 'owner', 'Continue?', at='2099-01-01T00:00:00Z')
    assert tasks.read(root, key)['asking']['id'] == later


def test_policy_receipt_requires_one_matching_request_and_answer(tmp_path):
    root = _book(tmp_path)
    ask = _policy_request(root)
    tasks.migrate(root, write=True)
    original, = tasks.listing(root)
    answer = flow.answer(root, ask['id'], True)
    ledger = state_path(root, 'flows.jsonl')
    for rows in ([], [None], [answer], [dict(ask, flow=None), answer],
                 [dict(ask, what=None), dict(answer, what=None)], [ask, dict(answer, at=None)],
                 [ask, dict(answer, at='1999-01-01T01:00:00Z')], [answer, ask], [ask, ask, answer], [ask, answer, answer],
                 [ask, answer, dict(answer, outcome='deny')], [ask, dict(answer, outcome='unknown')],
                 [ask, dict(answer, to=['people/else.md'])], [dict(ask, at='2000-01-01T00:00:00Z'), answer]):
        ledger.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        assert tasks.read(root, original['id']) == original
    ledger.write_text('{')
    assert tasks.listing(root) == [original]


def test_answer_restored_local_question_finishes_task(tmp_path):
    from connectonion.rem import task_questions

    root = _book(tmp_path)
    key = tasks.create(root, 'Plan pilot')['id']
    tasks.ask(root, key, 'owner', 'Which version?', from_=task_questions.LOCAL, options=['A', 'B'])
    waiting = _policy_request(root)
    tasks.ask(root, key, 'policy', 'Share?', from_='flow:' + waiting['id'], at=waiting['at'])
    assert not task_questions.pending(root)
    flow.answer(root, waiting['id'], False)
    card, = task_questions.pending(root)
    assert card['question'] == 'Which version?'
    result = task_questions.answer(root, key, card['revision'], 'B')
    assert result['status'] == 'done'
    assert not task_questions.pending(root)
    assert tasks.read(root, key)['history'][-1]['verb'] == 'done'
