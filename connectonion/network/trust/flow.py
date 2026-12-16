"""
Purpose: Decide whether something may go out, and what a counterpart may be told, from the compiled policy index
LLM-Note:
  Dependencies: imports from [nodes, record] | imported by [trust_agent.py, rem/policy.py] | tested by [tests/unit/test_policy_flow.py]
  Data flow: should_flow(root, what, to, via) → audience (edges) → class (code) → judge only for `low` → Flow + one record row
  State/Effects: every call appends one row to .state/flows.jsonl; answer() and expire() append rows; nothing is rewritten
  Integration: exposes should_flow, briefing_for, audience, answer, expire, pending, Flow | DD-082

The class of a flow is computed here, by code, from facts. A model that could choose the class could choose
its own scope, so the judge is asked only inside `low`, is shown only what this side wrote down, and any
failure of the judge is `ask`.

| Class | When | Outcome |
| --- | --- | --- |
| `denied` | the audience includes a blocked node, or a `never` line of anyone in the audience matches | deny |
| `high` | the topic is marked ask-first for someone in the audience; the fact is about a third party; a global red line matches; credentials, authority or money; a `sensitive` fact; someone in the audience is unknown, reached over an unverified edge, or a foreign or public agent; a personal fact nobody opened | ask the owner |
| `recoverable` | everything stays on the owner's own machines and services, at a level they may hold | allow |
| `low` | public facts, or personal facts every audience node has an `open` entry for | the judge; ask if it cannot say |

An ask is not always the owner's to answer. A topic marked ask-first names its approver, and a fact about
someone who is not in the audience is theirs to release: the row carries `approver`, the owner sees it in
Today as waiting on that person, and their yes covers that one flow and opens nothing.

A `never` line and a red line are matched as words: a term matches a fact when it is one of the fact's tags
or occurs in its title. That is crude on purpose. It can be re-read from the row, and it errs toward asking.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import nodes, record

RED_TAGS = ('credentials', 'authority', 'money')
OWN = ('device', 'service')
ASK_EXPIRES = timedelta(hours=24)


@dataclass
class Flow:
    outcome: str            # allow | ask | deny
    cls: str                # recoverable | low | high | denied
    reached: list = field(default_factory=list)
    rule: str = ''
    id: str = ''
    approver: str = nodes.OWNER   # who answers an ask: the owner, or the node whose call it is
    why: dict = field(default_factory=dict)   # the reason as data: {code, topic?, node?, term?}; empty when it went

    @property
    def allowed(self) -> bool:
        return self.outcome == 'allow'


def _match(terms: list, fact: dict) -> str:
    tags = {tag.casefold() for tag in fact.get('tags', [])}
    title = fact.get('title', '').casefold()
    return next((term for term in terms if term in tags or term in title), '')


def _rank(level: str) -> int:
    return nodes.LEVELS.index(level if level in nodes.LEVELS else 'sensitive')


def _edges(compiled: dict, rel: str, *, src: str = None, dst: str = None) -> list[dict]:
    return [edge for edge in compiled['edges'] if edge['rel'] == rel
            and (src is None or edge['from'] == src) and (dst is None or edge['to'] == dst)]


def audience(compiled: dict, to: list) -> tuple[list, list]:
    """Everyone who can see something once it reaches `to`, and the reasons that audience is not certain.

    A person or an organisation is themselves. An agent is the people it acts for and the people who manage
    it, all of them. A device is whoever it belongs to and whoever can log in. The owner is `me`.
    """
    return _audience(compiled, to)[:2]


def _audience(compiled: dict, to: list) -> tuple[list, list, list]:
    """`audience`, plus each doubt as data ({code, node}) beside its sentence."""
    reached, doubts, whys = [], [], []

    def add(node_id):
        if node_id not in reached:
            reached.append(node_id)

    def through(edges, pick, why):
        for edge in edges:
            add(edge[pick])
            if edge['verified'] not in nodes.VERIFIED:
                doubts.append(f'{why}: {edge["from"]} {edge["rel"]} {edge["to"]} is not verified')
                whys.append({'code': 'unverified', 'node': target_id[0]})

    target_id = ['']   # the node asked for, while its edges are followed
    for target in to:
        node_id, verified = nodes.resolve(compiled, target)
        if node_id is None:
            add(target)
            doubts.append(f'{target} is not a node anyone wrote a policy for')
            whys.append({'code': 'unknown-recipient', 'node': target})
            continue
        target_id[0] = node_id
        if not verified:
            doubts.append(f'{target} is listed on {node_id} but was never verified as theirs')
            whys.append({'code': 'unverified', 'node': node_id})
        node = compiled['nodes'][node_id]
        add(node_id)
        if node['kind'] == 'agent':
            if node.get('audience', 'private') in ('foreign', 'public'):
                doubts.append(f'{node_id} is a {node.get("audience")} agent')
                whys.append({'code': 'public-agent', 'node': node_id})
            through(_edges(compiled, 'acts_for', src=node_id), 'to', 'audience')
            through(_edges(compiled, 'manages', dst=node_id), 'from', 'audience')
        if node['kind'] in OWN:
            through(_edges(compiled, 'belongs_to', src=node_id), 'to', 'audience')
            through(_edges(compiled, 'can_log_in', dst=node_id), 'from', 'audience')
    return reached, doubts, whys


def _holds(compiled: dict, node_id: str, fact: dict) -> bool:
    """One of the owner's own machines or services, allowed to hold a fact of this level."""
    node = compiled['nodes'].get(node_id)
    if not node or node['kind'] not in OWN:
        return node_id == nodes.OWNER
    # A machine is the owner's when a verified edge says so. One nobody has claimed (a server `co server`
    # knows only by its ssh target) is not his by default: what is stored there asks until he says whose it is.
    if node['kind'] == 'device' and not any(edge['to'] == nodes.OWNER and edge['verified'] in nodes.VERIFIED
                                            for edge in _edges(compiled, 'belongs_to', src=node_id)):
        return False
    limit = node.get('store_level' if node['kind'] == 'device' else 'process_level', 'personal')
    return _rank(fact.get('level', 'personal')) <= _rank(limit)


