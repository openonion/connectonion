"""The owner's Today order, shared by the snapshot and the night's draft budget."""

import copy
import hashlib
import re
import sqlite3
import time
from calendar import monthrange
from contextlib import closing, nullcontext
from datetime import date, timedelta
from pathlib import Path

from . import census, headlines, threads
from .files import Notebook, read_json, state_path
from .service import notebook_today


MONTHS = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
WRITTEN_DATE = (r'\b(?:(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)'
                r'|(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\s+(\d{1,2}))(?:,?\s+(\d{4}))?\b')


def _valid_day(value):
    year, month, day = map(int, value.split('-'))
    return year > 0 and 1 <= month <= 12 and 1 <= day <= monthrange(year, month)[1]


def _dates(text, today):
    def written(match):
        day, a, b, other, year = match.groups()
        value = f'{year or today.year}-{MONTHS.index((a or b)[:3].lower()) + 1:02}-{int(day or other):02}'
        if not _valid_day(value):
            return match[0]
        if not year and (date.fromisoformat(value) - today).days > 30:
            value = str(today.year - 1) + value[4:]
        return value if _valid_day(value) else match[0]
    # Use the same unambiguous written dates as the page, before reading deadline words.
    normalized = re.sub(WRITTEN_DATE, written, text, flags=re.I)
    due = re.search(r'\b(?:due(?:\s+(?:on|is))?|deadline(?:\s+(?:on|is))?|by)\s*[:：]?\s*(\d{4}-\d{2}-\d{2})', normalized, re.I)
    due = due[1] if due and _valid_day(due[1]) else ''
    dated = re.sub(r'(?:open as of|last moved(?: on)?)\s+\d{4}-\d{2}-\d{2}', '', normalized, flags=re.I)
    after = lambda words: re.search(r'\b(?:' + words + r')\s*[:：]?\s*(\d{4}-\d{2}-\d{2})', normalized, re.I)
    moved, requested = after(r'last moved(?:\s+on)?'), after(r'since|requested(?:\s+on)?|asked(?:\s+on)?')
    days = [day for day in re.findall(census.DAY, dated) if _valid_day(day) and day != due and day <= today.isoformat()]
    moved = moved if moved and _valid_day(moved[1]) else None
    requested = requested if requested and _valid_day(requested[1]) else None
    event = after(r'(?:event|meeting|appointment|interview|webinar)(?:\s+(?:on|date))?')
    event = event[1] if event and _valid_day(event[1]) else ''
    return (moved[1] if moved else requested[1] if requested else max(days, default='')), due, event


def _owner_words(body):
    from .languages import own_words
    # Mail adapters may wrap the body in headers; cut these before quoted history.
    body = re.split(r'^\s*(?:-{2,}\s*(?:Email|Message) Body\s*-{2,}|邮件正文[:：])\s*$', body,
                    maxsplit=1, flags=re.I | re.M)[-1]
    body = own_words(body)
    body = re.split(r'^\s*(?:>|On\b[^\n]*\bwrote:|发件人[:：]|Sent from my\b|Get Outlook for\b)',
                    body, maxsplit=1, flags=re.I | re.M)[0]
    body = re.split(r'^\s*(?:--\s*|(?:thanks|thank you|best(?: regards)?|kind regards|regards|cheers|谢谢|此致)[,，!！]?\s*)$',
                    body, maxsplit=1, flags=re.I | re.M)[0]
    body = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', body)
    body = re.sub(r'<?(?:https?://|www\.)[^\s<>]+>?', '', body)
    body = re.sub(r'^\s*(?:hi|hello|dear)\s+[^\n,，]{1,60}[,，]\s*', '', body, count=1, flags=re.I)
    return ' '.join(body.split()).strip()


def _owner_quote(body):
    words = _owner_words(body)
    sentences = re.split(r'(?<=[.!?。！？])(?:\s+|(?=[\u4e00-\u9fff]))', words)
    quote = next((sentence for sentence in sentences if _future_commitment(sentence)), sentences[0])
    if len(quote) <= 90:
        return quote
    cut = quote[:90]
    # Latin words stay whole; unspaced Chinese still gets a bounded excerpt.
    if quote[89:91].isascii() and not quote[90].isspace() and ' ' in cut:
        cut = cut.rsplit(' ', 1)[0]
    return cut.rstrip(' ,;:') + '…'


