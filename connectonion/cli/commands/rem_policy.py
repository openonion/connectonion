"""
Purpose: `co rem policy`: read and maintain each counterpart's policy file from the terminal
LLM-Note:
  Dependencies: imports from [network.trust.nodes, network.trust.flow, network.trust.record, rem.files.RemError] | imported by [rem_commands.py] | tested by [tests/e2e/cli/test_rem_policy.py]
  Data flow: co rem policy VERB → one function here (root → value) → rem_commands._handle prints it with its Next line
  State/Effects: every change edits one NODE.policy.md and compiles .state/subjects.json; topic/never/level also append the owner's row; listing/show compile first when a file changed by hand
  Integration: exposes listing, show, flows, settled, write, open_topic, ask, topic, flows_by_itself, compile, never, level | help pages in rem_help.md | docs/rem-policy.md

Every function returns the value `--json` prints; `text()` turns the same value into the lines a terminal
shows, so the two cannot say different things. A refusal from the trust layer (ValueError) is the command's
own refusal (RemError), with the command that finds what was missing.
"""

from datetime import datetime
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
    # A project has a policy file too, but it is a subject, not someone a topic is opened to: these verbs are
    # for counterparts. Its one choice (is what is public about it public?) is made on its page.
    if node_id.startswith('projects/'):
        raise _refused(ValueError(f'{node_id!r} is not a node these commands write: a project is not a counterpart. '
                                  'Whether its public content flows is chosen on its page in the reader'))
    return node_id


def _now(root: Path) -> dict:
    """The index as the files are now. A file edited by hand since the last compile is compiled first, so nobody
    has to remember a command for it. A notebook with no policy file is only read."""
    built = Path(root) / '.state' / 'subjects.json'
    files = nodes.files(root)
    if not files and not built.exists():
        return nodes.index(root)
    at = built.stat().st_mtime_ns if built.exists() else 0
    if len(files) != len(nodes.index(root)['nodes']) or any(path.stat().st_mtime_ns > at for path in files):
        return nodes.compile(root)
    return nodes.index(root)


def settled(root: Path, value: dict) -> dict:
    """What a write did, in force at once, with what the compile refused about that node."""
    return {**value, 'problems': [row for row in nodes.compile(root)['problems'] if row['node'] == value['node']]}


def listing(root: Path) -> dict:
    compiled = _now(root)
    rows = [{'node': node_id, 'kind': node['kind'], 'level': node['level'],
             'open': len(node['open']), 'ask': len(node.get('ask', [])), 'suggested': len(node.get('suggest', [])),
             'never': len(node['never'])}
            for node_id, node in sorted(compiled['nodes'].items())]
    return {'nodes': rows, 'problems': compiled['problems'],
            'compiled': (Path(root) / '.state' / 'subjects.json').exists()}


def show(root: Path, node_id: str) -> dict:
    node_id = _node(root, node_id)
    compiled = _now(root)
    node = compiled['nodes'].get(node_id)
    if node is None:
        raise RemError(f'{node_id} has no policy file; `co rem policy show` lists the nodes that do')
    reached, doubts = flow.audience(compiled, [node_id])
    return {'node': node_id, 'file': str(nodes._path(root, node_id)), **node,
            'identities': sorted(key for key, found in compiled['identities'].items() if found['node'] == node_id),
            'edges': [edge for edge in compiled['edges'] if node_id in (edge['from'], edge['to'])],
            'reaches': reached, 'doubts': doubts,
            'problems': [row for row in compiled['problems'] if row['node'] == node_id]}


def flows(root: Path, to: str = '', owner: bool = False, last: int = 50, pending: bool = False) -> list[dict]:
    target = _node(root, to) if to else ''
    rows = flow.pending(root) if pending else record.rows(root)
    rows = [row for row in rows
            if (not target or target in row.get('to', [])) and (not owner or row.get('decided_by') == 'owner')]
    if pending:
        # Who answers it and until when: an ask nobody answers in 24 hours is a deny.
        rows = [{**row, 'approver': row.get('approver', nodes.OWNER),
                 'expires': (datetime.strptime(row['at'], '%Y-%m-%dT%H:%M:%SZ') + flow.ASK_EXPIRES).strftime('%Y-%m-%dT%H:%M:%SZ')}
                for row in rows]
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


def _topic(topic: str) -> str:
    if not topic.strip() or topic.strip().casefold() in ('everything', 'all', 'anything'):
        raise RemError('A topic is one subject in a few words, never "everything". Nothing was written')
    return topic.strip()


def open_topic(root: Path, node_id: str, topic: str, tags, level: str, evidence: str, why: str = '') -> dict:
    """With evidence: open the topic. Without: record REM's suggestion, which waits for the owner's choice."""
    node_id, topic = _node(root, node_id), _topic(topic)
    if not evidence:
        already = nodes.add_suggest(root, node_id, topic, list(tags), why)
        return {'node': node_id, 'suggested': topic, 'already': already}
    try:
        nodes.add_open(root, node_id, topic.strip(), list(tags), level, evidence)
    except ValueError as error:
        raise _refused(error, f'candidate rows: `co rem policy show {node_id} --flows --owner`') from None
    return {'node': node_id, 'opened': topic.strip(), 'tags': sorted({tag.casefold() for tag in tags}),
            'level': level, 'evidence': evidence}


def ask(root: Path, node_id: str, topic: str, tags, by: str, seen: str = '') -> dict:
    node_id, topic = _node(root, node_id), _topic(topic)
    by = by if by == nodes.OWNER else _node(root, by)
    return {'node': node_id, 'ask': topic, 'by': by, 'already': nodes.add_ask(root, node_id, topic, list(tags), by, seen)}


