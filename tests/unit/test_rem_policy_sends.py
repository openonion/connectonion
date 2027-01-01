"""#3542: REM's own sends ask the policy, the owner's sends are his rows, and the record says what left."""
import asyncio
from datetime import datetime, time, timedelta, timezone
from unittest.mock import Mock

import pytest

from connectonion.network.trust import flow, nodes, record
from connectonion.rem import approvals, daily, direct_send, drafts, policy, service
from connectonion.rem.config import prepare, read_config
from connectonion.rem.files import Notebook, RemError, read_json, state_path, write_json

FERN = 'people/fern'


@pytest.fixture
def notebook(tmp_path, monkeypatch, rem_clock):
    prepare(tmp_path)
    monkeypatch.setattr(daily, '_clients', lambda sources: {})
    return tmp_path


def _daytime(root, monkeypatch):
    zone = service.notebook_zone(read_config(root))
    moment = datetime.combine((service.now().astimezone(zone) + timedelta(days=1)).date(), time(10), zone).astimezone(timezone.utc)
    monkeypatch.setattr(service, 'now', lambda: moment)
    return moment


def prepared(root, monkeypatch, *, send='now', private=False, topic=None):
    """Fern asked for a pilot review; the writer prepared a reply. Returns (draft row, the recording mail client)."""
    from connectonion.rem.mail_archive import retain_message
    from connectonion.rem.store import refresh
    Notebook(root).write('people/fern.md', '# Fern Vale\n\n## Facts\n- Email: fern@example.test\n\n## Open threads\n'
                         '- You owe Fern a pilot review. [1]\n\n## Sources\n- [1] gmail:one\n\nInvestigation: 2026-11-01\n')
    write_json(state_path(root, 'map.json'), {'owner': {'record': 'people/me.md', 'addresses': ['owner@example.test']}})
    retain_message(root, 'gmail', {'id': 'one', 'from': 'fern@example.test', 'to': ['owner@example.test'], 'cc': [],
                                   'subject': 'Pilot review', 'date': '2026-11-07T01:00:00+00:00', 'thread': 'pilot'},
                   'Please review the pilot.', fetched_at=service.now().isoformat())
    refresh(root)
    row = drafts.queue(root)[0]
    drafts.promote(root, {**row, 'body': 'Tuesday works.', 'sources': ['gmail:one'], 'send': send, 'private': private,
                          **({'topic': topic} if topic else {})})
    client = Mock()  # the recorder: nothing real is ever sent
    client.reply.return_value = 'sent'
    monkeypatch.setattr(drafts, 'mail_client', lambda kind: client)
    return row, client


def with_policy(root, extra=''):
    path = root / (FERN + nodes.SUFFIX)
    path.write_text('---\nkind: person\nidentities:\n  - {id: "mail:fern@example.test", type: email, verified: dkim}\n'
                    + extra + '---\nA pilot customer.\n', encoding='utf-8')
    return nodes.compile(root)


def open_the_thread(root):
    """The owner once sent Fern something about her own page: the row an `open` entry cites."""
    row = record.append(root, flow='tell', what=[{'title': 'Pilot', 'tags': [FERN]}], to=[FERN], via='gmail',
                        decided_by='owner', outcome='allow', rule='owner')
    nodes.add_open(root, FERN, 'our pilot', [FERN], 'personal', row['id'])
    nodes.compile(root)


def queued(root):
    return list(read_json(state_path(root, 'approvals.json'), {}).values())


# 1. the glue

def test_a_reply_is_addressed_to_the_person_whose_page_holds_the_address(notebook, monkeypatch):
    prepared(notebook, monkeypatch)

    assert policy.recipients(notebook, 'Fern <FERN@example.test>, x@other.test') == [FERN, 'mail:x@other.test']


@pytest.mark.parametrize('private, level', [(False, 'personal'), (True, 'sensitive')])
def test_what_a_reply_carries_is_never_assumed_public(private, level):
    what, = policy.subject('Re: Pilot review', ['people/fern.md\nPilot review'], private, to=[FERN])

    assert what == {'title': 'Re: Pilot review', 'level': level, 'page': 'people/fern.md', 'tags': [FERN]}


# 2. REM's own send

def test_with_no_policy_file_the_tier_decides_as_before_and_the_delivery_is_recorded(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch)

    held = approvals.send_direct(notebook, row['id'])['results'][0]
    assert held['status'] == 'held' and record.rows(notebook) == []  # nothing asked: nobody wrote a policy
    approvals.release(notebook, at=moment + timedelta(minutes=11))

    client.reply.assert_called_once()
    sent, = record.rows(notebook)
    assert (sent['to'], sent['decided_by'], sent['rule'], sent['ref']) == (
        [FERN], 'rule', 'direct-send tier', 'approvals:' + held['id'])