def _future_commitment(words):
    # Only a first-person future commitment (or sentence-initial "Will send")
    # makes work pending. Ignore third-person "will", negatives and reporting cues;
    # mailbox history/signatures are removed before this rule reads the owner's words.
    return bool(re.search(r"(?<!said )(?<!says )(?<!wrote )\bI(?:['’]ll| will)\s+(?!(?:not|never)\b)\w+|"
                          r'(?:^|[.!?。！？,，]\s*)will\s+(?:send|review|watch|check|share|prepare|write|finish|follow up)\b|'
                          r'我(?:会(?!不)|(?:下周|下星期|明天|后天|稍后|之后|周[一二三四五六日天]))', words, re.I))


def _cited_mail(source):
    """The mail a Sources entry names: an attachment (`outlook:<digest>:<file>`) is cited through its mail.

    2026-11-16: the whole entry was taken for a message the archive lacked, the night asked
    Graph for `/me/messages/<digest>:<file>`, and the HTTP 400 that came back ended the night."""
    digest = re.match(r'(?:gmail|outlook):[0-9a-f]{12}(?![0-9a-f])', source)
    return digest[0] if digest else source


def _reply(root, sources, text, owner, db, direction):
    from .reader_model import _cited_row
    from .store_messages import archived_message
    mail = [_cited_mail(sources.get(number, '')) for number in census.CITATION.findall(text)
            if sources.get(number, '').partition(':')[0] in ('gmail', 'outlook')]
    if not mail:
        return {'state': 'task', 'last_word_yours': False, 'promise': text}
    result = {'state': 'unarchived', 'provider': mail[0].partition(':')[0], 'source': mail[0]}
    cited = [_cited_row(db, source) for source in mail] if db is not None else []
    missing = next((source for source, row in zip(mail, cited) if row is None), None)
    if missing:
        return {**result, 'provider': missing.partition(':')[0], 'source': missing}
    cited_threads = sorted({row['thread'] for row in cited if row is not None})
    latest = db.execute('select * from messages where thread in (' + ','.join('?' for _ in cited_threads)
                        + ') order by time desc, id desc limit 1', cited_threads).fetchone() if cited_threads else None
    if latest is None:
        return result
    saved = archived_message(root, dict(latest)) or {}
    result.update(provider=latest['source'], thread=latest['thread'], source=latest['id'], since=(latest['time'] or '')[:10])
    if not isinstance(saved.get('body'), str) or not saved['body'].strip():
        return result
    if latest['sender'].casefold() in owner:
        body = saved.get('body') or ''
        words = _owner_words(body)
        return {**result, 'state': 'task' if _future_commitment(words) or _unanswered(words) else 'replied',
                'last_word_yours': True, 'promise': _owner_quote(body)}
    if isinstance(saved.get('body'), str):
        from .mail import _address, _addresses
        if _address(saved.get('reply_to') or saved.get('from', '')) and owner.intersection(
                _addresses(saved.get('to')) + _addresses(saved.get('cc'))):
            result['state'] = 'queued' if direction == 'mine' else 'waiting'
    return result


def _unanswered(words):
    """A clarification or explicit noncompletion is not evidence for batch completion."""
    return bool(re.search(r'[?？]|\b(?:not|never|haven[’\x27]t|hasn[’\x27]t|didn[’\x27]t)\b|还没|尚未|未完成', words, re.I))


def _items(records, found, first, language):
    for record in records:
        entry = found.get(record['path'])
        if not entry or not census.listed(entry) or entry['category'] not in census.THREAD_KINDS:
            continue
        title = record.get('title') or record['text'].splitlines()[0].lstrip('# ')
        labels = headlines.page_headlines(record['text'], language)
        for text in census.threads(record['text']):
            if census.direction(text, first) != 'third':
                yield {**record, 'title': title}, text, census._thread_sources(record['text']), labels.get(text, {})


def _source_day(source, db, contexts):
    from .reader_model import _cited_row
    row = _cited_row(db, source) if db is not None else None
    # Canonical metadata is independent of how many body excerpts fit in a reader.
    stamp = (row['time'] if row is not None else contexts.get(source, {}).get('time')) or ''
    return stamp[:10]


