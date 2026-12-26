"""To Do and History: what waits on the owner, and what he answered (#3765, Decision 006).

A To Do card is a Task with an open `ask` and nothing else: a night draft that goes out in his name, a Bot's
choice, a Bot asking for his input. Progress (a Bot at work, a thread REM handled) is not a card. His answer is a
history line on the same Task, so History is read from Task histories and never stored twice.

Approval is the owner's act, not a device's: any device he paired may approve or undo, and the device's label is
kept on the answer line. A command carries an idempotency key; the same key returns the first result and sends
nothing twice.
"""

import json
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import task_questions, task_records
from .files import WRITE_WAIT_SECONDS, RemError, maintenance_lock, read_json, state_path, write_json

CORRESPONDENCE = 'bots/correspondence'
DRAFT_SOURCE = 'draft:'
KEYS_FILE = 'todo-commands.json'
KEYS_KEPT = 500
REASONS = {
    'approval': 'It goes out in your name, so it waits for your yes.',
    'decision': 'The Bot needs your choice to go on.',
    'collaboration': 'The Bot needs your input to go on.',
}


# ----------------------------------------------------------------- reading

def _fields(event):
    return dict(event['keys'])


def _asks(task):
    return {_fields(event).get('q'): event for event in task['history'] if event['verb'] == 'ask'}


def _kind(fields):
    if fields.get('draft_id') or fields.get('request'):
        return 'approval'
    return 'decision' if json.loads(fields.get('options') or '[]') else 'collaboration'


def _reason(fields, kind):
    return fields.get('reason') or REASONS[kind]


def _draft(root, fields):
    from . import drafts
    saved = read_json(drafts.path(root, fields['draft_id']), {})
    # What he says yes to travels with the card, so any device shows the words that will go out.
    result = {'id': fields['draft_id'], 'version': fields['version'], 'revision': drafts.mail_revision(saved),
                   'type': 'email', 'action': 'reply',
              **{key: saved.get(key) or '' for key in ('provider', 'thread', 'in_reply_to', 'from',
                                                       'to', 'cc', 'bcc', 'subject', 'body')},
              'attachments': [{k: f[k] for k in ('name', 'size', 'type') if k in f}
                              for f in saved.get('files') or []]}
    for key in ('private',):
        if saved.get(key):
            result[key] = saved[key]
    from .mail_decisions import decisions
    from .service import notebook_today
    if plan := decisions(saved, notebook_today(root)):
        result['decision'] = plan
    if saved.get('files'):
        result['files'] = [{k: f.get(k) for k in ('name', 'size')} for f in saved['files']]
    return saved, result


def _choices(card, runtime):
    """Build owner actions at read time. Stored asks and Bot reply strings never change."""
    from . import drafts

    groups = []
    def add(key, prompt, options, prefix=None):
        groups.append(dict(id=key, prompt=prompt, mode="single", min=1, max=1,
                           options=[dict(id=f"{prefix or key}-{i}", label=label, action=action)
                                    for i, (label, action) in enumerate(options)]))

    mail = card.get("draft")
    close = [("Complete", "complete"), ("Ignore", "ignore")]
    if runtime:
        # Approval is restricted to the original session. Never reinterpret it as a Bot reply.
        return
    if mail and mail.get("decision"):
        for index, group in enumerate(mail["decision"]["groups"]):
            # Older readers treat every field-* group member as a reply.
            add(f"decision-{index}", group["prompt"], [(label, "reply") for label in group["options"]] + close,
                prefix=f"field-{index}")
    else:
        options = [(label, "reply") for label in card["options"]]
        if mail:
            options = []
            body = (mail.get("body") or "").strip()
            if mail.get("from") and mail.get("to") and body and not drafts.has_slots(body):
                options.append(("Confirm send", "review_draft"))
            options.append(("Request changes", "request_changes"))
        if len(options) > 4:
            add("reply", card["question"], options)
            options = []
        add("task", card["question"], options + close)
    if mail:
        running = bool(card.get("running_revision"))
        recover = bool(card.get("failed_revision") and card.get("revision_answers"))
        for group in groups:
            group["active"] = not (running or recover)
        if recover and not running:
            # Keep the original questions for changing an answer. A retry is
            # a revision request, never a reply index or approval to send.
            add("recovery", "What next?", [("Retry revision", "retry_revision")] + close)
            groups[-1].update(active=True, attempt=card["failed_revision"])
    card["choices"] = groups
    # Legacy clients need the original literal Bot answers. Only fill empty projections.
    if not card["options"]:
        card["options"] = [option["label"] for option in groups[0]["options"]]


