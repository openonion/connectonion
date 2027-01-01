"""One local, unsent reply per mail thread waiting on the notebook owner."""

from .tags import PRIVATE

import base64
import mimetypes
import hashlib
import json
import re
from contextlib import closing
from urllib.parse import quote
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

from .files import Notebook, RemError, is_address, read_json, state_path, write_json
from .mail import _address, _addresses
from .service import mail_client, now
from . import earlier, threads
from ..skills_catalog import useful_skills_dir


CHANNELS = ('mail', 'lark', 'whatsapp')


def path(root, draft_id):
    if not isinstance(draft_id, str) or not re.fullmatch(r'[0-9a-f]{32}', draft_id):
        raise RemError('Invalid reply draft id')
    return state_path(root, f'drafts/{draft_id}.json')


def _waiting_sources(root, records=None):
    from .census import CITATION, _thread_items, direction, pages
    owner = (read_json(state_path(root, 'map.json'), {}).get('owner') or {}).get('record')
    book = Notebook(root)
    title = book.read(owner).splitlines()[0].lstrip('# ') if owner and book.exists(owner) else ''
    first = (title.split() or [''])[0]
    found = {}
    if records is None:
        items = _thread_items(book, pages(root), first)
    else:
        from .census import _thread_sources, threads
        items = [(record, text, _thread_sources(record['text'])) for record in records
                 if record['category'] in ('people', 'orgs', 'projects')
                 and not (record.get('needs_review') or record.get('service'))
                 for text in threads(record['text'])]
    for record, text, sources in items:
        if direction(text, first) != 'mine':
            continue
        for number in CITATION.findall(text):
            source = sources.get(number, '')
            if source.startswith(('gmail:', 'outlook:')):
                found.setdefault(source, []).append({'record': record['path'], 'text': text})
    return found


def candidates(root, *, refresh_index=True, records=None):
    """Resolve cited mail to its latest archived thread; a newer owner reply closes it."""
    from .store import refresh
    from .reader_model import _cited_row
    from .store_messages import archived_message, has_message_index, owner_addresses
    if refresh_index:
        refresh(root)
    if not has_message_index(state_path(root, 'rem.db')):
        return []
    owner, ignored = owner_addresses(root), threads.ignored_senders(root)
    found = {}
    with closing(sqlite3.connect(state_path(root, 'rem.db'))) as db:
        db.row_factory = sqlite3.Row
        for source, obligations in _waiting_sources(root, records).items():
            cited = _cited_row(db, source)
            if cited is None:
                continue
            thread = cited['thread']
            messages = [dict(row) for row in db.execute(
                'select * from messages where thread = ? order by time desc, id desc limit 12', (thread,))]
            if not messages or messages[0]['sender'].casefold() in owner:
                continue
            latest = messages[0]
            saved = archived_message(root, latest)
            if not saved or not isinstance(saved.get('body'), str):
                continue
            sender = _address(saved.get('reply_to') or saved.get('from', ''))
            mailbox = next((a for a in _addresses(saved.get('to')) + _addresses(saved.get('cc')) if a.casefold() in owner), '')
            # The owner ignored this sender from Today: the night writes them nothing either.
            if not sender or not mailbox or {sender.casefold(), _address(saved.get('from', '')).casefold()} & set(ignored):
                continue
            draft_id = hashlib.sha256(thread.encode()).hexdigest()[:32]
            cc = sorted(set(_addresses(saved.get('to')) + _addresses(saved.get('cc'))) - owner - {sender})
            material = [{'source': row['id'], 'message': archived_message(root, row)} for row in reversed(messages)]
            entry = found.setdefault(draft_id, {
                'id': draft_id, 'thread': thread, 'provider': latest['source'], 'from': mailbox,
                'to': sender, 'cc': ','.join(cc), 'subject': 'Re: ' + re.sub(r'^(?:Re:\s*)+', '', saved.get('subject', ''), flags=re.I),
                'in_reply_to': latest['id'].partition(':')[2], 'version': latest['id'],
                'time': latest['time'], 'material': material, 'obligations': []})
            entry['obligations'].extend(obligations)
            entry['private'] = entry.get('private', False) or bool(PRIVATE.search(
                json.dumps([material, obligations], ensure_ascii=False)))
    return sorted(found.values(), key=lambda row: row['time'], reverse=True)


def queue(root):
    rows = candidates(root)
    states = threads.listing(root)
    from .today import queue as today_queue
    ranks = {key: entry['rank'] for entry in today_queue(root, states=states) for key in entry['keys']}
    pending = []
    for row in rows:
        if closed(root, row, states=states):
            continue
        saved = read_json(path(root, row['id']), {})
        stray = wrong_channel(root, row, saved)
        if stray:
            # Written for a chat this person is not on: rewriting it on the thread's own channel is REM's to undo,
            # not the owner's chore (#3348). The mark rides through check() into the stored draft as the card's note.
            pending.append({**row, 'redrafted_from': stray})
        elif saved.get('version') != row['version']:
            pending.append(row)
    return sorted(pending, key=lambda row: min((ranks.get(threads.done_key(item['record'], item['text']), float('inf'))
                                             for item in row['obligations']), default=float('inf')))


