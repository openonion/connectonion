"""
Purpose: `co rem policy`: read and maintain each counterpart's policy file from the terminal
LLM-Note:
  Dependencies: imports from [network.trust.nodes, network.trust.flow, network.trust.record, rem.files.RemError] | imported by [rem_commands.py] | tested by [tests/e2e/cli/test_rem_policy.py]
  Data flow: co rem policy VERB → one function here (root → value) → rem_commands._handle prints it with its Next line
  State/Effects: write/open edit one NODE.policy.md; never/level also append the owner's row and compile; compile rewrites .state/subjects.json
  Integration: exposes listing, show, flows, write, open_topic, compile, never, level | help pages in rem_help.md | docs/rem-policy.md

Every function returns the value `--json` prints; `text()` turns the same value into the lines a terminal
shows, so the two cannot say different things. A refusal from the trust layer (ValueError) is the command's
own refusal (RemError), with the command that finds what was missing.
"""

from pathlib import Path

from ...network.trust import flow, nodes, record
from ...rem.files import RemError


def _refused(error: ValueError, hint: str = '') -> RemError:
    return RemError(str(error) + (f'; {hint}' if hint else ''))


def _node(root: Path, node_id: str) -> str:
    """The node as the files spell it: `people/mira-osei`, with a pasted `.md` or `.policy.md` dropped."""
    node_id = node_id.strip().removesuffix(nodes.SUFFIX).removesuffix('.md')
    try:
        nodes._path(root, node_id)
    except ValueError as error:
        raise _refused(error) from None
    return node_id


def listing(root: Path) -> dict:
    compiled = nodes.index(root)
    files = {node.id for node in nodes.load(root)}
    rows = [{'node': node_id, 'kind': node['kind'], 'level': node['level'],
             'open': len(node['open']), 'never': len(node['never'])}
            for node_id, node in sorted(compiled['nodes'].items())]
    return {'nodes': rows, 'problems': compiled['problems'],
            'compiled': (Path(root) / '.state' / 'subjects.json').exists(),
            'not_compiled': sorted(files - set(compiled['nodes']))}


def show(root: Path, node_id: str) -> dict:
    node_id = _node(root, node_id)
    compiled = nodes.index(root)
    node = compiled['nodes'].get(node_id)
    if node is None:
        exists = nodes._path(root, node_id).exists()
        raise RemError(f'{node_id} has a policy file that was not compiled yet; run `co rem policy compile`' if exists
                       else f'{node_id} has no policy file; `co rem policy list` shows the nodes that do')
    reached, doubts = flow.audience(compiled, [node_id])
    return {'node': node_id, 'file': str(nodes._path(root, node_id)), **node,
            'identities': sorted(key for key, found in compiled['identities'].items() if found['node'] == node_id),
            'edges': [edge for edge in compiled['edges'] if node_id in (edge['from'], edge['to'])],
            'reaches': reached, 'doubts': doubts,
            'problems': [row for row in compiled['problems'] if row['node'] == node_id]}


def flows(root: Path, to: str = '', owner: bool = False, last: int = 50) -> list[dict]:
    target = _node(root, to) if to else ''
    rows = [row for row in record.rows(root)
            if (not target or target in row.get('to', [])) and (not owner or row.get('decided_by') == 'owner')]
    return rows[-last:]


def _edge(text: str) -> dict:
    rel, _, to = text.partition(':')
    if not to:
        raise RemError(f'--edge is REL:NODE, e.g. acts_for:people/mira-osei, not {text!r}')
    return {'rel': rel, 'to': to}


def write(root: Path, node_id: str, body: str, identities=(), edges=(), seen: str = '') -> dict:
    node_id = _node(root, node_id)
    if not body.strip():
        raise RemError('The body is empty: pass --body-file FILE or pipe the body in. Nothing was written')
    kind = {'mail': 'email', '0x': 'agent'}
    try:
        changed = nodes.write_body(
            root, node_id, body,
            identities=[{'id': identity, 'seen': seen,
                         'type': next((name for prefix, name in kind.items() if identity.casefold().startswith(prefix)),
                                      identity.partition(':')[0] if ':' in identity else 'unknown')}
                        for identity in identities],
            edges=[{**_edge(edge), 'seen': seen} for edge in edges])
    except ValueError as error:
        raise _refused(error) from None
    return {'node': node_id, 'file': str(nodes._path(root, node_id)), 'changed': changed}