def _card(root, task, *, previews=None):
    card = task_questions._card(task)
    if not card:
        return None
    event = _asks(task)[card['q']]
    fields = _fields(event)
    kind = _kind(fields)
    result = {'id': f"{task['id']}#{card['q']}", 'kind': kind, 'title': card['title'], 'question': card['question'],
              'options': card['options'], 'reason': _reason(fields, kind), 'bot': card['bot'], 'task': task['id'],
              'revision': card['revision'], 'asked_at': event['at'], 'about': task['about'],
              'message': fields.get('message') or f"{task['id']}#{card['q']}"}
    if fields.get('draft_id'):
        saved, result['draft'] = _draft(root, fields)
        if saved.get('channel', 'mail') != 'mail':
            return None
        from .mail_decisions import bot_binding
        if binding := bot_binding(root, card['bot']):
            result['bot_binding'] = binding
        from .mail_decisions import revision_status, rewrite_plan
        revision = result["draft"]["revision"]
        progress = revision_status(root, revision)
        if progress.get("status") in ("failed", "running"):
            result[progress["status"] + "_revision"] = progress["attempt"]
            if progress["status"] == "running":
                result["revision_tracking"] = True
            elif progress.get("connection_failed") is True:
                result["revision_connection_failed"] = True
        plan = result["draft"].get("decision") or rewrite_plan()
        answers = progress.get("answers")
        if (progress.get("status") in ("failed", "running") and progress.get("card") == result["id"]
                and progress.get("revision") == revision and binding and progress.get("bot_binding") == binding
                and progress.get("decision") == plan["revision"]
                and isinstance(answers, list) and len(answers) == len(plan["groups"])
                and all(type(answer) is int and 0 <= answer < len(group["options"])
                        for answer, group in zip(answers, plan["groups"]))):
            result["revision_answers"] = answers
        returned = saved.get("revision_result") or {}
        if returned.get("result") == revision:
            result["revised_by"] = returned["attempt"]
        result['overview_title'] = saved.get('overview_title')
        if saved.get('status') != 'prepared' or saved.get('version') != fields['version']:
            return None   # held for sending, or gone: approved on another page, or the night will ask again
        if previews is not None:
            previews.append((result['draft'], saved))
    _choices(result, fields.get("request"))
    return result


def _short_title(value):
    """Only a short, single action may replace a subject on the overview."""
    if not isinstance(value, str) or '@' in value or '://' in value or '【' in value:
        return ''
    text = ' '.join(value.split())
    return text if len(text) <= 42 and sum(2 if ord(c) > 255 else 1 for c in text) <= 44 else ''


def save_overview_titles(root, titles):
    """Backfill legacy drafts by exact mail revision without editing mail or task history."""
    with maintenance_lock(root):
        path = state_path(root, 'todo-titles.json')
        active = {c['draft']['revision'] for c in todo(root) if c.get('draft')}
        if not set(titles) <= active or not all(_short_title(v) for v in titles.values()):
            raise RemError('Check the title length and refresh the drafts.')
        labels = read_json(path, {}) | titles
        write_json(path, {r: _short_title(labels[r]) for r in active if r in labels})


