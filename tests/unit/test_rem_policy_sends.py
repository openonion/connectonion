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


def prepared(root, monkeypatch, *, send='now', private=False):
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
    drafts.promote(root, {**row, 'body': 'Tuesday works.', 'sources': ['gmail:one'], 'send': send, 'private': private})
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
    what, = policy.subject('Re: Pilot review', ['people/fern.md\nPilot review'], private)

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


def test_a_policy_that_opened_nothing_leaves_the_reply_as_the_owners_card_with_the_reason(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)

    assert approvals.send_direct(notebook, row['id']) is None

    assert queued(notebook) == []
    card, = [item for item in approvals.outcomes(notebook) if item.get('draft_id') == row['id']]
    assert 'nothing opened to people/fern' in card['policy']
    assert approvals.send_direct(notebook, row['id']) is None  # a later night does not ask again
    assert len(record.rows(notebook)) == 1


def test_a_never_line_withholds_rems_send_and_says_why(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook, 'flow:\n  never: [pilot]\n')

    assert approvals.send_direct(notebook, row['id']) is None

    assert record.rows(notebook)[-1]['outcome'] == 'deny'
    assert read_json(drafts.path(notebook, row['id']), {})['policy'] == 'never to people/fern: pilot'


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


# 6. asks

def test_an_ask_with_no_card_of_its_own_is_listed_and_the_owner_answers_it(notebook):
    with_policy(notebook)
    asked = flow.should_flow(notebook, [{'title': 'Q4 budget', 'level': 'personal'}], [FERN], 'task', flow='hand')

    card, = policy.asks(notebook)
    assert (card['id'], card['title'], card['to']) == (asked.id, 'Q4 budget', [FERN])
    flow.answer(notebook, card['id'], True)
    assert policy.asks(notebook) == []


def test_a_held_back_reply_is_its_own_card_not_a_second_one(notebook, monkeypatch):
    row, client = prepared(notebook, monkeypatch)
    with_policy(notebook)
    approvals.send_direct(notebook, row['id'])

    assert policy.asks(notebook) == [] and len(flow.pending(notebook)) == 1


def test_the_hosts_minute_tick_expires_an_ask_nobody_answered(notebook):
    from connectonion.network.host.rem_http import approval_tick
    with_policy(notebook)
    asked = flow.should_flow(notebook, [{'title': 'Q4 budget', 'level': 'personal'}], [FERN], 'task', flow='hand')
    tick = approval_tick(notebook, None, None, None)

    asyncio.run(tick(datetime.now(timezone.utc) + timedelta(hours=1)))
    assert len(flow.pending(notebook)) == 1
    asyncio.run(tick(datetime.now(timezone.utc) + timedelta(hours=25)))

    expired = record.rows(notebook)[-1]
    assert (expired['ref'], expired['outcome'], expired['rule']) == (asked.id, 'deny', 'ask-expired')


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
