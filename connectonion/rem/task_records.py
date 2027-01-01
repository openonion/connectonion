"""
Purpose: A Task whose history is the truth, with Markdown and an opt-in SQLite store (#3636, #3662)
LLM-Note:
  Dependencies: imports from [files, census, threads] | imported by [cli/commands/rem_commands.py] | tested by [tests/unit/test_task_records.py]
  Data flow: create/append/add_context → history lines and context blocks → summary rewritten from them → atomic write
  State/Effects: writes to tasks/ or notebook.db under the maintenance lock; migrate reads but leaves old pages and .state intact
  Integration: exposes create, read, parse, append, add_context, merge, display, listing, migrate | docs/rem-task-records.md

The frontmatter is a summary of the history and nothing else. A task line under a page's Open threads was known by its
exact words; here it is known by its id, and the words it came from are kept once, in `source`.
"""

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .files import WRITE_WAIT_SECONDS, Notebook, RemError, atomic_write, maintenance_lock, read_json, state_path
from .service import now

VERBS = ('create', 'hand', 'ask', 'answer', 'context', 'done', 'ignore', 'reopen', 'change')
STATUS_VERBS = {'done': 'done', 'ignore': 'ignored', 'reopen': 'open'}
# `idea` is not agreed yet and `doing` is being worked on; only these two are over.
CLOSED = ('done', 'ignored')
# `asking` is not among them: a question is stored once, as its `ask` line, and read from there (#3636).
FIELDS = ('id', 'title', 'status', 'about', 'source', 'bot', 'draft')
# What a project update sets (rem/project_log.py). A task without them is written as it always was.
PROJECT_FIELDS = ('project', 'owner', 'due', 'blocked')
SEP = ' · '
_PAIR = re.compile(r'([A-Za-z_][\w-]*)=("(?:[^"\\]|\\.)*"|\S+)')
_CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'


def _new_id() -> str:
    """t- and a ULID: time-ordered, and two devices never pick the same one."""
    number = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return 't-' + ''.join(_CROCKFORD[(number >> shift) & 31] for shift in range(125, -1, -5))


def _at() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', now().utctimetuple())


def _path(root: Path, task_id: str) -> Path:
    if not re.fullmatch(r't-[0-9A-Z]{26}', task_id or ''):
        raise RemError(f'Not a task id: {task_id!r}')
    return Path(root) / 'tasks' / f'{task_id}.md'


# ----------------------------------------------------------------- key=value

def _value(value) -> str:
    value = str(value)
    return value if re.fullmatch(r'[^\s"·]+', value) else json.dumps(value, ensure_ascii=False)


def _pairs(keys: dict) -> list[tuple]:
    """Keyword arguments as ordered pairs; a list repeats its key."""
    found = []
    for key, value in keys.items():
        if value is None:
            continue
        found.extend((key, str(item)) for item in (value if isinstance(value, (list, tuple)) else [value]))
    return found


def _render_pairs(pairs) -> str:
    return ' '.join(f'{key}={_value(value)}' for key, value in pairs)


def _parse_pairs(text: str) -> list[tuple]:
    return [(key, json.loads(value) if value.startswith('"') else value) for key, value in _PAIR.findall(text)]


# ----------------------------------------------------------------- history and context

def _line(at, who, verb, pairs) -> str:
    return f'- {at}{SEP}{who}{SEP}{verb}' + (SEP + _render_pairs(pairs) if pairs else '')


def _parse_line(text: str) -> dict:
    parts = text[2:].split(SEP, 3)
    if len(parts) < 3 or parts[2] not in VERBS:
        raise RemError(f'Not a history line: {text!r}')
    return {'at': parts[0], 'who': parts[1], 'verb': parts[2],
            'keys': _parse_pairs(parts[3]) if len(parts) > 3 else [], 'text': text}


def _order(line: dict) -> tuple:
    """By time; at the same moment a task is created before anything happens to it."""
    return line['at'], {'create': 0, 'hand': 1, 'ask': 2, 'answer': 3}.get(line['verb'], 4), line['text']


