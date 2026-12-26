"""
Purpose: Read every counterpart's policy file in a notebook and compile them into one index the trust system reads
LLM-Note:
  Dependencies: imports from [fast_rules.parse_policy, access, record] | imported by [flow.py, trust_agent.py, rem/policy.py] | tested by [tests/unit/test_policy_flow.py]
  Data flow: <kind>/<slug>.policy.md (frontmatter + body) → Node → compile() → .state/subjects.json {nodes, identities, edges, problems}
  State/Effects: compile() writes .state/subjects.json atomically; add_open/set_never/set_level rewrite one policy file and, for owner decisions, append a record row
  Integration: exposes load, compile, index, resolve, write_body, add_ask, add_suggest, add_open, set_never, set_level, KINDS, LEVELS, EDGES | DD-082, DD-083, #3542

A node is a person, an organisation, an agent, a device or a service. Each has one policy file beside its
page, in the same two-part format `parse_policy` reads for `policies/careful.md`:

    ---
    kind: person
    identities:
      - {id: "mail:li@example.com", type: email, verified: dkim}
    trust: {level: contact, set_by: owner}
    flow:
      never: [fundraising]
      open:
        - {topic: project finances, tags: [finance], level: personal, evidence: f-20261118-3}
      autonomy: draft
    edges:
      - {rel: manages, to: agents/li-assistant, verified: owner}
    ---
    Partner for three years. Already knows the Q4 plan.

The night writes these files and the owner corrects them, so the file alone is not trusted for the three
things that widen what a counterpart gets. Each must be backed by a row the owner decided, in the flow record:

- an `open` entry counts only if its `evidence` names such a row that reached this node;
- a level above `contact` counts only if the owner set it (`set_level`);
- a `never` line that vanished from the file stays in force until the owner removed it (`set_never`).

An `ask` entry (`flow.ask: [{topic, tags, by}]`) only ever narrows, so anyone may write one: it says this
topic stops for approval first, and whose. `by` is `me` or another node, because some things are not the
owner's to approve: a co-manager's, a client's, the person the fact is about.

The owner does not edit these lists. He picks, per topic, one of three in the reader (`set_topic`):
flow by itself, ask first, or never.

compile() applies those three rules and lists what it refused under `problems`, so a wrong file narrows what
flows and says so, and never widens it.
"""

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import access, record
from .fast_rules import parse_policy

KINDS = {'people': 'person', 'orgs': 'organisation', 'agents': 'agent', 'devices': 'device', 'services': 'service',
         'projects': 'project'}
# A project is a subject, not a counterpart: nothing is sent to it and it is in nobody's audience. Its policy
# says two things: whether what is already public about it (an open-source project's code, docs, published
# design and discussion) may be told to people without a per-person choice, and who may read it (access.py).
PUBLIC_MODES = ('auto', 'ask', 'never')
LEVELS = ('public', 'personal', 'sensitive')
TRUST = ('blocked', 'stranger', 'contact', 'whitelisted', 'admin')
OWNER_ONLY_TRUST = ('whitelisted', 'admin')
VERIFIED = ('signed', 'dkim', 'owner')
OWNER = 'me'
SUFFIX = '.policy.md'


@dataclass
class Node:
    id: str
    kind: str
    identities: list = field(default_factory=list)
    level: str = 'stranger'
    never: list = field(default_factory=list)
    open: list = field(default_factory=list)
    ask: list = field(default_factory=list)
    suggest: list = field(default_factory=list)
    autonomy: str = 'draft'
    edges: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    body: str = ''


def _terms(lines) -> list[str]:
    """A `never` line is the owner's words: a string, or {topic, tags}. Either way it is matched as terms."""
    found = []
    for line in lines or []:
        parts = [line] if isinstance(line, str) else [line.get('topic', ''), *line.get('tags', [])]
        found += [part.strip().casefold() for part in parts if part and part.strip()]
    return found


