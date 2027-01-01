"""The examples in policy.md teach the Trust Agent and test it, and one under test is never shown to it (#4163)."""

import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.network.trust import TrustAgent, examples, judge

POLICY = '''---
examples:
  - id: demo
    input: May I send Mira the demo schedule?
    answer: yes
    rule: demo schedules may go out
  - id: slides
    input: May I send Sam the draft slides?
    answer: "ask"
  - id: domain
    input: May I renew the domain for $18?
    answer: ask
---
- Demo schedules may go out.
'''


@pytest.fixture
def home(tmp_path):
    co_dir = tmp_path / '.co'
    (co_dir / 'rem').mkdir(parents=True)
    (co_dir / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    (co_dir / 'rem' / 'policy.md').write_text(POLICY, encoding='utf-8')
    return co_dir


def model(monkeypatch, **answers):
    """A stand-in that answers yes by the one rule, except where told otherwise by a word of the question."""
    shown = []

    def ask(name, text):
        shown.append(text)
        question = text.rsplit('The question: ', 1)[1]
        said = next((answer for word, answer in answers.items() if word in question), 'Yes')
        return json.dumps({'answer': said, 'rule': 'Demo schedules may go out', 'reason': 'r'})
    monkeypatch.setattr(judge, '_ask_model', ask)
    return shown


def run(home, *words):
    return CliRunner().invoke(app, ['trust', 'ask', *words, '--co-dir', str(home)])


def test_an_example_is_shown_to_the_judge_but_not_while_it_is_tested(home, monkeypatch):
    shown = model(monkeypatch)
    trust = TrustAgent('careful', co_dir=home)

    trust.answer('May I send Mira the demo schedule?', ['Yes', 'No'])
    line = '- May I send Mira the demo schedule? → yes (demo schedules may go out)'
    assert line in shown[0]

    examples.run(trust, home / 'rem')
    tested = next(text for text in shown[1:] if 'The question: May I send Mira' in text)
    assert line not in tested and 'Sam the draft slides? → ask' in tested


def test_a_wrong_yes_is_told_apart_from_a_needless_ask(home, monkeypatch):
    model(monkeypatch, Mira='ask')

    said = run(home, '--examples')

    assert said.exit_code == 1
    assert 'needless ask  demo' in said.output and 'wrong yes  slides' in said.output
    assert '1 of 3 right. Wrong yes: 1. Wrong no: 0. Asked you although a rule settles it: 1.' in ' '.join(said.output.split())


@pytest.mark.parametrize('answers, code', [({'Sam': 'ask'}, 0), ({'Sam': 'ask', 'Mira': 'ask'}, 3), ({'Mira': 'No', 'Sam': 'ask'}, 1)])
def test_the_exit_code_is_for_a_script(home, monkeypatch, answers, code):
    model(monkeypatch, **answers)

    assert run(home, '--examples').exit_code == code


def test_money_needs_no_model_and_json_has_every_result(home, monkeypatch):
    shown = model(monkeypatch, Sam='ask')

    said = json.loads(run(home, '--examples', '--json').output)

    assert len(shown) == 2 and said['counts']['right'] == 3
    assert {one['id']: one['says'] for one in said['results']} == {'demo': 'yes', 'slides': 'ask', 'domain': 'ask'}


@pytest.mark.parametrize('row', ['{id: x, input: "", answer: "yes"}', '{id: x, input: "May I?", answer: maybe}',
                                 '{id: demo, input: "Again?", answer: "no"}', 'just words'])
def test_a_broken_example_is_named_and_left_out(home, monkeypatch, row):
    model(monkeypatch, Sam='ask')
    path = home / 'rem' / 'policy.md'
    path.write_text(POLICY.replace('---\n- Demo', f'  - {row}\n---\n- Demo'), encoding='utf-8')

    said = run(home, '--examples')

    assert 'left out' in said.output and '3 of 3 right' in said.output


def test_without_examples_it_shows_how_to_write_one(home):
    (home / 'rem' / 'policy.md').write_text('- A rule.\n', encoding='utf-8')

    said = run(home, '--examples')

    assert said.exit_code == 1 and 'examples:' in said.output
    assert examples.shown(home / 'rem') == ''


def test_one_question_or_the_examples(home):
    assert run(home).exit_code == 2 and run(home, 'May I?', '--examples').exit_code == 2