def open_topic(root: Path, node_id: str, topic: str, tags, level: str, evidence: str) -> dict:
    node_id = _node(root, node_id)
    if not topic.strip() or topic.strip().casefold() in ('everything', 'all', 'anything'):
        raise RemError('An open entry names one topic in a few words, never "everything". Nothing was opened')
    try:
        nodes.add_open(root, node_id, topic.strip(), list(tags), level, evidence)
    except ValueError as error:
        raise _refused(error, f'candidate rows: `co rem policy flows --owner --to {node_id}`') from None
    return {'node': node_id, 'opened': topic.strip(), 'tags': sorted({tag.casefold() for tag in tags}),
            'level': level, 'evidence': evidence}


def compile(root: Path) -> dict:
    compiled = nodes.compile(root)
    return {'nodes': len(compiled['nodes']), 'identities': len(compiled['identities']),
            'edges': len(compiled['edges']), 'problems': compiled['problems']}


def never(root: Path, node_id: str, words: str, lift: bool) -> dict:
    node_id = _node(root, node_id)
    if not words.strip():
        raise RemError('Say what is never mentioned, in a word or a short phrase. Nothing was changed')
    nodes.set_never(root, node_id, words, lifted=lift)
    return {'node': node_id, 'lifted' if lift else 'never': words.strip(),
            'in_force': nodes.compile(root)['nodes'][node_id]['never']}


def level(root: Path, node_id: str, value: str) -> dict:
    node_id = _node(root, node_id)
    try:
        nodes.set_level(root, node_id, value)
    except ValueError as error:
        raise _refused(error) from None
    return {'node': node_id, 'level': nodes.compile(root)['nodes'][node_id]['level'], 'set': value}


def _problems(rows: list) -> list[str]:
    if not rows:
        return []
    return ['', 'Problems (refused by the last compile):',
            *(f"  {row['node']}  {row['field']}  {row['entry']}: {row['why']}" for row in rows)]


def text(verb: str, value) -> str:
    """The same value `--json` returns, as the lines a terminal shows."""
    if verb == 'list':
        if not value['nodes'] and not value['not_compiled']:
            return 'No node has a policy file yet. The night writes them for whoever had activity that day.'
        lines = [f"{row['node']}  {row['kind']}  {row['level']}  open {row['open']}  never {row['never']}"
                 for row in value['nodes']]
        if value['not_compiled']:
            lines += ['', 'Not compiled yet: ' + ', '.join(value['not_compiled'])]
        return '\n'.join([*lines, *_problems(value['problems'])])
    if verb == 'show':
        opened = [f"  {entry['topic']}  [{', '.join(entry.get('tags', []))}]  {entry.get('level', 'personal')}"
                  f"  evidence {entry['evidence']}" for entry in value['open']]
        edges = [f"  {edge['from']} {edge['rel']} {edge['to']}  ({edge['verified']})" for edge in value['edges']]
        return '\n'.join([
            f"{value['node']}  {value['kind']}  {value['level']}", f"file: {value['file']}",
            'identities: ' + (', '.join(value['identities']) or 'none'),
            'never: ' + (', '.join(value['never']) or 'nothing'),
            'open:' + ('' if opened else ' nothing yet'), *opened,
            'edges:' + ('' if edges else ' none'), *edges,
            'reaches: ' + ', '.join(value['reaches']),
            *(f'doubt: {doubt}' for doubt in value['doubts']), *_problems(value['problems'])])
    if verb == 'flows':
        if not value:
            return 'No rows.'
        return '\n'.join(f"{row['id']}  {row['at']}  {row['flow']}  {row.get('outcome', '')}  {row.get('decided_by', '')}  "
                         f"{', '.join(row.get('to', []))}  {'; '.join(fact.get('title', '') for fact in row.get('what', []))}"
                         for row in value)
    if verb == 'write':
        return f"{'Wrote' if value['changed'] else 'Unchanged:'} {value['file']}"
    if verb == 'open':
        return f"Opened \"{value['opened']}\" to {value['node']} ({value['level']}), on the evidence of {value['evidence']}"
    if verb == 'compile':
        return '\n'.join([f"Compiled {value['nodes']} nodes, {value['identities']} identities, {value['edges']} relations",
                          *_problems(value['problems'])])
    if verb == 'never':
        word = 'Lifted' if 'lifted' in value else 'Never to'
        return (f"{word} {value['node']}: {value.get('lifted') or value['never']}\n"
                f"In force: {', '.join(value['in_force']) or 'nothing'}")
    return f"{value['node']} is {value['level']}" + (
        f" (asked for {value['set']}: a notebook grants at most whitelisted until an identity is verified)"
        if value['set'] != value['level'] else '')
