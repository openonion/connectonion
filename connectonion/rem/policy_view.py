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
    policy = {
        'level': node['level'], 'never': list(node['never']), 'autonomy': node.get('autonomy', 'draft'),
        'open': [{'topic': entry.get('topic', ''), 'level': entry.get('level', 'personal'), 'at': entry.get('at', '')}
                 for entry in node['open']],
        'problems': [{'field': problem['field'], 'entry': problem['entry'], 'why': problem['why']}
                     for problem in compiled['problems'] if problem['node'] == node_id],
        'edges': edges,
    }
    if node['kind'] in ('agent', 'device'):
        reached, _ = flow.audience(compiled, [node_id])
        policy['reaches'] = [other for other in reached if other != node_id]
        policy.update({key: node[key] for key in KIND_FIELDS if key in node})
    return policy


def policies(root: Path) -> dict:
    """{page path: policy} for every person, organisation, agent and device that has a compiled node."""
    compiled = nodes.index(root)
    return {node_id + '.md': _one(compiled, node_id) for node_id in compiled['nodes']
            if node_id.split('/', 1)[0] in SHOWN}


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


def editable(page, action, words) -> bool:
    """Is this an edit the page offers: a never line added or lifted, in a short sentence, on a node the reader shows."""
    if not (isinstance(page, str) and isinstance(words, str) and action in ('never', 'lift')):
        return False
    folder, _, name = page.partition('/')
    return (folder in SHOWN and name.endswith('.md') and '/' not in name and not name.startswith('.')
            and 0 < len(' '.join(words.split())) <= 200)


def edit(root: Path, page: str, action: str, words: str) -> dict:
    """The owner's sentence on a page: never mention this to them, or lift a line he wrote before."""
    if not editable(page, action, words):
        raise RemError('Expected a person, organisation, agent or device page, action never or lift, and a short sentence')
    node_id = page[:-3]
    with maintenance_lock(root):
        nodes.set_never(root, node_id, ' '.join(words.split()), lifted=action == 'lift')
        compiled = nodes.compile(root)
    return {'page': page, 'policy': _one(compiled, node_id)}