def _opened(node: dict, fact: dict) -> bool:
    if fact.get('level', 'personal') == 'public':
        return True
    tags = {tag.casefold() for tag in fact.get('tags', [])}
    return any(_rank(entry.get('level', 'personal')) >= _rank(fact.get('level', 'personal'))
               and (tags & set(entry.get('tags', [])) or entry.get('topic', '').casefold() in tags)
               for entry in node.get('open', []))


def _asks_first(known: list, reached: list, what: list) -> tuple[str, str, dict]:
    """(rule, approver, why) when the owner marked a topic ask-first, or a fact is someone else's to release."""
    for node_id, node in known:
        for fact in what:
            tags = {tag.casefold() for tag in fact.get('tags', [])}
            for entry in node.get('ask', []):
                if tags & set(entry.get('tags', [])) or entry.get('topic', '').casefold() in tags | {fact.get('title', '').casefold()}:
                    return (f'ask first: {entry.get("topic", "")} to {node_id}', entry.get('by', nodes.OWNER),
                            {'code': 'ask-first', 'topic': entry.get('topic', ''), 'node': node_id})
    for fact in what:
        # The owner set what is public about this fact's project to ask first: his choice for the project.
        if fact.get('ask_first'):
            return f'ask first: {fact["ask_first"]}', nodes.OWNER, {'code': 'ask-first', 'topic': fact['ask_first']}
    for fact in what:
        if fact.get('level', 'personal') == 'public':
            continue
        for about in fact.get('about', []):
            if about != nodes.OWNER and about not in reached:
                return f'about {about}: theirs to release', about, {'code': 'about', 'node': about}
    return '', nodes.OWNER, {}


