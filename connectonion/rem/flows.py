"""Who was told what: one flow record, derived read-only from the files that already say so (#3547, #3544 step 1).

Nothing here writes. Every row is computed when it is read, from what the send paths already keep, so there is
no second copy to drift from the first. A later step (DD-082) gives flows their own append-only file; until
then this module is the one place that reads the old ones and the one schema they are read into.

A flow row:

| Field | Value |
| --- | --- |
| `at` | ISO time it left: a reply's `release_at` or `sent_at`, a task's `dispatched_at` |
| `flow` | `tell` (words reached a person) or `hand` (work given to an agent) |
| `what` | `[{title, page?}]`: the subject or task title, and the page its thread or task belongs to |
| `to` | node paths: `people/<slug>.md` found from the address (`to`, and an Outlook reply's cc) by the pages' own Email lines (`people_basics.own_addresses`); `mail:<address>` when no page owns it; `<channel>:<to>` when `to` holds no address; `agents/<name>` for a task |
| `via` | the provider or chat it went through (`outlook`, `gmail`, `lark`, `whatsapp`), or `task` |
| `decided_by` | `owner` or `rem`; an outbox item with no `by` (saved on `_approve`'s error path) is the owner's |
| `source` | the file the row was read from: `approvals` or `drafts` |
| `ref` | `approvals:<id>` or `drafts:<draft id>`, the row's key in that file |
| `disagrees` | only when another file says otherwise about the same send: `{ref, says}` |

Where each row comes from:

| File | What it holds | Read as |
| --- | --- | --- |
| `.state/approvals.json` | the outbox: one item per prepared outcome, `kind` reply / handled / task, `status`, `by` | a reply with status `sent` is a `tell` decided by `by`; a task `dispatched` or `done` is a `hand` |
| `.state/drafts/<id>.json` | one reply per thread, `status` prepared / held / sent | a `sent` draft is a `tell`; with no live outbox item it was the owner's own Send in the reader |
| `.state/direct_send.jsonl` | a change of a person's send tier, `by` and `reason` | not a flow: nobody is told anything |
| `.state/consent.json` | which sources the owner let REM read | not a flow: it comes in, nothing goes out |
| `.state/owner-actions.jsonl` | the owner's marks (done, ignored, not now) | not a flow |

A reply the outbox released also marks its draft `sent`, so the two files usually say the same thing once and
the row is the outbox's (it knows who decided). When they disagree the record keeps what each says and names
the other: both rows when both say it went but with different recipients or words, and the one row with what
the other says (`error`, `sending`) when only one says it went. An outbox item the owner undid (`cancelled`)
and a draft he then sent himself is his send, not a disagreement.
"""

from .files import EMAIL, Notebook, read_json, state_path

SENT = 'sent'
HANDED = ('dispatched', 'done')


def _record(key: str) -> str:
    """A thread or task key starts with the page it belongs to."""
    page = key.split('\n', 1)[0]
    return page if page.endswith('.md') else ''


def _what(title: str, keys: list) -> list[dict]:
    page = _record(keys[0]) if keys else ''
    return [{'title': title, **({'page': page} if page else {})}]


def _via(saved: dict) -> str:
    return saved['provider'] if saved.get('channel', 'mail') == 'mail' else saved['channel']


def _recipients(saved: dict, pages: dict, cc: str = '') -> list[str]:
    """Who read it: `to`, and the cc that `drafts._send_locked` passes on, which is an Outlook mail reply's only.
    A chat reply redrafted from a mail thread keeps the thread's address in `to` and is found by it; a `to` with
    no address is kept as `<channel>:<to>`, so a row never disappears for want of a page."""
    copied = cc if saved.get('channel', 'mail') == 'mail' and saved['provider'] == 'outlook' else ''
    addresses = EMAIL.findall(f"{saved['to']}, {copied}")
    if not addresses:
        return [f"{_via(saved)}:{saved['to']}"]
    return list(dict.fromkeys(pages.get(address.casefold(), 'mail:' + address) for address in addresses))


def _decided(item: dict) -> str:
    """`approvals._approve` writes `by` only on success; an item saved on its error path carries none, and nobody
    recorded REM deciding it, so it is the owner's (the default `by` of `_approve`)."""
    return item.get('by', 'owner')


