"""
Purpose: An agent on another computer asks the owner's Trust Agent, and reads the answer (#4163, step 6)
LLM-Note:
  Dependencies: imports from [handoff/transport.py (the agent inbox), judge, nodes, tools, approvals, rem/asked_later] | imported by [network/host/server.py (start), cli/commands/trust_commands.py (request)] | tested by [tests/unit/test_ask_from_elsewhere.py]
  Data flow: request() there → a boxed message in the Host's agent inbox → look() here, once a minute → TrustAgent.answer(who=sender), then the owner's To Do → a boxed answer in the sender's inbox → request() returns it
  State/Effects: here <co_dir>/elsewhere.json, how far the inbox was read and which questions are open | there ~/.co/asked/<id>.json per question without an answer yet
  Integration: exposes request, look, start | only addresses on the whitelist, and admins, are judged; the Host reads its inbox for this only while the whitelist names somebody
  Errors: a failed request to the inbox is tried again a minute later; nothing here turns doubt or silence into a yes

The question carries no work: a yes is an answer, and nothing runs on the Host because of it.
"""

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

SUBJECT = '[co ask]'
FILE = 'elsewhere.json'
DAY = 24 * 60 * 60        # an unanswered question is closed after this, here and there
INTERVAL = 60             # seconds between two looks at the Host's inbox
LOOK = 5                  # and at the inbox of the one who waits
QUESTION_CHARS, OPTIONS, OPTION_CHARS = 2000, 10, 200

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------- the agent elsewhere

def request(host: str, question: str, options: list[str], wait: float) -> dict | None:
    """The answer of `host`'s owner, {answer, by}, or None while there is none.

    The same question asked again is the same question until its answer was read, so a caller that gave up waiting
    runs it again later. After that, or a day, it is asked anew.
    """
    from ...environment import global_config_dir
    from ...handoff import transport
    if not _fits(question, options):
        raise ValueError(f'a question has at most {QUESTION_CHARS} characters and 2 to {OPTIONS} different options')
    folder = global_config_dir() / 'asked'
    same = hashlib.sha256(json.dumps([host, question, options]).encode()).hexdigest()[:16]
    waiting = next((path for path in sorted(folder.glob(f'{same}-*.json')) if _fresh(path)), None)
    if waiting is None:
        waiting = folder / f'{same}-{secrets.token_hex(8)}.json'
        sent = transport.post_boxed(host, SUBJECT, json.dumps({'id': waiting.stem, 'question': question, 'options': options}))
        if not sent.get('success'):
            raise ConnectionError(sent['error'])
        folder.mkdir(parents=True, exist_ok=True)
        waiting.write_text(json.dumps({'host': host, 'question': question}), encoding='utf-8')
    deadline, after = time.monotonic() + wait, 0
    while True:
        mails, after = transport.read_inbox(after)
        said = next((said for mail in mails if (said := _said(mail, host)) and said.get('id') == waiting.stem), None)
        if said:
            waiting.unlink(missing_ok=True)
            return said
        if time.monotonic() >= deadline:
            return None
        time.sleep(LOOK)


def _fresh(path: Path) -> bool:
    if time.time() - path.stat().st_mtime < DAY:
        return True
    path.unlink(missing_ok=True)
    return False


def _said(mail: dict, sender: str = None) -> dict | None:
    """What a boxed message of ours holds, or None. A box proves who sent it; anything else in the inbox does not."""
    if not mail['sealed'] or mail['subject'] != SUBJECT or (sender and mail['sender'].lower() != sender.lower()):
        return None
    try:
        said = json.loads(mail['message'])
    except ValueError:
        return None
    return said if isinstance(said, dict) and isinstance(said.get('id'), str) else None


def _fits(question, options) -> bool:
    return (isinstance(question, str) and 0 < len(question.strip()) <= QUESTION_CHARS and isinstance(options, list)
            and 2 <= len(options) <= OPTIONS and len(set(map(str, options))) == len(options)
            and all(isinstance(one, str) and 0 < len(one.strip()) <= OPTION_CHARS for one in options))


# ----------------------------------------------------------------- the owner's Host

def look(trust) -> None:
    """One pass: take in new questions, and answer every open one that has an answer now."""
    from ...handoff import transport
    path = Path(trust._co_dir) / FILE
    kept = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'after': 0, 'open': []}
    mails, kept['after'] = transport.read_inbox(kept['after'])
    kept['open'] += [asked for mail in mails if (asked := _asked(trust, mail))]
    _write(path, kept)
    for asked in list(kept['open']):
        if 'reply' not in asked:
            reply = _decide(trust, asked)
            if reply:
                asked['reply'] = {'id': asked['id'], **reply}
            _write(path, kept)   # before it is sent: an answer the owner gave is handed out only once
            if not reply:
                continue
        sent = transport.post_boxed(asked['who'], SUBJECT, json.dumps(asked['reply']))
        if sent.get('success') or time.time() - asked['at'] > 2 * DAY:
            kept['open'].remove(asked)
            _write(path, kept)