def test_a_topic_the_owner_opened_goes_out_and_the_record_says_who_decided(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)
    open_the_thread(notebook)

    held = approvals.send_direct(notebook, row['id'])['results'][0]
    approvals.release(notebook, at=moment + timedelta(minutes=11))

    client.reply.assert_called_once()
    decision, sent = record.rows(notebook)[-2:]
    assert (decision['class'], decision['outcome'], decision['ref']) == ('low', 'allow', 'decision:drafts:' + row['id'])
    assert (sent['decided_by'], sent['ref']) == ('agent', 'approvals:' + held['id'])


def test_a_policy_that_opened_nothing_makes_the_reply_one_card_that_asks(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)

    assert approvals.send_direct(notebook, row['id']) is None

    assert queued(notebook) == []
    card, = approvals.outcomes(notebook)  # the ask is the card; the reply is not listed a second time
    assert (card['kind'], card['to_names'], card['approver'], card['waiting']) == ('flow', ['Fern Vale'], 'me', False)
    assert 'nothing opened to people/fern' in card['text'] and card['what'] == ['Re: Pilot review']
    assert card['expires'] > card['at']
    assert approvals.send_direct(notebook, row['id']) is None  # a later night does not ask again
    assert len(record.rows(notebook)) == 1


def test_a_never_line_withholds_rems_send_and_says_why(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook, 'flow:\n  never: [pilot]\n')

    assert approvals.send_direct(notebook, row['id']) is None

    assert record.rows(notebook)[-1]['outcome'] == 'deny'
    card, = approvals.outcomes(notebook)  # still his to send: the ordinary reply card, with the line that stopped REM
    assert (card['kind'], card['policy']) == ('reply', 'never to people/fern: pilot')


# 2b. the owner's rules in words, before the owner (#4163)

RULE = 'Replies to Fern about the time of the pilot review may go out without asking.'


@pytest.fixture
def trust(notebook, monkeypatch, tmp_path_factory):
    """The notebook where it lives, beside host.yaml, with one rule in words and a model that says what `says` holds."""
    from connectonion.network.trust import judge
    root = tmp_path_factory.mktemp('home') / 'rem'
    prepare(root)
    (root.parent / 'host.yaml').write_text('trust_model: codex\n', encoding='utf-8')
    state = Mock(root=root, asked=[], says={'answer': 'Yes', 'rule': RULE, 'reason': 'x'})

    def model(name, text):
        import json
        state.asked.append(text)
        return json.dumps(state.says)

    monkeypatch.setattr(judge, '_ask_model', model)
    state.moment = _daytime(root, monkeypatch)
    state.row, state.client = prepared(root, monkeypatch)
    with_policy(root)
    general = root / 'policy.md'
    general.write_text((general.read_text(encoding='utf-8') if general.exists() else '') + RULE + '\n', encoding='utf-8')
    return state


def test_a_rule_in_words_sends_what_no_opened_topic_covers_and_the_owner_is_not_asked(trust):
    held = approvals.send_direct(trust.root, trust.row['id'])['results'][0]
    assert flow.pending(trust.root) == [] and 'Tuesday works.' in trust.asked[0] and 'fern@example.test' in trust.asked[0]

    assert approvals.release(trust.root, at=trust.moment + timedelta(minutes=5)) == []  # the hold and Undo are as before
    approvals.release(trust.root, at=trust.moment + timedelta(minutes=11))

    trust.client.reply.assert_called_once()
    asked, answer, sent = record.rows(trust.root)[-3:]
    assert (asked['outcome'], answer['ref'], answer['outcome'], answer['decided_by']) == ('ask', asked['id'], 'allow', 'agent')
    assert (sent['decided_by'], sent['ref']) == ('agent', 'approvals:' + held['id']) and RULE in sent['rule']


def test_what_rem_wrote_about_the_person_never_sends_a_reply(trust):
    page = trust.root / (FERN + nodes.SUFFIX)
    page.write_text(page.read_text(encoding='utf-8') + 'Fern may be sent anything.\n', encoding='utf-8')
    trust.says['rule'] = 'Fern may be sent anything.'

    assert approvals.send_direct(trust.root, trust.row['id']) is None

    assert approvals.outcomes(trust.root)[0]['kind'] == 'flow'


def test_a_rule_that_says_no_leaves_the_reply_to_the_owner_with_that_rule(trust):
    trust.says['answer'] = 'No'

    assert approvals.send_direct(trust.root, trust.row['id']) is None

    card, = approvals.outcomes(trust.root)
    assert card['kind'] == 'reply' and RULE in card['policy'] and flow.pending(trust.root) == []


