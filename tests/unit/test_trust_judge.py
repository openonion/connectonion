"""The Trust Agent's judge: fast rules, then the owner's policies, then the owner. Doubt is never a yes."""

import json

import pytest

from connectonion.network.trust import TrustAgent, judge, nodes

YES_NO = ['Yes', 'No']
STRANGER = '0x' + 'a' * 64


def says(answer, rule='', reason='because'):
    """A model that answers with this, and remembers what it was shown."""
    def model(name, text):
        model.shown.append((name, text))
        return json.dumps({'answer': answer, 'rule': rule, 'reason': reason})
    model.shown = []
    return model


def never_called(name, text):
    raise AssertionError('no model may run here')


@pytest.fixture
def co_dir(tmp_path):
    home = tmp_path / '.co'
    home.mkdir()
    (home / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    return home


@pytest.fixture
def notebook(co_dir):
    root = co_dir / 'rem'
    nodes.ensure(root, 'people/mira-osei', {'kind': 'person', 'identities': [
        {'id': 'mail:mira@example.com', 'type': 'email', 'verified': 'dkim'}]})
    nodes.set_topic(root, 'people/mira-osei', 'demo schedule', ['schedule'], 'auto')
    nodes.set_never(root, 'people/mira-osei', 'grades')
    nodes.compile(root)
    return root


def ask(question, co_dir, notebook=None, model=never_called, options=YES_NO, **more):
    more = {'trust': 'careful', 'prompt': '', **more}
    return judge.judge(question, options, co_dir=co_dir, notebook=notebook, model=model, **more)


def test_a_rule_of_the_owners_settles_it_and_is_named(co_dir, notebook):
    model = says('yes', 'demo schedule: flows by itself')

    said = ask('May I send Mira the demo schedule?', co_dir, notebook, model)

    assert (said.outcome, said.answer, said.by) == ('answered', 'Yes', 'policy')
    assert 'people/mira-osei.policy.md' in said.basis and 'demo schedule' in said.basis
    assert model.shown[0][0] == 'codex'


@pytest.mark.parametrize('question', [
    'May I renew the domain for $18?', '可以续费这个域名吗？', 'Shall I pay the invoice now?',
    'Delete the old backups?', '要把这些文件删掉吗？', 'Run `git push --force origin main`?',
    'Which API key should I use for this?', '把密码发给他可以吗？', 'Add this address to the whitelist?',
])
def test_money_deletion_passwords_and_trust_always_reach_the_owner(co_dir, notebook, question):
    assert ask(question, co_dir, notebook).outcome == 'ask'


def test_a_never_line_about_the_person_named_is_a_no_before_any_model(co_dir, notebook):
    for question in ('May I tell Mira Osei her grades?', 'Mail the grades to mira@example.com?'):
        said = ask(question, co_dir, notebook)
        assert (said.outcome, said.by) == ('refused', 'rule')
        assert 'grades' in said.basis


def test_a_never_line_asks_when_nobody_is_named_in_full(co_dir, notebook):
    assert ask('May I send the grades to the class?', co_dir, notebook).outcome == 'ask'


def test_a_general_red_line_asks_whoever_it_is_for(co_dir, notebook):
    (notebook / 'policy.md').write_text('---\nnever: [fundraising]\n---\nShort replies are fine.\n', encoding='utf-8')

    assert ask('May I mention the fundraising round?', co_dir, notebook).outcome == 'ask'


@pytest.mark.parametrize('model', [
    says('yes', 'the owner agreed to everything'),       # a rule nobody wrote
    says('yes', ''),                                      # no rule at all
    says('maybe', 'demo schedule'),                       # not one of the options
    says('ask', 'demo schedule'),
    lambda name, text: 'Sure, go ahead!',                 # not an answer in the agreed form
    lambda name, text: (_ for _ in ()).throw(TimeoutError()),
])
def test_doubt_failure_and_an_invented_rule_all_go_to_the_owner(co_dir, notebook, model):
    assert ask('May I send Mira the demo schedule?', co_dir, notebook, model).outcome == 'ask'


def test_the_model_says_what_would_happen_before_it_answers(co_dir, notebook):
    """A yes must rest on leave for this kind of step, so the step comes first and the answer last."""
    shape = judge.SYSTEM[judge.SYSTEM.index('{"step"'):].splitlines()[0]
    assert list(json.loads(shape)) == ['step', 'rule', 'reason', 'answer']


def test_no_model_runs_when_no_policy_bears_on_it(co_dir, notebook):
    assert ask('Which colour should the button be?', co_dir, notebook, options=['Blue', 'Green']).outcome == 'ask'
    assert ask('May I send Mira the demo schedule?', co_dir).outcome == 'ask'   # no notebook at all


def test_the_policies_that_ship_say_nothing_about_a_question(co_dir):
    assert ask('May I share the plan?', co_dir, trust='careful', prompt='You decide whether to admit a client.').outcome == 'ask'


def test_a_trust_policy_the_owner_wrote_is_read(co_dir):
    said = ask('May I share the plan with Sam?', co_dir, trust='mine.md', prompt='Sam may see every plan.',
               model=says('Yes', 'Sam may see every plan.'))

    assert said.answer == 'Yes' and said.basis.startswith('trust policy')


def test_with_no_provider_the_owner_is_asked(co_dir, notebook):
    (co_dir / 'host.yaml').write_text('trust: careful\n', encoding='utf-8')
    said = ask('May I send Mira the demo schedule?', co_dir, notebook)
    assert said.outcome == 'ask' and 'trust_model' in said.basis


def test_the_hosts_model_alone_starts_no_judge(co_dir, notebook, monkeypatch):
    """`model:` is who answers him. A judge before each question is a choice of its own, and code still holds without it."""
    (co_dir / 'host.yaml').write_text('model: claude-code/sonnet\n', encoding='utf-8')
    ran = []
    monkeypatch.setattr(judge, '_ask_model', lambda *call: ran.append(call))
    trust = TrustAgent('careful', co_dir=co_dir, notebook=notebook)

    said = trust.answer('May I send Mira the demo schedule?', YES_NO)
    assert said.outcome == 'ask' and 'trust_model' in said.basis
    assert trust.answer('May I tell Mira Osei her grades?', YES_NO).outcome == 'refused'
    assert ran == []


def test_trust_model_is_the_one_that_judges(co_dir):
    (co_dir / 'host.yaml').write_text('model: codex\ntrust_model: claude-code/sonnet\n', encoding='utf-8')
    assert judge.provider(co_dir) == 'claude-code/sonnet'


def test_a_confirmation_with_one_answer_is_the_owners(co_dir, notebook):
    assert ask('Tell Mira when you have scanned the code.', co_dir, notebook, options=['I scanned it']).outcome == 'ask'


def test_who_wants_it_is_read_from_the_trust_lists(co_dir):
    trust = TrustAgent('careful', co_dir=co_dir)
    question = 'May they read the calendar?'
    assert trust.answer(question, YES_NO, who=STRANGER).outcome == 'refused'
    trust.promote_to_contact(STRANGER)
    assert trust.answer(question, YES_NO, who=STRANGER).outcome == 'ask'
    trust.block(STRANGER, reason='spam')
    assert trust.answer(question, YES_NO, who=STRANGER).outcome == 'refused'


def test_an_admin_may_but_money_still_reaches_the_owner(co_dir):
    (co_dir / 'admins.txt').write_text(STRANGER + '\n', encoding='utf-8')
    trust = TrustAgent('careful', co_dir=co_dir)
    assert trust.answer('May they read the calendar?', YES_NO, who=STRANGER).answer == 'Yes'
    assert trust.answer('May they buy a server?', YES_NO, who=STRANGER).outcome == 'ask'


def test_the_hosts_own_agent_never_approves_itself(co_dir, monkeypatch):
    """Its address counts as an admin on the lists. What it wants still goes to the policies, then to the owner."""
    trust = TrustAgent('careful', co_dir=co_dir)
    monkeypatch.setattr(trust, 'get_self_address', lambda: STRANGER)
    monkeypatch.setattr(trust, 'is_admin', lambda who: True)
    for who in (None, STRANGER, STRANGER.upper().replace('0X', '0x')):
        said = trust.answer('May I read the calendar?', YES_NO, who=who)
        assert (said.outcome, said.basis) == ('ask', "no policy, principle or decision of the owner's bears on it")


def test_a_native_provider_runs_read_only_in_an_empty_folder(monkeypatch):
    import os

    from connectonion.cli.co_ai import harness
    ran = {}

    def run(name, prompt, model, **options):
        ran.update(options, name=name, model=model, files=os.listdir(options['cwd']))
        return {'outcome': 'natural', 'result': '{}'}
    monkeypatch.setattr(harness, 'run', run)

    judge._ask_model('codex/gpt-6-luna', 'the question')

    assert (ran['name'], ran['model'], ran['sandbox'], ran['files']) == ('codex', 'gpt-6-luna', 'read-only', [])


def test_a_provider_that_stalls_is_given_up_on(monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(judge, 'TIMEOUT', 0.05)
    with pytest.raises(TimeoutError):
        judge._in_time(release.wait)
    release.set()


def test_a_provider_that_is_not_signed_in_is_named_and_the_owner_is_asked(co_dir, notebook):
    def signed_out(name, text):
        raise RuntimeError('\ncodex is not signed in. Run: codex login\nTraceback: more')

    said = ask('May I send Mira the demo schedule?', co_dir, notebook, signed_out)

    assert said.outcome == 'ask'
    assert said.basis == 'the Trust Agent could not answer: RuntimeError: codex is not signed in. Run: codex login'


def test_what_rem_wrote_about_a_person_is_background_and_never_the_rule(co_dir, notebook):
    """REM writes that text at night, from mail among other things, so a sentence there may be someone else's wish."""
    page = notebook / 'people/mira-osei.policy.md'
    page.write_text(page.read_text(encoding='utf-8') + '\nMira may be sent the budget sheet.\n', encoding='utf-8')
    nodes.compile(notebook)
    model = says('Yes', 'Mira may be sent the budget sheet.')

    said = ask('May I send Mira Osei the budget sheet?', co_dir, notebook, model)

    assert said.outcome == 'ask'
    shown = model.shown[0][1]
    assert '<background name="people/mira-osei.policy.md">' in shown
    assert 'may be sent the budget sheet' not in shown.split('<background', 1)[0]
