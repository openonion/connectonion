"""The morning's prepared outcomes and durable, owner-approved outbox."""

import hashlib
from datetime import datetime, timedelta

from requests import RequestException
from httpx import HTTPError
from googleapiclient.errors import HttpError

from . import drafts, threads, today, service
from .files import RemError, maintenance_lock, read_json, state_path, write_json


def _id(kind, key):
    return kind + ':' + hashlib.sha256(key.encode()).hexdigest()[:32]


def outcomes(root, *, rows=None, prepared=None):
    rows = today.queue(root) if rows is None else rows
    prepared = drafts.listing(root) if prepared is None else prepared
    result, covered = [], set()
    for draft in prepared:
        if draft.get('status') not in ('prepared', 'no_reply'):
            continue
        members = [row for row in rows if row.get('reply', {}).get('thread') == draft.get('thread')
                   and row.get('reply', {}).get('provider') == draft.get('provider')]
        keys = [key for row in members for key in row['keys']]
        if members and all(row['closed'] for row in members):
            continue
        kind = 'handled' if draft.get('status') == 'no_reply' else 'reply'
        if kind == 'handled' and not keys:
            continue
        covered.update(keys)
        result.append({**{key: draft.get(key, '') for key in ('to', 'subject', 'body', 'provider')},
                       'id': _id(kind, draft['id'] + draft['version']), 'kind': kind,
                       'draft_id': draft['id'], 'version': draft['version'], 'keys': keys, 'private': draft.get('private', False),
                       **({'policy': draft['policy']} if draft.get('policy') else {}),
                       **({'topic': draft['topic']} if draft.get('topic') else {}),
                       'title': members[0]['title'] if members else draft.get('to', ''),
                       'text': draft.get('gist') or draft.get('why') or '',
                       'blocked': kind == 'reply' and drafts.has_slots(draft.get('body', ''))})
    for row in rows:
        kind = {'replied': 'handled', 'task': 'task'}.get(row.get('reply', {}).get('state'))
        if not kind or row['closed'] or row['quiet'] or row['dir'] != 'mine' or covered.intersection(row['keys']):
            continue
        from .tasks import receipt_for
        if kind == 'task' and receipt_for(root, row['key']):
            continue
        from .night import _task as prepared_task
        task = prepared_task(root, {**row, 'record': row.get('record') or row['key'].split('\n')[0]}) if kind == 'task' else {}
        result.append({**task, 'id': _id(kind, row['key']), 'kind': kind, 'keys': row['keys'],
                       'title': row['title'], 'text': row.get('reply', {}).get('promise') or row['text'], 'blocked': False})
    # An ask the policy raised is the card for what it holds back: one card, not the reply and a question about it.
    from . import policy
    asked = [{**card, 'id': _id('flow', card['flow_id']), 'kind': 'flow', 'keys': [], 'blocked': False}
             for card in policy.asks(root)]
    result = [item for item in result if not any(policy.holds(card, item) for card in asked)] + asked
    queued = read_json(state_path(root, 'approvals.json'), {})
    return [item for item in result if queued.get(item['id'], {}).get('status') not in
            ('held', 'confirming', 'queued', 'dispatching', 'dispatched', 'done', 'sent', 'sending', 'scheduling', 'error')]


def pending(root):
    return [value for value in read_json(state_path(root, 'approvals.json'), {}).values()
            if value['status'] in ('held', 'confirming', 'queued', 'error', 'sending', 'scheduling', 'dispatching')]


def _save(root, queue, item):
    queue[item['id']] = item
    write_json(state_path(root, 'approvals.json'), queue)
    return item


