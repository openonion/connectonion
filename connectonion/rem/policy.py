"""REM's outward paths ask the policy and write the flow record (#3542, DD-082).

This is the glue between what REM sends (a reply draft, an outbox item, a task for an agent) and the trust
system's three modules: `nodes` (policy files and their index), `flow` (the decision) and `record` (the one
append-only file). It turns an item into `what` and `to`, asks, and writes down what was delivered.

**Which rule decides REM's own send.** A notebook nobody wrote a policy file in must behave as it did, so:

- the recipient's node is in the compiled index (it has a `<kind>/<slug>.policy.md`): `flow.should_flow`
  decides. `allow` goes out through the usual 10-minute hold; `ask` and `deny` leave the reply as the
  ordinary Today card, with the rule that stopped it as its reason.
- otherwise the direct-send tier decides, exactly as before, and the delivery is recorded with
  `decided_by: rule, rule: direct-send tier`.

REM's send reaches `should_flow` only after the reply writer said `send: now` under a partner or close tier.
That is the judge's yes: a model that read the page and the thread already chose to send. The class is still
computed by code, so the writer's yes counts only inside `low`.

**Topics.** A reply has no tags of its own. Its topic is the page its thread belongs to, as the tag
`projects/alpha`: an `open` entry tagged with that page covers replies about it.

**Two kinds of row.** A decision row is what `should_flow` appends when asked (`ref: decision:…`). A delivery
row is appended after something actually left (`ref: drafts:<id>` or `approvals:<id>`, the keys #3555's
reader already uses). "What they know from me" reads deliveries only: a yes that was undone told nobody.

The owner's own Send is never gated: his click is the decision, and it is recorded as his.
"""

import re
from datetime import datetime, timezone
from pathlib import Path

from ..network.trust import flow, nodes, record
from . import flows
from .files import EMAIL, Notebook, read_json, state_path

DELIVERED = ('drafts:', 'approvals:')
TIER_LINE = re.compile(r'^- Direct send: (partner|close|none|never)\b', re.M)


def node(page: str) -> str:
    """`people/li.md`, the page, is `people/li`, the node its policy file is named for."""
    return page[:-3] if page.endswith('.md') else page


def _page(node_id: str) -> str:
    return node_id + '.md' if node_id.split('/')[0] in nodes.KINDS else node_id


def recipients(root, to: str) -> list[str]:
    """Node ids for the addresses in a To line: the person page that owns the address, else `mail:<address>`."""
    pages = flows._pages_by_address(root)
    return [node(pages.get(address.casefold(), 'mail:' + address.casefold())) for address in EMAIL.findall(to or '')]


def subject(title: str, keys=(), private=False) -> list[dict]:
    """`what` for one reply or task. Never public: REM does not assume anything it holds is."""
    page = flows._record(keys[0]) if keys else ''
    return [{'title': title, 'level': 'sensitive' if private else 'personal',
             **({'page': page, 'tags': [node(page)]} if page else {})}]


def governed(root, to: list) -> bool:
    """True when someone wrote a policy file for a recipient; only then does the policy decide."""
    known = nodes.index(root)['nodes']
    return any(target in known for target in to)


def _decision(root, ref: str) -> dict | None:
    return next((row for row in reversed(record.rows(root)) if row.get('ref') == ref), None)


def gate_reply(root, item: dict) -> flow.Flow | None:
    """May REM send this prepared reply itself? None when no policy file covers it and the tier decides."""
    to = recipients(root, item.get('to', ''))
    if not governed(root, to):
        return None
    return flow.should_flow(root, subject(item.get('subject') or item['title'], item['keys'], item.get('private')),
                            to, flows._via(item), judge=lambda brief: True, ref='decision:drafts:' + item['draft_id'])


def gate_task(root, row: dict, agent: str) -> flow.Flow | None:
    """May REM hand this task to its agent unasked? Asked once per task: an earlier ask or deny stands."""
    to, ref = ['agents/' + agent], 'decision:task:' + row['key']
    if not governed(root, to):
        return None
    earlier = _decision(root, ref)
    if earlier and earlier['outcome'] != 'allow':
        return flow.Flow(earlier['outcome'], earlier['class'], earlier.get('reached', []), earlier['rule'], earlier['id'])
    return flow.should_flow(root, subject(row['title'], row['keys']), to, 'task', flow='hand',
                            judge=lambda brief: True, ref=ref)


def tier(root, to: list) -> str | None:
    """The Direct send line now on the recipient's page, or None when the page has none."""
    book = Notebook(root)
    for target in to:
        if target.startswith('people/') and book.exists(_page(target)):
            line = TIER_LINE.search(book.read(_page(target)))
            if line:
                return line.group(1)
    return None


