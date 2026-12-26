"""The night turns what the owner answered his agents into rules the Trust Agent goes by (#4163, step 2).

`ask_user` keeps each question and who answered it in the agent's record (`approvals.jsonl`, `path: ask`), beside the
notebook. A question on the To Do page keeps its answer in the task's own history (#4165). When the owner himself answered something new, one model turn reads his latest answers and proposes rules;
code writes them under one heading of the notebook's `policy.md`, which the judge reads for every question.

The model only proposes. Code keeps a rule when it rests on answers that are really his, and refuses one about what
always reaches him (money, permanent deletion, passwords, trust), one that stands already, and one he took out: every
rule written is a row in the flow record, so a line missing from the file is his correction and stays out.
useful_skills/rem-answers/SKILL.md is the prompt; docs/rem-policy.md the contract.
"""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import approvals
from ..network.trust import judge, nodes, record
from .files import RemError, read_json, state_path, write_json

HEADING = '## From your answers'
LATEST = 60          # answers one turn reads: a plain yes is offered again beside the next ones like it
RULE_CHARS = 240
MARKS = 'answers.json'
RULE = re.compile(r'(?m)^- (.+?)(?: \(your answers? of [\d, -]+\))?[ \t]*$')


def _norm(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text)).strip()


def _row(at: str, question, answer: str) -> dict:
    key = hashlib.sha256(json.dumps([at, question, answer]).encode()).hexdigest()[:12]
    return {'key': key, 'at': at, 'question': _norm(question or ''), 'answer': answer}


def _on_todo(root: Path):
    """What he answered on the To Do page or in a Bot's chat. A runtime approval is a yes to one command, and a
    private question or one about a secret is his alone: none of them is offered."""
    from .tags import privacy_marks
    from .task_records import listing
    for task in listing(root):
        asked = {}
        for event in task['history']:
            fields = dict(event['keys'])
            if event['verb'] == 'ask':
                asked[fields.get('q')] = fields
            elif event['verb'] == 'answer' and event['who'] == 'owner':
                ask, answer = asked.get(fields.get('q'), {}), _norm(fields.get('value') or '')
                question = f"{task['title']}: {ask.get('text', '')}"
                if answer and ask.get('text') and not ask.get('request') \
                        and not privacy_marks(question) and not privacy_marks(answer) and not judge.asks_for_a_secret(question):
                    yield _row(event['at'], question, approvals._redact(answer))


def given(root: Path) -> list[dict]:
    """The owner's own answers, oldest first: the agent's record, in the folder the notebook is in, and To Do."""
    found = []
    for row in approvals.read(Path(root).parent, last=100_000):
        answer = _norm(row.get('answer') or '')
        if row.get('path') == 'ask' and row.get('by') == 'owner' and answer and answer != '(not kept)':
            found.append(_row(row['ts'], row.get('args'), answer))
    return sorted([*found, *_on_todo(root)], key=lambda row: datetime.fromisoformat(row['at']))[-LATEST:]


def waiting(root: Path) -> list[dict]:
    """The latest answers when at least one was not read yet, else nothing. Read-only."""
    seen, latest = set(read_json(state_path(root, MARKS), {}).get('read', [])), given(root)
    return latest if any(row['key'] not in seen for row in latest) else []


def standing(root: Path) -> list[str]:
    """The rules under the heading, without the note of when he answered."""
    path = Path(root) / 'policy.md'
    text = path.read_text(encoding='utf-8') if path.is_file() else ''
    section = text.partition(HEADING + '\n')[2]
    return [_norm(found[1]) for found in RULE.finditer(re.split(r'(?m)^#', section)[0])]


def written(root: Path) -> list[dict]:
    """Every rule the night ever wrote: {rule, answers, at}."""
    return [{'rule': row['what'][0]['title'], 'answers': row.get('answers', []), 'at': row['at']}
            for row in record.rows(root) if row.get('flow') == 'rule']


def removed(root: Path) -> list[dict]:
    there = set(standing(root))
    return [row for row in written(root) if row['rule'] not in there]


