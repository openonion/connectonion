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
KIND_FIELDS = ('audience', 'reach', 'store_level', 'last_seen')


def _one(compiled: dict, node_id: str) -> dict:
    node = compiled['nodes'][node_id]
    edges = [{'rel': edge['rel'], 'other': edge['to'] if edge['from'] == node_id else edge['from'],
              'out': edge['from'] == node_id, 'verified': edge['verified'] in nodes.VERIFIED}
             for edge in compiled['edges'] if node_id in (edge['from'], edge['to'])]
    problems = [{'field': problem['field'], 'entry': problem['entry'], 'why': problem['why']}
                for problem in compiled['problems'] if problem['node'] == node_id]
    opened = [{'topic': entry.get('topic', ''), 'level': entry.get('level', 'personal'), 'at': entry.get('at', '')}
              for entry in node['open']]
    # One row per topic, in the one state the owner chose for it. What the night suggests could flow by itself
    # decides nothing: it is listed as proposed, waiting for his choice.
    topics = ([{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'mode': 'auto', 'at': entry.get('at', '')}
               for entry in node['open']]
              + [{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'mode': 'ask', 'by': entry.get('by', nodes.OWNER)}
                 for entry in node.get('ask', [])]
              + [{'topic': term, 'tags': [term], 'mode': 'never'} for term in node['never']]
              + [{'topic': entry.get('topic', ''), 'tags': entry.get('tags', []), 'mode': 'proposed',
                  **({'why': entry['why']} if entry.get('why') else {})} for entry in node.get('suggest', [])])
    policy = {
        'level': node['level'], 'never': list(node['never']), 'autonomy': node.get('autonomy', 'draft'),
        'open': opened, 'topics': topics, 'edges': edges, 'problems': problems,
    }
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


def policies(root: Path) -> dict:
    """{page path: policy} for every person, organisation, agent and device that has a compiled node."""
    compiled = nodes.index(root)
    waiting = _waiting(root)
    return {node_id + '.md': {**_one(compiled, node_id), 'waiting': waiting.get(node_id, 0)}
            for node_id in compiled['nodes'] if node_id.split('/', 1)[0] in SHOWN}


def stubs(root: Path, have: set) -> list[dict]:
    """A record for each agent or device that has a policy file and no page yet, so the list shows it."""
    found = []
    for node_id in nodes.index(root)['nodes']:
        folder, slug = node_id.split('/', 1)
        if folder not in ('agents', 'devices') or node_id + '.md' in have:
            continue
        title = slug.replace('-', ' ').replace('_', ' ').strip().title() or slug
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
    with maintenance_lock(root):
        if action == 'lift':
            nodes.set_never(root, node_id, topic, lifted=True)
        else:
            known = [str(tag) for tag in tags or [] if isinstance(tag, str)][:12]
            nodes.set_topic(root, node_id, topic, known or [topic], mode)
        compiled = nodes.compile(root)
    return {'page': page, 'policy': {**_one(compiled, node_id), 'waiting': _waiting(root).get(node_id, 0)}}


def night_changes(root: Path) -> dict | None:
    """What the last night changed in the policies (`.state/policy-changes.json`, rem/policy_stage.py): per
    counterpart, what now flows by itself, what waits for the owner and what waits for someone else."""
    from .files import read_json, state_path
    report = read_json(state_path(root, 'policy-changes.json'), None)
    if not isinstance(report, dict) or not report.get('policies'):
        return None
    import re
    from .policy import _name
    keys = ('flows_by_itself', 'waits_for_you', 'waits_for_others')
    # The night's line names the other approver by node id; the owner reads the name on that node's page.
    named = lambda item: re.sub(r'\(((?:%s)/[^)\s]+)\)' % '|'.join(SHOWN), lambda found: f'({_name(root, found.group(1))})', str(item))
    return {'at': report.get('at', ''), 'policies': [
        {'page': row['node'] + '.md', **{key: [named(item) for item in row.get(key, [])] for key in keys}}
        for row in report['policies'] if isinstance(row, dict) and str(row.get('node', '')).split('/', 1)[0] in SHOWN]}