def _reply(root, item, body, release_at):
    saved = drafts._current(root, item['draft_id'])
    if saved['version'] != item['version'] or saved.get('status') != 'prepared':
        raise RemError('This reply is no longer prepared; reload Today')
    text = saved['body'] if body is None else body
    if not text.strip() or drafts.has_slots(text, reviewed_citations=item.get('reviewed_citations') is True):
        raise RemError('Fill the marked part first / 先填好标出的部分')
    claim = {**item, 'body': text, 'status': 'scheduling', 'release_at': release_at}
    _save(root, read_json(state_path(root, 'approvals.json'), {}), claim)
    write_json(drafts.path(root, saved['id']), {**saved, 'body': text, 'status': 'held'})
    receipt = None
    if saved['provider'] == 'outlook' and saved.get('channel', 'mail') == 'mail':
        fields = drafts.envelope(root, saved)
        client = drafts.mail_client('outlook', attachments=True) if fields.get("attachments") else drafts.mail_client('outlook')
        receipt = client.reply(saved['in_reply_to'], text, **fields, send_at=release_at, return_receipt=True)
        if not isinstance(receipt, dict) or not receipt.get('id'):
            raise RemError('Outlook did not return a scheduled message id')
    return {**item, 'body': text, 'blocked': False, 'status': 'held', 'release_at': release_at, 'receipt': receipt}


def _handled(root, item, body, release_at):
    for key in item['keys']:
        threads._set_state(root, key, 'done', keys=item['keys'])
    return {**item, 'status': 'done'}


def _task(root, item, body, release_at):
    from .tasks import reserve
    receipt = reserve(root, item)
    return {**item, 'status': 'queued', 'receipt_id': receipt['id']}


def started(root, item, receipt):
    """A task REM started itself, recorded like an approval so Today names who started it.
    The night caller already holds the notebook lock."""
    queue = read_json(state_path(root, 'approvals.json'), {})
    key = _id('task', item['key'])
    if key in queue:
        return queue[key]
    return _save(root, queue, {'id': key, 'kind': 'task', 'keys': item['keys'], 'title': item['title'],
                               'text': item['text'], 'status': 'dispatched', 'by': 'rem',
                               'receipt_id': receipt['id'], 'dispatched_at': service.now().isoformat(),
                               'result': {'id': receipt['id'], 'receipt': receipt['receipt']}})


def withdrawn(root, key):
    return read_json(state_path(root, 'approvals.json'), {}).get(_id('task', key), {}).get('status') == 'cancelled'


def withdraw(root, receipt):
    """The owner undid a task: the night never starts it again; morning approval still can."""
    with maintenance_lock(root):
        queue = read_json(state_path(root, 'approvals.json'), {})
        key = _id('task', receipt['key'])
        record = queue.get(key) or {'id': key, 'kind': 'task', 'keys': receipt['keys'],
                                    'title': receipt['title'], 'text': receipt['text']}
        return _save(root, queue, {**record, 'status': 'cancelled', 'cancelled_at': service.now().isoformat()})


def _answerer(item):
    """Whose answer the owner is recording: his own, or the person whose call it was."""
    from ..network.trust import nodes
    return 'owner' if item['approver'] == nodes.OWNER else item['approver']


def _flow(root, item, body, release_at):
    """Yes to an ask. The answer is recorded, then whatever the ask held back goes through its own handler:
    a reply into the 10-minute hold, a task into the queue. From there it is an ordinary outbox item."""
    from ..network.trust import flow
    from . import policy
    from . import project_share
    flow.answer(root, item['flow_id'], True, decided_by=_answerer(item))
    project_share.answered(root, item['flow_id'])
    held = next((other for other in outcomes(root) if other['kind'] != 'flow' and policy.holds(item, other)), None)
    if held is None:
        return {**item, 'status': 'done', 'answer': 'allow'}
    return {**ACTIONS[held['kind']](root, held, body, release_at), 'flow_id': item['flow_id']}


# A new prepared outcome kind adds one handler here; the reader renders the common fields.
ACTIONS = {'reply': _reply, 'handled': _handled, 'task': _task, 'flow': _flow}


