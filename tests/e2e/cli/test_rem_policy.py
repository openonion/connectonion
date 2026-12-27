"""`co rem policy` from the terminal: what each verb prints, writes and refuses. Invented data only."""

import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.network.trust import flow, nodes, record

runner = CliRunner()
FINANCE = {'title': 'Q4 budget', 'tags': ['finance'], 'level': 'personal'}


def co(root, *words, stdin=None, code=0):
    result = runner.invoke(app, ['rem', '--root', str(root), *words], input=stdin)
    assert result.exit_code == code, result.output
    return result.output


def data(root, *words):
    result = runner.invoke(app, ['rem', '--root', str(root), '--json', *words])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


@pytest.fixture
def book(tmp_path):
    body = tmp_path / 'mira.md'
    body.write_text('Student in the capstone course since March.\n\nAlready has the demo schedule.\n')
    co(tmp_path, 'policy', 'write', 'people/mira-osei', '--body-file', str(body),
       '--identity', 'mail:mira@example.com', '--seen', 'gmail:1')
    return tmp_path


def owner_sent(root, node='people/mira-osei'):
    return record.append(root, flow='tell', what=[FINANCE], to=[node], via='gmail',
                         decided_by='owner', outcome='allow', rule='owner', source='observed')['id']


def test_an_empty_notebook_says_who_writes_policies_and_reading_writes_nothing(tmp_path):
    assert 'No node has a policy file yet' in co(tmp_path, 'policy')
    assert 'No rows.' in co(tmp_path, 'policy', 'show', '--flows')
    assert not (tmp_path / '.state' / 'subjects.json').exists()
    assert not (tmp_path / '.state' / 'flows.jsonl').exists()


def test_the_night_writes_a_body_and_what_it_saw_is_unverified(book):
    text = (book / 'people/mira-osei.policy.md').read_text()
    assert 'Already has the demo schedule.' in text
    assert "verified: none" in text and 'seen: gmail:1' in text
    assert 'people/mira-osei  person  stranger' in co(book, 'policy', 'show')
    shown = data(book, 'policy', 'show', 'people/mira-osei.md')
    assert shown['data']['level'] == 'stranger' and shown['data']['reaches'] == ['people/mira-osei']
    assert shown['next'].endswith('policy show people/mira-osei --flows')
    assert flow.briefing_for(book, 'mail:mira@example.com')['kind'] == 'stranger'


def test_the_body_can_be_piped_in_and_an_empty_one_is_refused(book):
    assert 'Wrote' in co(book, 'policy', 'write', 'orgs/harbour-university', stdin='The university that runs the course.\n')
    assert 'body is empty' in co(book, 'policy', 'write', 'orgs/other', stdin='', code=1)
    assert not (book / 'orgs/other.policy.md').exists()
    assert 'not a node' in co(book, 'policy', 'write', 'projects/tide', stdin='x', code=1)
    assert 'not a relation' in co(book, 'policy', 'write', 'agents/bot', '--edge', 'owns:me', stdin='x', code=1)
    assert 'REL:NODE' in co(book, 'policy', 'write', 'agents/bot', '--edge', 'acts_for', stdin='x', code=1)


def test_opening_needs_a_row_the_owner_decided_and_the_refusal_says_where_to_find_one(book):
    refused = co(book, 'policy', 'write', 'people/mira-osei', '--open', 'project finances', '--tag', 'finance',
                 '--evidence', 'f-20260101-9', code=1)
    assert 'nothing was opened' in refused
    assert 'co rem policy show people/mira-osei --flows --owner' in refused

    row = owner_sent(book)
    assert row in co(book, 'policy', 'show', 'people/mira-osei', '--owner')
    assert 'Opened "project finances"' in co(book, 'policy', 'write', 'people/mira-osei', '--open', 'project finances',
                                             '--tag', 'finance', '--evidence', row)
    assert data(book, 'policy', 'show')['data']['nodes'][0]['open'] == 1
    assert '"everything"' in co(book, 'policy', 'write', 'people/mira-osei', '--open', 'everything', '--evidence', row, code=1)