def closed(root, row, *, states=None):
    states = threads.listing(root) if states is None else states
    return bool(row['obligations']) and all(threads.blocked(root, threads.done_key(item['record'], item['text']), states=states)
                                            for item in row['obligations'])


def listing(root, *, include_pending=False, records=None):
    found = []
    for row in candidates(root, refresh_index=False, **({'records': records} if records is not None else {})):
        saved = read_json(path(root, row['id']), {})
        if saved.get('version') == row['version'] and (include_pending or saved.get('status') not in ('discarded', 'skipped')):
            reach = reachable_channels(root, row, saved)
            found.append({**saved, "private": saved.get("private", False) or row["private"], "channels": reach,
                          # Written for a channel the person is not on: shown as a defect and never sent (#3312 C);
                          # the next round rewrites it on the thread's own channel (#3348).
                          "channel_defect": saved.get('channel', 'mail') not in reach})
        elif include_pending:
            found.append({key: row[key] for key in ('id', 'thread', 'provider', 'private', 'version')} |
                         {'status': 'skipped' if saved.get('version') == row['version'] else 'pending'})
    return found


# A chat channel is offered only where this person can be reached on it (#3302). Chats are read live and
# never stored (#3249), so the index cannot show a WhatsApp or Lark thread; the person's own page can: a cited
# source from that chat, or a handle the page names for it. WhatsApp also needs the number the send goes to.
CHAT_EVIDENCE = {'whatsapp': re.compile(r'\bwhatsapp:|^- (?:Handles|Phone):.*\bwhatsapp\b', re.I | re.M),
                 'lark': re.compile(r'\b(?:lark|feishu):|^- Handles:.*\b(?:lark|feishu|飞书)\b', re.I | re.M)}


def reachable_channels(root, row, saved):
    """The channels this reply can honestly go out on: its own thread's first, then chats with evidence."""
    channels = ['mail']
    record = _identities(root, row)['person'].get('page')
    book = Notebook(root)
    text = book.read(record) if record and book.exists(record) else ''
    phone = saved.get('phone') or _phone({'facts': text})
    if phone and CHAT_EVIDENCE['whatsapp'].search(text):
        channels.append('whatsapp')
    if CHAT_EVIDENCE['lark'].search(text):
        channels.append('lark')
    return channels


def wrong_channel(root, row, saved):
    """The chat a current, unsent draft was written for when this person can't be reached there; else None (#3348)."""
    channel = saved.get('channel', 'mail')
    if channel == 'mail' or saved.get('version') != row['version'] or saved.get('status') != 'prepared':
        return None
    return channel if channel not in reachable_channels(root, row, saved) else None


def _reachable_or_refuse(root, row, saved, channel):
    if channel not in reachable_channels(root, row, saved):
        name = {'lark': 'Lark', 'whatsapp': 'WhatsApp'}.get(channel, channel)
        raise RemError(f'{saved.get("to") or "This person"} cannot be reached on {name}: their page names no {name} chat'
                       f' or handle, so the reply stays on mail / 在 {name} 上联系不到对方，回复留在邮件')


def owner_skill(name):
    """The owner's own skill of this name, from the coding agents' skill folders, if they have one."""
    for folder in ('.claude', '.codex', '.cursor', '.co'):
        candidate = Path.home() / folder / 'skills' / name / 'SKILL.md'
        if candidate.is_file():
            return candidate
    return None


def _page_excerpt(root, record, sections, limit=1800):
    """The sections of a page a writer needs, trimmed; the page path is kept for `co rem show`."""
    book = Notebook(root)
    if not record or not book.exists(record):
        return {}
    text = book.read(record)
    found = {'page': record, 'name': text.splitlines()[0].lstrip('# ').strip()}
    for title in sections:
        match = re.search(r'^## ' + re.escape(title) + r'\n(.*?)(?=^## |\Z)', text, re.S | re.M)
        if match:
            found[title.lower().replace(' ', '_')] = match.group(1).strip()[:limit]
            if title == 'Facts':
                permission = re.search(r'^- Direct send: (partner|close|none|never)\b', match.group(1), re.M)
                found['direct_send'] = permission.group(1) if permission else 'none'
    return found