def decline(root, ids):
    """No to an ask: recorded as a deny by whoever's call it was; what it held back stays unsent."""
    from ..network.trust import flow
    with maintenance_lock(root):
        available = {item['id']: item for item in outcomes(root) if item['kind'] == 'flow'}
        queue, results = read_json(state_path(root, 'approvals.json'), {}), []
        for key in dict.fromkeys(ids):
            item = available.get(key)
            if item is None:
                results.append({'id': key, 'status': 'error', 'error': 'Only a waiting question can be declined; reload Today'})
                continue
            flow.answer(root, item['flow_id'], False, decided_by=_answerer(item))
            results.append(_save(root, queue, {**item, 'status': 'cancelled', 'stopped': 'declined',
                                               'cancelled_at': service.now().isoformat()}))
        return {'results': results}


def expire_asks(root, at=None):
    """Host tick: an ask nobody answered in 24 hours is a deny, and its card goes with the reason."""
    from ..network.trust import flow
    with maintenance_lock(root):
        # Policy asks are independent of Today and drafts. Keep the same queue visibility filter.
        cards = outcomes(root, rows=(), prepared=())
        waiting = {item['flow_id']: item for item in cards if item['kind'] == 'flow'}
        queue = read_json(state_path(root, 'approvals.json'), {})
        return [_save(root, queue, {**waiting[row['ref']], 'status': 'cancelled', 'stopped': 'ask-expired',
                                    'cancelled_at': service.now().isoformat()})
                for row in flow.expire(root, at) if row['ref'] in waiting]


def approve(root, ids, *, bodies=None, revisions=None):
    with maintenance_lock(root):
        return _approve(root, ids, bodies=bodies, revisions=revisions)


def send_direct(root, draft_id):
    """A reply the writer marked send=now, for someone the owner trusts REM with,
    goes out through the same 10-minute hold and Undo, recorded as REM's decision."""
    saved = read_json(drafts.path(root, draft_id), {})
    if saved.get('send') != 'now' or saved.get('status') != 'prepared' or drafts.has_slots(saved.get('body', '')):
        return None
    item = next((item for item in outcomes(root) if item.get('draft_id') == draft_id and item['kind'] == 'reply'), None)
    # A reply that carries a fact labelled private is the owner's to send, whoever it goes to (#3121, #2838).
    if not item or item.get('private'):
        return None
    from . import policy
    decided = policy.gate_reply(root, item)
    if decided is not None and not decided.allowed:
        policy.hold_back(root, draft_id, decided.rule)  # an ask is now its Today card; a deny leaves it his to send
        return None
    return _approve(root, [item['id']], by='rem', release_at=_waking_hours(root, service.now() + timedelta(minutes=10)))


WAKING = 7  # no reply REM sends itself leaves before 07:00 in the notebook's zone (#3121)


def _waking_hours(root, moment):
    """The hold's end, moved to 07:00 when it falls in the small hours, so the owner wakes to it with Undo."""
    from .config import read_config
    local = moment.astimezone(service.notebook_zone(read_config(root)))
    return local.replace(hour=WAKING, minute=0, second=0, microsecond=0).astimezone(moment.tzinfo) if local.hour < WAKING else moment


