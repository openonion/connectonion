"""Owner-only REM actions shared by the loopback and signed transports."""
import base64
import json
import re
import tempfile
from pathlib import Path

from . import task_records as tasks
from .files import RemError, maintenance_lock, state_path

PREFIX = "rem-personal:"
MARK = "\n\n[REM attached files] "


def _personal(task):
    return (len(task["source"]) == 1 and task["source"][0].startswith(PREFIX)
            and not task["asking"] and not task["bot"] and task["status"] in ("open", "done"))


def _row(task):
    return dict(id=task["id"], title=task["title"], done=task["status"] == "done")


def rows(root: Path) -> list[dict]:
    return [_row(t) for t in reversed(tasks.listing(root)) if _personal(t)]


def command(root: Path, request: dict) -> dict:
    action = request.get("action")
    if action == "transcribe":
        from ..audio_asr import asr
        audio = _decode(request.get("audio"))
        if audio[4:8] != b"ftyp":
            raise RemError("Expected an M4A recording")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.m4a"
            path.write_bytes(audio)
            return asr(path)
    with maintenance_lock(root):
        if action == "create":
            key, title = request.get("key"), request.get("title")
            if (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)
                    or not isinstance(title, str) or not 1 <= len(title.strip()) <= 300 or not title.isprintable()):
                raise RemError("Invalid task")
            source = PREFIX + key
            for task in tasks.listing(root):
                if task["source"] == [source]:
                    if task["title"] != title.strip():
                        raise RemError("Task already exists")
                    return _row(task)
            line = tasks._history_line(None, "owner", "create", {"title": title.strip(), "source": [source]})
            task = dict(id=tasks._new_id(), history=[line], context=[])
        elif action in ("finish", "reopen") and isinstance(request.get("task"), str):
            task = tasks.read(root, request["task"])
            if not _personal(task):
                raise RemError("Task needs its own decision")
            if (task["status"] == "done") == (action == "finish"):
                return _row(task)
            task["history"].append(tasks._history_line(None, "owner", "done" if action == "finish" else "reopen", {}))
        else:
            raise RemError("Invalid action")
        tasks._save(root, task)
        return _row(tasks.read(root, task["id"]))


def _decode(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 4_000_000:
        raise RemError("Invalid upload")
    return base64.b64decode(raw, validate=True)


def with_files(root: Path, text: str, raw: str | None) -> str:
    if raw is None:
        return text
    if not isinstance(raw, str) or len(raw.encode()) > 4_020_000:
        raise RemError("Invalid files")
    files = json.loads(raw)
    if not isinstance(files, list) or not 1 <= len(files) <= 5:
        raise RemError("Invalid files")
    blobs = {}
    for item in files:
        name = item.get("name") if isinstance(item, dict) else None
        if (not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.encode()) <= 180
                or name.startswith(".") or "/" in name or "\\" in name or name in blobs):
            raise RemError("Invalid file name")
        blobs[name] = _decode(item.get("data"))
    folder = state_path(root, "chat-files")
    if folder.is_symlink():
        raise RemError("Invalid file store")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(dir=folder))
    for name, data in blobs.items():
        with (dest / name).open("xb") as out:
            out.write(data)
    return text + MARK + json.dumps([str(dest / name) for name in blobs], ensure_ascii=False)


def display(text: str) -> str:
    body, sep, tail = text.rpartition(MARK)
    if sep:
        try:
            paths = json.loads(tail)
            if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
                return body + "".join("\n📎 " + Path(p).name for p in paths)
        except ValueError:
            pass
    return text