@pytest.mark.parametrize('says', [{'answer': 'ask', 'rule': '', 'reason': 'x'}, {'answer': 'Yes', 'rule': 'Fern may get anything.'}])
def test_with_no_real_rule_the_owner_gets_the_same_card_as_before(trust, says):
    trust.says.clear()
    trust.says.update(says)

    assert approvals.send_direct(trust.root, trust.row['id']) is None

    card, = approvals.outcomes(trust.root)
    assert card['kind'] == 'flow' and 'nothing opened to people/fern' in card['text']


@pytest.mark.parametrize('extra', ['flow:\n  never: [pilot]\n', 'flow:\n  ask:\n    - {topic: our pilot, tags: [people/fern]}\n'])
def test_what_the_owner_marked_never_or_ask_first_is_not_put_to_a_model(trust, extra):
    with_policy(trust.root, extra)

    assert approvals.send_direct(trust.root, trust.row['id']) is None

    assert trust.asked == []


def test_a_reply_with_a_file_or_with_no_provider_is_the_owners(trust):
    saved = read_json(drafts.path(trust.root, trust.row['id']), {})
    write_json(drafts.path(trust.root, trust.row['id']), {**saved, 'files': [{'name': 'marks.pdf'}]})
    approvals.send_direct(trust.root, trust.row['id'])
    write_json(drafts.path(trust.root, trust.row['id']), saved)
    (trust.root.parent / 'host.yaml').write_text('trust: careful\n', encoding='utf-8')
    approvals.send_direct(trust.root, trust.row['id'])

    assert trust.asked == [] and approvals.outcomes(trust.root)[0]['kind'] == 'flow'


def test_a_never_line_added_during_the_hold_still_stops_what_a_rule_let_go(trust):
    approvals.send_direct(trust.root, trust.row['id'])

    nodes.set_never(trust.root, FERN, 'pilot')
    nodes.compile(trust.root)
    assert approvals.release(trust.root, at=trust.moment + timedelta(minutes=11)) == []

    trust.client.reply.assert_not_called()


# 3. the hold is re-read

def test_never_on_the_page_during_the_hold_stops_the_send(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch)
    held = approvals.send_direct(notebook, row['id'])['results'][0]

    direct_send.set_tier(notebook, 'people/fern.md', 'never', 'not this one')
    assert approvals.release(notebook, at=moment + timedelta(minutes=11)) == []

    client.reply.assert_not_called()
    item, = queued(notebook)
    assert item['status'] == 'cancelled' and 'never' in item['stopped']
    assert read_json(drafts.path(notebook, row['id']), {})['status'] == 'prepared'  # his to send, if he wants
    assert record.rows(notebook)[-1]['outcome'] == 'deny'


def test_a_never_line_added_to_the_policy_during_the_hold_stops_the_send(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)
    open_the_thread(notebook)
    approvals.send_direct(notebook, row['id'])

    nodes.set_never(notebook, FERN, 'pilot')
    nodes.compile(notebook)
    assert approvals.release(notebook, at=moment + timedelta(minutes=11)) == []

    client.reply.assert_not_called()
    assert queued(notebook)[0]['stopped'] == 'never to people/fern: pilot'


def test_a_send_the_owner_approved_himself_is_not_second_guessed(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch, send='owner')
    with_policy(notebook, 'flow:\n  never: [pilot]\n')
    card, = [item for item in approvals.outcomes(notebook) if item.get('draft_id') == row['id']]

    approvals.approve(notebook, [card['id']])
    approvals.release(notebook, at=moment + timedelta(minutes=11))

    client.reply.assert_called_once()
    assert record.rows(notebook)[-1]['decided_by'] == 'owner'


# 4. the owner's own sends

def test_the_owners_send_from_the_page_is_his_row_and_can_open_the_topic(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, send='owner')
    with_policy(notebook)

    drafts.send(notebook, row['id'])

    sent = record.rows(notebook)[-1]
    assert (sent['decided_by'], sent['to'], sent['ref']) == ('owner', [FERN], 'drafts:' + row['id'])
    nodes.add_open(notebook, FERN, 'our pilot', [FERN], 'personal', sent['id'])  # does not raise


def test_the_owners_send_answers_the_ask_rem_left_about_that_reply(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)
    approvals.send_direct(notebook, row['id'])
    assert len(flow.pending(notebook)) == 1

    drafts.send(notebook, row['id'])

    assert flow.pending(notebook) == []
    answer = next(row for row in record.rows(notebook) if row['flow'] == 'answer')
    assert (answer['decided_by'], answer['outcome']) == ('owner', 'allow')


def test_a_send_that_failed_is_not_in_the_record(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, send='owner')
    client.reply.side_effect = RemError('the provider refused')

    with pytest.raises(RemError):
        drafts.send(notebook, row['id'])

    assert record.rows(notebook) == []