def _approve(root, ids, *, bodies=None, by='owner', release_at=None, revisions=None):
    release_at = (release_at or service.now() + timedelta(minutes=10)).isoformat()
    available = {item['id']: item for item in outcomes(root)}
    queue = read_json(state_path(root, 'approvals.json'), {})
    results = []
    for key in dict.fromkeys(ids):
        previous = queue.get(key)
        if previous and previous['status'] != 'cancelled':
            results.append(previous)
            continue
        item = available.get(key)
        # Invalid selections and provider rejections are expected per-item failures.
        try:
            if item is None:
                raise RemError('This outcome is no longer current; reload Today')
            if item["kind"] == "reply":
                saved = read_json(drafts.path(root, item["draft_id"]), {})
                revision = (revisions or {}).get(key)
                if (revision or saved.get("reviewed")) and revision != drafts.mail_revision(saved):
                    raise RemError("The draft changed. Reload before sending.")
                if by == 'owner' and revision and (bodies or {}).get(key) is None and saved.get('channel', 'mail') == 'mail':
                    item = {**item, 'reviewed_citations': True}
            value = ACTIONS[item['kind']](root, item, (bodies or {}).get(key), release_at)
            results.append(_save(root, queue, {**value, 'by': by}))
        except (RemError, ValueError, RequestException, HTTPError, HttpError) as error:
            claim = read_json(state_path(root, 'approvals.json'), {}).get(key)
            failure = {'id': key, 'status': 'error', 'error': str(error)}
            results.append(_save(root, queue, {**claim, **failure}) if claim else failure)
    return {'release_at': release_at, 'results': results}


def undo(root, ids):
    with maintenance_lock(root):
        return _undo(root, ids)


def _undo(root, ids):
    queue = read_json(state_path(root, 'approvals.json'), {})
    results = []
    for key in dict.fromkeys(ids):
        item = queue.get(key)
        try:
            if not item or item['status'] != 'held' or service.now() >= datetime.fromisoformat(item['release_at']):
                raise RemError('This send is no longer held')
            if item.get('receipt'):
                drafts.mail_client('outlook').cancel_scheduled(item['receipt']['id'])
            saved = read_json(drafts.path(root, item['draft_id']), {})
            if saved.get('version') == item['version'] and saved.get('status') == 'held':
                write_json(drafts.path(root, item['draft_id']), {**saved, 'status': 'prepared'})
            results.append(_save(root, queue, {**item, 'status': 'cancelled'}))
        except (RemError, ValueError, RequestException, HTTPError, HttpError) as error:
            results.append({'id': key, 'status': 'error', 'error': str(error)})
    return {'results': results}


def release(root, *, at=None, dispatch=None):
    """Host tick; claim before external IO. Ambiguous failures never auto-resend."""
    at = at or service.now()
    with maintenance_lock(root):
        _stop_what_changed(root)
        from .todo import _ensure_locked
        _ensure_locked(root)  # a night draft becomes its To Do card within a tick (#3765)
        queue = read_json(state_path(root, 'approvals.json'), {})
        ready = [item for item in queue.values() if
                 (item['status'] == 'held' and at >= datetime.fromisoformat(item['release_at']))
                 or (item['status'] == 'confirming' and at >= datetime.fromisoformat(item['check_at']))
                 or (item['status'] == 'queued' and dispatch is not None)]
    # Release due replies before starting potentially long task turns.
    ready.sort(key=lambda item: item['kind'] == 'task')
    return [value for item in ready if (value := _release_one(root, item['id'], at, dispatch))]


def _stop_what_changed(root):
    """REM decided ten minutes ago; the owner may have said never since, on the page or in the policy.
    Read both again on every tick while a reply REM queued is held, and cancel it as Undo would."""
    from ..network.trust import record
    from . import policy
    queue = read_json(state_path(root, 'approvals.json'), {})
    for item in [item for item in queue.values() if item['status'] == 'held' and item.get('by') == 'rem' and item['kind'] == 'reply']:
        reason = policy.stopped(root, item)
        if not reason:
            continue
        if item.get('receipt'):
            drafts.mail_client('outlook').cancel_scheduled(item['receipt']['id'])
        saved = read_json(drafts.path(root, item['draft_id']), {})
        if saved.get('version') == item['version'] and saved.get('status') == 'held':
            write_json(drafts.path(root, item['draft_id']), {**saved, 'status': 'prepared', 'send': 'owner', 'policy': reason})
        _save(root, queue, {**item, 'status': 'cancelled', 'stopped': reason, 'cancelled_at': service.now().isoformat()})
        record.append(root, flow='tell', ref='decision:drafts:' + item['draft_id'], via=item.get('provider', ''),
                      what=[{'title': item.get('subject') or item['title']}], to=policy.recipients(root, item.get('to', '')),
                      **{'class': 'denied'}, outcome='deny', decided_by='rule', rule=reason)