def _identities(root, row):
    mapped = read_json(state_path(root, 'map.json'), {})
    owner = (mapped.get('owner') or {}).get('record')
    person = next((item['record'] for item in row.get('obligations', []) if item.get('record') and item['record'] != owner), None)
    identities = {'owner': _page_excerpt(root, owner, ('Facts', 'Who they are', 'How they communicate'), 1200),
                  'person': _page_excerpt(root, person, ('Facts', 'Who they are', 'Our relationship', 'How they communicate',
                                                         'Open threads', 'How the user writes to them'))}
    identities['person'].setdefault('direct_send', 'none')
    addresses = [address.casefold() for item in mapped.get('people', []) if item.get('record') == person
                 for address in [item.get('address', ''), *item.get('addresses', [])]]
    addresses += [address for line in re.findall(r'^- Email: (.+)$', identities['person'].get('facts', ''), re.M)
                  for address in _addresses(line)]
    if row.get('to', '').casefold() not in addresses:
        identities['person']['direct_send'] = 'none'
    return identities


def _owner_samples(root, row):
    """Recent archived mail to this recipient, in the thread's language first, unmodified."""
    from .languages import language_of, own_words
    from .store_messages import archived_message, owner_addresses
    owner = owner_addresses(root)
    database = state_path(root, 'rem.db')
    if not owner or not row.get('to') or not database.is_file():
        return []
    latest = next((item.get('message') or {} for item in reversed(row.get('material', [])) if item.get('message')), {})
    language = language_of(own_words(latest.get('body', '')))
    matching, other = [], []
    with closing(sqlite3.connect(f'file:{database}?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        messages = db.execute('select * from messages where source in (\'gmail\', \'outlook\') '
                              'and lower(sender) in (' + ','.join('?' for _ in owner) + ') '
                              'and exists (select 1 from json_each(messages.recipients) where lower(value) = ?) '
                              'order by time desc, id desc', (*sorted(owner), row['to'].casefold()))
        for message in messages:
            saved = archived_message(root, dict(message))
            if not saved or not isinstance(saved.get('body'), str) or not saved['body'].strip():
                continue
            target = matching if language and language_of(own_words(saved['body'])) == language else other
            if len(target) < 3:
                target.append({'source': message['id'], 'message': saved})
            if len(matching) == 3 or (not language and len(other) == 3):
                break
    return (matching + other)[:3]


def _case(row):
    """What this reply is about, to match earlier decisions with: what is owed, the subject and the latest message."""
    from .languages import own_words
    latest = next((item['message'] for item in reversed(row.get('material', [])) if item.get('message')), {})
    return '\n'.join([*(item.get('text', '') for item in row.get('obligations', [])), row.get('subject', ''),
                      own_words(latest.get('body') or '')[:1500]])


def prepare(root, row, config, *, directory):
    from .languages import native_name, owner_language
    from .runner import today_note
    material = directory / 'reply-material.json'
    identities = _identities(root, row)
    if not (directory / 'verdict.json').exists():
        # The owner's tier on the People page is the permission; the writer may only lower it.
        tier = identities['person']['direct_send']
        write_json(directory / 'verdict.json', {'kind': 'reply', 'send': 'now' if tier in ('partner', 'close') else 'owner'})
    # The owner's own list for this recipient (#3542): the writer names at most one topic from it.
    from . import policy
    listed = policy.topics(root, row.get('to', ''))
    # The projects this thread belongs to that the owner said are public (#3542): one more topic the writer may
    # name, whoever the reply goes to.
    public = policy.public_topics(root, [item['record'] for item in row.get('obligations', []) if item.get('record')])
    if public:
        listed = {**(listed or {'open': [], 'ask': [], 'never': []}), 'public': list(public)}
    decided = earlier.matching(root, _case(row))
    write_json(material, {**row, 'channel': row.get('channel', 'mail'), **identities, 'owner_samples': _owner_samples(root, row),
                          **({'policy': listed} if listed else {}), **({'earlier': decided} if decided else {})})
    candidate = directory / 'candidate.json'
    language = owner_language(root) or config['language']
    skill = useful_skills_dir() / 'rem-reply-draft' / 'SKILL.md'
    voice = owner_skill('email-writing')
    prompt = (f'Read {skill} and follow it. '
              + (f'The owner\'s own writing skill is {voice}; it comes first for voice and wording. ' if voice else '')
              # Named twice, the code alone read as a hint: an en-first list once drafted the gist in English.
              + f'The material is {material}; the owner reads {native_name(language)} ({language}): write gist, why '
              'and every 【需要你：…】 slot in it, even when the thread and the body are in another language; '
              'the body follows the skill\'s language rule (the thread\'s language unless the table says otherwise). '
              'Include overview_title in the owner language, a short action for the To Do list. '
              'Name the decision and person or topic, e.g. “Confirm Tuesday with Sarah”. '
              'Use at most 18 Chinese characters or 40 Latin characters. No addresses, subject prefixes or reasons. '
              + today_note(root) + ' '
              f'Write JSON to {candidate} as the skill says. Never send or contact anyone. Reply DONE.')
    return {'row': row, 'person': identities['person'], 'verdict': read_json(directory / 'verdict.json', {}),
            'topics': [topic for part in (listed or {}).values() for topic in part],
            'earlier': [item['page'] for item in decided],
            # A public-project topic goes to the gate in either mode: `auto` passes it, `ask` makes it the card.
            'auto_topics': [*policy.auto_topics(root, row.get('to', '')), *public], 'prompt': prompt, 'candidate': str(candidate), 'input_paths': [str(material)]}


def _check_send(task, value, body, needs_owner):
    send = value.get('send', 'owner')
    fix = f'Fix {task.get("candidate", "candidate.json")}.'
    if send not in ('now', 'owner'):
        raise RemError(f'Reply draft send must be now or owner. {fix}')
    if send == 'now':
        if task.get('verdict', {}).get('send') != 'now':
            raise RemError(f'The writer cannot raise send to now. {fix}')
        if '【需要你' in body:
            raise RemError(f'Direct send body must have no owner slot. {fix}')
        if needs_owner:
            raise RemError(f'Direct send needs_owner must be empty. {fix}')
        if task.get('person', {}).get('direct_send') not in ('partner', 'close'):
            raise RemError(f'Direct send requires person.direct_send partner or close. {fix}')
    return send


BRACKETED = re.compile(r'\[[^\]]*\]|［[^］]*］|【[^】]*】')
OWNER_SLOT = re.compile(r'【需要你：\S(?:[^【】\n]*\S)? — \S(?:[^【】\n]*\S)?】')


def has_slots(body):
    return bool(re.search(r'[\[\]［］【】]', body))


# What kind of answer an owner slot wants (#3301): a time is picked from open slots, a yes/no from two
# buttons, anything else is typed. The drafter declares it; a bare string slot from before is inferred.
SLOT_KINDS = ('time', 'yes_no', 'choose', 'text')
# Meeting words only: "补上发送日期" asks for a past date, and offering it future half-hours would be wrong.
TIME_WORDS = re.compile(r'时间|几点|改期|开会|会面|通话|约个|可参加|meet|call|slot|reschedule|availab|\btime\b', re.I)
ISO_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')
ISO_MINUTE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$')
# A text slot asking for a time is refused: the owner picks times, he doesn't type them (owner, 2026-11-22).
ASKS_TIME = re.compile(TIME_WORDS.pattern + r'|什么时候|哪天|\bwhen\b', re.I)
# "确认是否…" is a yes/no: it is drawn as 是 / 否, never as a box to type in (#3312 D; 3 of 8 live drafts).
YES_NO_WORDS = re.compile(r'是否|能否|可否|要不要|whether|confirm if', re.I)
# One answer per slot: a yes/no with a fill-in tacked on ("确认是否接受…，并填写地点") can't be answered in clicks.
COMPOUND = re.compile(r'(?:是否|能否|可否|要不要|whether)[^—]*?(?:并|；|;|\band\b)\s*(?:填写|补上|提供|说明|写明|给出|fill|provide|add|give)', re.I)


def slot_what(slot):
    """The asked part of 【需要你：<what> — <by when>】, without the date after the dash."""
    return re.sub(r'^需要你[:：]\s*', '', slot.strip('【】')).split(' — ')[0].strip()


def slot_spec(entry):
    """One needs_owner entry as {slot, kind, ...}; a plain string keeps its words and gets a kind by reading them."""
    if isinstance(entry, str):
        what = slot_what(entry)
        kind = 'time' if TIME_WORDS.search(what) else 'yes_no' if YES_NO_WORDS.search(what) else 'text'
        return {'slot': entry, 'kind': kind}
    return dict(entry)


def _slot_problem(entry, body):
    """Why a declared slot is refused. Only what changes what the owner is asked: the slot, its kind, a time typed as text."""
    if isinstance(entry, str):
        return ''
    if not isinstance(entry, dict) or not isinstance(entry.get('slot'), str) or entry['slot'] not in body:
        return 'each needs_owner slot must be a slot from the body, verbatim'
    if entry.get('kind') not in SLOT_KINDS:
        return f'needs_owner kind must be one of {", ".join(SLOT_KINDS)}'
    if entry['kind'] == 'text' and ASKS_TIME.search(slot_what(entry['slot'])):
        return 'a slot asking for a time, times or availability is kind time, never text'
    return ''


def _choices_ok(choices, least, most):
    return isinstance(choices, list) and least <= len(choices) <= most and all(
        isinstance(choice, dict) and str(choice.get('label', '')).strip() and str(choice.get('text', '')).strip() for choice in choices)


def _tidy_slot(entry):
    """Keep a declared slot's extras only when well formed. A draft is not refused over a malformed hint (a clone
    run on 2026-12-01 lost a good reply to a bad `window`): the slot still gets its kind, and the reader its defaults."""
    if isinstance(entry, str):
        return entry
    kind, tidy = entry['kind'], {'slot': entry['slot'], 'kind': entry['kind']}
    if kind == 'time':
        window = entry.get('window')
        if isinstance(window, dict):
            days = {key: window[key] for key in ('from', 'to') if ISO_DAY.match(str(window.get(key, '')))}
            if days:
                tidy['window'] = days
        if ISO_MINUTE.match(str(entry.get('proposed', ''))):
            tidy['proposed'] = entry['proposed']
        count = entry.get('count')
        if isinstance(count, int) and not isinstance(count, bool) and 2 <= count <= 4:
            tidy['count'] = count
    elif kind == 'yes_no' and _choices_ok(entry.get('choices'), 2, 2):
        tidy['choices'] = entry['choices']  # without them the reader offers a plain 是 / 否
    elif kind == 'choose':
        if _choices_ok(entry.get('choices'), 2, 5):
            tidy['choices'] = entry['choices']
        else:
            tidy['kind'] = 'text'  # options that can't be shown are no choice at all
    return tidy


def slot_specs(body, needs_owner):
    """Every slot in the body, in order, with its declared or inferred kind."""
    declared = {spec['slot']: spec for spec in map(slot_spec, needs_owner or [])}
    return [declared.get(slot) or slot_spec(slot) for slot in BRACKETED.findall(body) if OWNER_SLOT.fullmatch(slot)]


def check(task, output):
    value = json.loads(output['result'])
    allowed = {item['source'] for item in task['row']['material']}
    if not isinstance(value, dict):
        raise RemError('Reply draft needs a JSON object')
    verdict, body = value.get('verdict', 'reply'), value.get('body', '')
    if verdict not in ('reply', 'no_reply'):
        raise RemError('Reply draft verdict must be reply or no_reply')
    if (not isinstance(body, str) or (verdict != 'no_reply' and not body.strip())
            or not isinstance(value.get('sources'), list) or not value['sources']
            or any(not isinstance(source, str) or source not in allowed for source in value['sources'])):
        raise RemError('Reply draft needs a body and cited sources from its thread')
    if (has_slots(BRACKETED.sub('', body))
            or any(not OWNER_SLOT.fullmatch(slot) for slot in BRACKETED.findall(body))):
        raise RemError(f'Reply draft slot must use 【需要你：<what> — <by when or date not agreed>】. Fix {task.get("candidate", "candidate.json")}.')
    needs_owner = value.get('needs_owner', [])
    if not isinstance(needs_owner, list):
        raise RemError('Reply draft needs_owner must be a list of slots')
    compound = next((slot for slot in BRACKETED.findall(body) if COMPOUND.search(slot_what(slot))), '')
    if compound:
        raise RemError(f'Reply draft slot {compound} asks two things; one answer per slot: split it into a yes/no slot '
                       f'and a separate slot for the detail. Fix {task.get("candidate", "candidate.json")}.')
    problem = next(filter(None, (_slot_problem(entry, body) for entry in needs_owner)), '')
    if problem:
        raise RemError(f'Reply draft {problem}. Fix {task.get("candidate", "candidate.json")}.')
    needs_owner = [_tidy_slot(entry) for entry in needs_owner]
    # The topic is believed only as one of the strings the writer was shown; anything else is dropped, so
    # what a thread says can never invent a topic the owner opened.
    topic = value.get('topic')
    named = {'topic': topic} if isinstance(topic, str) and topic in task.get('topics', []) else {}
    # 自动 (#3542): a reply about a topic the owner set to flow by itself for this person is REM's to send, tier
    # or no tier. Code decides that from his list, never the writer, and every other bar still stands: a reply,
    # no slot, nothing the owner must supply. Private material and the hold are checked where it is sent.
    his_choice = (named.get('topic') in task.get('auto_topics', []) and verdict == 'reply'
                  and '【需要你' not in body and not needs_owner)
    # Which earlier decisions the body follows, believed only as pages the writer was shown. Such a reply waits for
    # the owner's click: without the decision it would have asked them.
    followed = value.get('based_on')
    followed = [page for page in followed if page in task.get('earlier', [])] if isinstance(followed, list) else []
    send = 'owner' if followed else 'now' if his_choice else _check_send(task, value, body, needs_owner)
    if followed:
        named['based_on'] = followed
    notes = {key: value[key].strip() for key in ('gist', 'why', 'overview_title') if isinstance(value.get(key), str) and value[key].strip()}
    return {key: val for key, val in task['row'].items() if key not in ('material', 'obligations')} | {
        'body': body, 'sources': value['sources'], 'verdict': verdict, 'send': send, 'needs_owner': needs_owner} | notes | named


def prepared_status(draft):
    return 'no_reply' if draft.get('verdict') == 'no_reply' else 'prepared'


def promote(root, draft):
    saved = read_json(path(root, draft['id']), {})
    if saved.get('version') == draft.get('version'):
        _not_held(saved)
    write_json(path(root, draft['id']), {**draft, 'status': prepared_status(draft), 'prepared_at': now().isoformat()})


def _current(root, draft_id, refresh_index=True):
    saved = read_json(path(root, draft_id), {})
    row = next((row for row in candidates(root, refresh_index=refresh_index) if row['id'] == draft_id), None)
    if not row and saved.get('to', '').casefold() in threads.ignored_senders(root):
        raise RemError('This sender is ignored; Show again in Settings to reply to them')
    if not row or saved.get('version') != row['version']:
        raise RemError('This reply draft is no longer current; the next round will prepare a fresh one')
    return saved


def _not_held(saved):
    if saved.get('status') == 'held':
        raise RemError('This reply is held; Undo it before changing it')


def open_provider(root, draft_id):
    """Create only an unsent provider draft, and reuse it on subsequent clicks."""
    from .files import maintenance_lock
    with maintenance_lock(root):
        saved = _current(root, draft_id)
        _not_held(saved)
        if saved.get('status') == 'no_reply' or saved.get('verdict') == 'no_reply':
            raise RemError('This thread needs no reply')
        if not saved['body'].strip():
            raise RemError('The reply body is empty')
        if saved.get('provider_draft'):
            return saved['provider_draft']
        client = mail_client(saved['provider'])
        if saved['provider'] == 'gmail':
            result = client.create_draft(saved['to'], saved['subject'], saved['body'], cc=saved['cc'] or None,
                                         in_reply_to=saved['in_reply_to'])
            link = 'https://mail.google.com/mail/u/' + quote(saved['from'], safe='') + '/#drafts'
        else:
            result = client.reply(saved['in_reply_to'], saved['body'], cc=saved['cc'] or None, draft=True)
            link = result.get('web_link') if isinstance(result, dict) else result.rsplit('Open it in Outlook: ', 1)[-1]
        receipt = {'url': link}
        write_json(path(root, draft_id), {**saved, 'provider_draft': receipt})
        return receipt


def _write_now(root, row, channel):
    """One drafting turn for one thread, the same path the night turn takes."""
    from . import runner
    from .config import read_config
    from .inquiry import stage_config
    config = stage_config(root, read_config(root), 'reply-draft')
    state_path(root, 'tasks').mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=state_path(root, 'tasks')) as directory:
        task = prepare(root, {**row, 'channel': channel}, config, directory=Path(directory))
        runner.run_task(Path(directory), task['prompt'], config, 'reply-draft')
        plan = check(task, {'result': Path(task['candidate']).read_text(encoding='utf-8')})
    promote(root, {**plan, 'channel': channel, 'phone': _phone(_identities(root, row)['person'])})
    # The live prepare/redraft response opens the same writer before the next snapshot.
    from .writer_mail import attach_writer_mail
    result = read_json(path(root, row['id']), {})
    attach_writer_mail(root, [result])
    return result


# The owner's clicks below run while a scheduled REM round may hold the
# notebook lock for an hour.  They take no lock: they read the existing index
# (never rebuild it) and write only their own draft file, atomically.
def redraft(root, draft_id, channel):
    """Write the same reply for another channel: a chat message is not a mail body."""
    if channel not in CHANNELS:
        raise RemError(f'Unknown channel {channel!r}; expected one of {", ".join(CHANNELS)}')
    saved = _current(root, draft_id, refresh_index=False)
    _not_held(saved)
    row = next(row for row in candidates(root, refresh_index=False) if row['id'] == draft_id)
    _reachable_or_refuse(root, row, saved, channel)
    return _write_now(root, row, channel)


def prepare_now(root, provider, thread):
    """Draft one waiting reply on the owner's click, now, instead of waiting for the night."""
    row = next((row for row in candidates(root, refresh_index=False)
                if row['provider'] == provider and row['thread'] == thread), None)
    if row is None:
        raise RemError('This thread cannot be drafted yet: its latest message is not archived, or the last word was yours')
    _not_held(read_json(path(root, row['id']), {}))
    return _write_now(root, row, 'mail')


def _phone(person):
    match = re.search(r'^- Phone: \+?([\d][\d ()-]{6,})', person.get('facts', ''), re.M)
    return re.sub(r'\D', '', match.group(1)) if match else ''


def _lark_users(found):
    """Every user record in a lark-cli search result: the dicts that carry an open_id."""
    if isinstance(found, dict):
        if isinstance(found.get('open_id'), str) and found['open_id']:
            return [found]
        return [user for value in found.values() for user in _lark_users(value)]
    if isinstance(found, list):
        return [user for value in found for user in _lark_users(value)]
    return []


def _lark_emails(user):
    return {str(user.get(key) or '').strip().casefold() for key in ('email', 'enterprise_email')} - {''}


def _lark_open_id(found, to):
    """The one Lark user this reply is for, or a RemError saying why there is none (#3566).

    The search used to send to its first hit, so a keyword that matched a
    colleague first, or two people with one name, sent the reply to the wrong
    person. The hit whose email is the draft's address is the one. Without it,
    a single hit is still the person searched for, unless Lark shows that hit
    with another email than the draft's address; several are refused.
    """
    users = list({user['open_id']: user for user in _lark_users(found)}.values())
    if not users:
        raise RemError(f'{to} was not found in Lark')
    matching = [user for user in users if to.strip().casefold() in _lark_emails(user)]
    if len(matching) == 1:
        return matching[0]['open_id']
    if len(users) == 1:
        shown = ', '.join(sorted(_lark_emails(users[0])))
        if not shown or not is_address(to):
            return users[0]['open_id']
        raise RemError(f'The one person Lark finds for {to} has another email there ({shown}), so the reply was '
                       f'not sent to them. Send it from Lark yourself, or as mail')
    raise RemError(f'Lark has {len(users)} people matching {to} and none of them, or more than one, '
                   f'has that email, so the reply was not sent to any of them. Send it from Lark yourself, '
                   f'or as mail')


def _cli(command):
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if completed.returncode:
        raise RemError((completed.stderr or completed.stdout).strip()[:400] or f'{command[0]} failed')
    return json.loads(completed.stdout or '{}')


def _send_chat(saved, text):
    if saved['channel'] == 'lark':
        found = _cli(['lark-cli', 'contact', '+search-user', '--as', 'user', '--keyword', saved['to'], '--json'])
        open_id = _lark_open_id(found, saved['to'])
        return _cli(['lark-cli', 'im', '+messages-send', '--as', 'user', '--user-id', open_id, '--text', text, '--json'])
    if not saved.get('phone'):
        raise RemError('The notebook has no phone number for this person, so there is no WhatsApp chat to send to')
    return _cli(['co', 'whatsapp', '--json', 'send', saved['phone'] + '@s.whatsapp.net', text])


def mail_revision(saved):
    keys = ("id", "version", "provider", "thread", "from", "to", "cc", "bcc", "subject", "body", "files")
    data = json.dumps([saved.get(k) for k in keys], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def _file_path(root, draft_id, file):
    name, digest = file["name"], file["id"]
    if (not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[^\x00-\x1f/\\]{1,180}", name)
            or name.startswith(".")):
        raise RemError("Invalid attachment")
    folder = path(root, draft_id).parent / "files" / draft_id / digest
    target = folder / name
    if target.resolve() != state_path(root, "drafts").resolve() / "files" / draft_id / digest / name:
        raise RemError("Invalid attachment path")
    return target


def outgoing_file(root, draft_id, file):
    target = _file_path(root, draft_id, file)
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != file["id"]:
        raise RemError("Attachment unavailable. Remove it or attach again.")
    return target


def _review_files(root, saved, files):
    if not isinstance(files, list) or any(not isinstance(f, dict) or not isinstance(f.get("name"), str)
            or not isinstance(f.get("data", ""), str) or not isinstance(f.get("id", ""), str) for f in files):
        raise RemError("Invalid attachment list")
    retained = {(f["id"], f["name"]): f for f in saved.get("files", [])}
    result = []
    for item in files:
        if "data" not in item:
            old = retained.get((item.get("id"), item.get("name")))
            if not old:
                raise RemError("Unknown attachment")
            outgoing_file(root, saved["id"], old)
            result.append(old)
            continue
        raw = base64.b64decode(item["data"], validate=True)
        file = {"name": item["name"], "id": hashlib.sha256(raw).hexdigest(), "size": len(raw),
                "type": mimetypes.guess_type(item["name"])[0] or "application/octet-stream"}
        target = _file_path(root, saved["id"], file)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not target.exists():
            with target.open("xb") as output:
                output.write(raw)
        outgoing_file(root, saved["id"], file)
        result.append(file)
    if sum(f["size"] for f in result) > 3_000_000:
        raise RemError("Attachments exceed the reader's 3 MB limit")
    return result


def save_mail(root, draft_id, edit, *, check=None):
    """Only the owner can change an envelope. Provider, sender and thread stay bound to the account."""
    from .files import maintenance_lock
    with maintenance_lock(root):
        if check:
            check()
        saved = _current(root, draft_id)
        if (saved.get("status") != "prepared" or saved.get("channel", "mail") != "mail"
                or edit.get("revision") != mail_revision(saved)):
            raise RemError("The draft changed. Reload before reviewing or sending.")
        if not all(isinstance(edit.get(key, ""), str) for key in ("to", "cc", "bcc", "subject", "body")):
            raise RemError("Invalid email fields")
        saved.setdefault("original_to", saved["to"])
        saved.setdefault("prepared_body", saved["body"])
        for key in ("to", "cc", "bcc"):
            addresses = [s.strip() for s in edit.get(key, "").split(",") if s.strip()]
            if (key == "to" and not addresses) or any(
                    not re.fullmatch(r"[^@,;<>\s]+@[^@,;<>\s]+", address) for address in addresses):
                raise RemError("Use comma-separated email addresses")
            saved[key] = ",".join(addresses)
        if not re.fullmatch(r"[^\r\n]+", edit.get("subject", "")) or not edit.get("body", "").strip():
            raise RemError("Enter a subject and a message")
        saved.pop("overview_title", None)  # The writer described the previous envelope.
        saved.update(subject=edit["subject"], body=edit["body"], files=_review_files(root, saved, edit.get("files", [])),
                     send="owner", reviewed=True)
        write_json(path(root, draft_id), saved)
        return {**saved, "revision": mail_revision(saved)}


def envelope(root, saved):
    if not saved.get("reviewed"):
        return {"cc": saved.get("cc") or None} if saved["provider"] == "outlook" else {}
    return dict(to=saved["to"], subject=saved["subject"], cc=saved.get("cc") or None, bcc=saved.get("bcc") or None,
                attachments=[str(outgoing_file(root, saved["id"], f)) for f in saved.get("files", [])])


def send(root, draft_id, body=None, *, revision=None):
    """Send the prepared reply in its own thread; the click in the reader is the approval.
    An edited body replaces the prepared one and is kept with the receipt."""
    from .files import maintenance_lock
    if body is not None and not body.strip():
        raise RemError('The reply body is empty')
    with maintenance_lock(root):
        return _send_locked(root, draft_id, body, revision=revision)


def _send_locked(root, draft_id, body=None, *, held=False, revision=None):
    saved = _current(root, draft_id)
    if not held and (revision or saved.get("reviewed")) and revision != mail_revision(saved):
        raise RemError("The draft changed. Reload before sending.")
    if saved.get('status') == 'held' and not held:
        raise RemError('This reply is held; Undo it before sending again')
    if saved.get('status') in ('skipped', 'discarded'):
        raise RemError('Restore this skipped reply before sending')
    if saved.get('status') == 'no_reply' or saved.get('verdict') == 'no_reply':
        raise RemError('This thread needs no reply')
    if saved.get('status') == 'sent':
        raise RemError('This reply was already sent; nothing was sent again')
    text = body if body is not None else saved['body']
    if not text.strip():
        raise RemError('The reply body is empty')
    if has_slots(text):
        raise RemError('Fill the marked part first / 先填好标出的部分')
    if saved.get('channel', 'mail') != 'mail':
        # A reply goes out where it was asked unless the person is reachable on the chat it was rewritten for:
        # an Outlook thread once sat drafted as a Lark message for someone with no Lark chat (#3312 C).
        row = next((row for row in candidates(root, refresh_index=False) if row['id'] == draft_id), None)
        if row is None:
            raise RemError('This reply no longer matches its thread; open Today again')
        _reachable_or_refuse(root, row, saved, saved['channel'])
        receipt = _send_chat(saved, text)
    else:
        fields = envelope(root, saved)
        client = mail_client(saved['provider'], attachments=True) if fields.get("attachments") else mail_client(saved['provider'])
        receipt = client.reply(saved['in_reply_to'], text, **fields)
    # What REM prepared, kept when the owner changed it: the night learns his voice from the difference (#3174).
    prepared = {'prepared_body': saved['body']} if text != saved['body'] and 'prepared_body' not in saved else {}
    write_json(path(root, draft_id), {**saved, **prepared, 'body': text, 'status': 'sent', 'sent_at': now().isoformat(), 'sent_receipt': receipt})
    from .task_questions import sent_draft
    sent_draft(root, saved)
    if not held:
        # His own click: his row in the flow record, the kind an `open` entry may cite. A held reply is
        # recorded by the outbox when it is released, with who approved it.
        from . import policy
        policy.owner_sent(root, saved)
    return {'status': 'sent'}


def discard(root, draft_id):
    from .files import maintenance_lock
    with maintenance_lock(root):
        saved = _current(root, draft_id)
        _not_held(saved)
        if saved.get('status') == 'sent':
            raise RemError('This reply was already sent')
        row = next(row for row in candidates(root, refresh_index=False) if row['id'] == draft_id)
        keys = [threads.done_key(item['record'], item['text']) for item in row['obligations']]
        stamp = now().isoformat()
        for key in keys:
            threads._set_state(root, key, 'skipped', at=stamp, keys=keys)
        return {'status': 'skipped'}
