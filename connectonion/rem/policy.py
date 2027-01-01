"""REM's outward paths ask the policy and write the flow record (#3542, DD-082).

This is the glue between what REM sends (a reply draft, an outbox item, a task for an agent) and the trust
system's three modules: `nodes` (policy files and their index), `flow` (the decision) and `record` (the one
append-only file). It turns an item into `what` and `to`, asks, and writes down what was delivered.

**Which rule decides REM's own send.** A notebook nobody wrote a policy file in must behave as it did, so:

- the recipient's node is in the compiled index (it has a `<kind>/<slug>.policy.md`): `flow.should_flow`
  decides. `allow` goes out through the usual 10-minute hold; `ask` and `deny` leave the reply as the
  ordinary Today card, with the rule that stopped it as its reason. An ask only because nobody opened the
  topic goes to the Trust Agent first: a rule the owner wrote in words may settle it (`_by_his_rules`).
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
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from ..network.trust import flow, judge, nodes, record
from . import flows, page_store
from .files import EMAIL, Notebook, read_json, state_path

DELIVERED = ('drafts:', 'approvals:', 'sent:')
SENT_DAYS = 365
COVERAGE = 'policy-backfill.json'
TIER_LINE = re.compile(r'^- Direct send: (partner|close|none|never)\b', re.M)


def node(page: str) -> str:
    """`people/li.md`, the page, is `people/li`, the node its policy file is named for."""
    return page[:-3] if page.endswith('.md') else page


def _page(node_id: str) -> str:
    return node_id + '.md' if node_id.split('/')[0] in nodes.KINDS else node_id


def recipients(root, to: str) -> list[str]:
    """Node ids for the addresses in a To line: the person page that owns the address, else `mail:<address>`."""
    pages = flows._pages_by_address(root, None)
    return [node(pages.get(address.casefold(), 'mail:' + address.casefold())) for address in EMAIL.findall(to or '')]


def topics(root, to_line: str) -> dict | None:
    """The owner's own list for a reply's recipients: which topics flow by themselves, which ask first, what
    is never mentioned. The reply writer is shown it and names at most one; None when nobody wrote a policy.
    """
    known = nodes.index(root)['nodes']
    held = [known[target] for target in recipients(root, to_line) if target in known]
    if not held:
        return None
    listed = lambda part: list(dict.fromkeys(entry.get('topic', '') for node in held for entry in node.get(part, [])
                                             if entry.get('topic')))
    return {'open': listed('open'), 'ask': listed('ask'),
            'never': list(dict.fromkeys(term for node in held for term in node['never']))}


def auto_topics(root, to_line: str) -> list[str]:
    """The topics the owner himself set to flow by itself for this reply's recipient. A reply about one of
    them is REM's to send, whatever tier the page carries; a topic he merely discussed before is not here."""
    known = nodes.index(root)['nodes']
    return list(dict.fromkeys(entry.get('topic', '') for target in recipients(root, to_line) if target in known
                              for entry in known[target].get('open', []) if entry.get('by') == 'owner' and entry.get('topic')))


def subject(title: str, keys=(), private=False, *, to=(), owner='', topic='') -> list[dict]:
    """`what` for one reply or task. Never public: REM does not assume anything it holds is.

    `topic` is the one topic from the owner's list the writer said the reply is about (`drafts.check` kept it
    only if it was on that list). It joins the tags, so his choice for that topic is what decides.

    `about` is the other people whose pages the material cites: a reply to Fern built on what is owed to
    Quinn is partly Quinn's to release. The recipient and the owner are not "about".
    """
    pages = list(dict.fromkeys(flows._record(key) for key in keys))
    page = pages[0] if pages else ''
    about = [node(other) for other in pages if other.startswith('people/') and other != owner and node(other) not in to]
    tags = ([node(page)] if page else []) + ([topic.casefold()] if topic else [])
    return [{'title': title, 'level': 'sensitive' if private else 'personal', **({'page': page} if page else {}),
             **({'tags': tags} if tags else {}), **({'about': about} if about else {})}]


def _owner(root) -> str:
    return (read_json(state_path(root, 'map.json'), {}).get('owner') or {}).get('record', '')