def topic(root: Path, node_id: str, name: str, tags, mode: str, by: str) -> dict:
    node_id, name = _node(root, node_id), _topic(name)
    by = by if by == nodes.OWNER else _node(root, by)
    try:
        nodes.set_topic(root, node_id, name, list(tags), mode, by)
    except ValueError as error:
        raise _refused(error) from None
    return {'node': node_id, 'topic': name, 'mode': mode, 'by': by, 'now': flows_by_itself(nodes.compile(root), node_id)}


def flows_by_itself(compiled: dict, node_id: str) -> dict:
    """One node in the owner's three words: what flows by itself, what waits for him, what waits for someone else."""
    node = compiled['nodes'][node_id]
    asks = node.get('ask', [])
    return {'auto': [entry['topic'] for entry in node['open'] if entry.get('by') == 'owner'],
            'discussed': [entry['topic'] for entry in node['open'] if entry.get('by') != 'owner'],
            'waits_for_you': [entry['topic'] for entry in asks if entry.get('by', nodes.OWNER) == nodes.OWNER]
                             + [entry['topic'] + ' (REM suggests)' for entry in node.get('suggest', [])],
            'waits_for_others': [f"{entry['topic']} ({entry['by']})" for entry in asks
                                 if entry.get('by', nodes.OWNER) != nodes.OWNER],
            'never': node['never']}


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


def _did(verb: str, value: dict) -> str:
    """What an agent's write did, in one line."""
    if verb == 'write':
        return f"{'Wrote' if value['changed'] else 'Unchanged:'} {value['file']}"
    if verb == 'open' and 'suggested' in value:
        return (f"Suggested \"{value['suggested']}\" for {value['node']}; it opens nothing until the owner chooses"
                if not value['already'] else
                f"Not suggested: {value['node']} already has \"{value['suggested']}\" under {value['already']}")
    if verb == 'ask':
        return (f"Ask first: \"{value['ask']}\" to {value['node']}, approver {value['by']}" if not value['already'] else
                f"Unchanged: {value['node']} already has \"{value['ask']}\" under {value['already']}; the owner's choice stands")
    return f"Opened \"{value['opened']}\" to {value['node']} ({value['level']}), on the evidence of {value['evidence']}"


def text(verb: str, value) -> str:
    """The same value `--json` returns, as the lines a terminal shows."""
    if verb in ('write', 'open', 'ask'):
        return '\n'.join([_did(verb, value), *_problems(value['problems'])])
    if verb == 'list':
        if not value['nodes']:
            return 'No node has a policy file yet. The night writes them for whoever had activity that day.'
        lines = [f"{row['node']}  {row['kind']}  {row['level']}  open {row['open']}  ask {row['ask']}  "
                 f"suggested {row['suggested']}  never {row['never']}" for row in value['nodes']]
        return '\n'.join([*lines, *_problems(value['problems'])])
    if verb == 'show':
        opened = [f"  {entry['topic']}  [{', '.join(entry.get('tags', []))}]  {entry.get('level', 'personal')}"
                  f"  evidence {entry['evidence']}" for entry in value['open']]
        edges = [f"  {edge['from']} {edge['rel']} {edge['to']}  ({edge['verified']})" for edge in value['edges']]
        return '\n'.join([
            f"{value['node']}  {value['kind']}  {value['level']}", f"file: {value['file']}",
            'identities: ' + (', '.join(value['identities']) or 'none'),
            'never: ' + (', '.join(value['never']) or 'nothing'),
            'open (flows by itself):' + ('' if opened else ' nothing yet'), *opened,
            *(f"ask first: {entry['topic']}  [{', '.join(entry.get('tags', []))}]  approver {entry.get('by', nodes.OWNER)}"
              for entry in value.get('ask', [])),
            *(f"REM suggests, waiting for your choice: {entry['topic']}  [{', '.join(entry.get('tags', []))}]"
              + (f"  ({entry['why']})" if entry.get('why') else '') for entry in value.get('suggest', [])),
            'edges:' + ('' if edges else ' none'), *edges,
            'reaches: ' + ', '.join(value['reaches']),
            *(f'doubt: {doubt}' for doubt in value['doubts']), *_problems(value['problems'])])
    if verb == 'flows':
        if not value:
            return 'No rows.'
        return '\n'.join(f"{row['id']}  {row['at']}  {row['flow']}  {row.get('outcome', '')}  {row.get('decided_by', '')}  "
                         f"{', '.join(row.get('to', []))}  {'; '.join(fact.get('title', '') for fact in row.get('what', []))}"
                         + (f"  approver {row['approver']}  expires {row['expires']}" if 'expires' in row else '')
                         for row in value)
    if verb == 'topic':
        now = value['now']
        return '\n'.join([f"{value['node']}: \"{value['topic']}\" is {value['mode']}"
                          + (f" (approver {value['by']})" if value['mode'] == 'ask' else ''),
                          'Flows by itself: ' + (', '.join(now['auto']) or 'nothing'),
                          'Already discussed: ' + (', '.join(now['discussed']) or 'nothing'),
                          'Waits for you: ' + (', '.join(now['waits_for_you']) or 'nothing'),
                          'Waits for someone else: ' + (', '.join(now['waits_for_others']) or 'nothing'),
                          'Never: ' + (', '.join(now['never']) or 'nothing')])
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
