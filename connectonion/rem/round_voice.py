"""What a round says as it goes: a line when a task starts, one when it ends, and one in a long silence (#3893)."""

import threading
import time
from contextlib import contextmanager

# A turn can run for more than an hour. Someone at the terminal should hear from it at least this often.
SILENCE_SECONDS = 600


def _why(text) -> str:
    text = " ".join(str(text or "").removeprefix("parked: ").split())
    return ": " + (text if len(text) <= 160 else text[:157].rsplit(" ", 1)[0] + "…") if text else ""


def started(task) -> str:
    """`people/mara.md: investigate…`; a task about no single page is named by its stage alone."""
    return f"{task['record']}: {task['stage']}…" if task.get("record") else f"{task['stage']}…"


def ended(task, result) -> str:
    """The same words a sync ends a page with, so the terminal marks them ✓ ✗ or ○."""
    stage, changed, outcome = f"({task['stage']})", result.get("changed") or [], result.get("outcome")
    page = task.get("record") or (changed[0] if changed else task["stage"])
    if outcome == "task":  # the page is written; the audit of its claims is the next task
        return f"Drafted {page} {stage}; its claims are checked next"
    if outcome in ("done", "stopped"):
        return f"Stopped after {page} {stage}{_why(result.get('reason'))}"
    if outcome == "refused":
        return f"Refused {page} {stage}, trying again{_why(result.get('reason'))}"
    if outcome != "accepted":
        return f"Failed {page} {stage}, set aside{_why(result.get('reason'))}"
    if not changed:
        return f"Nothing new for {page} {stage}"
    more = len(set(changed) - {page})
    return f"Updated {page}" + (f" and {more} more page{'s' if more > 1 else ''}" if more else "") + f" {stage}"


def deepened(row) -> str:
    """One page's deepen round, from the row saved for it."""
    if row["enrich"] == "refused" or row["enrich"].startswith("failed"):
        word = "Refused" if row["enrich"] == "refused" else "Failed"
        return f"{word} {row['record']} (Deepening){_why(row.get('enrich_cause'))}"
    return f"Updated {row['record']} (Deepening)"


@contextmanager
def voice(say, silence=None):
    """`say`, plus a line naming what is under way whenever nothing was said for `silence` seconds."""
    if say is None:
        yield None
        return
    silence = SILENCE_SECONDS if silence is None else silence
    lock, stop = threading.Lock(), threading.Event()
    spoken = began = time.monotonic()
    under_way = {}  # each line that opened something, and when; pages are deepened side by side

    def speak(text):
        nonlocal spoken
        with lock:
            if text.endswith("…"):
                under_way[text.removesuffix("…")] = time.monotonic()
            else:  # an end names what its start named: the page, or the stage of a task without one
                for line in [line for line in under_way if line.partition(":")[0] in text]:
                    del under_way[line]
            spoken = time.monotonic()
            say(text)

    def watch():
        nonlocal spoken
        while not stop.wait(max(0.01, spoken + silence - time.monotonic())):
            with lock:
                now = time.monotonic()
                if now - spoken < silence:
                    continue
                since = min(under_way.values(), default=began)
                doing = "; ".join(under_way) or "between tasks"
                say(f"Still working after {max(1, round((now - since) / 60))} min: {doing}")
                spoken = now

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield speak
    finally:
        stop.set()
        watcher.join()