def _overview(card, labels, zh):
    draft = card.get('draft')
    if not draft:
        return _short_title(card['title']) or card['title']
    generic = '确认回信草稿' if zh else 'Review reply'
    if draft.get('private'):
        return generic
    title = _short_title(labels.get(draft['revision'])) or _short_title(card.get('overview_title'))
    if title:
        return title
    # Old drafts may have no title. Never expose a whole address or a relay token.
    name = str(draft.get('to', '')).split('@')[0].split('.')[0]
    if name.isalpha() and len(name) <= 14 and name.lower() not in ('express', 'info', 'support', 'noreply'):
        name = name.capitalize()
        return f'确认给 {name} 的回信' if zh else f'Reply to {name}'
    return generic


def _reply_time(draft, zh):
    original = draft.get("original")
    try:
        stamp = datetime.fromisoformat(original["time"]).astimezone()
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return "", ""
    day = f"{stamp.month}月{stamp.day}日" if zh else stamp.strftime("%m/%d")
    return day, f"{day} {stamp:%H:%M}"


def _distinct_reply(title, stamp, number, used, zh):
    if stamp:
        action = title
        if zh and title.startswith("确认给 ") and title.endswith(" 的回信"):
            action = "回复 " + title.removeprefix("确认给 ").removesuffix(" 的回信")
        if zh and title == "确认回信草稿":
            action = "确认回信"
        prefix = f"{stamp}来信" if zh else f"Received {stamp}"
        label = _short_title(f"{prefix} · {action}")
        if label and label.casefold() not in used:
            return label
    while True:
        label = f"{number} · {title}"
        if not _short_title(label):
            title = title[:-1].rstrip()
        elif label.casefold() in used:
            number += 1
        else:
            return label


def _label_overview(cards, labels, zh):
    groups = {}
    for card in cards:
        title = card["overview_title"] = _overview(card, labels, zh)
        draft = card.get("draft")
        if draft and not draft.get("private"):
            groups.setdefault(title.casefold(), []).append(card)

    used = {card["overview_title"].casefold() for card in cards}
    for group in groups.values():
        if len(group) < 2:
            continue
        times = [_reply_time(card["draft"], zh) for card in group]
        days = Counter(day for day, _ in times)
        minutes = Counter(minute for _, minute in times)
        for number, (card, (day, minute)) in enumerate(zip(group, times), 1):
            stamp = day if days[day] == 1 else minute if minutes[minute] == 1 else ""
            label = _distinct_reply(card["overview_title"], stamp, number, used, zh)
            card["overview_title"] = label
            used.add(label.casefold())


def todo(root, *, classify_mail=False):
    """Every open question, oldest first."""
    from .writer_mail import attach_writer_mail
    pairs = []
    cards = [card for task in task_records.listing(root) if (card := _card(root, task, previews=pairs))]
    # Do not walk the notebook for every phone request. Unclassified originals stay covered.
    if pairs:
        if classify_mail:
            # An old projection in a draft cannot authorize a new offline copy.
            for _, saved in pairs:
                saved.pop("writer_mail", None)
        prepared = [saved for _, saved in pairs if saved.get('status') == 'prepared'
                    and all(saved.get(k) for k in ('thread', 'version', 'provider', 'to'))]
        attach_writer_mail(root, prepared, records=None if classify_mail else [], preview_only=not classify_mail)
        for envelope, saved in pairs:
            original = (saved.get('writer_mail') or {}).get('original')
            if original and saved.get('version') == envelope['version']:
                envelope['original'] = {k: original[k] for k in ('sender','time','subject','excerpt','truncated','level')
                                        if k in original}
    from .languages import owner_language
    labels = read_json(state_path(root, 'todo-titles.json'), {})
    zh = (owner_language(root) or '').startswith('zh')
    cards.sort(key=lambda card: card['asked_at'])
    _label_overview(cards, labels, zh)
    return cards