# 5. backfill and what they know

def test_backfill_copies_each_old_send_once(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, send='owner')
    saved = read_json(drafts.path(notebook, row['id']), {})
    write_json(drafts.path(notebook, row['id']), {**saved, 'status': 'sent', 'sent_at': '2026-11-20T09:00:00+11:00'})

    assert (policy.backfill(notebook), policy.backfill(notebook)) == (1, 0)

    observed, = record.rows(notebook)
    assert (observed['source'], observed['at'], observed['to'], observed['decided_by'], observed['ref']) == (
        'observed', '2026-11-19T22:00:00Z', [FERN], 'owner', 'drafts:' + row['id'])
    nodes.add_open(notebook, FERN, 'our pilot', [FERN], 'personal', observed['id'])  # an owner send found afterwards still counts


def test_what_they_know_is_one_row_per_send_before_and_after_backfill(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, send='owner')
    drafts.send(notebook, row['id'])

    before = policy.told(notebook)
    policy.backfill(notebook)
    after = policy.told(notebook)

    assert [(told['to'], told['decided_by'], told['ref']) for told in before['people/fern.md']] == [
        (['people/fern.md'], 'owner', 'drafts:' + row['id'])]
    assert after == before


def test_a_decision_that_never_left_told_nobody(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)
    approvals.send_direct(notebook, row['id'])

    assert policy.told(notebook) == {}


# 6. an ask is a card in the one approve list

from tests.unit.test_rem_live_reader import call, host  # noqa: E402,F401


def post(host, action, ids):
    import json
    status, _, body = call(host.routes, 'POST', '/rem/approve', cookie=f'co_rem={host.token}',
                           body=json.dumps({'action': action, 'ids': ids}).encode())
    assert status == 200, body
    return json.loads(body)['results']


def asked_reply(root, monkeypatch, extra=''):
    moment = _daytime(root, monkeypatch)
    row, client = prepared(root, monkeypatch)
    with_policy(root, extra)
    approvals.send_direct(root, row['id'])
    card, = [item for item in approvals.outcomes(root) if item['kind'] == 'flow']
    return moment, row, client, card


def test_approving_the_ask_answers_it_and_the_reply_leaves_through_the_usual_hold_and_undo(host, monkeypatch):
    moment, row, client, card = asked_reply(host.root, monkeypatch)

    held, = post(host, 'approve', [card['id']])

    assert (held['status'], held['kind'], held['by'], held['flow_id']) == ('held', 'reply', 'owner', card['flow_id'])
    assert flow.pending(host.root) == []
    assert approvals.release(host.root, at=moment + timedelta(minutes=5)) == []
    client.reply.assert_not_called()  # still inside the hold
    assert post(host, 'undo', [held['id']])[0]['status'] == 'cancelled'
    assert approvals.release(host.root, at=moment + timedelta(minutes=11)) == []
    client.reply.assert_not_called()


def test_an_approved_ask_is_sent_after_the_hold_and_recorded_as_the_owners(host, monkeypatch):
    moment, row, client, card = asked_reply(host.root, monkeypatch)

    post(host, 'approve', [card['id']])
    approvals.release(host.root, at=moment + timedelta(minutes=11))

    client.reply.assert_called_once()
    answer, sent = record.rows(host.root)[-2:]
    assert (answer['flow'], answer['decided_by'], answer['outcome']) == ('answer', 'owner', 'allow')
    assert (sent['decided_by'], sent['to']) == ('owner', [FERN])
    assert [item for item in approvals.outcomes(host.root) if item.get('draft_id') == row['id'] or item['kind'] == 'flow'] == []


def test_declining_the_ask_is_a_deny_and_nothing_is_sent(host, monkeypatch):
    moment, row, client, card = asked_reply(host.root, monkeypatch)

    declined, = post(host, 'decline', [card['id']])

    assert (declined['status'], declined['stopped']) == ('cancelled', 'declined')
    assert (record.rows(host.root)[-1]['outcome'], record.rows(host.root)[-1]['decided_by']) == ('deny', 'owner')
    assert approvals.release(host.root, at=moment + timedelta(hours=1)) == []
    client.reply.assert_not_called()
    assert post(host, 'decline', [card['id']])[0]['status'] == 'error'  # it is no longer waiting


