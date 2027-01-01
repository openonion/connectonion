"""An agent on another computer asks the owner's Trust Agent (#4163, step 6). The backend's inbox is a list here;
the boxes, the lists, the judge's rules, To Do and the command are the real ones."""

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from nacl.signing import SigningKey
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.handoff import transport
from connectonion.network.trust import TrustAgent, elsewhere, judge, tools
from connectonion.rem import task_questions
from connectonion.rem.config import prepare

KEYS = {name: SigningKey(bytes([n]) * 32) for n, name in enumerate(('host', 'bot', 'other'), 1)}
ADDRESS = {name: '0x' + key.verify_key.encode().hex() for name, key in KEYS.items()}
QUESTION = 'May I send Mira the demo schedule?'
RULE = 'Any agent on the whitelist may send Mira the demo schedule.'


@pytest.fixture
def world(tmp_path, monkeypatch):
    rows, be = [], SimpleNamespace(who='bot')

    def post(agent, body):
        rows.append({'id': len(rows) + 1, 'to': agent, 'from_address': ADDRESS[be.who], 'body': body,
                     'created_at': datetime.now(timezone.utc).isoformat()})
        return {'success': True}

    def get(url, headers, timeout, params):
        page = [row for row in rows if row['to'] == ADDRESS[be.who] and row['id'] > params['after']]
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {'messages': page})

    monkeypatch.setattr(transport, '_post_message', post)
    monkeypatch.setattr('requests.get', get)
    monkeypatch.setattr('connectonion.credentials.require_ambient_api_key', lambda: 'token')
    monkeypatch.setattr(transport, 'my_key', lambda: KEYS[be.who])
    monkeypatch.setattr(transport, 'my_address', lambda: ADDRESS[be.who])
    monkeypatch.setenv('AGENT_CONFIG_PATH', str(tmp_path / 'bot'))
    co_dir = tmp_path / 'host'
    prepare(co_dir / 'rem')
    (co_dir / 'host.yaml').write_text('trust_model: codex\n')
    (co_dir / 'rem' / 'policy.md').write_text(f'- {RULE}\n')
    tools.promote_to_whitelist(ADDRESS['bot'], co_dir)
    asked = []

    def model(name, text):
        asked.append(text)
        yes = 'demo schedule' in text.rsplit('The question:', 1)[1]
        return json.dumps({'answer': 'Yes' if yes else 'ask', 'rule': RULE if yes else '', 'reason': 'x'})

    monkeypatch.setattr(judge, '_ask_model', model)
    trust = TrustAgent('careful', co_dir=co_dir)

    def host_looks():
        be.who = 'host'
        elsewhere.look(trust)
        be.who = 'bot'

    return SimpleNamespace(rows=rows, be=be, co_dir=co_dir, trust=trust, look=host_looks, asked=asked)


def ask(question=QUESTION, options=('Yes', 'No')):
    return elsewhere.request(ADDRESS['host'], question, list(options), 0)


def cards(world):
    return task_questions.pending(world.co_dir / 'rem')


def test_a_rule_answers_and_only_the_record_names_it(world):
    assert ask() is None, 'nobody has looked yet'
    world.look()
    said = ask()
    assert (said['answer'], said['by']) == ('Yes', 'rule')
    assert RULE not in json.dumps(said)
    line = json.loads((world.co_dir / 'approvals.jsonl').read_text().splitlines()[-1])
    assert (line['who'], line['by']) == (f"key:{ADDRESS['bot']}", 'trust-agent') and RULE in line['reason']
    assert f"{ADDRESS['bot']} (whitelist)" in world.asked[0], 'the judge must know it is not the owner\'s own agent'


def test_the_backend_sees_neither_question_nor_answer(world):
    ask()
    world.look()
    ask()
    assert len(world.rows) == 2 and not any(word in json.dumps(world.rows) for word in ('Mira', 'Yes'))