def reply_previews(root):
    """Allow only owner labels whose source was classified by the full citation pass."""
    from .reader_model import _level
    items = []
    for card in todo(root, classify_mail=True):
        mail = card.get("draft")
        if not mail or mail.get("private") or mail.get("original", {}).get("level") != "personal":
            continue
        title = _short_title(card["overview_title"])
        if title and not _level(title) and title not in ("Review reply", "确认回信草稿"):
            items.append(dict(id=card["id"], revision=card["revision"], mail=mail["revision"], title=title))
    return items


def _bot(event):
    sender = _fields(event).get('from') or ''
    return 'bots/' + sender[4:] if sender.startswith('bot-') else event['who'].removesuffix('.md')


def bot_events(root, bot: str) -> list[dict]:
    """Project task events into the conversation without injecting messages into model context."""
    from . import approvals
    queue = read_json(state_path(root, 'approvals.json'), {})
    events = []
    for task in task_records.listing(root):
        asks = _asks(task)
        cancelled = {_fields(e).get('q') for e in task['history']
                     if e['verb'] == 'answer' and _fields(e).get('value') == 'undone'}
        for e in task['history']:
            fields = _fields(e)
            q = fields.get('q')
            if not q or q not in asks or _bot(asks[q]) != bot:
                continue
            card = f"{task['id']}#{q}"
            row = dict(card=card, task=task['id'], title=task['title'], at=e['at'], message=card)
            if e['verb'] == 'ask':
                row.update(event='ask', text=fields.get('text', ''), draft=bool(fields.get('draft_id')))
            elif e['verb'] == 'answer' and e['who'] == 'owner':
                answer = fields.get('value', '')
                kind = answer if fields.get('draft') and answer in ('approved', 'undone') else 'answer'
                row.update(event=kind, text=answer, message=card + '/' + kind)
                if kind == 'approved':
                    key = approvals._id('reply', fields['draft'] + fields['version'])
                    item = queue.get(key, {})
                    row.update(delivery='cancelled' if q in cancelled else item.get('status', 'unknown'),
                               release_at=item.get('release_at'))
            else:
                continue
            events.append(row)
    # Undo and the reopened question can share a timestamp.
    return sorted(events, key=lambda x: (x['at'], x['event'] != 'undone'))[-200:]


def history(root, before=None, limit=50):
    """What the owner answered, newest first; `before` pages by answered_at."""
    items = []
    for task in task_records.listing(root):
        asks = {}
        for event in task['history']:
            fields = _fields(event)
            if event['verb'] == 'ask':
                asks[fields.get('q')] = fields
            elif event['verb'] == 'answer' and event['who'] == 'owner' and fields.get('q') in asks:
                kind = _kind(asks[fields['q']])
                ask = _asks(task)[fields['q']]
                items.append({'bot': _bot(ask), 'about': task['about'], 'card': f"{task['id']}#{fields['q']}", 'kind': kind, 'title': task['title'],
                              'answer': fields.get('value', ''), 'answered_by': 'owner',
                              'device': fields.get('device'), 'answered_at': event['at'], 'task': task['id'],
                              'message': fields.get('message') or f"{task['id']}#{fields['q']}"})
    items = [item for item in items if not before or item['answered_at'] < before]
    items.sort(key=lambda item: item['answered_at'], reverse=True)
    return items[:limit]


def tasks_about(root, page):
    """The Tasks a page is about, for that page's payload."""
    found = []
    for task in task_records.listing(root):
        if page not in task['about']:
            continue
        card = _card(root, task)
        found.append({'id': task['id'], 'title': task['title'], 'status': task_records.display(task),
                      'asking': card['id'] if card else None, 'reason': card['reason'] if card else None})
    return found


# ----------------------------------------------------------------- night drafts become cards

def _after(task):
    """A moment after the Task's last line, so a new line always sorts after it."""
    latest = datetime.fromisoformat(task['history'][-1]['at'].replace('Z', '+00:00'))
    at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
    return at.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _draft_ask(saved, q, at, who=CORRESPONDENCE):
    return task_records._history_line(at, who, 'ask', {
        'draft_id': saved['id'], 'version': saved['version'], 'q': q,
        'text': saved.get('gist') or 'Send this reply?', 'reason': saved.get('why') or REASONS['approval'],
        'options': '[]'})