def _block_text(block: dict) -> str:
    head = f"### {block['name']}{SEP}{block['at']}{SEP}for={_value(block['for'])}{SEP}by={_value(block['by'])}"
    return '\n'.join([head] + ['- ' + _render_pairs(item.items()) for item in block['items']])


def _parse_block(text: str) -> dict:
    head, *items = text.strip().split('\n')
    name, at, *rest = head[4:].split(SEP)
    fields = dict(_parse_pairs(' '.join(rest)))
    return {'name': name, 'at': at, 'for': fields.get('for', ''), 'by': fields.get('by', ''),
            'items': [dict(_parse_pairs(item[2:])) for item in items if item.startswith('- ')]}


def _change(task: dict, keys: list[tuple]) -> None:
    """What a project update sent about a task: the newest value wins, an empty one clears it, and lists grow."""
    for key, value in keys:
        if key in ('title', 'status') and value:
            task[key] = value
        elif key in ('about', 'source') and value not in task[key]:
            task[key].append(value)
        elif key in PROJECT_FIELDS and value:
            task[key] = value
        elif key in PROJECT_FIELDS:
            task.pop(key, None)


def _summary(history: list[dict], *, settled=frozenset()) -> dict:
    """Stored summaries use history alone. A local read can also account for policy receipts."""
    task = {'title': '', 'status': 'open', 'about': [], 'source': [], 'bot': None, 'asking': None, 'draft': None}
    asks = {}   # every question not yet answered, in the order asked
    for line in history:
        keys, verb = line['keys'], line['verb']
        one = dict(keys)
        if verb == 'create':
            task.update(title=one.get('title', ''), about=[v for k, v in keys if k == 'about'],
                        source=[v for k, v in keys if k == 'source'])
            _change(task, [pair for pair in keys if pair[0] in ('status', *PROJECT_FIELDS)])
        elif verb == 'context' and line['who'] == 'owner' and one.get('replace_refs') == '1':
            task['about'] = [v for k, v in keys if k == 'about']
        elif verb == 'hand' and one.get('bot'):
            task['bot'] = one['bot']
        elif verb == 'ask':
            asks.pop(one.get('q', ''), None)
            if line['who'] == 'policy' and (one.get('from'), line['at']) in settled:
                continue
            asks[one.get('q', '')] = {'q': one.get('q', ''), 'from': one.get('from', ''), 'text': one.get('text', ''),
                                      'options': json.loads(one.get('options') or '[]')}
        elif verb == 'answer':
            asks.pop(one.get('q'), None)
        elif verb in STATUS_VERBS:
            task['status'] = STATUS_VERBS[verb]
            task['draft'] = one.get('draft', task['draft'])
            _change(task, keys)
        elif verb == 'change':
            _change(task, keys)
        if task['status'] in CLOSED:
            task.pop('blocked', None)   # nothing waits for a task that is over
    # The latest question with no answer yet; answering it uncovers the one asked before it.
    task['asking'] = list(asks.values())[-1] if asks else None
    return task


# ----------------------------------------------------------------- the file

def render(task_id: str, history: list[dict], blocks: list[dict]) -> str:
    history = sorted(history, key=_order)
    summary = {'id': task_id, **_summary(history)}
    fields = [*FIELDS, *(key for key in PROJECT_FIELDS if key in summary)]
    front = yaml.safe_dump({key: summary[key] for key in fields}, allow_unicode=True, sort_keys=False,
                           default_flow_style=None, width=10_000)
    parts = [f'---\n{front}---\n']
    if blocks:
        parts.append('## Context\n\n' + '\n\n'.join(_block_text(block) for block in blocks) + '\n')
    parts.append('## History\n\n' + '\n'.join(line['text'] for line in history) + '\n')
    return '\n'.join(parts)


def parse(text: str) -> dict:
    """A task as written; the summary is recomputed, so a hand-edited frontmatter is not believed."""
    match = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not match:
        raise RemError('A task file starts with its frontmatter')
    front = yaml.safe_load(match.group(1)) or {}
    body = text[match.end():]
    history_part = body.partition('## History\n')[2]
    context_part = body.partition('## Context\n')[2].partition('## History\n')[0]
    history = sorted((_parse_line(line) for line in history_part.split('\n') if line.startswith('- ')), key=_order)
    blocks = [_parse_block('### ' + chunk) for chunk in re.split(r'^### ', context_part, flags=re.M)[1:]]
    task = {'id': front.get('id', ''), **_summary(history), 'context': blocks, 'history': history}
    if task['asking']:   # the question's full id, which a session message cites to answer it
        task['asking'] = {'id': f"{task['id']}#{task['asking']['q']}", **task['asking']}
    return task