def classify(compiled: dict, red: list, what: list, to: list) -> tuple[str, str, list]:
    """(class, the rule that settled it, the audience). Pure: reads the index, writes nothing."""
    return _classify(compiled, red, what, to)[:3]


def _classify(compiled: dict, red: list, what: list, to: list) -> tuple[str, str, list, str, dict]:
    """(class, rule, audience, approver, why). `rule` is the sentence the record keeps; `why` is the same
    reason as data, so a reader can say it in its own language and with names in place of node ids."""
    me = nodes.OWNER
    reached, doubts, whys = _audience(compiled, to)
    if not reached:
        # Nobody named is not "stays on my own machines": with no audience every check below passes vacuously.
        return 'high', 'no recipient this side can name', reached, me, {'code': 'unknown-recipient'}
    known = [(node_id, compiled['nodes'][node_id]) for node_id in reached if node_id in compiled['nodes']]
    for node_id, node in known:
        if node['level'] == 'blocked':
            return 'denied', f'{node_id} is blocked', reached, me, {'code': 'blocked', 'node': node_id}
        for fact in what:
            term = _match(node['never'], fact)
            if term:
                return 'denied', f'never to {node_id}: {term}', reached, me, {'code': 'never', 'term': term, 'node': node_id}
    rule, approver, why = _asks_first(known, reached, what)
    if rule:
        return 'high', rule, reached, approver, why
    for fact in what:
        term = _match(red, fact) or _match(list(RED_TAGS), {'tags': fact.get('tags', [])})
        if term:
            return 'high', f'red line: {term}', reached, me, {'code': 'red-line', 'term': term}
        if fact.get('level', 'personal') not in nodes.LEVELS[:2]:
            return 'high', f'sensitive: {fact.get("title", "")}', reached, me, {'code': 'sensitive', 'topic': fact.get('title', '')}
    if doubts:
        return 'high', doubts[0], reached, me, whys[0]
    if all(_holds(compiled, node_id, fact) for node_id in reached for fact in what):
        return 'recoverable', 'stays on the owner\'s own machines and services', reached, me, {}
    for node_id in reached:
        node = compiled['nodes'].get(node_id)
        for fact in what:
            if _holds(compiled, node_id, fact):
                continue
            if node is None or not _opened(node, fact):
                return ('high', f'nothing opened to {node_id} covers: {fact.get("title", "")}', reached, me,
                        {'code': 'not-opened', 'topic': fact.get('title', ''), 'node': node_id})
    return 'low', 'every topic is public or already open to everyone it reaches', reached, me, {}


def _brief(compiled: dict, root: Path, what: list, reached: list) -> dict:
    """What the judge reads: only what this side wrote down. Never the counterpart's message."""
    told = [row for row in record.rows(root) if row.get('outcome') == 'allow' and set(row.get('to', [])) & set(reached)]
    return {
        'what': [{key: fact[key] for key in ('title', 'tags', 'level', 'summary') if key in fact} for fact in what],
        'audience': {node_id: {key: compiled['nodes'][node_id][key] for key in ('kind', 'open', 'never')}
                     for node_id in reached if node_id in compiled['nodes']},
        'recent': [{key: row[key] for key in ('at', 'flow', 'what', 'to', 'decided_by')} for row in told[-5:]],
    }