def _read(path: Path, node_id: str, kind: str) -> Node:
    config, body = parse_policy(path.read_text(encoding='utf-8'), source=str(path))
    flow = config.get('flow') or {}
    known = ('id', 'kind', 'identities', 'trust', 'flow', 'edges')
    return Node(
        id=node_id, kind=config.get('kind', kind),
        identities=config.get('identities') or [],
        level=(config.get('trust') or {}).get('level', 'stranger'),
        never=_terms(flow.get('never')), open=flow.get('open') or [], ask=flow.get('ask') or [],
        suggest=flow.get('suggest') or [],
        autonomy=flow.get('autonomy', 'draft'), edges=config.get('edges') or [],
        extra={**{key: value for key, value in config.items() if key not in known}, 'order': flow.get('order') or []},
        body=body,
    )


def files(root: Path) -> list[Path]:
    """Every policy file, unread."""
    return [path for folder in KINDS for path in sorted((Path(root) / folder).glob('*' + SUFFIX))]


def load(root: Path) -> list[Node]:
    """Every node that has a policy file. A page without one is a node nobody wrote a policy for: a stranger."""
    nodes = []
    for folder, kind in KINDS.items():
        for path in sorted((Path(root) / folder).glob('*' + SUFFIX)):
            nodes.append(_read(path, f'{folder}/{path.name[:-len(SUFFIX)]}', kind))
    return nodes


def red_lines(root: Path) -> list[str]:
    """The owner's global red lines: `never` in the notebook's own policy.md. They ask first, for everyone."""
    path = Path(root) / 'policy.md'
    if not path.exists():
        return []
    config, _ = parse_policy(path.read_text(encoding='utf-8'), source=str(path))
    return _terms(config.get('never'))


def _owner_rows(root: Path) -> list[dict]:
    return [row for row in record.rows(root) if row.get('decided_by') == 'owner']


def _backed_open(node: Node, owned: dict, problems: list) -> list:
    kept = []
    for entry in node.open:
        row = owned.get(entry.get('evidence'))
        if row and node.id in row.get('to', []) and row.get('outcome') != 'deny':
            # Two things back an open topic, and they are not the same permission. `owner`: he chose "flows by
            # itself" for it (`set_topic`), so REM may send a reply about it unasked. `observed`: he once sent
            # them something about it, or approved one ask; they know the topic, and nothing more follows.
            kept.append({**entry, 'by': 'owner' if row.get('flow') == 'open' else 'observed'})
        else:
            problems.append({'node': node.id, 'field': 'flow.open', 'entry': entry.get('topic', ''),
                             'why': 'its evidence is not a flow to this node that the owner decided'})
    return kept


def _backed_level(node: Node, rules: list, problems: list) -> str:
    if node.level not in TRUST:
        problems.append({'node': node.id, 'field': 'trust.level', 'entry': str(node.level), 'why': 'not a level'})
        return 'stranger'
    if node.level not in OWNER_ONLY_TRUST:
        return node.level
    said = [row for row in rules if row['flow'] == 'trust' and row['to'] == [node.id]]
    if said and said[-1]['what'][0]['title'] == node.level:
        return node.level
    problems.append({'node': node.id, 'field': 'trust.level', 'entry': node.level,
                     'why': 'only the owner sets this level; counted as contact'})
    return 'contact'


def _standing_never(node: Node, before: dict, rules: list, problems: list) -> list:
    lifted = {row['what'][0]['title'] for row in rules if row['flow'] == 'unnever' and row['to'] == [node.id]}
    kept = list(node.never)
    for term in before.get(node.id, {}).get('never', []):
        if term not in kept and term not in lifted:
            kept.append(term)
            problems.append({'node': node.id, 'field': 'flow.never', 'entry': term,
                             'why': 'the line left the file but the owner did not remove it; still in force'})
    return kept


def _backed_public(node: Node, rules: list, problems: list) -> None:
    """A project's `public` line counts only when it is the owner's latest choice for that project. One the
    night or a hand wrote is kept as its suggestion and decides nothing."""
    stated = node.extra.get('public')
    if node.kind != 'project' or not isinstance(stated, dict):
        return
    said = [row for row in rules if row['flow'] == 'open' and row['to'] == [node.id]]
    if said and said[-1]['what'][0]['title'] == stated.get('mode') and stated.get('mode') in PUBLIC_MODES:
        return
    node.extra.pop('public')
    node.extra.setdefault('public_suggested', {'why': 'written in the file; the owner has not chosen'})