def _settled_flows(root: Path) -> set[tuple[str, str]]:
    """Read-only evidence of a decision, never authority to send or grant access."""
    from collections import Counter
    # Loading the network package just to read this local log delays the first task list.
    try:
        path = state_path(root, 'flows.jsonl')
        if not path.is_file():
            return set()
        with path.open(encoding='utf-8') as stream:
            rows = [json.loads(line) for line in stream if line.strip()]
    except (OSError, ValueError, RemError):
        return set()  # An interrupted append is not a decision.
    if not all(isinstance(row, dict) and isinstance(row.get('id'), str) and row['id'] for row in rows):
        return set()
    ids = Counter(row['id'] for row in rows)
    answers = Counter(row['ref'] for row in rows if row.get('flow') == 'answer'
                      and isinstance(row.get('ref'), str))
    asks, settled = {}, set()
    for row in rows:
        if ids[row['id']] != 1:
            continue
        if (row.get('outcome') == 'ask' and isinstance(row.get('flow'), str)
                and row['flow'] not in ('', 'answer') and isinstance(row.get('what'), list)
                and isinstance(row.get('to'), list) and isinstance(row.get('via'), str)):
            asks[row['id']] = row
        if row.get('flow') != 'answer' or not isinstance(row.get('ref'), str):
            continue
        ask = asks.get(row['ref'])
        if not ask or answers[row['ref']] != 1 or row.get('outcome') not in ('allow', 'deny'):
            continue
        try:
            requested = datetime.fromisoformat(ask['at'].replace('Z', '+00:00'))
            answered = datetime.fromisoformat(row['at'].replace('Z', '+00:00'))
            if not requested.tzinfo or not answered.tzinfo or answered < requested:
                continue
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if all(k in ask and k in row and ask[k] == row[k] for k in ('what', 'to', 'via')):
            settled.add(('flow:' + row['ref'], ask['at']))
    return settled


def remaining_question(root: Path, history: list[dict]) -> dict | None:
    """Check after an answer, before deciding whether to append a completion."""
    ask = _summary(history)['asking']
    if ask and ask['from'].startswith('flow:'):
        return _summary(history, settled=_settled_flows(root))['asking']
    return ask


def _with_policy_receipts(root: Path, records: list[dict]) -> list[dict]:
    """Overlay local receipts once per read, leaving history and replicated projections untouched."""
    candidates = [t for t in records if t.get('asking') and (t['asking'].get('from') or '').startswith('flow:')]
    if not candidates or not (settled := _settled_flows(root)):
        return records
    for task in candidates:
        history = task['history']
        remaining = _summary(history, settled=settled)['asking']
        if remaining:
            remaining['id'] = f"{task['id']}#{remaining['q']}"
        elif (task['source'] == [task['asking']['from']] and task['status'] == 'open'
              and [line['verb'] for line in history] == ['create', 'ask']):
            task['status'] = 'done'
        task['asking'] = remaining
    return records


def read(root: Path, task_id: str) -> dict:
    from . import task_db
    path = _path(root, task_id)
    if task_db.active(root):
        return task_db.read(root, task_id)
    if not path.is_file():
        raise RemError(f'No task {task_id}')
    return _with_policy_receipts(root, [parse(path.read_text(encoding='utf-8'))])[0]


def listing(root: Path, *, source_prefix: str = "") -> list[dict]:
    """Optionally restrict candidates by the literal prefix of their first source."""
    from . import task_db
    if task_db.active(root):
        return task_db.listing(root, source_prefix=source_prefix)
    folder = Path(root) / 'tasks'
    records = [parse(path.read_text(encoding='utf-8')) for path in sorted(folder.glob('t-*.md'))]
    if source_prefix:
        records = [t for t in records if t["source"] and t["source"][0].startswith(source_prefix)]
    return _with_policy_receipts(root, records)