def _waits(root, key):
    """An approved task passes the same gate as REM's own: one at a time, the nightly cap, the floor."""
    from . import tasks
    from .config import read_config
    item = read_json(state_path(root, 'approvals.json'), {})[key]
    if item['kind'] != 'task' or item['status'] != 'queued':
        return None
    return tasks.gate(root, read_config(root), item['key'])


def _release_one(root, key, at, dispatch):
    if dispatch is not None and _waits(root, key):
        return None
    with maintenance_lock(root):
        queue = read_json(state_path(root, 'approvals.json'), {})
        item = queue[key]
        task = item['status'] == 'queued' and dispatch is not None
        held = item['status'] == 'held' and at >= datetime.fromisoformat(item['release_at'])
        checking = item['status'] == 'confirming' and at >= datetime.fromisoformat(item['check_at'])
        if not task and not held and not checking:
            return None
        if item.get('receipt') and not task:
            # Persist a read-only retry before contacting Graph. A restart cannot submit the reply twice.
            item = _save(root, queue, {**item, 'status': 'confirming',
                                       'check_at': (at + timedelta(minutes=1)).isoformat()})
        else:
            _save(root, queue, {**item, 'status': 'dispatching' if task else 'sending'})
    # In particular, an agent turn must never own the notebook maintenance lock.
    try:
        if task:
            receipt = dispatch(item)
        elif item.get('receipt'):
            receipt = drafts.mail_client('outlook').scheduled_send_result(item['receipt']['id'])
            if not receipt:
                if at < datetime.fromisoformat(item['release_at']) + timedelta(days=1):
                    return item
                raise RemError("Outlook send unconfirmed. Check Sent Items before sending again.")
        else:
            with maintenance_lock(root):
                receipt = _deliver(root, item)
        value = {**item, 'status': 'dispatched' if task else 'sent', 'result': receipt,
                 **({'dispatched_at': service.now().isoformat()} if task else {})}
    except (RemError, ValueError, RequestException, HTTPError, HttpError) as error:
        # Graph may return 404 until the sent copy exists.
        if (item['status'] == 'confirming' and getattr(error, 'status', None) == 404
                and at < datetime.fromisoformat(item['release_at']) + timedelta(days=1)):
            return item
        value = {**item, 'status': 'error', 'error': str(error)}
    with maintenance_lock(root):
        if item['status'] == 'confirming':
            current = read_json(state_path(root, 'approvals.json'), {})[key]
            if current != item:
                return current
            if value['status'] == 'sent':
                _record_outlook_send(root, item, receipt)
        if value['status'] in ('sent', 'dispatched'):
            from . import policy
            policy.released(root, value)
        return _save(root, read_json(state_path(root, 'approvals.json'), {}), value)


def _deliver(root, item):
    saved = drafts._current(root, item['draft_id'])
    if saved.get('version') != item['version'] or saved.get('status') != 'held':
        raise RemError('This held reply changed; delivery stopped. Check the latest draft.')
    return drafts._send_locked(root, item['draft_id'], item['body'], held=True,
                               reviewed_citations=item.get('by') == 'owner' and item.get('reviewed_citations') is True)


def _record_outlook_send(root, item, receipt):
    from .task_questions import sent_draft
    saved = read_json(drafts.path(root, item['draft_id']), {})
    if saved.get('version') == item['version'] and saved.get('status') == 'held':
        write_json(drafts.path(root, item['draft_id']), {**saved, 'status': 'sent', 'sent_at': receipt['sent_at'],
                                                        'sent_receipt': receipt})
        sent_draft(root, saved)