def should_flow(root: Path, what: list, to: list, via: str, *, flow: str = 'tell', judge=None, ref: str = None) -> Flow:
    """May `what` go to `to` by `via`? Appends one row, whatever the answer.

    `judge(brief) -> bool` is asked only for a `low` flow. No judge, an exception from it, or anything but
    True or False is `ask`: an unavailable judge is not an approving one. `ref` names what the caller was
    deciding about (a draft, a task), so the row can be found again when that thing is sent or answered.
    """
    compiled = nodes.index(root)
    cls, rule, reached, approver, why = _classify(compiled, nodes.red_lines(root), what, to)
    outcome, decided_by = {'denied': 'deny', 'high': 'ask', 'recoverable': 'allow'}.get(cls), 'rule'
    if cls == 'low':
        outcome, decided_by, rule = _judged(judge, _brief(compiled, Path(root), what, reached), rule)
        why = {} if outcome == 'allow' else {'code': 'judge-declined' if decided_by == 'agent' else 'judge-unavailable'}
    row = record.append(root, flow=flow, what=what, to=list(to), reached=reached, via=via,
                        **{'class': cls}, outcome=outcome, decided_by=decided_by, rule=rule,
                        **({'why': why} if why else {}),
                        **({'approver': approver} if outcome == 'ask' else {}), **({'ref': ref} if ref else {}))
    return Flow(outcome, cls, reached, rule, row['id'], approver, why)


def _judged(judge, brief: dict, rule: str) -> tuple[str, str, str]:
    if judge is None:
        return 'ask', 'rule', 'judge-unavailable'
    try:
        said = judge(brief)
    except Exception as failure:  # the judge is a model call: a timeout or a provider error is an expected answer
        return 'ask', 'rule', f'judge-unavailable: {type(failure).__name__}'
    if said is True:
        return 'allow', 'agent', rule
    if said is False:
        return 'ask', 'agent', 'the judge would not send it'
    return 'ask', 'rule', 'judge-unavailable: no yes or no'


def pending(root: Path) -> list[dict]:
    """Every `ask` nobody has answered yet, oldest first."""
    rows = record.rows(root)
    answered = {row['ref'] for row in rows if row['flow'] == 'answer'}
    return [row for row in rows if row.get('outcome') == 'ask' and row['id'] not in answered]


def answer(root: Path, ask_id: str, allow: bool, *, decided_by: str = 'owner', rule: str = 'owner') -> dict:
    """An ask is answered. The answer is a row of its own that names the ask and repeats what and to, so an
    `open` entry can cite it when the owner decided. When the ask was someone else's to answer, `decided_by`
    is that node: their yes lets this one flow go and is not evidence for opening the topic."""
    asked = next((row for row in pending(root) if row['id'] == ask_id), None)
    if asked is None:
        raise ValueError(f'{ask_id!r} is not waiting for an answer')
    return record.append(root, flow='answer', ref=ask_id, what=asked['what'], to=asked['to'], via=asked['via'],
                         outcome='allow' if allow else 'deny', decided_by=decided_by, rule=rule)


def expire(root: Path, now: datetime = None) -> list[dict]:
    """An ask nobody answered in 24 hours is a deny. Answering it later is a new flow."""
    now = now or datetime.now(timezone.utc)
    late = [row for row in pending(root)
            if now - datetime.strptime(row['at'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc) >= ASK_EXPIRES]
    return [answer(root, row['id'], False, decided_by='rule', rule='ask-expired') for row in late]


def briefing_for(root: Path, identity: str) -> dict:
    """What one counterpart may be given: their level, what is open to them, what is never mentioned.

    An identity nobody verified, or nobody knows, gets the stranger briefing: public only, nothing open.
    """
    compiled = nodes.index(root)
    node_id, verified = nodes.resolve(compiled, identity)
    if node_id is None or not verified:
        return {'node': None, 'kind': 'stranger', 'level': 'stranger', 'max': 'public', 'open': [], 'never': []}
    node = compiled['nodes'][node_id]
    if node['level'] == 'blocked':
        return {'node': node_id, 'kind': node['kind'], 'level': 'blocked', 'max': None, 'open': [], 'never': node['never']}
    return {'node': node_id, 'kind': node['kind'], 'level': node['level'],
            'max': 'personal' if node['open'] else 'public', 'open': node['open'], 'never': node['never'],
            'ask': node.get('ask', [])}