def _agent(root, item: dict) -> str:
    """The agent a task went to is on its receipt; `tasks.reserve` names codex when nobody chose."""
    from .tasks import directory
    return read_json(directory(root, item['receipt_id']) / 'receipt.json', {}).get('agent', 'codex')


def _from_approval(item: dict, pages: dict, root=None, cc: str = '') -> dict:
    if item['kind'] == 'task':
        return {'at': item['dispatched_at'], 'flow': 'hand', 'what': _what(item['title'], item['keys']),
                'to': ['agents/' + _agent(root, item)], 'via': 'task', 'decided_by': _decided(item), 'source': 'approvals',
                'ref': 'approvals:' + item['id']}
    return {'at': item['release_at'], 'flow': 'tell', 'what': _what(item.get('subject') or item['title'], item['keys']),
            'to': _recipients(item, pages, cc), 'via': _via(item), 'decided_by': _decided(item),
            'source': 'approvals', 'ref': 'approvals:' + item['id']}


def _from_draft(draft: dict, pages: dict, decided_by: str) -> dict:
    return {'at': draft['sent_at'], 'flow': 'tell', 'what': [{'title': draft['subject']}],
            'to': _recipients(draft, pages, draft.get('cc') or ''), 'via': _via(draft), 'decided_by': decided_by,
            'source': 'drafts', 'ref': 'drafts:' + draft['id']}


def _same_send(item: dict, draft: dict) -> bool:
    return item['to'] == draft['to'] and item['body'] == draft['body']


def _reply_rows(item: dict | None, draft: dict | None, pages: dict) -> list[dict]:
    """One send as the outbox and the draft each tell it; see the module docstring for when they disagree."""
    told = item is not None and item['status'] == SENT
    drafted = draft is not None and draft['status'] == SENT
    live = item is not None and item['status'] != 'cancelled'
    cc = (draft or {}).get('cc') or ''  # the outbox item does not copy the draft's cc
    if told and drafted and _same_send(item, draft):
        return [_from_approval(item, pages, cc=cc)]
    rows = []
    if told:
        rows.append({**_from_approval(item, pages, cc=cc), **({'disagrees': {
            'ref': 'drafts:' + draft['id'], 'says': 'sent other words' if drafted else draft['status']}} if draft else {})})
    if drafted:
        row = _from_draft(draft, pages, _decided(item) if live else 'owner')
        if live:
            row['disagrees'] = {'ref': 'approvals:' + item['id'], 'says': 'sent other words' if told else item['status']}
        rows.append(row)
    return rows


def _drafts(root) -> dict:
    folder = state_path(root, 'drafts')
    return {saved['id']: saved for saved in (read_json(path, {}) for path in sorted(folder.glob('*.json')))} \
        if folder.is_dir() else {}


def _pages_by_address(root, texts: dict | None) -> dict:
    """The notebook's own identity lookup, inverted: an address belongs to the one person page that lists it.
    `texts` ({path: page text}) is what a caller already read, so the pages are not read twice."""
    from .people_basics import own_addresses
    found = own_addresses(Notebook(root), texts=texts)
    return {address: record for record, addresses in found.items() for address in addresses}


def rows(root, texts: dict | None = None) -> list[dict]:
    """Every flow the existing files record, newest first."""
    pages, drafts = _pages_by_address(root, texts), _drafts(root)
    out, covered = [], set()
    for item in read_json(state_path(root, 'approvals.json'), {}).values():
        if item['kind'] == 'task' and item['status'] in HANDED:
            out.append(_from_approval(item, pages, root))
        elif item['kind'] == 'reply':
            covered.add(item['draft_id'])
            out += _reply_rows(item, drafts.get(item['draft_id']), pages)
    for draft_id, draft in drafts.items():
        if draft_id not in covered:
            out += _reply_rows(None, draft, pages)
    return sorted(out, key=lambda row: row['at'], reverse=True)


def told(root, found: list[dict] | None = None, texts: dict | None = None) -> dict[str, list[dict]]:
    """What each person page has been told, newest first; a person with none is absent."""
    by_person = {}
    for row in rows(root, texts) if found is None else found:
        for page in row['to']:
            if row['flow'] == 'tell' and page.startswith('people/'):
                by_person.setdefault(page, []).append(row)
    return by_person
