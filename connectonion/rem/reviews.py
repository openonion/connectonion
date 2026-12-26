"""Questions and links a person answered, or proposed by hand.

REM itself asks nobody about its own pages anymore (#4165): the turn that writes a page decides its links from
the originals and leaves what no source settles as Unknown. What was decided here before stays decided."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from .files import Notebook, RemError, maintenance_lock, read_json, state_path, write_json


WITHDRAWN = "withdrawn"


def listing(root: Path) -> list[dict]:
    return read_json(state_path(root, "reviews.json"), [])


def _match(rows: list[dict], kind: str, subjects: list[str], question: str):
    """The stored review this proposal repeats, or None.

    A link is the same link whatever its wording: #3286 changed a topic link's question from the
    page path to its title, and matching on the text re-asked every stored link (36 became 77 on a
    real notebook) and would re-ask decided ones too. A question is still matched on its words.
    A pending link found under old wording takes the new wording, so stale path questions migrate.
    """
    for row in rows:
        if row['status'] == WITHDRAWN or row['kind'] != kind or set(row['subjects']) != set(subjects):
            continue
        if kind == 'link':
            if row['status'] == 'pending' and row['question'] != question:
                row['question'] = question
                row['_reworded'] = True
            return row
        if row['question'] == question:
            return row
    return None


def propose(root: Path, kind: str, subjects: list[str], question: str, basis: str) -> dict:
    if kind not in ("question", "link") or not question.strip() or not basis.strip():
        raise RemError("Review requires question/link, a question and evidence basis")
    if len(set(subjects)) != (2 if kind == "link" else 1):
        raise RemError("Link needs two different subjects; question needs one")
    for subject in subjects:
        if not Notebook(root).exists(subject):
            raise RemError("Review subjects must be existing pages")
    with maintenance_lock(root):
        rows = listing(root)
        # A rejected proposal must not repeatedly demand attention.
        found = _match(rows, kind, subjects, question)
        if found:
            if found.pop('_reworded', False):
                write_json(state_path(root, "reviews.json"), rows)
            return found
        row = dict(id=uuid.uuid4().hex, kind=kind, subjects=subjects, question=question,
                   basis=basis, status="pending", by="hand", created_at=datetime.now(timezone.utc).isoformat())
        rows.append(row)
        write_json(state_path(root, "reviews.json"), rows)
    return row


def decide(root: Path, review_id: str, verdict: str, *, author: str, response: str = "") -> dict:
    if verdict not in ("yes", "no", "answer") or not author.strip():
        raise RemError("Review decision requires yes/no/answer and an author")
    with maintenance_lock(root):
        rows = listing(root)
        row = next((r for r in rows if r['id'] == review_id), None)
        if not row or row['status'] != 'pending':
            raise RemError("Review does not exist or has already been decided")
        if row['kind'] == 'question' and (verdict != 'answer' or not response.strip()):
            raise RemError("A question requires an answer with response text")
        if row['kind'] == 'link' and verdict == 'answer':
            raise RemError("A link requires yes or no")
        row.update(status={"yes": "accepted", "no": "rejected", "answer": "answered"}[verdict],
                   author=author, response=response, decided_at=datetime.now(timezone.utc).isoformat())
        if row['kind'] == 'link' and row['subjects'][0].startswith('knowledge/'):
            from .topic_map import apply_review
            apply_review(Notebook(root), row, verdict)
        write_json(state_path(root, "reviews.json"), rows)
    return row


def withdraw_links(root: Path) -> int:
    """Take back the links REM asked about and nobody answered: one notebook had 1,290 (#3636). Caller holds the lock.

    The rows stay in the file, marked. The match they came from is found again whenever its topic is investigated."""
    rows = listing(root)
    asked = [row for row in rows if row["kind"] == "link" and row["status"] == "pending" and row.get("by") != "hand"]
    for row in asked:
        row.update(status=WITHDRAWN, withdrawn_at=datetime.now(timezone.utc).isoformat())
    if asked:
        write_json(state_path(root, "reviews.json"), rows)
    return len(asked)


def context(root: Path, subject: str = "") -> list[dict]:
    return [{"role": "review", "source": f"review:{r['id']}", "subjects": list(r['subjects']),
             "timestamp": r.get('decided_at', r['created_at']), "text": str(r)}
            for r in listing(root) if r['status'] not in ('pending', WITHDRAWN) and (not subject or subject in r['subjects'])]


def _problem(root: Path, candidate) -> str:
    """Why a proposed review cannot be kept, or '' when it can."""
    if not isinstance(candidate, dict) or set(candidate) != {'kind', 'subjects', 'question', 'basis'}:
        return 'Invalid review candidate fields'
    kind, subjects = candidate['kind'], candidate['subjects']
    if kind not in ('question', 'link') or not isinstance(subjects, list) or any(not isinstance(s, str) for s in subjects):
        return 'Invalid review candidate type or subjects'
    if len(subjects) != (2 if kind == 'link' else 1) or len(subjects) != len(set(subjects)):
        return 'Invalid number of review subjects'
    if any(not isinstance(candidate[k], str) or not candidate[k].strip() for k in ('question', 'basis')):
        return 'Candidate needs a question and evidence basis'
    if any(not Notebook(root).exists(subject) for subject in subjects):
        return 'Candidate points to a missing notebook page'
    return ''


def ingest(root: Path, candidates: list[dict]) -> list[dict]:
    """Caller holds maintenance lock. Keep the valid proposals; drop the rest, saying why.

    A proposed question is an optional by-product of a pass. On a real notebook
    one malformed proposal -- a link with one subject -- failed a maintenance
    batch whose pages had already been written, and a failed batch does not
    advance, so the same material would be worked again on every run. Each
    proposal is checked exactly as before; only a bad one is dropped.
    """
    if not isinstance(candidates, list):
        candidates = []
    rows = listing(root)
    created, dropped, reworded = [], [], False
    for candidate in candidates[:2]:
        problem = _problem(root, candidate)
        if problem:
            dropped.append({'candidate': candidate, 'reason': problem})
            continue
        kind, subjects = candidate['kind'], candidate['subjects']
        found = _match(rows, kind, subjects, candidate['question'])
        if found:
            reworded = found.pop('_reworded', False) or reworded
            continue
        row = dict(candidate, id=uuid.uuid4().hex, status='pending', created_at=datetime.now(timezone.utc).isoformat())
        rows.append(row)
        created.append(row)
    if created or reworded:
        write_json(state_path(root, 'reviews.json'), rows)
    if dropped:
        write_json(state_path(root, 'reviews-dropped.json'), read_json(state_path(root, 'reviews-dropped.json'), []) + dropped)
    return created