def test_open_without_evidence_is_a_suggestion_that_opens_nothing(book):
    said = co(book, 'policy', 'write', 'people/mira-osei', '--open', 'course schedule', '--tag', 'schedule',
              '--why', 'asked twice')
    assert 'Suggested "course schedule"' in said and 'opens nothing' in said

    shown = co(book, 'policy', 'show', 'people/mira-osei')
    assert 'REM suggests, waiting for your choice: course schedule  [schedule]  (asked twice)' in shown
    assert 'open (flows by itself): nothing yet' in shown
    asked = flow.should_flow(book, [{'title': 'week 9 schedule', 'tags': ['schedule'], 'level': 'personal'}],
                             ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    assert asked.outcome == 'ask'


def test_the_owner_chooses_per_topic_and_sees_the_node_in_four_lines(book):
    co(book, 'policy', 'write', 'orgs/harbour-university', stdin='The client.\n')
    co(book, 'policy', 'write', 'people/mira-osei', '--open', 'course schedule', '--tag', 'schedule')

    said = co(book, 'policy', 'set', 'people/mira-osei', 'course schedule', '--tag', 'schedule', '--mode', 'auto')
    assert 'Flows by itself: course schedule' in said and 'Waits for you: nothing' in said
    said = co(book, 'policy', 'set', 'people/mira-osei', 'the Harbour contract', '--tag', 'contract', '--mode', 'ask',
              '--by', 'orgs/harbour-university')
    assert 'Waits for someone else: the Harbour contract (orgs/harbour-university)' in said
    said = co(book, 'policy', 'set', 'people/mira-osei', 'salary', '--mode', 'never')
    assert 'Never: salary' in said
    assert 'not a choice' in co(book, 'policy', 'set', 'people/mira-osei', 'x', '--mode', 'maybe', code=1)

    sent = flow.should_flow(book, [{'title': 'week 9', 'tags': ['schedule'], 'level': 'personal'}],
                            ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    held = flow.should_flow(book, [{'title': 'clause 4', 'tags': ['contract'], 'level': 'personal'}],
                            ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    assert (sent.outcome, held.outcome, held.approver) == ('allow', 'ask', 'orgs/harbour-university')
    waiting = co(book, 'policy', 'show', '--pending')
    assert held.id in waiting and 'approver orgs/harbour-university' in waiting and 'expires' in waiting
    assert sent.id not in waiting


def test_the_night_may_ask_first_but_not_over_the_owners_choice(book):
    row = owner_sent(book)
    co(book, 'policy', 'write', 'people/mira-osei', '--open', 'project finances', '--tag', 'finance', '--evidence', row)

    assert 'Ask first: "the Harbour contract"' in co(book, 'policy', 'write', 'people/mira-osei', '--ask',
                                                      'the Harbour contract', '--tag', 'contract', '--seen', 'gmail:7')
    kept = co(book, 'policy', 'write', 'people/mira-osei', '--ask', 'money', '--tag', 'finance')
    assert "already has" in kept and "the owner's choice stands" in kept
    assert 'ask first: the Harbour contract  [contract]  approver me' in co(book, 'policy', 'show', 'people/mira-osei')


def test_never_and_level_are_the_owners_rows_and_in_force_at_once(book):
    assert 'Never: fundraising' in co(book, 'policy', 'set', 'people/mira-osei', 'fundraising', '--mode', 'never')
    assert 'people/mira-osei is blocked' in co(book, 'policy', 'set', 'people/mira-osei', '--level', 'blocked')
    rows = data(book, 'policy', 'show', '--owner')['data']
    assert [(row['flow'], row['decided_by']) for row in rows] == [('never', 'owner'), ('trust', 'owner')]
    assert 'In force: nothing' in co(book, 'policy', 'set', 'people/mira-osei', 'fundraising', '--mode', 'lift')
    assert 'not a level' in co(book, 'policy', 'set', 'people/mira-osei', '--level', 'boss', code=1)


def test_a_file_edited_by_hand_shows_as_it_is_now_with_its_problems(book):
    path = book / 'people/mira-osei.policy.md'
    path.write_text(path.read_text().replace('---\nStudent', 'trust: {level: admin}\nflow:\n  open:\n'
                    '    - {topic: finances, tags: [finance], evidence: f-20260101-1}\n---\nStudent'))

    said = co(book, 'policy', 'show')
    assert 'people/mira-osei  flow.open  finances' in said and 'people/mira-osei  trust.level  admin' in said
    assert 'Problems' in co(book, 'policy', 'show')

    path.write_text('---\nkind: [person\n---\n')
    assert 'mira-osei.policy.md' in co(book, 'policy', 'show', code=1)


@pytest.mark.parametrize('old,new', [
    (['list'], 'policy show'), (['compile'], 'policy show'),
    (['flows', '--owner', '--to', 'people/mira-osei'], 'policy show people/mira-osei --flows --owner'),
    (['open', 'people/mira-osei', '--topic', 'course', '--tag', 'schedule'], 'policy write people/mira-osei --open course --tag schedule'),
    (['ask', 'people/mira-osei', '--topic', 'visa', '--by', 'people/mira-osei'], 'policy write people/mira-osei --ask visa --by people/mira-osei'),
    (['topic', 'people/mira-osei', 'grades', '--mode', 'ask'], 'policy set people/mira-osei grades --mode ask'),
    (['never', 'people/mira-osei', 'grades'], 'policy set people/mira-osei grades --mode never'),
    (['never', 'people/mira-osei', 'grades', '--lift'], 'policy set people/mira-osei grades --mode lift'),
    (['level', 'people/mira-osei', 'contact'], 'policy set people/mira-osei --level contact')])
def test_an_old_name_works_and_says_the_new_one(book, old, new):
    result = runner.invoke(app, ['rem', '--root', str(book), 'policy', *old])
    assert result.exit_code == 0, result.output
    assert f'`co rem --root {book} {new}`' in ' '.join(result.stderr.split())


def test_an_agents_write_never_becomes_the_owners_row_and_mixed_asks_are_refused(book):
    """`write` and `set` stay two commands so that no flag turns one into the other (#4165)."""
    for words in (['--open', 'course'], ['--ask', 'visa']):
        co(book, 'policy', 'write', 'people/mira-osei', *words)
    assert co(book, 'policy', 'show', '--owner').startswith('No rows.')
    co(book, 'policy', 'write', 'people/mira-osei', '--open', 'a', '--ask', 'b', code=2)
    for words in ([], ['x'], ['--mode', 'ask'], ['x', '--mode', 'ask', '--level', 'contact']):
        co(book, 'policy', 'set', 'people/mira-osei', *words, code=2)