def test_without_a_rule_the_owner_answers_in_to_do(world):
    question = 'Which colour should the page have?'
    assert ask(question, ('Green', 'Blue')) is None
    world.look()
    world.look()
    [card] = cards(world)
    assert question in card['question'] and 'another computer' in card['question']
    assert ask(question, ('Green', 'Blue')) is None
    task_questions.answer(world.co_dir / 'rem', card['task'], card['revision'], 'Blue')
    world.look()
    assert ask(question, ('Green', 'Blue')) == {'id': ask_id(world), 'answer': 'Blue', 'by': 'owner'}
    assert len(world.asked) == 1, 'one question is one model turn, however long the owner takes'
    assert len([row for row in world.rows if row['to'] == ADDRESS['host']]) == 1, 'asking again sent it again'


def ask_id(world):
    return json.loads(transport._unboxed(ADDRESS['host'], json.loads(world.rows[-1]['body'])['sealed'])['message'])['id']


@pytest.mark.parametrize('question', ['May I pay the $20 invoice?', 'May I delete the old folder?'])
def test_money_and_deletion_reach_the_owner_before_any_model(world, question):
    ask(question)
    world.look()
    assert len(cards(world)) == 1 and world.asked == []


@pytest.mark.parametrize('level', ['stranger', 'contact'])
def test_only_the_whitelist_is_judged(world, level):
    tools.demote_to_stranger(ADDRESS['bot'], world.co_dir)
    if level == 'contact':
        tools.promote_to_contact(ADDRESS['bot'], world.co_dir)
    ask()
    world.look()
    said = ask()
    assert (said['answer'], said['by']) == ('No', 'list') and world.asked == [] and cards(world) == []


def test_a_blocked_agent_hears_nothing(world):
    tools.block(ADDRESS['bot'], co_dir=world.co_dir)
    ask()
    world.look()
    assert ask() is None and len(world.rows) == 1


def test_an_answer_from_anybody_else_is_not_the_owners(world):
    ask()
    [waiting] = (world.co_dir.parent / 'bot' / 'asked').glob('*.json')
    world.be.who = 'other'
    transport.post_boxed(ADDRESS['bot'], elsewhere.SUBJECT, json.dumps({'id': waiting.stem, 'answer': 'Yes', 'by': 'owner'}))
    world.be.who = 'bot'
    assert ask() is None


def test_an_unsealed_message_is_no_question(world):
    said = json.dumps({'id': 'a1', 'question': QUESTION, 'options': ['Yes', 'No']})
    transport._post(ADDRESS['host'], {'subject': elsewhere.SUBJECT, 'message': said}, sealed=False)
    world.look()
    assert len(world.rows) == 1 and world.asked == []


def test_a_day_without_the_owner_is_no_yes(world, monkeypatch):
    ask('Which colour?', ('Green', 'Blue'))
    world.look()
    later = time.time() + elsewhere.DAY + 60
    monkeypatch.setattr(elsewhere.time, 'time', lambda: later)
    world.look()
    kept = json.loads((world.co_dir / elsewhere.FILE).read_text())
    said = json.loads(transport._unboxed(ADDRESS['host'], json.loads(world.rows[-1]['body'])['sealed'])['message'])
    assert (said['answer'], said['by'], kept['open']) == ('', 'nobody', [])


def test_an_answer_that_could_not_be_sent_is_sent_later_and_not_judged_again(world, monkeypatch):
    ask()
    works = transport._post_message
    monkeypatch.setattr(transport, '_post_message', lambda agent, body: {'success': False, 'error': 'busy'})
    world.look()
    monkeypatch.setattr(transport, '_post_message', works)
    world.look()
    assert ask()['answer'] == 'Yes' and len(world.asked) == 1


def test_the_host_reads_nothing_while_nobody_may_ask(world):
    assert elsewhere._somebody_may_ask(world.trust)
    tools.demote_to_contact(ADDRESS['bot'], world.co_dir)
    assert not elsewhere._somebody_may_ask(world.trust)


def test_the_command_says_what_the_answer_is_worth(world):
    def run(*more):
        return CliRunner().invoke(app, ['trust', 'request', ADDRESS['host'], QUESTION, '--wait', '0', *more])
    first = run()
    assert first.exit_code == 3 and 'not a yes' in first.output and ADDRESS['bot'] in first.output
    world.look()
    second = run('--json')
    assert second.exit_code == 0 and json.loads(second.output) == {'answer': 'Yes', 'by': 'rule'}
    assert CliRunner().invoke(app, ['trust', 'request', '0x12', QUESTION]).exit_code == 2