def public_topics(root, keys=()) -> dict[str, dict]:
    """{topic label: {node, mode}} for the projects a thread belongs to that the owner said are public.

    An open-source project's code, docs, published design and discussion are already everyone's, so the owner
    chooses once for the project instead of once per person. The label is what the reply writer is shown and
    may name (`项目：<title>（公开）`); `never` and a mere suggestion are not listed, so they change nothing.
    """
    from .languages import owner_language
    known, found = nodes.index(root)['nodes'], {}
    label = '项目：{}（公开）' if (owner_language(root) or '').startswith('zh') else 'Project: {} (public)'
    for page in dict.fromkeys(flows._record(key) for key in keys):
        mode = ((known.get(node(page)) or {}).get('public') or {}).get('mode') if page.startswith('projects/') else None
        if mode in ('auto', 'ask'):
            found[label.format(_name(root, node(page)))] = {'node': node(page), 'mode': mode}
    return found


def _what(root, item: dict, to: list) -> list[dict]:
    facts = subject(item.get('subject') or item.get('title', ''), item.get('keys', ()), item.get('private'),
                    to=to, owner=_owner(root), topic=item.get('topic', ''))
    project = public_topics(root, item.get('keys', ())).get(item.get('topic', ''))
    # What is public about a project stays public only while the reply is about nothing else: a private label
    # or another person's matter in the material keeps it personal, and the usual rules decide.
    if project and not item.get('private') and not facts[0].get('about'):
        facts[0]['tags'] = [*facts[0].get('tags', []), project['node']]
        facts[0].update({'level': 'public'} if project['mode'] == 'auto' else {'ask_first': item['topic']})
    return facts


def governed(root, to: list) -> bool:
    """True when someone wrote a policy file for a recipient; only then does the policy decide."""
    known = nodes.index(root)['nodes']
    return any(target in known for target in to)


def _decision(root, ref: str) -> dict | None:
    return next((row for row in reversed(record.rows(root)) if row.get('ref') == ref), None)


def gate_reply(root, item: dict) -> flow.Flow | None:
    """May REM send this prepared reply itself? None when no policy file covers it and the tier decides."""
    to = recipients(root, item.get('to', ''))
    if item.get('topic') in public_topics(root, item.get('keys', ())):
        # A public-project reply is always decided by the policy, tier or no tier. Someone who has a page is a
        # known counterpart and gets a policy file here (a stranger with nothing open); an address no page
        # owns stays unknown, so the first reply to it asks.
        book = Notebook(root)
        if [target for target in to if target.startswith('people/') and book.exists(_page(target))
                and nodes.ensure(root, target, {'kind': 'person'})]:
            nodes.compile(root)
    elif not governed(root, to):
        return None
    decided = flow.should_flow(root, _what(root, item, to), to, flows._via(item), judge=lambda brief: True,
                               ref='decision:drafts:' + item['draft_id'])
    return _by_his_rules(root, item, to, decided)


def _by_his_rules(root, item: dict, to: list, decided: flow.Flow) -> flow.Flow:
    """The Trust Agent before the owner (#4163), when all that stops a reply is that nobody opened its topic: a rule
    he wrote in words may still cover it. It reads the whole reply. What he marked ask-first, never, sensitive, a
    red line or someone else's to release stays his. With no provider set, or no rule that covers it, he is asked."""
    home = Path(root).parent
    if decided.outcome != 'ask' or decided.why.get('code') != 'not-opened' or judge.provider(home) is None:
        return decided
    from ..network.host.config import load_host_config
    from ..network.trust import TrustAgent
    from . import drafts
    saved = read_json(drafts.path(root, item['draft_id']), {})
    if saved.get('files'):   # the judge reads the words, not what is attached
        return decided
    copies = ''.join(f'{name}: {saved[key]}\n' for name, key in (('Cc', 'cc'), ('Bcc', 'bcc')) if saved.get(key))
    question = (f"May REM send this reply in the owner's name now?\nTo: {item.get('to', '')} ({', '.join(to)})\n{copies}"
                f"Subject: {item.get('subject', '')}\n{item.get('body', '')}")
    trust = TrustAgent(str(load_host_config(home).get('trust') or 'careful'), co_dir=home, notebook=root)
    verdict = trust.answer(question, ['Yes', 'No'])
    if verdict.outcome == 'ask':
        return decided
    yes = verdict.outcome == 'answered' and verdict.answer == 'Yes'
    flow.answer(root, decided.id, yes, decided_by='agent', rule=verdict.basis)
    return replace(decided, outcome='allow' if yes else 'deny', rule=verdict.basis)


