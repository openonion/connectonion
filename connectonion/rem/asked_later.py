"""
Purpose: A question an agent had while nobody was there: a card in To Do, and its answer for the next time it is asked
LLM-Note:
  Dependencies: imports from [task_questions, task_records, files] | imported by [useful_tools/ask_user.py] | tested by [tests/unit/test_ask_user_later.py]
  Data flow: ask(root, question, options) → the owner's answer when the same question was answered within a day, once | else the card, made now or waiting already → ''
  State/Effects: one local Task per question under the maintenance lock; an answer that was handed out is marked used
  Errors: RemError while REM holds the notebook longer than WAIT; the caller then goes on as if there were no To Do

A question is the same when its words and options are. One nobody answers in a day is closed, and asked anew if it
comes up again (DD-082: unanswered is a no, and not for ever).
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import task_questions, task_records
from .files import maintenance_lock

DAY = timedelta(days=1)
WAIT = 5   # seconds: a night may hold the notebook for minutes, and the agent has other work


def _age(line: dict) -> timedelta:
    return datetime.now(timezone.utc) - datetime.fromisoformat(line['at'])


def ask(root: Path, question: str, options: list[str]) -> str:
    """The owner's answer, or '' when it is waiting for them in To Do."""
    source = 'asked-later:' + hashlib.sha256(json.dumps([question, options]).encode()).hexdigest()[:24]
    with maintenance_lock(root, wait=WAIT):
        for task in task_records.listing(root, source_prefix=source):
            last, keys = task['history'][-1], [key for line in task['history'] for key, _ in line['keys']]
            if task['asking'] and task['status'] not in task_records.CLOSED:
                if _age(last) < DAY:
                    return ''
                _add(root, task, 'host', 'ignore', reason='nobody answered in a day')
            elif 'used' not in keys and _age(last) < DAY:
                # Done has the answer. Ignored has none: the owner put the question away, and that is a no for today.
                answer = next((dict(line['keys'])['value'] for line in task['history'] if line['verb'] == 'answer'), '')
                if not answer:
                    return ''
                _add(root, task, 'host', 'done', used='yes')
                return answer
        title = question.strip().splitlines()[0]
        task_records._save(root, task_questions.new_task(
            title if len(title) <= 100 else title[:99] + '…', question, options, who='agent', source=[source]))
    return ''


def _add(root, task, who, verb, **keys):
    task['history'].append(task_records._history_line(None, who, verb, keys))
    task_records._save(root, task)
