"""Each counterpart's policy, as the owner's own reader shows it (#3542).

The policy is the file beside the page (`people/li.policy.md`, network/trust/nodes.py); what counts is the index
compiled from it (`.state/subjects.json`). This module only reads that index into the shape the page draws, and
takes the one edit the page offers: the owner's own "never mention this" sentence, added or lifted.

A node with no policy file gets nothing, so its page draws no empty section. An agent or a device the night wrote
a policy for before anyone wrote its page still lists, under a name made from its file name.
"""

from datetime import datetime, timezone
from pathlib import Path

from ..network.trust import flow, nodes
from .files import RemError, maintenance_lock

SHOWN = {'people': 'person', 'orgs': 'organisation', 'agents': 'agent', 'devices': 'device'}
# What an agent's or a device's own file says about it, beyond the shared fields.
KIND_FIELDS = ('audience', 'reach', 'store_level', 'last_seen', 'name', 'this_machine')


def _one(compiled: dict, node_id: str) -> dict:
    node = compiled['nodes'][node_id]
    edges = [{'rel': edge['rel'], 'other': edge['to'] if edge['from'] == node_id else edge['from'],
              'out': edge['from'] == node_id, 'verified': edge['verified'] in nodes.VERIFIED}
             for edge in compiled['edges'] if node_id in (edge['from'], edge['to'])]
    problems = [{'field': problem['field'], 'entry': problem['entry'], 'why': problem['why']}
                for problem in compiled['problems'] if problem['node'] == node_id]
    opened = [{'topic': entry.get('topic', ''), 'level': entry.get('level', 'personal'), 'at': entry.get('at', '')}
              for entry in node['open']]
    # One row per topic, and `mode` says which of five things it is, so the page never has to infer it:
    # `auto`, `ask`, `never` are his choices. `known` is a topic he already discusses with them (the night read
    # it from a send of his): they know it, and REM does not send on it by itself. `suggested` is the night's
    # idea with nothing behind it yet. The last two wait for his choice and show none selected.
    topics = ([{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'at': entry.get('at', ''),
                'mode': 'auto' if entry.get('by') == 'owner' else 'known'}
               for entry in node['open']]
              + [{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'mode': 'ask', 'by': entry.get('by', nodes.OWNER)}
                 for entry in node.get('ask', [])]
              + [{'topic': term, 'tags': [term], 'mode': 'never'} for term in node['never']]
              + [{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'mode': 'suggested',
                  **({'why': entry['why']} if entry.get('why') else {})} for entry in node.get('suggest', [])])
    # On the line where it first appeared, whatever he has changed it to since; a topic the file's `order`
    # does not know (a hand-edited file) keeps its place after the others.
    place = {topic.casefold(): index for index, topic in enumerate(node.get('order', []))}
    topics.sort(key=lambda row: place.get(row['topic'].casefold(), len(place)))
    policy = {
        'level': node['level'], 'never': list(node['never']), 'autonomy': node.get('autonomy', 'draft'),
        'open': opened, 'topics': topics, 'edges': edges, 'problems': problems,
    }
    # A machine nobody claimed: the page asks whose it is, because until then everything stored there asks.
    if node['kind'] == 'device' and not any(edge['rel'] == 'belongs_to' and edge['out'] for edge in edges):
        policy['unclaimed'] = True
    if node['kind'] == 'agent':
        policy['handed'] = True   # filled by `policies`, which reads the record once for every agent
    if node['kind'] in ('agent', 'device'):
        reached, _ = flow.audience(compiled, [node_id])
        policy['reaches'] = [other for other in reached if other != node_id]
        policy.update({key: node[key] for key in KIND_FIELDS if key in node})
    return policy


def _waiting(root: Path) -> dict:
    """{node id: how many flows to it are waiting for an answer}."""
    counts = {}
    for row in flow.pending(root):
        for node_id in {*row.get('to', []), *row.get('reached', [])}:
            counts[node_id] = counts.get(node_id, 0) + 1
    return counts