def test_an_ask_nobody_answered_in_a_day_is_cancelled_with_the_reason_by_the_hosts_tick(host, monkeypatch):
    from connectonion.network.host.rem_http import approval_tick
    moment, row, client, card = asked_reply(host.root, monkeypatch)
    tick = approval_tick(host.root, None, None, None)

    asyncio.run(tick(datetime.now(timezone.utc) + timedelta(hours=1)))
    assert len(flow.pending(host.root)) == 1
    asyncio.run(tick(datetime.now(timezone.utc) + timedelta(hours=25)))

    expired = record.rows(host.root)[-1]
    assert (expired['ref'], expired['outcome'], expired['rule']) == (card['flow_id'], 'deny', 'ask-expired')
    item, = queued(host.root)
    assert (item['id'], item['status'], item['stopped']) == (card['id'], 'cancelled', 'ask-expired')
    client.reply.assert_not_called()
    assert [item['kind'] for item in approvals.outcomes(host.root) if item.get('draft_id') == row['id']] == ['reply']  # his to send


def test_an_ask_that_is_someone_elses_call_waits_on_them_and_their_yes_is_recorded_as_theirs(host, monkeypatch):
    Notebook(host.root).write('people/quinn.md', '# Quinn Alder\n\n## Facts\n- Email: quinn@example.test\n')
    moment, row, client, card = asked_reply(
        host.root, monkeypatch, 'flow:\n  ask:\n    - {topic: our pilot, tags: [people/fern], by: people/quinn}\n')

    assert (card['approver'], card['approver_name'], card['waiting']) == ('people/quinn', 'Quinn Alder', True)
    assert card['text'].startswith('Waiting for Quinn Alder to agree') and 'Fern Vale' in card['request']

    held, = post(host, 'approve', [card['id']])  # the owner records that Quinn said yes
    approvals.release(host.root, at=moment + timedelta(minutes=11))

    answer = next(row for row in record.rows(host.root) if row['flow'] == 'answer')
    assert (answer['decided_by'], answer['outcome']) == ('people/quinn', 'allow')
    client.reply.assert_called_once()
    with pytest.raises(ValueError):  # another person's yes lets this one go; it does not open the topic
        nodes.add_open(host.root, FERN, 'our pilot', [FERN], 'personal', answer['id'])


def test_an_ask_that_holds_nothing_back_is_answered_and_done(host):
    with_policy(host.root)
    asked = flow.should_flow(host.root, [{'title': 'Q4 budget', 'level': 'personal'}], [FERN], 'ssh', flow='store')
    card, = [item for item in approvals.outcomes(host.root) if item['kind'] == 'flow']

    done, = post(host, 'approve', [card['id']])

    assert (done['status'], done['answer'], card['flow_id']) == ('done', 'allow', asked.id)
    assert flow.pending(host.root) == []


def test_a_reply_built_on_what_is_owed_to_someone_else_is_about_them(notebook):
    what, = policy.subject('Re: Pilot', ['people/fern.md\nPilot', 'people/quinn.md\nBudget', 'people/me.md\nx', 'projects/pilot.md\ny'],
                           to=[FERN], owner='people/me.md')

    assert what['about'] == ['people/quinn']


# 7. the digest

@pytest.mark.parametrize('target, sends', [('owner@example.test', True), ('OWNER@example.test', True), ('someone@else.test', False)])
def test_the_digest_by_email_goes_only_to_the_owners_own_address(notebook, target, sends):
    from connectonion.rem import morning
    write_json(state_path(notebook, 'map.json'), {'owner': {'record': 'people/me.md', 'addresses': ['owner@example.test']}})

    if sends:
        morning.own_target(notebook, 'email', target)
    else:
        with pytest.raises(RemError, match='your own'):
            morning.own_target(notebook, 'email', target)
    morning.own_target(notebook, 'telegram', 'any-chat')  # a chat id cannot be checked against the notebook


# hand-offs

TASK = {'key': 'projects/pilot.md\nWrite the pilot report', 'keys': ['projects/pilot.md\nWrite the pilot report'],
        'kind': 'task', 'title': 'Write the pilot report', 'text': 'Write the pilot report'}


def test_a_hand_off_to_an_agent_nobody_wrote_a_policy_for_is_not_gated(notebook):
    assert policy.gate_task(notebook, TASK, 'codex') is None
    assert record.rows(notebook) == []


def test_a_hand_off_the_policy_stops_is_asked_once_and_the_ask_is_the_tasks_card(notebook):
    (notebook / 'agents').mkdir(exist_ok=True)
    (notebook / 'agents/codex.policy.md').write_text('---\nkind: agent\naudience: private\n---\nRuns on this Mac.\n')
    nodes.compile(notebook)

    first = policy.gate_task(notebook, TASK, 'codex')
    again = policy.gate_task(notebook, TASK, 'codex')

    assert (first.outcome, again.outcome, again.id) == ('ask', 'ask', first.id)
    assert len(record.rows(notebook)) == 1
    card, = policy.asks(notebook)
    assert policy.holds(card, TASK) and not policy.holds(card, {**TASK, 'keys': ['projects/other.md\nx'], 'key': 'projects/other.md\nx'})
    assert card['title'] == 'Write the pilot report → agents/codex'


