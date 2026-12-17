"""#3767: the owner approves or undoes a night draft from any device he paired; nobody else can.

Every person, mail and device here is invented. Mail is a Gmail draft, so approving it only holds it locally.
"""

import asyncio

import pytest

from connectonion.rem import reader, todo
from connectonion.rem.files import read_json, state_path

from test_rem_todo import _card, night, notebook  # noqa: F401 - shared fixtures


@pytest.fixture(autouse=True)
def _no_rebuild(monkeypatch):
    monkeypatch.setattr(reader, 'owner_changed', lambda root: False)


class Trust:
    def is_admin(self, address):
        return address == 'owner'


def _command(root, frame, *, address='owner'):
    from connectonion.network.host.ws_router.rem import handle_rem_draft
    sent = []

    async def send(message):
        sent.append(message)

    conn = {'authenticated': True, 'signed_commands': True, 'agent_address': address}
    asyncio.run(handle_rem_draft({'request_id': 'r-1', **frame}, send, conn,
                                 {'rem_root': root, 'trust_agent': Trust()}))
    return sent[0]


def _approve_frame(card, key='k-1'):
    draft = card['draft']
    return {'type': 'REM_DRAFT_APPROVE', 'card': card['id'], 'draft_id': draft['id'], 'version': draft['version'],
            'revision': draft['revision'], 'idempotency_key': key, 'device': 'iPhone'}


def test_the_owners_phone_approves_and_undoes_a_draft(night):
    card = _card(night, 'approval')
    reply = _command(night, _approve_frame(card))
    assert reply['type'] == 'REM_DRAFT_RESULT' and reply['ok'] is True and reply['result']['status'] == 'held'
    assert _command(night, _approve_frame(card))['result'] == reply['result']
    undo = _command(night, {'type': 'REM_DRAFT_UNDO', 'card': card['id'], 'idempotency_key': 'k-2', 'device': 'iPhone'})
    assert undo['ok'] is True and undo['result']['status'] == 'cancelled'


def test_a_peer_that_is_not_the_owner_cannot_approve(night):
    card = _card(night, 'approval')
    reply = _command(night, _approve_frame(card), address='bot-or-stranger')
    assert reply['ok'] is False and reply['error'] == 'Owner required'
    assert read_json(state_path(night, 'approvals.json'), {}) == {}


def test_a_stale_command_says_stale_and_sends_nothing(night):
    card = _card(night, 'approval')
    frame = {**_approve_frame(card), 'revision': 'old'}
    reply = _command(night, frame)
    assert reply['ok'] is False and reply['error'] == 'stale'
    assert read_json(state_path(night, 'approvals.json'), {}) == {}


def test_a_malformed_command_is_refused(night):
    card = _card(night, 'approval')
    frame = {**_approve_frame(card), 'idempotency_key': ''}
    assert _command(night, frame)['error'] == 'Invalid command'


def test_edit_is_not_approval(night):
    import json
    card = _card(night, 'approval')
    edit = dict(to=card['draft']['to'], cc='', bcc='', subject='Meeting', body='Tuesday', files=[])
    frame = {**_approve_frame(card), 'type':'REM_DRAFT_EDIT', 'edit':json.dumps(edit)}
    assert not _command(night, frame, address='peer')['ok']
    assert _command(night, frame)['ok']
    assert _card(night, 'approval')['draft']['body'] == 'Tuesday'
    assert not _command(night, frame)['ok']
    assert not _command(night, _approve_frame(card))['ok']
    assert not read_json(state_path(night, 'approvals.json'), {})