def _entries(root, records, today, contexts, states, db, found):
    from .store_messages import owner_addresses
    mapped = read_json(state_path(root, 'map.json'), {})
    owner = (mapped.get('owner') or {}).get('record')
    title = next((record['text'].splitlines()[0].lstrip('# ') for record in records if record['path'] == owner), '')
    first, addresses = (title.split() or [''])[0], owner_addresses(root)
    found = census.pages(root, records=records) if found is None else found
    ignored, notices = threads.ignored_senders(root), _notices(mapped)
    rows = []
    language = headlines.owner_language(root) or 'en'
    saved = read_json(headlines.cache_path(root, language), {})
    for record, text, sources, headline in _items(records, found, first, language):
        senders = _senders(sources, text, addresses, db)
        if _notice_thread(record['text'], text, senders, ignored, notices, addresses):
            continue
        key = threads.done_key(record['path'], text)
        since, due, event = _dates(text, today)
        times = [_source_day(sources.get(n, ''), db, contexts) for n in census.CITATION.findall(text)]
        times = [day for day in times if day and _valid_day(day) and day <= today.isoformat()]
        returned = states.get(key, {}).get('returned_at')
        since = max(since, *times, (returned or '')[:10])
        direction = census.direction(text, first)
        quiet = bool(not returned and since and not due and (today - date.fromisoformat(since)).days > 60)
        # The row's own dates; the page's last rewrite only when the row has none (the night rewrites pages often).
        activity = max(due, event, since) or found[record['path']].get('last') or ''
        # An overdue row stays up front while it has life (a chase, a reply, a reopen in the last 30 days);
        # one that went quiet months ago folds like any other (owner's real notebook: an April due date led Home).
        backlog = (direction in ('mine', 'theirs') and not returned
                   and activity and activity < (today - timedelta(days=30)).isoformat())
        bucket = 'backlog' if backlog else 'quiet' if quiet else 'other' if direction == 'plain' else direction
        rows.append({'bucket': bucket, 'key': key, 'keys': [key], 'record': record['path'], 'text': text, 'title': record['title'],
                     'headline': headline.get('headline', ''), 'role': headline.get('role', ''), 'dir': direction, 'since': since, 'due': due, 'quiet': quiet,
                     'closed': threads.blocked(root, key, states=states),
                     'reply': _reply(root, sources, text, addresses, db, direction), 'sources': sources,
                     'sender': _offered(senders, addresses, notices)})
    rows = _grouped(rows, owner, first)
    _waiting_counterparts(rows, records, found, owner, first)
    from .bots import parse_card
    active_roles = set()
    for record in records:
        if record['path'].startswith('bots/'):
            fields = record.get('bot') or parse_card(record['text'])[0]
            if fields.get('status', 'active') == 'active':
                active_roles.add(fields.get('role'))
    for row in rows:
        cached = saved.get(headlines.cache_key(row), {})
        if isinstance(cached, str):
            cached = {'headline': cached}
        row['headline'] = row['headline'] or cached.get('headline', '')
        if row['role'] not in active_roles:
            row['role'] = cached.get('role', '')
    return rows


def _waiting_counterparts(rows, records, found, owner, first):
    contacts, projects = [], []
    for record in records:
        path = record['path']
        if path == owner or path not in found or found[path]['category'] not in census.THREAD_KINDS:
            continue
        project = path.startswith('projects/')
        if project or census.listed(found[path]):
            title = record.get('title') or record['text'].splitlines()[0].lstrip('# ')
            (projects if project else contacts).append({'path': path, 'title': title})
    # People are often named by first name in a promise, including on the owner's page.
    first_names = {}
    for contact in contacts:
        if contact['path'].startswith('people/'):
            given = contact['title'].partition(' ')[0]
            first_names[given] = None if given in first_names else contact['path']
    contacts.extend({'path': path, 'title': name} for name, path in first_names.items() if path)
    for row in rows:
        if row['dir'] != 'theirs':
            continue
        item = ({'path': row['record']}, row['text'], {})
        # A project can be the named recipient even on a person's page. Conversely
        # a project page can explicitly record a debt owed by a real contact.
        named_project = any(census._thread_counterpart(item, p, owner, first) for p in projects)
        named_channel = re.match(r'^(?:the user|you|user) (?:asked|requested|reminded) (?:#[^\s]+|'
                                 r'(?:the )?(?:channel|repository|repo)\b|[\w.-]+/[\w.-]+|你的页面)',
                                 row['text'].replace('**', ''), re.I)
        if row['record'] != owner and not row['record'].startswith('projects/') and not (named_project or named_channel):
            continue
        contact = next((p for p in contacts if census._thread_counterpart(item, p, owner, first)), None)
        if contact:
            row['counterpart'] = contact['path']
        else:
            row['bucket'] = 'other'


