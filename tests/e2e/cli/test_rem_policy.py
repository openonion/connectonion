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
    assert 'No rows.' in co(tmp_path, 'policy', 'flows')
    assert not (tmp_path / '.state' / 'subjects.json').exists()
    assert not (tmp_path / '.state' / 'flows.jsonl').exists()


def test_the_night_writes_a_body_and_what_it_saw_is_unverified(book):
    text = (book / 'people/mira-osei.policy.md').read_text()
    assert 'Already has the demo schedule.' in text
    assert "verified: none" in text and 'seen: gmail:1' in text
    assert 'Not compiled yet: people/mira-osei' in co(book, 'policy', 'list')

    assert 'Compiled 1 nodes, 1 identities' in co(book, 'policy', 'compile')
    shown = data(book, 'policy', 'show', 'people/mira-osei.md')
    assert shown['data']['level'] == 'stranger' and shown['data']['reaches'] == ['people/mira-osei']
    assert shown['next'].endswith('policy flows --to people/mira-osei')
    assert flow.briefing_for(book, 'mail:mira@example.com')['kind'] == 'stranger'


def test_the_body_can_be_piped_in_and_an_empty_one_is_refused(book):
    assert 'Wrote' in co(book, 'policy', 'write', 'orgs/harbour-university', stdin='The university that runs the course.\n')
    assert 'body is empty' in co(book, 'policy', 'write', 'orgs/other', stdin='', code=1)
    assert not (book / 'orgs/other.policy.md').exists()
    assert 'not a node' in co(book, 'policy', 'write', 'projects/tide', stdin='x', code=1)
    assert 'not a relation' in co(book, 'policy', 'write', 'agents/bot', '--edge', 'owns:me', stdin='x', code=1)
    assert 'REL:NODE' in co(book, 'policy', 'write', 'agents/bot', '--edge', 'acts_for', stdin='x', code=1)


def test_opening_needs_a_row_the_owner_decided_and_the_refusal_says_where_to_find_one(book):
    refused = co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'project finances', '--tag', 'finance',
                 '--evidence', 'f-20260101-9', code=1)
    assert 'nothing was opened' in refused
    assert 'co rem policy flows --owner --to people/mira-osei' in refused

    row = owner_sent(book)
    assert row in co(book, 'policy', 'flows', '--owner', '--to', 'people/mira-osei')
    assert 'Opened "project finances"' in co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'project finances',
                                             '--tag', 'finance', '--evidence', row)
    co(book, 'policy', 'compile')
    assert data(book, 'policy', 'list')['data']['nodes'][0]['open'] == 1
    assert '"everything"' in co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'everything', '--evidence', row, code=1)


def test_open_without_evidence_is_a_suggestion_that_opens_nothing(book):
    said = co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'course schedule', '--tag', 'schedule',
              '--why', 'asked twice')
    assert 'Suggested "course schedule"' in said and 'opens nothing' in said
    co(book, 'policy', 'compile')

    shown = co(book, 'policy', 'show', 'people/mira-osei')
    assert 'REM suggests, waiting for your choice: course schedule  [schedule]  (asked twice)' in shown
    assert 'open (flows by itself): nothing yet' in shown
    asked = flow.should_flow(book, [{'title': 'week 9 schedule', 'tags': ['schedule'], 'level': 'personal'}],
                             ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    assert asked.outcome == 'ask'


def test_the_owner_chooses_per_topic_and_sees_the_node_in_four_lines(book):
    co(book, 'policy', 'write', 'orgs/harbour-university', stdin='The client.\n')
    co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'course schedule', '--tag', 'schedule')

    said = co(book, 'policy', 'topic', 'people/mira-osei', 'course schedule', '--tag', 'schedule', '--mode', 'auto')
    assert 'Flows by itself: course schedule' in said and 'Waits for you: nothing' in said
    said = co(book, 'policy', 'topic', 'people/mira-osei', 'the Harbour contract', '--tag', 'contract', '--mode', 'ask',
              '--by', 'orgs/harbour-university')
    assert 'Waits for someone else: the Harbour contract (orgs/harbour-university)' in said
    said = co(book, 'policy', 'topic', 'people/mira-osei', 'salary', '--mode', 'never')
    assert 'Never: salary' in said
    assert 'not a choice' in co(book, 'policy', 'topic', 'people/mira-osei', 'x', '--mode', 'maybe', code=1)

    sent = flow.should_flow(book, [{'title': 'week 9', 'tags': ['schedule'], 'level': 'personal'}],
                            ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    held = flow.should_flow(book, [{'title': 'clause 4', 'tags': ['contract'], 'level': 'personal'}],
                            ['people/mira-osei'], 'gmail', judge=lambda brief: True)
    assert (sent.outcome, held.outcome, held.approver) == ('allow', 'ask', 'orgs/harbour-university')
    waiting = co(book, 'policy', 'flows', '--pending')
    assert held.id in waiting and 'approver orgs/harbour-university' in waiting and 'expires' in waiting
    assert sent.id not in waiting


def test_the_night_may_ask_first_but_not_over_the_owners_choice(book):
    row = owner_sent(book)
    co(book, 'policy', 'open', 'people/mira-osei', '--topic', 'project finances', '--tag', 'finance', '--evidence', row)

    assert 'Ask first: "the Harbour contract"' in co(book, 'policy', 'ask', 'people/mira-osei', '--topic',
                                                      'the Harbour contract', '--tag', 'contract', '--seen', 'gmail:7')
    kept = co(book, 'policy', 'ask', 'people/mira-osei', '--topic', 'money', '--tag', 'finance')
    assert "already has" in kept and "the owner's choice stands" in kept
    co(book, 'policy', 'compile')
    assert 'ask first: the Harbour contract  [contract]  approver me' in co(book, 'policy', 'show', 'people/mira-osei')


def test_never_and_level_are_the_owners_rows_and_compile_at_once(book):
    assert 'In force: fundraising' in co(book, 'policy', 'never', 'people/mira-osei', 'fundraising')
    assert 'people/mira-osei is blocked' in co(book, 'policy', 'level', 'people/mira-osei', 'blocked')
    rows = data(book, 'policy', 'flows', '--owner')['data']
    assert [(row['flow'], row['decided_by']) for row in rows] == [('never', 'owner'), ('trust', 'owner')]
    assert 'In force: nothing' in co(book, 'policy', 'never', 'people/mira-osei', 'fundraising', '--lift')
    assert 'not a level' in co(book, 'policy', 'level', 'people/mira-osei', 'boss', code=1)


def test_compile_reports_a_hand_edited_file_as_problems_and_still_exits_zero(book):
    path = book / 'people/mira-osei.policy.md'
    path.write_text(path.read_text().replace('---\nStudent', 'trust: {level: admin}\nflow:\n  open:\n'
                    '    - {topic: finances, tags: [finance], evidence: f-20260101-1}\n---\nStudent'))

    said = co(book, 'policy', 'compile')
    assert 'people/mira-osei  flow.open  finances' in said and 'people/mira-osei  trust.level  admin' in said
    assert 'Problems' in co(book, 'policy', 'list')

    path.write_text('---\nkind: [person\n---\n')
    assert 'mira-osei.policy.md' in co(book, 'policy', 'compile', code=1)