def compile(root: Path) -> dict:
    """Read every policy file, apply the three owner-only rules, write and return .state/subjects.json."""
    root = Path(root)
    before = index(root).get('nodes', {})
    said = record.rows(root)
    rules = [row for row in said if row.get('decided_by') == 'owner']
    owned = {row['id']: row for row in rules}
    problems, nodes, identities, edges = [], {}, {}, []
    for node in load(root):
        _backed_public(node, rules, problems)
        nodes[node.id] = {
            'kind': node.kind, 'level': _backed_level(node, rules, problems),
            'never': _standing_never(node, before, rules, problems),
            'open': (access.backed(said, node.id, node.open, problems) if node.kind == 'project'
                     else _backed_open(node, owned, problems)), 'ask': node.ask, 'suggest': node.suggest,
            'autonomy': node.autonomy, **node.extra,
        }
        for identity in node.identities:
            key = str(identity['id']).strip().casefold()
            other = identities.get(key)
            if other and other['node'] != node.id:
                problems.append({'node': node.id, 'field': 'identities', 'entry': key,
                                 'why': f"also claimed by {other['node']}; neither is believed"})
                other['verified'] = 'none'
                continue
            identities[key] = {'node': node.id, 'verified': identity.get('verified', 'none')}
        edges += [{'from': node.id, 'rel': edge['rel'], 'to': edge['to'],
                   'verified': edge.get('verified', 'none')} for edge in node.edges]
    compiled = {'nodes': nodes, 'identities': identities, 'edges': edges, 'problems': problems}
    _write(root / '.state' / 'subjects.json', json.dumps(compiled, ensure_ascii=False, indent=1, sort_keys=True))
    return compiled


def index(root: Path) -> dict:
    """The compiled index, or an empty one when nothing was compiled yet."""
    path = Path(root) / '.state' / 'subjects.json'
    if not path.exists():
        return {'nodes': {}, 'identities': {}, 'edges': [], 'problems': []}
    return json.loads(path.read_text(encoding='utf-8'))


def resolve(compiled: dict, identity: str) -> tuple[str | None, bool]:
    """(node id, is the binding verified) for an address, a mail address or a chat id. Unknown is (None, False)."""
    if identity in compiled['nodes']:
        return identity, True
    found = compiled['identities'].get(str(identity).strip().casefold())
    return (found['node'], found['verified'] in VERIFIED) if found else (None, False)


def level_of(compiled: dict, identity: str) -> str | None:
    """The level the index gives an identity; None when it does not know it or the binding is unverified.

    An unverified binding gives nothing: a page that merely lists an address did not prove the address is
    that person, so the caller stays whatever the project's own lists say it is.
    """
    node, verified = resolve(compiled, identity)
    if node is None:
        return None
    level = compiled['nodes'][node]['level']
    return level if verified or level == 'blocked' else None


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.')
    with os.fdopen(handle, 'w', encoding='utf-8') as out:
        out.write(text)
    os.replace(name, path)


def _path(root: Path, node_id: str) -> Path:
    folder, slug = node_id.split('/', 1)
    if folder not in KINDS or '/' in slug or slug.startswith('.'):
        raise ValueError(f'{node_id!r} is not a node: expected <{"|".join(KINDS)}>/<name>')
    return Path(root) / folder / (slug + SUFFIX)


def _edit(root: Path, node_id: str, change, body: str = None) -> None:
    """Rewrite one policy file's frontmatter, keeping its body unless a new one is given. Creates the file
    for a node that has none."""
    path = _path(root, node_id)
    config, kept = parse_policy(path.read_text(encoding='utf-8'), source=str(path)) if path.exists() else ({}, '')
    body = kept if body is None else body
    config.setdefault('kind', KINDS[node_id.split('/', 1)[0]])
    _keep_order(config)   # a file written before `order` existed: its lines as they stand are the order
    change(config)
    _keep_order(config)
    front = yaml.safe_dump(config, allow_unicode=True, sort_keys=False).strip()
    _write(path, f'---\n{front}\n---\n{body}\n' if body else f'---\n{front}\n---\n')