def _notice_thread(page, text, senders, ignored, notices, addresses):
    from .mail import AUTOMATED_SENDER
    from .map import BULK, RELAY
    if '- Correspondent classification: automated candidate;' in page:
        return True
    if re.search(r'\b(?:automated notice|sales pitch|vendor pitch)\b|\[(?:automated|marketing)\]', text, re.I):
        return True
    if re.search(r'\b\d+% (?:offer|discount) (?:is )?(?:valid|available) (?:through|until)\b', text, re.I):
        return True
    if re.search(r'\bdrive access\b', text, re.I) and re.search(r'\bdrive (?:lines|requests) are automated', page, re.I):
        return True
    # A shared notification address can carry a person's request. Without a
    # known owner we cannot even tell whether the sender is the owner.
    return bool(senders) and all(address in ignored or (
        addresses and not RELAY.search(address) and not SHARED_NOTIFICATIONS.search(address)
        and (address in notices or AUTOMATED_SENDER.search(address) or BULK.search(address))
    ) for address in senders)


def _notices(mapped):
    """Senders the map set apart as notices, not the service desks a person may answer."""
    return {row['address'].casefold() for row in mapped.get('automated_correspondents', [])
            if row.get('address') and row.get('classification') != 'service desk'}


def _senders(sources, text, owner, db):
    """Every address that wrote a cited mail, other than the owner's own."""
    from .reader_model import _cited_row
    if db is None:
        return set()
    rows = [_cited_row(db, sources.get(number, '')) for number in census.CITATION.findall(text)
            if sources.get(number, '').partition(':')[0] in ('gmail', 'outlook')]
    return {address for row in rows if row is not None for address in [(row['sender'] or '').casefold()]
            if address and address not in owner}


# These mailboxes multiplex other people's messages. Never offer a bulk stop,
# even on a custom domain or if the map classified the address as a notice.
SHARED_NOTIFICATIONS = re.compile(r"^(?:messages[-_.]noreply|notifications|calendar[-_.]notification)@", re.I)


def _offered(senders, owner, notices):
    """The one address 忽略 may offer to stop, or ''.

    Only a sole sender, so stopping it never hides a person cited beside it; only when the owner's addresses are
    known, so his own is never offered; and only one that looks like a machine or bulk mail (a no-reply or
    sending-subdomain shape, or a notice sender the map already set apart), never a relay that carries many
    different people (map.RELAY) and never a person-looking address."""
    from .files import EMAIL
    from .mail import AUTOMATED_SENDER
    from .map import BULK, MACHINE, RELAY
    if not owner or len(senders) != 1:
        return ''
    address = next(iter(senders))
    machine = AUTOMATED_SENDER.search(address) or MACHINE.search(address) or BULK.search(address) or address in notices
    shared = RELAY.search(address) or SHARED_NOTIFICATIONS.search(address)
    return address if EMAIL.fullmatch(address) and not shared and machine else ''


def _grouped(rows, owner='', first=''):
    rows.sort(key=lambda row: row['since'], reverse=True)
    rows.sort(key=lambda row: row['due'] or '9999')
    grouped = census._thread_groups([({'path': row['record']}, row['text'], row['sources']) for row in rows])
    lookup = {row['key']: row for row in rows}
    result = []
    for group in grouped:
        members = [lookup[threads.done_key(record['path'], text)] for record, text, _ in group]
        open_members = [row for row in members if not row['closed']] or members
        chosen = sorted(open_members, key=lambda row: (row['dir'] != 'plain', row['since'] or row['due'], len(row['text'])), reverse=True)[0]
        chosen = next((member for member in open_members if any(census._thread_counterpart(
            ({'path': other['record']}, other['text'], {}), {'path': member['record'], 'title': member['title']},
            owner, first) for other in members)), chosen)
        result.append({**chosen, 'keys': [row['key'] for row in members], 'closed': all(row['closed'] for row in members)})
    return result


def _recorded_names(record):
    title = record.get('title') or record['text'].splitlines()[0].lstrip('# ')
    aliases = re.findall(r'^\s*-?\s*(?:also known as|aka|别名)[:：]\s*(.*)$',
                         '\n'.join(record['text'].splitlines()[:40]), re.I | re.M)
    names = [title, *re.findall(r'\(([^()]*)\)', title),
             *(part for line in aliases for part in re.split(r'[,;、]', census.CITATION.sub('', line)))]
    return [census._obligation_words(re.sub(r'\s*\([^()]*\)$', '', name.strip().strip('`'))) for name in names]