def _about(root, saved):
    from . import flows
    from .policy import EMAIL
    pages = flows._pages_by_address(root, None)
    return list(dict.fromkeys(page for address in EMAIL.findall(saved.get('to') or '')
                              if (page := pages.get(address.casefold()))))


def _sync_draft(root, saved, task):
    if task is None:
        at = task_records._at()
        title = saved.get('subject') or 'Reply to ' + saved.get('to', '')
        task = {'id': task_records._new_id(), 'context': [], 'history': [
            task_records._history_line(at, CORRESPONDENCE, 'create', {
                'title': title, 'about': _about(root, saved), 'source': [DRAFT_SOURCE + saved['id']]}),
            _draft_ask(saved, 'q1', at)]}
        task_records._save(root, task)
        return
    asking = task['asking']
    open_ask = asking and _fields(_asks(task)[asking['q']])
    if open_ask and open_ask.get('version') == saved['version']:
        return
    at = _after(task)
    if open_ask:   # the night wrote a newer version: the old question no longer stands
        task['history'].append(task_records._history_line(at, 'host', 'answer', {'q': asking['q'], 'value': 'superseded'}))
    if task['status'] in task_records.CLOSED:
        task['history'].append(task_records._history_line(at, 'host', 'reopen', {'draft': saved['id']}))
    task['history'].append(_draft_ask(saved, task_records._next_q(task['history']), at))
    task_records._save(root, task)


def _ensure_locked(root):
    """The notebook lock is held. One Task per prepared mail draft, asking once per version."""
    from . import drafts
    tasks = {source: task for task in task_records.listing(root)
             for source in task['source'] if source.startswith(DRAFT_SOURCE)}
    for saved in drafts.listing(root):
        if saved.get('channel', 'mail') != 'mail' or saved.get('status') != 'prepared' or saved.get('channel_defect'):
            continue
        # A held draft is skipped above; one he approved that is prepared again was stopped, so it asks again.
        _sync_draft(root, saved, tasks.get(DRAFT_SOURCE + saved['id']))


def _approved(task, saved):
    """His last word on this version was yes and he has not undone it."""
    for event in reversed(task['history']):
        fields = _fields(event)
        if event['verb'] == 'answer' and event['who'] == 'owner':
            return fields.get('value') == 'approved' and fields.get('version') == saved['version']
    return False


def ensure_draft_asks(root):
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        _ensure_locked(root)


# ----------------------------------------------------------------- the owner's commands

def _remember(root, key, run):
    """Run once per command, card and idempotency key; the first result is kept and returned again."""
    path = state_path(root, KEYS_FILE)
    keys = read_json(path, {})
    if key in keys:
        return keys[key]['result']
    result = run()
    keys[key] = {'at': task_records._at(), 'result': result}
    write_json(path, dict(list(keys.items())[-KEYS_KEPT:]))
    return result


def _open_draft_card(root, card_id, draft_id):
    task_id, _, q = card_id.partition('#')
    try:
        task = task_records.read(root, task_id)
    except RemError:
        raise RemError('stale') from None
    card = task_questions._card(task)
    fields = _fields(_asks(task)[card['q']]) if card else {}
    if not card or card['q'] != q or fields.get('draft_id') != draft_id:
        raise RemError('stale')
    return task, card, fields