def display(task: dict) -> str:
    """The one state the reader shows; never stored."""
    if task['asking'] and task['status'] not in CLOSED:
        return 'waiting on you'
    if task['status'] != 'open':
        return task['status']
    return 'with a Bot' if task['bot'] else 'to do'


def _save(root: Path, task: dict) -> None:
    from . import task_db
    file = _path(root, task['id'])
    if task_db.active(root):
        task_db.save_many(root, [task])
    else:
        atomic_write(file, render(task['id'], task['history'], task['context']))


def _history_line(at, who, verb, keys) -> dict:
    if verb not in VERBS:
        raise RemError(f'Unknown task verb {verb!r}; choose from {", ".join(VERBS)}')
    return _parse_line(_line(at or _at(), who, verb, _pairs(keys)))


# ----------------------------------------------------------------- writes

def create(root: Path, title: str, *, about=(), source=(), who='owner', at=None) -> dict:
    task = {'id': _new_id(), 'context': [],
            'history': [_history_line(at, who, 'create', {'title': title, 'about': list(about), 'source': list(source)})]}
    with maintenance_lock(root):
        _save(root, task)
    return read(root, task['id'])


def _question_record(title, question, source, evidence, options):
    at, who = _at(), 'device-scan'
    return {'id': _new_id(), 'context': [], 'history': [
        _history_line(at, who, 'create', {'title': title, 'source': [source, evidence]}),
        _history_line(at, who, 'ask', {'q': 'q1', 'text': question,
                                      'options': json.dumps(list(options), ensure_ascii=False)}),
    ]}


def ensure_question(root: Path, title: str, question: str, *, source: str, evidence: str,
                    options: tuple[str, ...]) -> dict:
    """Create one scan question per source, with its first ask in the same write."""
    with maintenance_lock(root):
        for task in listing(root):
            if source in task['source']:
                return task
        task = _question_record(title, question, source, evidence, options)
        _save(root, task)
        return read(root, task['id'])


def append(root: Path, task_id: str, who: str, verb: str, *, at=None, **keys) -> dict:
    line = _history_line(at, who, verb, keys)
    with maintenance_lock(root):
        task = read(root, task_id)
        if line['text'] not in {old['text'] for old in task['history']}:
            task['history'].append(line)
            _save(root, task)
    return read(root, task_id)


def _next_q(history: list[dict]) -> str:
    numbers = [int(dict(line['keys']).get('q', 'q0')[1:] or 0) for line in history if line['verb'] == 'ask']
    return f'q{1 + max(numbers, default=0)}'


def ask(root: Path, task_id: str, who: str, text: str, *, options=(), from_: str = '', at=None, draft_id=None) -> str:
    """Put one question to the owner, stored once in this task; returns its id, `t-…#q<n>`.

    `from_` is where the answer goes back to: the asking session's address. The session keeps no copy of the
    question, only a message citing this id.
    """
    with maintenance_lock(root):
        task = read(root, task_id)
        q = _next_q(task['history'])
        draft = {}
        if draft_id:
            from . import drafts
            saved = drafts._current(root, draft_id)
            if saved.get('channel', 'mail') != 'mail' or saved.get('status') != 'prepared':
                raise RemError('This email is not ready for review.')
            draft = {'draft_id': draft_id, 'version': saved['version']}
        task['history'].append(_history_line(at, who, 'ask', {**draft,
            'q': q, 'from': from_ or None, 'text': text, 'options': json.dumps(list(options), ensure_ascii=False)}))
        _save(root, task)
    return f'{task_id}#{q}'


def page_rev(root: Path, page: str) -> str:
    """The version of a page a context cites: the first 12 hex digits of its text's sha256."""
    return hashlib.sha256(Notebook(root).read(page).encode('utf-8')).hexdigest()[:12]