def _keep_order(config: dict) -> None:
    """`flow.order`: the topics in the order they first appeared. A topic moves between open, ask and never
    when the owner changes his mind; on the page it must stay on its line, and a new one goes last."""
    flow = config.get('flow')
    if not isinstance(flow, dict):
        return
    present = [entry.get('topic', '') for part in ('open', 'ask', 'suggest') for entry in flow.get(part) or []]
    present += [line if isinstance(line, str) else line.get('topic', '') for line in flow.get('never') or []]
    seen = {topic.casefold(): topic for topic in present if topic}
    order = [topic for topic in flow.get('order') or [] if topic.casefold() in seen]
    flow['order'] = order + [topic for key, topic in seen.items() if key not in {kept.casefold() for kept in order}]


EDGES = ('manages', 'acts_for', 'talks_to', 'runs_on', 'belongs_to', 'can_log_in', 'member_of', 'is', 'uses')


def write_body(root: Path, node_id: str, body: str, identities: list = (), edges: list = ()) -> bool:
    """The night's write: the body, and identities and edges it saw, each recorded as unverified.

    It cannot reach `trust` or `flow`: those lines are carried over as they are. What it adds is marked
    `verified: none` whatever it says, and an identity or edge already in the file keeps the mark it has,
    so the night can neither verify a claim nor un-verify what code or the owner established.
    Returns whether the file changed.
    """
    path = _path(root, node_id)
    before = path.read_text(encoding='utf-8') if path.exists() else None

    def change(config):
        have = {str(row['id']).strip().casefold() for row in config.get('identities') or []}
        for row in identities:
            key = str(row.get('id', '')).strip()
            if key and key.casefold() not in have:
                have.add(key.casefold())
                config.setdefault('identities', []).append(
                    {'id': key, 'type': str(row.get('type', 'unknown')), 'verified': 'none',
                     **({'seen': str(row['seen'])} if row.get('seen') else {})})
        linked = {(row['rel'], row['to']) for row in config.get('edges') or []}
        for row in edges:
            rel, to = row.get('rel'), str(row.get('to', '')).strip()
            if rel not in EDGES:
                raise ValueError(f'{rel!r} is not a relation: {", ".join(EDGES)}')
            if to and (rel, to) not in linked:
                linked.add((rel, to))
                config.setdefault('edges', []).append(
                    {'rel': rel, 'to': to, 'verified': 'none', **({'seen': str(row['seen'])} if row.get('seen') else {})})

    _edit(root, node_id, change, body=body.strip())
    return path.read_text(encoding='utf-8') != before


def _covered(flow: dict, topic: str, tags: list) -> str:
    """Which of never / open / ask already speaks for this topic or one of its tags, or ''."""
    words = {topic.casefold(), *tags}
    if words & set(_terms(flow.get('never'))):
        return 'never'
    for part in ('open', 'ask'):
        for entry in flow.get(part) or []:
            if words & {entry.get('topic', '').casefold(), *entry.get('tags', [])}:
                return part
    return ''


def _propose(root: Path, node_id: str, part: str, topic: str, tags: list, more: dict) -> str:
    """Add an entry to `flow.ask` or `flow.suggest` unless a choice already covers the topic.

    Returns '' when it was added, else the part that already speaks for it: the owner's `open`, `never` and
    earlier `ask` entries stand, so the night can add a question but never undo an answer.
    """
    topic, tags = topic.strip(), sorted({tag.strip().casefold() for tag in tags if tag.strip()})
    if not topic:
        raise ValueError('a topic is a few words; nothing was written')
    found = []

    def change(config):
        flow = config.setdefault('flow', {})
        already = _covered(flow, topic, tags) or next(
            ('suggest' for entry in flow.get('suggest') or [] if entry.get('topic', '').casefold() == topic.casefold()), '')
        found.append(already)
        if not already:
            flow.setdefault(part, []).append({'topic': topic, 'tags': tags, **more})

    _path(root, node_id)   # not a node: refused before anything is read
    before = index(root)['nodes'].get(node_id, {})
    if topic.casefold() in before.get('never', []) or set(tags) & set(before.get('never', [])):
        return 'never'   # a never line still in force though it left the file
    _edit(root, node_id, change)
    return found[0]