def approve_draft(root, card_id, draft_id, version, revision, *, idempotency_key, device=None):
    """His yes to a night draft: the same hold and Undo as Today's approve, recorded on the card's Task."""
    from . import approvals, drafts

    def run():
        task, card, fields = _open_draft_card(root, card_id, draft_id)
        saved = read_json(drafts.path(root, draft_id), {})
        if (fields.get('version') != version or saved.get('version') != version
                or saved.get('status') != 'prepared' or drafts.mail_revision(saved) != revision):
            raise RemError('stale')
        if drafts.has_slots(saved.get("body") or ""):
            raise RemError("Resolve draft fields before approving mail.")
        outcome = approvals._id('reply', draft_id + version)
        [item] = approvals._approve(root, [outcome], revisions={outcome: revision})['results']
        if item['status'] == 'error':
            raise RemError(item.get('error') or 'This reply could not be held.')
        task['history'].append(task_records._history_line(_after(task), 'owner', 'answer', {
            'q': card['q'], 'value': 'approved', 'draft': draft_id, 'version': version, 'device': device}))
        task_records._save(root, task)
        return {'card': card_id, 'status': item['status'], 'release_at': item.get('release_at'), 'message': card_id + '/approved'}

    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return _remember(root, f"approve {card_id} {idempotency_key}", run)


def undo_draft(root, card_id, *, idempotency_key, device=None):
    """While the reply is held: cancel it and put the same question back on To Do."""
    from . import approvals, drafts

    def run():
        task_id, _, q = card_id.partition('#')
        try:
            task = task_records.read(root, task_id)
        except RemError:
            raise RemError('stale') from None
        yes = next((_fields(event) for event in reversed(task['history']) if event['verb'] == 'answer'
                    and event['who'] == 'owner' and _fields(event).get('q') == q), None)
        if not yes or yes.get('value') != 'approved':
            raise RemError('This send is no longer held')
        outcome = approvals._id('reply', yes['draft'] + yes['version'])
        [item] = approvals._undo(root, [outcome])['results']
        if item['status'] != 'cancelled':
            raise RemError(item.get('error') or 'This send is no longer held')
        at = _after(task)
        task['history'].append(task_records._history_line(at, 'owner', 'answer', {
            'q': q, 'value': 'undone', 'draft': yes['draft'], 'device': device}))
        saved = read_json(drafts.path(root, yes['draft']), {})
        who = _asks(task)[q]['who']
        task['history'].append(_draft_ask(saved, task_records._next_q(task['history']), at, who=who))
        task_records._save(root, task)
        return {'card': card_id, 'status': 'cancelled', 'message': card_id + '/undone'}

    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return _remember(root, f"undo {card_id} {idempotency_key}", run)


def close_sent(root, saved):
    """The mail lock is held. A reply he approved has gone: its Task is done."""
    for task in task_records.listing(root):
        if task['status'] in task_records.CLOSED or task['asking'] or DRAFT_SOURCE + saved['id'] not in task['source']:
            continue
        if _approved(task, saved):
            task['history'].append(task_records._history_line(_after(task), 'host', 'done', {'draft': saved['id']}))
            task_records._save(root, task)


def edit_draft(root, data):
    """Explicitly save a revision. Approval always requires another signed command."""
    from . import drafts
    raw = data.get("edit")
    if not isinstance(raw, str) or len(raw.encode()) > 4_080_000:
        raise RemError("Invalid edit")
    edit = json.loads(raw)
    if not isinstance(edit, dict) or set(edit) != {"to", "cc", "bcc", "subject", "body", "files"}:
        raise RemError("Invalid edit")
    files = edit["files"]
    if not isinstance(files, list) or len(files) > 100:
        raise RemError("Invalid attachments")
    saved_files = read_json(drafts.path(root, data["draft_id"]), {}).get("files", [])
    for i, f in enumerate(files):
        if type(f) is int and 0 <= f < len(saved_files):
            files[i] = {k: saved_files[f][k] for k in ("id", "name")}
        elif not isinstance(f, dict) or set(f) != {"name", "data"}:
            raise RemError("Invalid attachment")
    def check():
        _, _, fields = _open_draft_card(root, data["card"], data["draft_id"])
        if fields["version"] != data["version"]:
            raise RemError("stale")
    saved = drafts.save_mail(root, data["draft_id"], dict(edit, revision=data["revision"]), check=check)
    return {"card":data["card"], "status":"saved", "revision":saved["revision"]}