def add_context(root: Path, task_id: str, *, for_: str, by: str, items: list[dict], at=None) -> str:
    """Add one immutable block, citing each page at its current version; returns its name."""
    at = at or _at()
    cited = [{**item, 'rev': page_rev(root, item['page'])} if 'page' in item and 'rev' not in item else dict(item)
             for item in items]
    with maintenance_lock(root):
        task = read(root, task_id)
        name = f"c{1 + max((int(block['name'][1:]) for block in task['context']), default=0)}"
        task['context'].append({'name': name, 'at': at, 'for': for_, 'by': by, 'items': cited})
        task['history'].append(_history_line(at, by, 'context', {'c': name}))
        _save(root, task)
    return name


# ----------------------------------------------------------------- merge

def _content(block: dict) -> str:
    return _block_text({**block, 'name': ''})


def _renamed(line: dict, names: dict) -> dict:
    if not any(key == 'c' for key, _ in line['keys']):
        return line
    keys = [(key, names.get(value, value) if key == 'c' else value) for key, value in line['keys']]
    return _parse_line(_line(line['at'], line['who'], line['verb'], keys))


def merge(mine: str, theirs: str) -> str:
    """Two copies of one task: the union of their context blocks and their history, sorted by time.

    A block is the same block when its contents are the same. Two different blocks that took the same name keep
    it in time order: the later one moves to the next free number, and each side's lines that named it follow.
    """
    sides = [parse(mine), parse(theirs)]
    if sides[0]['id'] != sides[1]['id']:
        raise RemError('These are two different tasks')
    unique = {}
    for side in sides:
        for block in side['context']:
            unique.setdefault(_content(block), block)
    final, taken = {}, set()
    top = max((int(block['name'][1:]) for block in unique.values()), default=0)
    for content, block in sorted(unique.items(), key=lambda item: (item[1]['at'], item[0])):
        name = block['name']
        if name in taken:
            top += 1
            name = f'c{top}'
        taken.add(name)
        final[content] = name
    blocks = [{**block, 'name': final[content]} for content, block in unique.items()]
    blocks.sort(key=lambda block: int(block['name'][1:]))
    history = {}
    for side in sides:
        names = {block['name']: final[_content(block)] for block in side['context']}
        for line in side['history']:
            line = _renamed(line, names)
            history.setdefault(line['text'], line)
    return render(sides[0]['id'], list(history.values()), blocks)


# ----------------------------------------------------------------- migration

def _line_source(record: str, text: str) -> str:
    return f"line:{record}#{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


class _Plan:
    """Every task the old state names, found by its source key, and the history lines each one gains."""

    def __init__(self, root):
        self.root, self.tasks, self.by_source, self.added = root, {}, {}, 0
        for task in listing(root):
            self.tasks[task['id']] = {'task': task, 'new': False, 'lines': []}
            for source in task['source']:
                self.by_source[source] = task['id']

    def task(self, source: str, title: str, about=(), extra=()) -> str:
        if source not in self.by_source:
            task_id = _new_id()
            self.tasks[task_id] = {'task': {'id': task_id, 'context': [], 'history': []}, 'new': True, 'lines': [],
                                   'create': {'title': title, 'about': list(about), 'source': [source, *extra]}}
            self.by_source[source] = task_id
        return self.by_source[source]

    def add(self, task_id: str, who: str, verb: str, at: str, **keys) -> None:
        entry = self.tasks[task_id]
        line = _history_line(at, who, verb, keys)
        if line['text'] not in {old['text'] for old in entry['task']['history'] + entry['lines']}:
            entry['lines'].append(line)

    def ask(self, task_id: str, who: str, at: str, *, from_: str, text: str, options=()) -> str:
        """One question, known by where its answer goes: asking it again adds nothing. Returns its q."""
        entry = self.tasks[task_id]
        history = entry['task']['history'] + entry['lines']
        asked = [line for line in history if line['verb'] == 'ask' and dict(line['keys']).get('from') == from_]
        if asked:
            return dict(asked[0]['keys'])['q']
        q = _next_q(history)
        entry['lines'].append(_history_line(at, who, 'ask', {
            'q': q, 'from': from_, 'text': text, 'options': json.dumps(list(options), ensure_ascii=False)}))
        return q

    def finish(self) -> None:
        """A new task is created at the moment of its first known event, or now."""
        for entry in self.tasks.values():
            if entry['new']:
                at = min((line['at'] for line in entry['lines']), default=_at())
                entry['lines'].insert(0, _history_line(at, 'rem', 'create', entry['create']))
            self.added += len(entry['lines'])