def _ruled(root, decision: dict | None) -> dict | None:
    """The Trust Agent's answer to a decision row that was an ask, or None."""
    return next((row for row in record.rows(root) if decision and row['flow'] == 'answer'
                 and row['ref'] == decision['id'] and row['decided_by'] == 'agent'), None)


def task_ref(row: dict) -> str:
    return 'decision:task:' + (row.get('key') or next(iter(row.get('keys') or []), ''))


def gate_task(root, row: dict, agent: str) -> flow.Flow | None:
    """May REM hand this task to its agent unasked? Asked once per task: an earlier ask or deny stands."""
    to, ref = ['agents/' + agent], task_ref(row)
    if not governed(root, to):
        return None
    earlier = _decision(root, ref)
    if earlier and earlier['outcome'] != 'allow':
        return flow.Flow(earlier['outcome'], earlier['class'], earlier.get('reached', []), earlier['rule'], earlier['id'])
    return flow.should_flow(root, _what(root, row, to), to, 'task', flow='hand', judge=lambda brief: True, ref=ref)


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
    if not governed(root, to) and item.get('topic') not in public_topics(root, item.get('keys', ())):
        return ''
    cls, rule, _ = flow.classify(nodes.index(root), nodes.red_lines(root), _what(root, item, to), to)
    decision = _decision(root, 'decision:drafts:' + item['draft_id'])
    if cls == 'high' and _ruled(root, decision) and rule == decision['rule']:
        return ''   # nothing new: it is the reason one of his rules already answered
    return rule if cls in ('denied', 'high') else ''


def delivered(root, ref: str, saved: dict, *, kind='tell', to=None, decided_by='owner', rule='owner') -> dict:
    """Something left. One delivery row, keyed by the same ref the old files give it."""
    to = to if to is not None else recipients(root, saved.get('to', ''))
    return record.append(root, flow=kind, ref=ref, via='task' if kind == 'hand' else flows._via(saved),
                         what=_what(root, saved, to), to=to, outcome='allow', decided_by=decided_by, rule=rule)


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
        agent = flows._agent(root, item) if item.get('receipt_id') else 'codex'  # `reserve` names codex when nobody chose
        to, kind, ref = ['agents/' + agent], 'hand', task_ref(item)
    else:
        to, kind, ref = None, 'tell', 'decision:drafts:' + item['draft_id']
    if item.get('by') != 'rem':
        return delivered(root, 'approvals:' + item['id'], item, kind=kind, to=to)
    decided = _decision(root, ref)
    decided = _ruled(root, decided) or decided
    by, rule = (decided['decided_by'], decided['rule']) if decided else ('rule', 'direct-send tier')
    return delivered(root, 'approvals:' + item['id'], item, kind=kind, to=to, decided_by=by, rule=rule)


def _utc(stamp: str) -> datetime:
    moment = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def backfill(root) -> int:
    """Copy what was sent before the record existed into it, once each, as `source: observed`.

    Two places say so: the files REM's own send paths keep (drafts, the outbox), and the mail archive, which
    holds everything the owner sent from his own mailbox. The second is nearly all of it: without it the
    record knows one or two sends and no topic can be opened or suggested for anyone. Idempotent by `ref`.
    """
    have = {row.get('ref') for row in record.rows(root)}
    old = [{'at': _utc(row['at']).strftime('%Y-%m-%dT%H:%M:%SZ'), 'flow': row['flow'], 'ref': row['ref'],
            'what': row['what'], 'to': [node(target) for target in row['to']], 'via': row['via'], 'outcome': 'allow',
            'decided_by': 'owner' if row['decided_by'] == 'owner' else 'rule', 'rule': 'observed', 'source': 'observed'}
           for row in reversed(flows.rows(root)) if row['ref'] not in have and 'disagrees' not in row]
    record.extend(root, old)
    return len(old) + backfill_sent(root)['added']