def prepare(root: Path, rows: list[dict], *, directory: Path) -> dict:
    ids = {f'a{number}': row for number, row in enumerate(rows, 1)}
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / 'answers.json', [{'id': key, **{name: row[name] for name in ('at', 'question', 'answer')}}
                                            for key, row in ids.items()], readable=True)
    write_json(directory / 'rules.json', {'standing': standing(root), 'removed': [row['rule'] for row in removed(root)]},
               readable=True)
    output = directory / 'candidate.json'
    prompt = (f'/rem-answers <co_rem_task> Read {directory}/answers.json ({len(ids)} answers) and {directory}/rules.json. '
              f'Write the JSON object to {output}. </co_rem_task>')
    return {'answers': ids, 'candidate': str(output), 'prompt': prompt}


def check(root: Path, task: dict, output: dict) -> dict:
    """The reply as a plan: the rules kept and the ones refused, nothing written yet."""
    reply = re.sub(r'\A```(?:json)?\s*\n?(.*?)\n?```\Z', r'\1', str(output.get('result') or '').strip(), flags=re.S)
    value = json.loads(reply)
    rows = value.get('rules') if isinstance(value, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise RemError('The reply must be {"rules": [{"rule": "…", "answers": ["a1"]}]}; an empty list is fine')
    there, gone = {rule.casefold() for rule in standing(root)}, removed(root)
    kept, refused = [], []
    for row in rows:
        rule = _norm(row.get('rule') or '')
        cited = [task['answers'].get(key) for key in row.get('answers') or []] if isinstance(row.get('answers'), list) else []
        keys = {found['key'] for found in cited if found}
        klass = judge.always_the_owner(rule)
        why = ('it is empty or longer than one short sentence' if not 10 <= len(rule) <= RULE_CHARS
               else 'it cites no answer of the owner\'s' if not cited or None in cited
               else f'it always reaches the owner ({klass})' if klass
               else 'it stands already' if rule.casefold() in there
               else 'the owner took out a rule from the same answers' if any(
                   keys <= set(old['answers']) or rule.casefold() == old['rule'].casefold() for old in gone)
               else '')
        if why:
            refused.append({'rule': rule[:RULE_CHARS], 'why': why})
            continue
        there.add(rule.casefold())
        kept.append({'rule': rule, 'answers': sorted(keys), 'days': sorted({found['at'][:10] for found in cited})})
    return {'rules': kept, 'refused': refused, 'read': [row['key'] for row in task['answers'].values()]}


def _line(entry: dict) -> str:
    return f"- {entry['rule']} (your answer{'s' if len(entry['answers']) > 1 else ''} of {', '.join(entry['days'])})"


def promote(root: Path, plan: dict) -> dict:
    """Write the rules under their heading, a row each in the record; the caller holds the maintenance lock.

    Everything else in policy.md is the owner's and stays as it is, byte for byte.
    """
    path = Path(root) / 'policy.md'
    if plan['rules']:
        text = path.read_text(encoding='utf-8') if path.is_file() else ''
        text += '' if not text or text.endswith('\n') else '\n'
        if HEADING + '\n' not in text:
            text = text.rstrip('\n') + ('\n\n' if text.strip() else '') + HEADING + '\n'
        head, heading, tail = text.partition(HEADING + '\n')
        section, *rest = re.split(r'(?m)^(?=#)', tail, maxsplit=1)
        lines = '\n'.join(filter(None, [section.strip('\n'), *map(_line, plan['rules'])]))
        nodes._write(path, head + heading + lines + '\n' + ('\n' + rest[0] if rest else ''))
        for entry in plan['rules']:
            record.append(root, flow='rule', what=[{'title': entry['rule']}], to=[], via='policy',
                          decided_by='agent', outcome='allow', rule='learned from the owner\'s answers',
                          answers=entry['answers'])
    write_json(state_path(root, MARKS), {'read': plan['read']})
    return {'changed': [], 'rules': [entry['rule'] for entry in plan['rules']], 'refused_rules': plan['refused']}


def learned_lately(root: Path) -> list[str]:
    """The rules written in the last day that still stand, for the reader's `Policies changed`."""
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ')
    there = set(standing(root))
    return [row['rule'] for row in written(root) if row['at'] >= since and row['rule'] in there]