def add_ask(root: Path, node_id: str, topic: str, tags: list, by: str = OWNER, seen: str = '') -> str:
    """The night marks a topic ask-first for a node, naming whose call it is. It only narrows, so it needs
    no evidence; it does not replace a choice the owner already made (see `_propose`)."""
    return _propose(root, node_id, 'ask', topic, tags, {'by': by, 'set_by': 'rem', **({'seen': seen} if seen else {})})


def add_suggest(root: Path, node_id: str, topic: str, tags: list, why: str = '') -> str:
    """The night suggests a topic could flow by itself. A suggestion decides nothing: no flow reads it. It
    waits for the owner's choice (`set_topic`), which is what makes it open, ask-first or never."""
    return _propose(root, node_id, 'suggest', topic, tags, {'at': record.now(), **({'why': why} if why else {})})


def add_open(root: Path, node_id: str, topic: str, tags: list, level: str, evidence: str) -> None:
    """Open a topic to a node. Refused unless `evidence` is a flow to this node that the owner decided."""
    row = {row['id']: row for row in _owner_rows(root)}.get(evidence)
    if not row or node_id not in row.get('to', []) or row.get('outcome') == 'deny':
        raise ValueError(f'{evidence!r} is not a flow to {node_id} that the owner decided; nothing was opened')
    if level not in LEVELS[:2]:
        raise ValueError(f'a topic opens at {LEVELS[0]} or {LEVELS[1]}, not {level!r}')
    entry = {'topic': topic, 'tags': sorted({tag.casefold() for tag in tags}), 'level': level,
             'evidence': evidence, 'at': record.now()}
    _edit(root, node_id, lambda config: config.setdefault('flow', {}).setdefault('open', []).append(entry))


def set_never(root: Path, node_id: str, words: str, lifted: bool = False) -> None:
    """The owner adds a `never` line in his own words, or lifts one. Both are rows in the record."""
    term = words.strip()

    def change(config):
        lines = config.setdefault('flow', {}).setdefault('never', [])
        lines[:] = [line for line in lines if _terms([line]) != [term.casefold()]]
        if not lifted:
            lines.append(term)

    _edit(root, node_id, change)
    record.append(root, flow='unnever' if lifted else 'never', what=[{'title': term.casefold()}], to=[node_id],
                  via='policy', decided_by='owner', outcome='allow', rule='owner')


def set_level(root: Path, node_id: str, level: str) -> None:
    """The owner sets a node's trust level. Above `contact` this row is what makes the file's line count."""
    if level not in TRUST:
        raise ValueError(f'{level!r} is not a level: {", ".join(TRUST)}')
    _edit(root, node_id, lambda config: config.update(trust={'level': level, 'set_by': 'owner', 'since': record.now()}))
    record.append(root, flow='trust', what=[{'title': level}], to=[node_id], via='policy',
                  decided_by='owner', outcome='allow', rule='owner')


MODES = ('auto', 'ask', 'never')