def _write(path: Path, kept: dict) -> None:
    from ...rem.files import atomic_write
    atomic_write(path, json.dumps(kept, ensure_ascii=False))


def _asked(trust, mail: dict) -> dict | None:
    """A new question. One from a blocked address, one a day old, and one that is no question get no answer."""
    said = _said(mail)
    if not said or not _fits(said.get('question'), said.get('options')) or not re.fullmatch(r'[0-9a-f-]{1,64}', said['id']):
        return None
    at = _when(mail['timestamp'])
    if time.time() - at > DAY or trust.get_level(mail['sender']) == 'blocked':
        return None
    return {'id': said['id'], 'who': mail['sender'].lower(), 'question': said['question'], 'options': said['options'], 'at': at}


def _when(stamp) -> float:
    at = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def _decide(trust, asked: dict) -> dict | None:
    """{answer, by}, or None while the owner has not answered. The rule itself is only in the record: it is the owner's."""
    who, question, options = asked['who'], asked['question'], asked['options']
    if not trust.is_admin(who) and trust.get_level(who) != 'whitelist':
        return {'answer': 'No', 'by': 'list'}
    if 'judged' not in asked:   # once: the owner's answer may take hours, and each look would be a model turn
        verdict = trust.answer(question, options, who=who)
        asked['judged'] = verdict.basis
        if verdict.outcome != 'ask':
            _keep(trust, asked, verdict.answer or 'No', f'Trust Agent, {verdict.basis}', 'trust-agent', verdict.outcome == 'answered')
            return {'answer': verdict.answer or 'No', 'by': 'rule'}
    answer = _in_to_do(trust, asked)
    if answer:
        _keep(trust, asked, answer, f"the owner, in To Do (asked: {asked['judged']})", 'owner', True)
        return {'answer': answer, 'by': 'owner'}
    if answer is None or time.time() - asked['at'] > DAY:
        return {'answer': '', 'by': 'nobody'}
    return None


def _in_to_do(trust, asked: dict) -> str | None:
    """The owner's answer, '' while the question waits in To Do, None when this Host has no To Do."""
    from ...rem import asked_later
    from ...rem.files import RemError
    from . import judge, nodes
    notebook = trust.notebook or Path(trust._co_dir) / 'rem'
    if not notebook.is_dir():
        return None
    try:
        name = judge._known_as(nodes.index(notebook), asked['who']) or f"{asked['who'][:8]}…{asked['who'][-4:]}"
        return asked_later.ask(notebook, f"{name}, an agent on another computer, asks: {asked['question']}", asked['options'])
    except (RemError, OSError, sqlite3.Error):   # REM holds the notebook for minutes at night: the next look asks again
        logger.warning('Could not reach To Do for a question from elsewhere', exc_info=True)
        return ''


def _keep(trust, asked: dict, answer: str, reason: str, by: str, done: bool) -> None:
    from ... import approvals
    approvals.append(trust._co_dir, {
        'path': 'ask', 'who': approvals.identity(asked['who']), 'session': None, 'tool': 'ask_user',
        'args': approvals.short(asked['question']), 'choices': approvals.choice_id(asked['options']),
        'decision': 'done' if done else 'declined', 'answer': approvals.short(answer), 'by': by,
        'reason': approvals.short(f'{answer}: {reason}')})


def _somebody_may_ask(trust) -> bool:
    from . import tools
    path = tools.list_file('whitelist', trust._co_dir)
    return path.is_file() and any(map(tools._is_entry, path.read_text(encoding='utf-8').splitlines()))


def start(trust, interval: int = INTERVAL) -> threading.Event:
    """Look in a daemon thread until the returned event is set."""
    stop = threading.Event()

    def loop():
        failed = ''
        while not stop.wait(interval):
            try:
                if _somebody_may_ask(trust):
                    look(trust)
                failed = ''
            except Exception as error:   # a Host runs for weeks: said once, and tried again the next minute
                if failed != type(error).__name__:
                    logger.warning('Could not look for questions from agents elsewhere, trying again', exc_info=True)
                failed = type(error).__name__

    threading.Thread(target=loop, name='asked-from-elsewhere', daemon=True).start()
    return stop