def _open_thread_lines(root: Path) -> dict:
    """{done key: (page, line)} for every line under every page's Open threads."""
    from .census import threads
    from .threads import done_key
    book, found = Notebook(root), {}
    for record in book.list():
        for text in threads(book.read(record)):
            found[done_key(record, text)] = (record, text)
    return found


def _for_key(plan: _Plan, lines: dict, key: str) -> str:
    record, _, text = key.partition('\n')
    record, text = lines.get(key, (record, text))
    return plan.task(_line_source(record, text), text, [record])


def _when(root: Path, name: str, row: dict, *keys) -> str:
    """When an old record says it happened, written the way history writes it. A record with no time takes its
    file's, never now: a rerun must write the same line, or it would add the event twice."""
    from datetime import datetime, timezone
    found = next((row[key] for key in keys if row.get(key)), None)
    moment = (datetime.fromisoformat(str(found).replace('Z', '+00:00')) if found
              else datetime.fromtimestamp(state_path(root, name).stat().st_mtime, timezone.utc))
    moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _receipts(root: Path) -> list[dict]:
    folder = state_path(root, 'tasks')
    return [read_json(path, {}) for path in sorted(folder.glob('do-*/receipt.json'))] if folder.is_dir() else []


def _policy_asks(root: Path, plan: _Plan, lines: dict) -> int:
    """Each "ask me first" flow nobody answered (flows.jsonl) becomes a question in the task it is about.

    A flow about an approval is in that approval's tasks; any other gets a task of its own. The answer goes back
    to `flow:<id>`, where the policy records it. flows.jsonl itself is left as it is.
    """
    from ..network.trust import flow
    approvals = read_json(state_path(root, 'approvals.json'), {})
    for row in flow.pending(root):
        what = (row.get('what') or [{}])[0]
        title = what.get('title') or row['id']
        kind, _, ref = str(row.get('ref') or '').partition(':')
        keys = approvals.get(ref, {}).get('keys', []) if kind == 'approvals' else []
        about = [what['page']] if what.get('page') else []
        task_ids = ([_for_key(plan, lines, key) for key in keys]
                    or [plan.task(f"flow:{row['id']}", title, about)])
        to = ', '.join(row.get('to') or []) or 'its audience'
        for task_id in task_ids:
            plan.ask(task_id, 'policy', row['at'], from_=f"flow:{row['id']}", text=f'Let "{title}" go to {to}?',
                     options=['allow', 'deny'])
    return len(flow.pending(root))


def _add_hand(root, plan, lines, key, receipt):
    bot = receipt.get('bot') or (f"bots/{receipt['agent']}" if receipt.get('agent') else None)
    fields = {'headline': receipt.get('headline'), 'key': key} if receipt.get('bot') else {'result': receipt.get('result')}
    if receipt.get('bot'):
        fields['attempt'] = receipt.get('attempt')
        fields['session'] = receipt.get('bot_session')
        task_id = plan.task(key if key.startswith('message:') else _line_source(receipt['record'], receipt['text']),
                            receipt.get('headline') or receipt['text'], [receipt['record']] if receipt['record'] else [])
    else:
        task_id = _for_key(plan, lines, key)
    plan.add(task_id, receipt.get('by') or 'owner', 'hand',
             _when(root, 'tasks', receipt, 'queued_at', 'started_at'), bot=bot, receipt=receipt.get('id'), **fields)
    return task_id


def sync_thread(root, keys, state):
    """While holding the thread maintenance lock, project the owner's mark onto linked Tasks."""
    from .tasks import directory, identity
    verb = {"open": "reopen", "done": "done", "ignored": "ignore"}.get(state)
    if not verb:
        return
    linked = {read_json(directory(root, identity(key)) / "receipt.json", {}).get("decision_task")
              for key in keys}
    for task_id in linked - {None}:
        task = read(root, task_id)
        if task["status"] == state or state == "open" and task["status"] not in CLOSED:
            continue
        history = task["history"]
        # Answers can have a logical timestamp ahead of wall time.
        stamp = max(datetime.now(timezone.utc), datetime.fromisoformat(history[-1]["at"]) + timedelta(seconds=1))
        history.append(_history_line(stamp.strftime("%Y-%m-%dT%H:%M:%SZ"), "owner", verb, {"via": "thread"}))
        _save(root, task)