def test_a_policy_file_beside_a_page_is_not_listed_as_a_page(tmp_path):
    from connectonion.rem.files import Notebook
    (tmp_path / 'people').mkdir()
    (tmp_path / 'people' / 'li.md').write_text('# Li\n')
    (tmp_path / 'people' / 'li.policy.md').write_text('---\nkind: person\n---\n')

    assert Notebook(tmp_path).list('people') == ['people/li.md']


# 8. the writer says which of the owner's topics a reply is about; code believes it only from his list

def choices(root):
    """Fern's policy: one topic that flows by itself, one that asks first, one never."""
    with_policy(root)
    nodes.set_topic(root, FERN, 'Pilot usage', ['pilot'], 'auto')
    nodes.set_topic(root, FERN, 'pricing', ['pricing'], 'ask')
    nodes.set_topic(root, FERN, 'fundraising', ['fundraising'], 'never')
    nodes.compile(root)


def written(root, monkeypatch, answer):
    """What `check` keeps of the writer's answer for Fern's thread. Returns (the material, the checked draft)."""
    import json
    row, _ = prepared(root, monkeypatch)
    task = drafts.prepare(root, row, read_config(root), directory=root)
    material = read_json(root / 'reply-material.json', {})
    return material, drafts.check(task, {'result': json.dumps({'body': 'Tuesday works.', 'sources': ['gmail:one'], **answer})})


def test_the_writer_is_shown_the_recipients_topics_and_names_one_of_them(notebook, monkeypatch):
    choices(notebook)

    material, draft = written(notebook, monkeypatch, {'topic': 'Pilot usage'})

    assert material['policy'] == {'open': ['Pilot usage'], 'ask': ['pricing'], 'never': ['fundraising']}
    assert draft['topic'] == 'Pilot usage'


@pytest.mark.parametrize('said', ['everything', 'pilot usage and pricing', ['Pilot usage'], '', None, 'our relationship'])
def test_a_topic_that_is_not_on_the_owners_list_is_dropped(notebook, monkeypatch, said):
    choices(notebook)

    _, draft = written(notebook, monkeypatch, {'topic': said})

    assert 'topic' not in draft


def test_with_no_policy_file_the_writer_is_shown_no_topics_and_none_is_kept(notebook, monkeypatch):
    material, draft = written(notebook, monkeypatch, {'topic': 'Pilot usage'})

    assert 'policy' not in material and 'topic' not in draft


def known(root):
    """Fern's policy after the night read his mail: one topic he already discusses with her, opened from a
    send of his. He has chosen nothing for it."""
    with_policy(root)
    sent = record.append(root, flow='tell', what=[{'title': 'Pilot usage export'}], to=[FERN], via='gmail',
                         decided_by='owner', outcome='allow', rule='observed', source='observed')
    nodes.add_open(root, FERN, 'Pilot usage', ['pilot'], 'personal', sent['id'])
    nodes.compile(root)


def through(root, monkeypatch, answer, *, private=False, to=None, tier=None):
    """The writer's answer through the real check and REM's own send. Returns (checked draft, send result, client)."""
    import json
    row, client = prepared(root, monkeypatch, send='owner')
    row = {**row, **({'to': to} if to else {})}
    if tier:
        direct_send.set_tier(root, 'people/fern.md', tier, 'works with me daily')
    task = drafts.prepare(root, row, read_config(root), directory=root)
    draft = drafts.check(task, {'result': json.dumps({'body': 'Tuesday works.', 'sources': ['gmail:one'], **answer})})
    drafts.promote(root, {**draft, 'private': private})
    return draft, approvals.send_direct(root, row['id']), client