def _named_elsewhere(row, records):
    if not row['record'].startswith('people/') or len(row['keys']) > 1:
        return False
    named = re.match(r'^(?:the user|user|you)\s+owes?\s+(.+)', row['text'].replace('**', ''), re.I)
    if not named:
        return False
    words = census._obligation_words(named[1])
    names = [(record['path'], _recorded_names(record))
             for record in records if record['path'].startswith('people/')]
    # Titles nominate a counterpart; aliases can make that identity ambiguous,
    # but an alias alone must never move an obligation onto another page.
    full = [variants[0] for _, variants in names if ' ' in variants[0] and words.startswith(variants[0] + ' ')]
    longest = max(map(len, full), default=0)
    nominated = {name for name in full if len(name) == longest} if full else {
        variants[0].split()[0] for _, variants in names if variants[0] and words.startswith(variants[0].split()[0] + ' ')}
    matches = [path for path, variants in names if any(
        (name if full else name.split()[0]) in nominated for name in variants if name)]
    return len(matches) == 1 and matches[0] != row['record']


# The queue for the notebook as it stands (#3106: each approve and talk rebuilt it from every page, 8-24 s). Keyed
# by the reader's own stamp, which every REM write moves (files._changed) and which carries the notebook's day, and
# by the mail archive's folders, whose files are also removed (a reply's original gone is its state); a page edited
# in place by another tool is picked up within QUEUE_TTL seconds.
_QUEUE: dict = {}
QUEUE_TTL = 60
MAIL_FOLDERS = [f"mail/{kind}/{provider}" for kind in ("messages", "observed") for provider in ("gmail", "outlook")]


def _queue_key(root: Path) -> str:
    from .reader import reader_version
    folders = [(path.stat().st_mtime_ns if path.is_dir() else None) for path in (state_path(root, name) for name in MAIL_FOLDERS)]
    return repr([reader_version(root), folders])


def queue(root, *, records=None, contexts=None, states=None, as_of=None):
    """Visible deadline cards, visible morning cards, then the rest; no model or writes."""
    if records is None and contexts is None and states is None and as_of is None:
        key, now = (str(Path(root).resolve()), _queue_key(Path(root))), time.monotonic()
        held = _QUEUE.get(key[0])
        if not held or held[0] != key[1] or now - held[1] > QUEUE_TTL:
            _QUEUE[key[0]] = held = (key[1], now, _queue(root))
        return copy.deepcopy(held[2])
    return _queue(root, records=records, contexts=contexts, states=states, as_of=as_of)


def _waiting_bucket(root, row):
    from .drafts import path as draft_path
    from .tasks import directory, identity
    task = read_json(directory(root, identity(row['key'])) / 'receipt.json', {})
    if task.get('result') in ('queued', 'starting', 'running') and not task.get('dismissed'):
        return 'busy'
    reply = row['reply']
    if reply.get('thread'):
        draft_id = hashlib.sha256(reply['thread'].encode()).hexdigest()[:32]
        draft = read_json(draft_path(root, draft_id), {})
        if draft.get('version') == reply.get('source') and draft.get('status') in ('sent', 'held'):
            return 'answered'
    return 'mine'


def _queue(root, *, records=None, contexts=None, states=None, as_of=None, found=None):
    today = as_of or notebook_today(root)
    if records is None:
        book = Notebook(root)
        records = [{'path': path, 'text': book.read(path)} for path in book.list()]
    contexts = contexts or {}
    states = threads.listing(root) if states is None else states
    from .store_messages import has_message_index
    database = state_path(root, 'rem.db')
    with (closing(sqlite3.connect(database.absolute().as_uri() + '?mode=ro', uri=True)) if has_message_index(database) else nullcontext(None)) as db:
        if db is not None:
            db.row_factory = sqlite3.Row
        rows = _entries(root, records, today, contexts, states, db, found)
    for row in rows:
        if row['bucket'] == 'mine':
            row['bucket'] = _waiting_bucket(root, row)
    soon = (today + timedelta(days=3)).isoformat()
    due = [row for row in rows if not row['closed'] and row['bucket'] == 'mine'
           and (row['due'] <= soon if row['due'] else row['since'] == today.isoformat())]
    pages, morning = set(), []
    for row in rows:
        if row not in due and not row['closed'] and row['bucket'] == 'mine' and row['record'] not in pages and not _named_elsewhere(row, records):
            morning.append(row)
            pages.add(row['record'])
            if len(morning) == 3:
                break
    ordered = due[:5] + morning + due[5:] + [row for row in rows if row not in due and row not in morning]
    # An item carries its record's tags and its people's, so Waiting can filter and close by tag (#3093).
    from .tags import item_tags
    texts = {record['path']: record['text'] for record in records}
    return [{key: value for key, value in row.items() if key != 'sources'} | {
        'rank': rank, 'section': 'today' if row in due else 'morning' if row in morning else '',
        'tags': item_tags(texts, row['record'], row['text'])}
        for rank, row in enumerate(ordered)]