def _body(root: Path, node_id: str) -> str:
    """What the night wrote about this counterpart, for the owner to read above his choices."""
    path = nodes._path(root, node_id)
    return nodes.parse_policy(path.read_text(encoding='utf-8'), source=str(path))[1].strip() if path.exists() else ''


def policies(root: Path) -> dict:
    """{page path: policy} for every person, organisation, agent and device that has a compiled node."""
    compiled = nodes.index(root)
    waiting = _waiting(root)
    found = {node_id + '.md': {**_one(compiled, node_id), 'body': _body(root, node_id), 'waiting': waiting.get(node_id, 0)}
             for node_id in compiled['nodes'] if node_id.split('/', 1)[0] in SHOWN}
    # What each agent was handed, newest first: an agent page that says only "it works for you" says nothing.
    from ..network.trust import record
    hands = [row for row in record.rows(root) if row.get('flow') == 'hand' and row.get('outcome') == 'allow']
    for page, policy in found.items():
        if policy.pop('handed', None):
            policy['handed'] = [{'at': row['at'], 'title': row['what'][0].get('title', '')}
                                for row in reversed(hands) if page[:-3] in row.get('to', [])][:5]
    return found


def project(compiled: dict, page: str) -> dict:
    """A project page's policy: whether the owner said it is public and how that flows, or the night's reason
    to think it is. Every project page has it, since any of them may be the one he opens next."""
    node = compiled['nodes'].get(page[:-3], {})
    return {'project': True, 'public': (node.get('public') or {}).get('mode'), 'suggested': node.get('public_suggested')}


def public_projects(root: Path) -> list[dict]:
    """The projects whose public content flows by itself, for the line on a person's page that says why a
    reply went to them with no topic of theirs behind it."""
    from .policy import _name
    return [{'page': node_id + '.md', 'title': _name(root, node_id)}
            for node_id, node in sorted(nodes.index(root)['nodes'].items())
            if node['kind'] == 'project' and (node.get('public') or {}).get('mode') == 'auto']


def unwritten() -> dict:
    """The policy of a person or organisation nobody wrote one for: a stranger, nothing open, nothing asked.
    The page still has the section, because that is where the owner makes his first choice for them."""
    return {'level': 'stranger', 'never': [], 'autonomy': 'draft', 'open': [], 'topics': [], 'edges': [],
            'problems': [], 'body': '', 'waiting': 0, 'unwritten': True}


def stubs(root: Path, have: set) -> list[dict]:
    """A record for each agent or device that has a policy file and no page yet, so the list shows it."""
    found = []
    for node_id in nodes.index(root)['nodes']:
        folder, slug = node_id.split('/', 1)
        if folder not in ('agents', 'devices') or node_id + '.md' in have:
            continue
        # The name as it was given (a server's, as typed in `co server add`); a slug is only the file's name.
        title = str(nodes.index(root)['nodes'][node_id].get('name') or '') or slug.replace('-', ' ').replace('_', ' ').strip().title() or slug
        updated = datetime.fromtimestamp((Path(root) / (node_id + nodes.SUFFIX)).stat().st_mtime, timezone.utc)
        found.append({'path': node_id + '.md', 'category': folder, 'title': title, 'text': f'# {title}\n',
                      'updated': updated.isoformat(timespec='seconds'), 'policy_only': True})
    return found


def services(root: Path) -> list[dict]:
    """The services the notebook's content is processed by: listed under Devices, not a category of their own."""
    compiled = nodes.index(root)
    return [{'node': node_id, 'title': node_id.split('/', 1)[1].replace('-', ' ').title(),
             **{key: node[key] for key in ('purpose', 'retention', 'process_level') if key in node}}
            for node_id, node in sorted(compiled['nodes'].items()) if node['kind'] == 'service']