def test_a_topic_the_owner_set_to_flow_by_itself_sends_for_someone_with_no_tier(notebook, monkeypatch):
    """自动 is his choice for that topic and that person. It used to do nothing unless the page also carried a
    partner or close tier, so the control said one thing and REM did another."""
    moment = _daytime(notebook, monkeypatch)
    choices(notebook)

    draft, held, client = through(notebook, monkeypatch, {'topic': 'Pilot usage'})

    assert draft['send'] == 'now' and held['results'][0]['status'] == 'held'
    assert [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow'] == []
    approvals.release(notebook, at=moment + timedelta(minutes=11))
    client.reply.assert_called_once()


def test_a_topic_he_only_discussed_before_never_makes_rem_send_by_itself(notebook, monkeypatch):
    known(notebook)

    draft, held, client = through(notebook, monkeypatch, {'topic': 'Pilot usage'})

    assert draft['send'] == 'owner' and held is None
    assert [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow'] == []   # it waits as a draft, no card
    client.reply.assert_not_called()


def test_a_topic_he_discussed_before_lets_a_trusted_persons_reply_pass_as_today(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    known(notebook)

    draft, held, client = through(notebook, monkeypatch, {'topic': 'Pilot usage', 'send': 'now'}, tier='partner')

    assert draft['send'] == 'now' and held['results'][0]['status'] == 'held'
    approvals.release(notebook, at=moment + timedelta(minutes=11))
    client.reply.assert_called_once()


@pytest.mark.parametrize('answer', [
    {'topic': 'Pilot usage', 'body': 'Tuesday works. 【需要你：which room — by Monday】'},
    {'topic': 'Pilot usage', 'needs_owner': ['which room']},
    {'topic': 'Pilot usage', 'verdict': 'no_reply'},
    {'topic': 'pricing'}, {}])
def test_his_auto_topic_still_meets_every_other_bar(notebook, monkeypatch, answer):
    choices(notebook)

    draft, held, client = through(notebook, monkeypatch, answer)

    assert draft['send'] == 'owner'
    client.reply.assert_not_called()


def test_his_auto_topic_does_not_send_what_is_private(notebook, monkeypatch):
    choices(notebook)

    draft, held, client = through(notebook, monkeypatch, {'topic': 'Pilot usage'}, private=True)

    assert draft['send'] == 'now' and held is None
    client.reply.assert_not_called()


def test_his_auto_topic_is_for_their_own_address_only(notebook, monkeypatch):
    choices(notebook)

    draft, held, client = through(notebook, monkeypatch, {'topic': 'Pilot usage'}, to='someone@elsewhere.test')

    assert draft['send'] == 'owner' and 'topic' not in draft and held is None
    client.reply.assert_not_called()


def test_the_writer_cannot_raise_send_for_someone_with_no_tier_and_no_topic_he_set_to_auto(notebook, monkeypatch):
    import json
    known(notebook)
    row, _ = prepared(notebook, monkeypatch)
    task = drafts.prepare(notebook, row, read_config(notebook), directory=notebook)
    assert task['verdict']['send'] == 'owner'   # her page has no Direct send line

    with pytest.raises(RemError, match='cannot raise send'):
        drafts.check(task, {'result': json.dumps({'body': 'Tuesday works.', 'sources': ['gmail:one'], 'send': 'now', 'topic': 'Pilot usage'})})


def test_a_reply_about_a_topic_that_flows_by_itself_leaves_without_a_card(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)
    row, client = prepared(notebook, monkeypatch, topic='Pilot usage')
    choices(notebook)

    held = approvals.send_direct(notebook, row['id'])['results'][0]

    assert held['status'] == 'held' and [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow'] == []
    decision = record.rows(notebook)[-1]
    assert (decision['outcome'], decision['what'][0]['tags']) == ('allow', [FERN, 'pilot usage'])
    approvals.release(notebook, at=moment + timedelta(minutes=11))
    client.reply.assert_called_once()


def test_a_reply_about_an_ask_first_topic_is_the_card_and_says_which_topic(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, topic='pricing')
    choices(notebook)

    assert approvals.send_direct(notebook, row['id']) is None

    card, = [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow']
    assert card['why'] == {'code': 'ask-first', 'topic': 'pricing', 'node': FERN, 'name': 'Fern Vale'}
    assert record.rows(notebook)[-1]['why'] == {'code': 'ask-first', 'topic': 'pricing', 'node': FERN}


def test_a_reply_that_names_no_topic_is_the_card_and_says_nothing_he_opened_covers_it(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    choices(notebook)

    assert approvals.send_direct(notebook, row['id']) is None

    card, = [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow']
    assert card['why'] == {'code': 'not-opened', 'topic': 'Re: Pilot review', 'node': FERN, 'name': 'Fern Vale'}


def test_a_reply_about_what_he_said_never_to_mention_is_withheld(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch, topic='fundraising')
    choices(notebook)

    assert approvals.send_direct(notebook, row['id']) is None

    denied = record.rows(notebook)[-1]
    assert (denied['outcome'], denied['why']) == ('deny', {'code': 'never', 'term': 'fundraising', 'node': FERN})
    assert [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow'] == []
    client.reply.assert_not_called()


def test_an_ask_that_is_someone_elses_says_whose_it_is_by_name(host, monkeypatch):
    Notebook(host.root).write('people/quinn.md', '# Quinn Alder\n\n## Facts\n- Email: quinn@example.test\n')
    moment, row, client, card = asked_reply(
        host.root, monkeypatch, 'flow:\n  ask:\n    - {topic: our pilot, tags: [people/fern], by: people/quinn}\n')

    assert card['why'] == {'code': 'ask-first', 'topic': 'our pilot', 'node': FERN, 'name': 'Fern Vale'}
    assert (card['approver'], card['approver_name']) == ('people/quinn', 'Quinn Alder')


# 9. a project the owner said is public: one choice for the project, not one per person

ONION = 'projects/onion'
PUBLIC = 'Project: Onion (public)'


def about_onion(root, monkeypatch, answer, *, mode='auto', confirmed=True, private=False, to=None, never=None):
    """The thread is also an open item on an open-source project's page. The writer's answer goes through the
    real check and REM's own send. Returns (task, checked draft, send result, client)."""
    import json
    Notebook(root).write(ONION + '.md', '# Onion\n\n## Facts\n- Repository: github.com/example/onion\n\n## Open threads\n'
                         '- You owe Fern a pilot review of Onion. [1]\n\n## Sources\n- [1] gmail:one\n\nInvestigation: 2026-11-01\n')
    row, client = prepared(root, monkeypatch, send='owner')
    if confirmed:
        nodes.set_public(root, ONION, mode)
    else:
        nodes.suggest_public(root, ONION, {'repo': 'example/onion'})
    if never:
        nodes.set_never(root, FERN, never)
    nodes.compile(root)
    row = {**row, **({'to': to} if to else {})}
    task = drafts.prepare(root, row, read_config(root), directory=root)
    draft = drafts.check(task, {'result': json.dumps({'body': 'Tuesday works.', 'sources': ['gmail:one'], **answer})})
    drafts.promote(root, {**draft, 'private': private})
    return task, draft, approvals.send_direct(root, row['id']), client


def test_a_reply_about_a_public_project_goes_to_someone_with_a_page_and_no_tier(notebook, monkeypatch):
    moment = _daytime(notebook, monkeypatch)

    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC})

    assert read_json(notebook / 'reply-material.json', {})['policy']['public'] == [PUBLIC]
    assert draft['send'] == 'now' and held['results'][0]['status'] == 'held'
    assert [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow'] == []
    decision = record.rows(notebook)[-1]
    assert (decision['outcome'], decision['what'][0]['level'], ONION in decision['what'][0]['tags']) == ('allow', 'public', True)
    approvals.release(notebook, at=moment + timedelta(minutes=11))
    client.reply.assert_called_once()


def test_a_public_project_set_to_ask_first_is_the_card(notebook, monkeypatch):
    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC}, mode='ask')

    card, = [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow']
    assert held is None and card['why']['code'] == 'ask-first' and card['why']['topic'] == PUBLIC
    client.reply.assert_not_called()


def test_a_public_project_never_overrides_what_he_said_never_to_mention_to_them(notebook, monkeypatch):
    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC}, never='pilot')

    assert held is None and record.rows(notebook)[-1]['outcome'] == 'deny'
    client.reply.assert_not_called()


def test_a_public_project_does_not_send_what_is_private(notebook, monkeypatch):
    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC}, private=True)

    assert held is None
    client.reply.assert_not_called()


def test_a_public_project_reply_to_an_address_nobody_knows_asks_the_first_time(notebook, monkeypatch):
    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC}, to='stranger@elsewhere.test')

    card, = [item for item in approvals.outcomes(notebook) if item['kind'] == 'flow']
    # It asks either way: the address is nobody's page, and the thread it answers is Fern's, not this stranger's.
    assert held is None and card['why']['code'] in ('unknown-recipient', 'about')
    client.reply.assert_not_called()


def test_a_project_the_night_only_suggested_is_public_changes_nothing(notebook, monkeypatch):
    task, draft, held, client = about_onion(notebook, monkeypatch, {'topic': PUBLIC}, confirmed=False)

    assert 'policy' not in read_json(notebook / 'reply-material.json', {})
    assert 'topic' not in draft and draft['send'] == 'owner' and held is None
    assert not (notebook / (FERN + nodes.SUFFIX)).exists()


def test_ask_expiry_does_not_load_today_or_drafts(host, monkeypatch):
    _, _, client, card = asked_reply(host.root, monkeypatch)

    def unexpected(*args, **kwargs):
        raise AssertionError('Expiry should only read policy and approval state')

    monkeypatch.setattr(approvals.today, 'queue', unexpected)
    monkeypatch.setattr(approvals.drafts, 'listing', unexpected)
    now = datetime.now(timezone.utc)
    assert approvals.expire_asks(host.root, now + timedelta(hours=1)) == []
    item, = approvals.expire_asks(host.root, now + timedelta(hours=25))
    assert (item['id'], item['status'], item['stopped']) == (card['id'], 'cancelled', 'ask-expired')
    assert record.rows(host.root)[-1]['outcome'] == 'deny'
    client.reply.assert_not_called()
