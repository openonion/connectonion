"""Notebook memory in two lanes (#2828, owner's decision C, 2026-11-29).

`.state/memory.md` holds worker lines, exactly as a worker wrote them; nothing
here edits or replaces one. Code may also distil or merge them, but such a line
goes to `.state/memory-model.md`, starts with the `model` marker and names the
worker lines it came from by id. A worker line's id is a hash of its text, so
the 2,668 lines a notebook already holds have ids without being rewritten.

A model line is a hint toward the worker lines it names, never evidence on its
own: a task is shown both lanes under their own headings, and a model line with
no ids, or with ids no worker line has, is refused when written and dropped
when read. `config set memory.generate false` stops new model lines and leaves
the worker lane as it is.
"""
import hashlib
import re
from pathlib import Path

from .files import state_path

MODEL = "model"
MODEL_FILE = "memory-model.md"
MODEL_CHARS = 400
LINE = re.compile(r"^model · from (m-[0-9a-f]{10}(?:,m-[0-9a-f]{10})*) · (\S.*)$")


class Refused(ValueError):
    """A model line that cannot be traced to a worker line."""


def line_id(line: str, repeat: int = 0) -> str:
    """A hash of the line's text; the nth repeat of the same text in the file gets its own id."""
    text = line.strip() + (f"\0{repeat}" if repeat else "")
    return "m-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.is_file() else []


def verbatim(root) -> dict:
    """Worker lines by id, in file order."""
    seen, rows = {}, {}
    for line in _lines(state_path(root, "memory.md")):
        key = line.strip()
        rows[line_id(line, seen.get(key, 0))] = line
        seen[key] = seen.get(key, 0) + 1
    return rows


def generated(root, known: dict | None = None) -> list[dict]:
    """Model lines whose every id is a worker line; any other line is dropped."""
    known = verbatim(root) if known is None else known
    rows = []
    for line in _lines(state_path(root, MODEL_FILE)):
        match = LINE.match(line)
        if match and all(source in known for source in match[1].split(",")):
            rows.append({"line": line, "sources": match[1].split(","), "text": match[2]})
    return rows


def enabled(root) -> bool:
    from .config import read_config
    try:
        return bool(read_config(Path(root)).get("memory", {}).get("generate", True))
    except Exception:
        return False  # A config that cannot be read never turns generation on.


def add_generated(root, text: str, sources) -> str | None:
    """Append one model line; refuse it without worker ids. None when generation is off or the line is already there."""
    sources = list(dict.fromkeys(sources or []))
    text = " ".join(str(text).split())[:MODEL_CHARS]
    if not sources:
        raise Refused("A model memory line needs the ids of the worker lines it came from")
    known = verbatim(root)
    unknown = [source for source in sources if source not in known]
    if unknown:
        raise Refused("A model memory line names ids no worker line has: " + ", ".join(unknown))
    if not text:
        raise Refused("A model memory line needs text")
    if not enabled(root):
        return None
    line = f"{MODEL} · from {','.join(sources)} · {text}"
    path = state_path(root, MODEL_FILE)
    if line in _lines(path):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(("\n" if before and not before.endswith("\n") else "") + line + "\n")
    return line


def _key(line: str) -> str:
    return re.sub(r"[\W_]+", " ", line.casefold()).strip()


def merge(root, lines=None) -> list[str]:
    """One model line for each worker line said again: it points at every copy, which all stay.

    `lines` limits the merge to groups holding one of them (a turn's new lines); None merges the whole lane."""
    known = verbatim(root)
    groups = {}
    for source, line in known.items():
        groups.setdefault(_key(line), []).append(source)
    wanted = None if lines is None else {_key(line) for line in lines}
    written = []
    for key, sources in groups.items():
        if len(sources) > 1 and key and (wanted is None or key in wanted):
            line = add_generated(root, f"said {len(sources)} times: {known[sources[-1]]}", sources)
            written += [line] if line else []
    return written


NEXT = re.compile(r"(?mi)^\s*(?:[-*]\s*)?next\s*:\s*(\S.*)$")


def distil(root, record: str, report: str, lines) -> str | None:
    """The report's `next:` for this page, pointing at the worker lines its turn left."""
    match = NEXT.search(report or "")
    if not match or not lines:
        return None
    known = verbatim(root)
    latest = {}
    for source, line in known.items():  # a turn's lines are the newest copies of their text
        latest[line.strip()] = source
    return add_generated(root, f"{Path(record).stem} · next (from its report): {match[1]}",
                         [latest[line.strip()] for line in lines if line.strip() in latest])


def after_accept(root, record: str, report: str, lines) -> list[str]:
    """What code writes when a turn's worker lines are accepted; nothing when generation is off."""
    if not lines or not enabled(root):
        return []
    written = merge(root, lines)
    try:
        line = distil(root, record, report, lines)
    except Refused:  # a turn is accepted on its page; a model line that cannot be traced is just not written
        line = None
    return written + ([line] if line else [])


def counts(root) -> dict:
    known = verbatim(root)
    return {"verbatim": len(known), "model": len(generated(root, known))}


def render(worker_text: str, model_rows: list[dict], total: dict) -> str:
    """Both lanes for a prompt, apart and named."""
    parts = []
    if worker_text:
        parts.append(f"Worker memory lines, as workers wrote them ({len(worker_text.splitlines())} of "
                     f"{total['verbatim']} shown):\n" + worker_text)
    if model_rows:
        parts.append(f"Model memory lines, written by code from the worker lines whose ids they name "
                     f"({len(model_rows)} of {total['model']} shown). A model line is a hint toward those "
                     "worker lines, never evidence on its own: ground a fact in a worker line or a source.\n"
                     + "\n".join(row["line"] for row in model_rows))
    return "\n\n".join(parts)