def set_topic(root: Path, node_id: str, topic: str, tags: list, mode: str, by: str = OWNER) -> None:
    """The owner's one choice per topic and counterpart: it flows by itself, it asks first, or never.

    `auto` is an owner decision like a send he wrote himself, so it is a row in the record and the `open`
    entry cites that row. `ask` names who approves: `me`, or the node whose call it is. `never` is his word.
    A topic is in exactly one of the three afterwards.
    """
    if mode not in MODES:
        raise ValueError(f'{mode!r} is not a choice: {", ".join(MODES)}')
    topic, tags = topic.strip(), sorted({tag.strip().casefold() for tag in tags if tag.strip()})
    same = lambda entry: entry.get('topic', '').casefold() == topic.casefold()

    def clear(config):
        flow = config.setdefault('flow', {})
        for part in ('open', 'ask', 'suggest'):
            flow[part] = [entry for entry in flow.get(part, []) if not same(entry)]
        if not flow['suggest']:
            del flow['suggest']
        flow['never'] = [line for line in flow.get('never', []) if _terms([line])[:1] != [topic.casefold()]]
        return flow

    if mode == 'never':
        # One edit, so the topic never leaves the file and keeps its line; then his row, as `set_never` writes it.
        _edit(root, node_id, lambda config: clear(config)['never'].append(topic))
        record.append(root, flow='never', what=[{'title': topic.casefold()}], to=[node_id], via='policy',
                      decided_by='owner', outcome='allow', rule='owner')
        return None
    lifted = topic.casefold() in index(root).get('nodes', {}).get(node_id, {}).get('never', [])
    if lifted:
        record.append(root, flow='unnever', what=[{'title': topic.casefold()}], to=[node_id], via='policy',
                      decided_by='owner', outcome='allow', rule='owner')
    if mode == 'ask':
        return _edit(root, node_id, lambda config: clear(config)['ask'].append({'topic': topic, 'tags': tags, 'by': by}))
    row = record.append(root, flow='open', what=[{'title': topic, 'tags': tags}], to=[node_id], via='policy',
                        decided_by='owner', outcome='allow', rule='owner')
    entry = {'topic': topic, 'tags': tags, 'level': 'personal', 'evidence': row['id'], 'at': row['at']}
    _edit(root, node_id, lambda config: clear(config)['open'].append(entry))


SOMEONE_ELSE = 'someone-else'


def ensure(root: Path, node_id: str, fields: dict) -> bool:
    """Create a node's policy file from facts code holds, if it has none. Never touches one that exists:
    what the owner or the night wrote there stands. True when it was created."""
    if _path(root, node_id).exists():
        return False
    _edit(root, node_id, lambda config: config.update(fields))
    return True


def set_owner(root: Path, node_id: str, mine: bool) -> None:
    """The owner says whose machine a device is: his, or someone else's. Until he does it belongs to nobody
    known, and everything stored there asks first. His answer is a row in the record like his other choices."""
    edge = {'rel': 'belongs_to', 'to': OWNER if mine else SOMEONE_ELSE, 'verified': 'owner'}

    def change(config):
        config['edges'] = [kept for kept in config.get('edges') or [] if kept.get('rel') != 'belongs_to'] + [edge]

    _edit(root, node_id, change)
    record.append(root, flow='edge', what=[{'title': f'belongs_to {edge["to"]}'}], to=[node_id], via='policy',
                  decided_by='owner', outcome='allow', rule='owner')


def set_public(root: Path, node_id: str, mode: str) -> None:
    """The owner says how what is already public about a project flows: by itself, ask first, or never.
    One row in the record; the file's line counts because of it."""
    if not node_id.startswith('projects/'):
        raise ValueError(f'{node_id!r} is not a project')
    if mode not in PUBLIC_MODES:
        raise ValueError(f'{mode!r} is not a choice: {", ".join(PUBLIC_MODES)}')
    row = record.append(root, flow='open', what=[{'title': mode}], to=[node_id], via='policy',
                        decided_by='owner', outcome='allow', rule='owner')

    def change(config):
        config['public'] = {'mode': mode, 'evidence': row['id'], 'since': row['at']}
        config.pop('public_suggested', None)

    _edit(root, node_id, change)


def suggest_public(root: Path, node_id: str, why: dict) -> bool:
    """The night thinks this project is public (its repository is, or its page says open source). It decides
    nothing; the page shows it and waits for the owner. True when the suggestion is new."""
    if not node_id.startswith('projects/'):
        raise ValueError(f'{node_id!r} is not a project')
    path = _path(root, node_id)
    config = parse_policy(path.read_text(encoding='utf-8'), source=str(path))[0] if path.exists() else {}
    if config.get('public') or config.get('public_suggested') == why:
        return False
    _edit(root, node_id, lambda config: config.update(public_suggested=why))
    return True
