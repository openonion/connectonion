"""The night turns what the owner answered his agents into rules the Trust Agent goes by (#4163, step 2).

`ask_user` keeps each question and who answered it in the agent's record (`approvals.jsonl`, `path: ask`), beside the
notebook. When the owner himself answered something new, one model turn reads his latest answers and proposes rules;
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


def _history(root: Path) -> list[dict]:
    """The owner's own answers, oldest first. The record is the agent's, in the folder the notebook is in."""
    found = []
    legacy = approvals.choice_id(['Yes', 'No'])
    for row in approvals.read(Path(root).parent, last=100_000):
        answer = _norm(row.get('answer') or '')
        if row.get('path') == 'ask' and row.get('by') == 'owner' and answer and answer != '(not kept)':
            parts = [row['ts'], row.get('args'), answer]
            if 'choices' in row:
                parts.append(row['choices'])
            key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]
            found.append({'key': key, 'at': row['ts'], 'question': _norm(row.get('args') or ''), 'answer': answer,
                          'choices': row.get('choices', legacy)})
    return found


def given(root: Path) -> list[dict]:
    return _history(root)[-LATEST:]


def _supports(history, keys, question=None, choices=None):
    """Use the actual, current replies. Multiple references to one reply are one vote."""
    evidence = {row['key']: row for row in history if row['key'] in keys}
    if not keys or evidence.keys() != keys:
        return False
    scopes = {(row['question'], row['choices']) for row in evidence.values()}
    if len(scopes) != 1:
        return False
    asked, original_choices = scopes.pop()
    if not asked or asked.endswith('…') or (question is not None and asked != _norm(question)):
        return False
    if choices is not None and original_choices != approvals.choice_id(choices):
        return False
    related = [row for row in history if row['question'] == asked]
    if related[-1]['key'] not in keys:
        return False
    lasting = {'yes always', 'always', 'yes every time', '以后都可以', '每次都可以', '总是允许'}
    plain = {'yes', 'ok', '可以', '好', '是'}
    replies = [_norm(re.sub('[，,]', ' ', row['answer'].casefold().rstrip('!。！.'))) for row in related]
    if replies[-1] in lasting:
        return True
    return len(keys) > 1 and all(reply in lasting | plain for reply in replies)


def for_question(root, body, question, choices):
    """Hide unsupported generated rules from the judge without changing the owner's file."""
    if HEADING not in body:
        return body
    history = _history(root)
    evidence = {item['rule']: set(item['answers']) for item in written(root)}
    visible = []
    generated = False
    for line in body.splitlines(keepends=True):
        if line.startswith('#'):
            generated = line.strip() == HEADING
        if generated and (match := RULE.fullmatch(line.rstrip())) and ' (your answer' in line:
            if not _supports(history, evidence.get(match[1], set()), question, choices):
                continue
        visible.append(line)
    return ''.join(visible)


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
    history = _history(root)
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
               else 'the current answers do not establish a continuing choice' if not _supports(history, keys)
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