def stopped(root, item: dict) -> str:
    """Why a reply REM queued must not leave after all, or ''. Read again during the hold: the owner may
    have said never, on the page or in the policy, after REM decided."""
    to = recipients(root, item.get('to', ''))
    now = tier(root, to)
    if now in ('none', 'never'):
        return f'Direct send is now {now} for this person'
    if not governed(root, to):
        return ''
    what = subject(item.get('subject') or item['title'], item['keys'], item.get('private'))
    cls, rule, _ = flow.classify(nodes.index(root), nodes.red_lines(root), what, to)
    return rule if cls in ('denied', 'high') else ''


def delivered(root, ref: str, saved: dict, *, kind='tell', to=None, decided_by='owner', rule='owner') -> dict:
    """Something left. One delivery row, keyed by the same ref the old files give it."""
    return record.append(root, flow=kind, ref=ref, via='task' if kind == 'hand' else flows._via(saved),
                         what=subject(saved.get('subject') or saved.get('title', ''), saved.get('keys', ()), saved.get('private')),
                         to=to if to is not None else recipients(root, saved.get('to', '')),
                         outcome='allow', decided_by=decided_by, rule=rule)


def owner_sent(root, saved: dict) -> dict:
    """The owner pressed Send on a draft. That answers any ask REM left about it, and is a row of his own
    that an `open` entry may cite."""
    for ask in flow.pending(root):
        if ask.get('ref') == 'decision:drafts:' + saved['id']:
            flow.answer(root, ask['id'], True)
    return delivered(root, 'drafts:' + saved['id'], saved)


def released(root, item: dict) -> dict:
    """An outbox item left: the owner's approval is his decision; REM's is the policy's or the tier's."""
    if item['kind'] == 'task':
        agent = flows._agent(root, item)
        to, kind, ref = ['agents/' + agent], 'hand', 'decision:task:' + item.get('key', '')
    else:
        to, kind, ref = None, 'tell', 'decision:drafts:' + item['draft_id']
    if item.get('by') != 'rem':
        return delivered(root, 'approvals:' + item['id'], item, kind=kind, to=to)
    decided = _decision(root, ref)
    by, rule = (decided['decided_by'], decided['rule']) if decided else ('rule', 'direct-send tier')
    return delivered(root, 'approvals:' + item['id'], item, kind=kind, to=to, decided_by=by, rule=rule)


def _utc(stamp: str) -> datetime:
    moment = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def backfill(root) -> int:
    """Copy what the old files say was sent into the record, once each, as `source: observed`.

    The old files are pruned and rewritten; the record is not. Idempotent by `ref`.
    """
    have = {row.get('ref') for row in record.rows(root)}
    added = 0
    for row in reversed(flows.rows(root)):
        if row['ref'] in have or 'disagrees' in row:
            continue
        record.append(root, at=_utc(row['at']).strftime('%Y-%m-%dT%H:%M:%SZ'), flow=row['flow'], ref=row['ref'],
                      what=row['what'], to=[node(target) for target in row['to']], via=row['via'], outcome='allow',
                      decided_by='owner' if row['decided_by'] == 'owner' else 'rule', rule='observed', source='observed')
        added += 1
    return added


def _as_told(row: dict) -> dict:
    """A delivery row in the shape #3555's reader draws."""
    return {'at': row['at'], 'flow': row['flow'], 'what': row['what'], 'to': [_page(target) for target in row['to']],
            'via': row['via'], 'decided_by': 'owner' if row['decided_by'] == 'owner' else 'rem',
            'source': row['ref'].split(':')[0], 'ref': row['ref']}


def told(root) -> dict[str, list[dict]]:
    """What each person has been told, newest first: the record's deliveries, and whatever the old files
    say that nobody has copied in yet. Reads only, so the reader never writes."""
    kept = [_as_told(row) for row in record.rows(Path(root))
            if row.get('ref', '').startswith(DELIVERED) and row.get('outcome') == 'allow']
    have = {row['ref'] for row in kept}
    rows = kept + [row for row in flows.rows(root) if row['ref'] not in have]
    return flows.told(root, sorted(rows, key=lambda row: _utc(row['at']), reverse=True))


def asks(root) -> list[dict]:
    """Asks waiting for the owner that no Today card already carries. A reply REM held back is its own card
    (the prepared draft), so only asks without a draft are listed."""
    return [{'id': row['id'], 'at': row['at'], 'flow': row['flow'], 'title': row['what'][0].get('title', ''),
             'to': row['to'], 'via': row['via'], 'reason': row['rule']}
            for row in flow.pending(root) if not row.get('ref', '').startswith('decision:drafts:')]


def hold_back(root, draft_id: str, rule: str) -> None:
    """Leave a reply for the owner, with why. `send: owner` also keeps a later night from asking again."""
    from . import drafts
    from .files import write_json
    saved = read_json(drafts.path(root, draft_id), {})
    write_json(drafts.path(root, draft_id), {**saved, 'send': 'owner', 'policy': rule})