def _sent_mail(root, since: str) -> list:
    """(id, provider, time, subject, recipients) of every archived message the owner sent since `since`."""
    import json
    import sqlite3
    from contextlib import closing
    from .store_messages import owner_addresses
    mine, database = sorted(owner_addresses(root)), state_path(root, 'rem.db')
    if not mine or not database.is_file():
        return []
    with closing(sqlite3.connect(f'file:{database}?mode=ro', uri=True)) as db:
        found = db.execute("select id, source, time, subject, recipients from messages where source in ('gmail', 'outlook') "
                           'and lower(sender) in (' + ','.join('?' for _ in mine) + ') and time >= ? order by time, id',
                           (*mine, since)).fetchall()
    return [(key, source, time, subject or '', [address.casefold() for address in json.loads(to or '[]')
                                                if address.casefold() not in mine])
            for key, source, time, subject, to in found]


def backfill_sent(root, now: datetime = None) -> dict:
    """The owner's own sent mail of the last year, each message one observed `tell` he decided.

    `ref` is `sent:<provider>:<message id>`, so a second run adds nothing. A recipient with a person page is
    that node; any other stays `mail:<address>`. What was read and what was left out is written to
    `.state/policy-backfill.json` and returned: a count nobody can check is not coverage.
    """
    from datetime import timedelta
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=SENT_DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    kept, pages, new, skipped, copies, reached = record.rows(root), flows._pages_by_address(root, None), [], 0, 0, set()
    have = {row.get('ref') for row in kept}
    # One mail is often archived twice (the Sent copy and the conversation copy, or two linked mailboxes): the
    # same subject to the same people in the same minute is one send, whichever id it was first seen under.
    seen = {(row['what'][0]['title'], tuple(sorted(row['to'])), row['at'][:16]) for row in kept if str(row.get('ref', '')).startswith('sent:')}
    mail = _sent_mail(root, since)
    for key, provider, time, subject, to in mail:
        if not to or not time:
            skipped += 1   # a note to himself, or a message the archive holds no date for
            continue
        reached.update(to)
        targets = [node(pages.get(address, 'mail:' + address)) for address in to]
        once = (subject, tuple(sorted(targets)), _utc(time).strftime('%Y-%m-%dT%H:%M'))
        if 'sent:' + key not in have and once in seen:
            copies += 1
            continue
        seen.add(once)
        if 'sent:' + key not in have:
            new.append({'at': _utc(time).strftime('%Y-%m-%dT%H:%M:%SZ'), 'flow': 'tell', 'ref': 'sent:' + key,
                        'what': [{'title': subject, 'level': 'personal'}], 'via': provider, 'outcome': 'allow',
                        'to': targets,
                        'decided_by': 'owner', 'rule': 'observed', 'source': 'observed'})
    record.extend(root, new)
    coverage = {'at': record.now(), 'since': since, 'sent': len(mail), 'added': len(new),
                'already': len(mail) - skipped - copies - len(new), 'second_copies': copies, 'no_recipient_or_date': skipped,
                'recipients': len(reached), 'recipients_with_page': sum(1 for address in reached if address in pages),
                'not_read': 'chat messages the owner sent (WhatsApp, WeChat, Lark) are not in the message store'}
    if mail:
        from .files import write_json
        write_json(state_path(root, COVERAGE), coverage, readable=True)
    return coverage


def _as_told(row: dict) -> dict:
    """A delivery row in the shape #3555's reader draws."""
    return {'at': row['at'], 'flow': row['flow'], 'what': row['what'], 'to': [_page(target) for target in row['to']],
            'via': row['via'], 'decided_by': 'owner' if row['decided_by'] == 'owner' else 'rem',
            'source': row['ref'].split(':')[0], 'ref': row['ref']}


def told(root, texts: dict | None = None) -> dict[str, list[dict]]:
    """What each person has been told, newest first: the record's deliveries, and whatever the old files
    say that nobody has copied in yet. Reads only, so the reader never writes."""
    kept = [_as_told(row) for row in record.rows(Path(root))
            if row.get('ref', '').startswith(DELIVERED) and row.get('outcome') == 'allow']
    have = {row['ref'] for row in kept}
    rows = kept + [row for row in flows.rows(root, texts) if row['ref'] not in have]
    # A reply REM's own path sent is also in the mail archive: the same subject to the same people within
    # minutes is one send, and the row that knows who decided it is kept.
    own = {(row['what'][0]['title'], tuple(row['to']), _utc(row['at']).strftime('%Y-%m-%dT%H')) for row in rows
           if not row['ref'].startswith('sent:')}
    rows = [row for row in rows if not row['ref'].startswith('sent:')
            or (row['what'][0]['title'], tuple(row['to']), _utc(row['at']).strftime('%Y-%m-%dT%H')) not in own]
    once, single = set(), []
    for row in sorted(rows, key=lambda row: _utc(row['at']), reverse=True):
        key = (row['what'][0]['title'], tuple(sorted(row['to'])), _utc(row['at']).strftime('%Y-%m-%dT%H:%M'))
        if row['ref'].startswith('sent:') and key in once:
            continue   # the second archived copy of one mail, from a record written before backfill told them apart
        once.add(key)
        single.append(row)
    return flows.told(root, _one_a_day(single), texts)