def record_hand(root, receipt):
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        plan = _Plan(root)
        key = receipt['key']
        task_id = _add_hand(root, plan, {}, key, receipt)
        plan.finish()
        entry = plan.tasks[task_id]
        if entry['lines']:
            _save(root, {**entry['task'], 'history': entry['task']['history'] + entry['lines']})
        return task_id


def _plan(root: Path) -> tuple:
    plan, lines = _Plan(root), _open_thread_lines(root)
    counts = dict.fromkeys(('open_threads', 'marks', 'approvals', 'receipts', 'questions'), 0)
    for key in lines:
        _for_key(plan, lines, key)
        counts['open_threads'] += 1
    for key, mark in read_json(state_path(root, 'threads.json'), {}).items():
        verb = {'done': 'done', 'ignored': 'ignore'}.get(mark.get('state'))
        if verb:   # a put-off mark leaves the task open: it comes back by itself
            plan.add(_for_key(plan, lines, key), 'owner', verb, _when(root, 'threads.json', mark, 'at'))
            counts['marks'] += 1
    receipts = _receipts(root)
    receipted = {receipt.get('id') for receipt in receipts}
    for approval in read_json(state_path(root, 'approvals.json'), {}).values():
        if approval.get('kind') == 'reply' and approval.get('status') == 'sent':
            verb, keys = 'done', {'via': 'reply'}
        elif approval.get('kind') == 'task' and approval.get('receipt_id') not in receipted:
            verb, keys = 'hand', {'receipt': approval.get('receipt_id')}
        else:
            continue
        at = _when(root, 'approvals.json', approval, 'sent_at', 'dispatched_at', 'release_at', 'at')
        for key in approval.get('keys', []):
            plan.add(_for_key(plan, lines, key), approval.get('by') or 'owner', verb, at, **keys)
        counts['approvals'] += 1
    for receipt in receipts:
        for key in ([receipt.get('key')] if receipt.get('bot') else receipt.get('keys') or [receipt.get('key')]):
            if key:
                if not key.startswith(('message:', 'answer:')):
                    _add_hand(root, plan, lines, key, receipt)
        counts['receipts'] += 1
    reviews = read_json(state_path(root, 'reviews.json'), [])
    for review in reviews if isinstance(reviews, list) else []:
        if review.get('kind') != 'question':
            continue   # a link review is maintenance, not something to do
        origin = f"review:{review['id']}"
        task_id = plan.task(origin, review.get('question', ''), review.get('subjects', []))
        at = _when(root, 'reviews.json', review, 'created_at')
        q = plan.ask(task_id, 'rem', at, from_=origin, text=review.get('question', ''))
        if review.get('status') not in (None, 'pending'):
            plan.add(task_id, 'owner', 'answer', review.get('answered_at') or at, q=q)
        counts['questions'] += 1
    counts['policy_asks'] = _policy_asks(root, plan, lines)
    plan.finish()
    return plan, counts


def migrate(root: Path, *, write: bool = False) -> dict:
    """Turn Open threads lines, marks, approvals, receipts and questions into task files. Pages are not edited.

    Without `write` nothing is written: the report says what would be. Run again, it creates nothing twice.
    """
    root = Path(root)
    if write:
        with maintenance_lock(root):
            plan, counts = _plan(root)
            from . import task_db
            changed = [{**entry['task'], 'history': entry['task']['history'] + entry['lines']}
                       for entry in plan.tasks.values() if entry['lines']]
            if changed and task_db.active(root):
                task_db.save_many(root, changed)
            else:
                for task in changed:
                    _save(root, task)
    else:   # a dry run only reads, so it takes no lock and never waits for the night
        plan, counts = _plan(root)
    new = sum(entry['new'] for entry in plan.tasks.values())
    return {'write': write, 'created': new, 'existing': len(plan.tasks) - new, 'lines_added': plan.added,
            'from': counts}