def editable(page, action, words, mode=None) -> bool:
    """Is this an edit the page offers: one topic set to flow by itself, ask first or never, or a never line lifted,
    in a short sentence, on a node the reader shows."""
    if not (isinstance(page, str) and isinstance(words, str)):
        return False
    if action == 'public':   # a project's public content: 自动 / 先问我 / 不提
        return page.startswith('projects/') and page.endswith('.md') and '/' not in page[9:] and mode in nodes.PUBLIC_MODES
    if action == 'owner':   # 我的 / 别人的, on a device page
        return page.startswith('devices/') and page.endswith('.md') and '/' not in page[8:] and mode in ('mine', 'other')
    if not (action == 'lift' and mode is None or action == 'topic' and mode in nodes.MODES):
        return False
    folder, _, name = page.partition('/')
    return (folder in SHOWN and name.endswith('.md') and '/' not in name and not name.startswith('.')
            and 0 < len(' '.join(words.split())) <= 200)


def edit(root: Path, page: str, action: str, words: str, mode: str = None, tags: list = None) -> dict:
    """The owner's choice for one topic and one counterpart, in his own words. Nothing is guessed from the
    sentence: the mode is the choice he tapped."""
    if not editable(page, action, words, mode):
        raise RemError('Expected a person, organisation, agent or device page, a short sentence, '
                       'and a choice: auto, ask or never')
    node_id, topic = page[:-3], ' '.join(words.split())
    if action == 'public':
        with maintenance_lock(root):
            nodes.set_public(root, node_id, mode)
            return {'page': page, 'policy': project(nodes.compile(root), page)}
    with maintenance_lock(root):
        if action == 'owner':
            nodes.set_owner(root, node_id, mine=mode == 'mine')
        elif action == 'lift':
            nodes.set_never(root, node_id, topic, lifted=True)
        else:
            known = [str(tag) for tag in tags or [] if isinstance(tag, str)][:12]
            nodes.set_topic(root, node_id, topic, known or [topic], mode)
        compiled = nodes.compile(root)
    return {'page': page, 'policy': {**_one(compiled, node_id), 'body': _body(root, node_id),
                                     'waiting': _waiting(root).get(node_id, 0)}}


def night_changes(root: Path) -> dict | None:
    """What the last night changed in the policies (`.state/policy-changes.json`, rem/policy_stage.py): per
    counterpart, what now flows by itself, what waits for the owner and what waits for someone else."""
    from .files import read_json, state_path
    report = read_json(state_path(root, 'policy-changes.json'), None)
    # A project the night thinks is public waits for his choice: said here once, until he chooses on its page.
    waiting = [{'page': node_id + '.md', 'suggested_public': True} for node_id, node in sorted(nodes.index(root)['nodes'].items())
               if node['kind'] == 'project' and node.get('public_suggested') and not node.get('public')]
    # What the night learned from the owner's own answers to his agents (rem/answers.py): it answers for him now.
    from .answers import learned_lately
    rules = learned_lately(root)
    if not isinstance(report, dict) or not report.get('policies'):
        return ({'at': '', 'policies': [], 'projects': waiting, **({'rules': rules} if rules else {})}
                if waiting or rules else None)
    import re
    from .policy import _name
    keys = ('flows_by_itself', 'discussed', 'waits_for_you', 'waits_for_others')
    # The night's line names the other approver by node id; the owner reads the name on that node's page.
    named = lambda item: re.sub(r'\(((?:%s)/[^)\s]+)\)' % '|'.join(SHOWN), lambda found: f'({_name(root, found.group(1))})', str(item))
    return {'at': report.get('at', ''), 'projects': waiting, **({'rules': rules} if rules else {}), 'policies': [
        {'page': row['node'] + '.md', **{key: [named(item) for item in row.get(key, [])] for key in keys}}
        for row in report['policies'] if isinstance(row, dict) and str(row.get('node', '')).split('/', 1)[0] in SHOWN
        # A counterpart whose file changed only in its body has nothing to say here: a name over no line read as a fault.
        and any(row.get(key) for key in keys)]}
