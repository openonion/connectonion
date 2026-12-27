"""
Purpose: Who may read a project: one entry per reader in the project's own policy file, each backed by a decision in the record
LLM-Note:
  Dependencies: imports from [record; lazily nodes] | imported by [nodes.py, rem/project_share.py, rem/approvals.py] | tested by [tests/unit/test_project_share.py]
  Data flow: `co project share` → a `share` row (allow, ask or deny) → the owner's `answer` row when it was an ask → standing() → grant() writes projects/<name>.policy.md
  State/Effects: grant() and stop() rewrite one policy file and compile; stop() appends a `share` row. standing() and backed() only read
  Integration: exposes ref, standing, backed, grant, stop | #4153, DD-082

A project's policy uses the field every policy file has: `flow.open`. On a person's file an entry is a topic that
flows to them. On a project's file it is someone who may read the project:

    ---
    kind: project
    flow:
      open:
        - {topic: people/fern, evidence: f-20261225-8, at: "2026-12-25T09:30:00Z"}
    ---

As on every policy file, the line alone opens nothing. `evidence` has to name the row that settled it, and that row
has to be the last word on this reader and this project, so a line put back by hand after a stop stays closed.
"""

from pathlib import Path

from . import record

FLOW = 'share'


def ref(project: str, who: str) -> str:
    """What the rows about one reader of one project are filed under. Both are node ids."""
    return f'decision:share:{project}:{who}'


def standing(rows: list, project: str, who: str) -> tuple[str, dict]:
    """('yes' | 'no' | 'waiting' | 'none', the row that settled it).

    'no' is a person's no and it stands. A no by rule or by a policy, an ask that expired and an access that was
    taken away are 'none': the next `share` decides afresh.
    """
    last = next((row for row in reversed(rows) if row['flow'] == FLOW and row.get('ref') == ref(project, who)), None)
    if last is None:
        return 'none', {}
    if last['outcome'] == 'ask':
        said = next((row for row in rows if row['flow'] == 'answer' and row.get('ref') == last['id']), None)
        if said is None:
            return 'waiting', last
        if said['outcome'] == 'deny':
            return ('none', {}) if said['decided_by'] == 'rule' else ('no', said)
        return 'yes', said
    return ('yes', last) if last['outcome'] == 'allow' else ('none', {})


def backed(rows: list, project: str, entries: list, problems: list) -> list:
    """The entries of a project's policy that count, each with who decided it."""
    kept = []
    for entry in entries:
        said, row = standing(rows, project, entry.get('topic', ''))
        if said == 'yes' and entry.get('evidence') == row['id']:
            kept.append({**entry, 'by': row['decided_by']})
        else:
            problems.append({'node': project, 'field': 'flow.open', 'entry': entry.get('topic', ''),
                             'why': 'its evidence is not the last decision to share this project with them'})
    return kept


def _edit(root: Path, project: str, who: str, entries: list) -> dict:
    from . import nodes

    def change(config):
        flow = config.setdefault('flow', {})
        flow['open'] = [entry for entry in flow.get('open') or [] if entry.get('topic') != who] + entries
    nodes._edit(root, project, change)
    return nodes.compile(root)


def grant(root: Path, project: str, who: str) -> dict:
    """Write the reader into the project's policy, on the yes the record holds. Returns the compiled index."""
    said, row = standing(record.rows(root), project, who)
    if said != 'yes':
        raise ValueError(f'nobody said yes to sharing {project} with {who}; nothing was opened')
    return _edit(root, project, who, [{'topic': who, 'evidence': row['id'], 'at': row['at']}])


def stop(root: Path, project: str, who: str, title: str, via: str) -> dict:
    """Take the reader out. It only narrows, so it needs no yes. It also clears an earlier no."""
    record.append(root, flow=FLOW, what=[{'title': title, 'page': project + '.md'}], to=[who], via=via,
                  outcome='deny', decided_by='rule', rule='sharing stopped', ref=ref(project, who))
    return _edit(root, project, who, [])
