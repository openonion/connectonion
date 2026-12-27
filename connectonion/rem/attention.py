"""What an agent should look at first: the top of `co rem status` (#4165).

Fixed rules, no model. At most five things, in this order: what stops REM from running, tasks that broke, and what is
late. Each says what to do about it and names the command to start with. What waits on the owner is only a number:
listed here, an agent would go and ask them again.
"""

from datetime import date
from pathlib import Path

from .files import read_json, state_path

MOST = 5
STOPPED = "Background needs attention — "


def _sentence(row: dict) -> str:
    """An item in the notebook's words, without its citation marks, ending in one full stop."""
    from .census import CITATION
    text = " ".join(CITATION.sub("", row["text"]).split())
    return f"{row['title']}: {text}" + ("" if text.endswith((".", "!", "?", "。", "！", "？")) else ".")


def _broken_tasks(root: Path) -> list[dict]:
    from .tasks import FAILED, _one_more_try, _why
    found = [read_json(path, {}) for path in state_path(root, "tasks").glob("do-*/receipt.json")]
    # One the owner stopped is theirs, and one the night tries again by itself needs nobody yet.
    broken = [row for row in found if row.get("result") in FAILED and row["result"] != "stopped"
              and not row.get("dismissed") and not _one_more_try(row)]
    return [{"what": f"\"{_sentence(row)}\" failed{' twice' if row.get('attempt') else ''}: {_why(row)}",
             "do": "Read what it left, then do the work another way. If only the owner has what is missing, say exactly what that is.",
             "next": ["task", "status", row["id"]]}
            for row in sorted(broken, key=lambda row: row.get("finished_at", ""), reverse=True)]


def _late(rows: list[dict], today: date) -> list[dict]:
    late = sorted((row for row in rows if not row["closed"] and row["bucket"] in ("mine", "theirs")
                   and row["due"] and row["due"] < today.isoformat()), key=lambda row: row["due"])
    said = []
    for row in late:
        days = (today - date.fromisoformat(row["due"][:10])).days
        said.append({"what": f"{_sentence(row)} It was due {row['due'][:10]}, {days} day{'' if days == 1 else 's'} ago.",
                     "do": ("The owner owes this. Prepare what is missing, so that they only have to check and send it."
                            if row["bucket"] == "mine" else
                            "Somebody owes the owner this. Draft a reminder. It goes out only with the owner's yes."),
                     "next": ["show", row["record"]]})
    return said


def attention(root, state: str, next_step: list) -> dict:
    """{"attention": [...], "waiting_for_owner": N}. `state` is status's first line, `next_step` the command that mends it."""
    from .census import thread_counts
    from .service import notebook_today
    from .today import queue
    root = Path(root)
    rows = queue(root)
    stopped = ([{"what": state.removeprefix(STOPPED), "do": "REM is not running until this is fixed. Start with this command.",
                 "next": next_step}] if state.startswith(STOPPED) else [])
    return {"attention": [*stopped, *_broken_tasks(root), *_late(rows, notebook_today(root))][:MOST],
            "waiting_for_owner": thread_counts(rows)["mine"]}