REPLY_PREFIX = re.compile(r'^(?:\s*(?:re|fwd?|fw|回复|答复|转发)\s*[:：]\s*)+', re.I)


def _one_a_day(rows: list[dict]) -> list[dict]:
    """A thread answered three times in a day is one line with "×3", not "RE: X", "Re: X", "RE: X". The view
    collapses sends to the same people with the same subject (reply and forward prefixes aside) on the same
    day; the record keeps every row. The newest stands for the day."""
    kept = {}
    for row in rows:
        key = (REPLY_PREFIX.sub('', row['what'][0]['title']).strip().casefold(), tuple(sorted(row['to'])), _utc(row['at']).date())
        if key in kept:
            kept[key]['count'] = kept[key].get('count', 1) + 1
        else:
            kept[key] = dict(row)
    return list(kept.values())


def _name(root, target: str) -> str:
    """A node's name as its page says it; the node id when it has no page (an address, an agent with only a
    policy file). Read from the path, since not every kind of node is a notebook category yet."""
    page_name = _page(target)
    page = Path(root) / page_name
    if target.split('/')[0] not in nodes.KINDS or not page.is_file():
        return target
    book = Notebook(root)
    text = book.read(page_name) if page_store.stored(book.root, page_name) else page.read_text(encoding='utf-8')
    first = text.splitlines()[:1]
    return first[0].lstrip('# ').strip() if first and first[0].startswith('#') else target


def asks(root) -> list[dict]:
    """Every ask waiting for an answer, as Today draws it: what would go to whom, the line that stopped it,
    whose yes it needs and when it lapses. `holds` names the reply or task the ask is keeping back."""
    cards = []
    for row in flow.pending(root):
        approver = row.get('approver', nodes.OWNER)
        titles = [fact.get('title', '') for fact in row['what']]
        names = [_name(root, target) for target in row['to']]
        waiting = approver != nodes.OWNER
        cards.append({
            'flow_id': row['id'], 'at': row['at'], 'flow': row['flow'], 'what': titles, 'to_nodes': row['to'],
            'to_names': names, 'via': row['via'], 'rule': row['rule'], 'approver': approver,
            'approver_name': _name(root, approver), 'waiting': waiting, 'holds': row.get('ref', ''),
            # The reason as data, with the name its page gives the node: the reader says it in its own language.
            'why': {**row.get('why', {}), **({'name': _name(root, row['why']['node'])} if row.get('why', {}).get('node') else {})},
            'expires': (_utc(row['at']) + flow.ASK_EXPIRES).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'title': '; '.join(titles) + ' → ' + ', '.join(names),
            'text': (f'Waiting for {_name(root, approver)} to agree: {row["rule"]}.' if waiting
                     else f'Not sent by itself: {row["rule"]}.'),
            # What the owner can send that person to get their yes; there is no compose path to draft it into yet.
            **({'request': f'May I share "{"; ".join(titles)}" with {", ".join(names)}?'} if waiting else {}),
        })
    return cards


def holds(card: dict, item: dict) -> bool:
    """Is this prepared reply or task the thing an ask is keeping back? Then the ask is its card."""
    if item['kind'] == 'reply':
        return card['holds'] == 'decision:drafts:' + item['draft_id']
    return item['kind'] == 'task' and card['holds'] == task_ref(item)


def hold_back(root, draft_id: str, rule: str) -> None:
    """Leave a reply for the owner, with why. `send: owner` also keeps a later night from asking again."""
    from . import drafts
    from .files import write_json
    saved = read_json(drafts.path(root, draft_id), {})
    write_json(drafts.path(root, draft_id), {**saved, 'send': 'owner', 'policy': rule})
