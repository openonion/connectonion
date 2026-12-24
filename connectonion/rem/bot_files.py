"""File delivery for native REM turns. Never open a path found in assistant text."""
import base64
import hashlib
import logging
import os
import re
import stat
import unicodedata
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .files import RemError, state_path

LIMIT = 3_000_000


@contextmanager
def output_folder(enabled: bool) -> Iterator[Path | None]:
    if not enabled:
        yield None
        return
    try:
        folder = TemporaryDirectory(prefix='rem-reply-')
    except OSError:
        logging.getLogger(__name__).warning("REM reply folder unavailable")
        yield None
        return
    try:
        yield Path(folder.name)
    finally:
        try:
            folder.cleanup()
        except OSError:
            logging.getLogger(__name__).warning("REM reply folder cleanup failed")


def _bytes(path: Path, limit: int) -> bytes:
    def check(info):
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
            raise RemError('Invalid output file')

    check(path.lstat())
    flags = getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with open(path, 'rb', opener=lambda name, mode: os.open(name, mode | flags)) as stream:
        info = os.fstat(stream.fileno())
        check(info)
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise RemError('File changed during delivery')
        return data


def _filename(name: object) -> bool:
    return (isinstance(name, str) and name.isprintable() and 0 < len(name.encode()) <= 180
            and not name.startswith('.') and not any(c in name for c in '/\\:'))


def _outputs(folder: Path) -> dict[str, bytes]:
    if folder.is_symlink():
        raise RemError('Invalid output folder')
    remaining = LIMIT
    outputs, seen = {}, set()
    for path in folder.iterdir():
        name = path.name
        key = unicodedata.normalize('NFC', name).lower()
        if key in seen or len(outputs) >= 5 or not _filename(name):
            raise RemError('Invalid output name')
        seen.add(key)
        outputs[name] = _bytes(path, remaining)
        remaining -= len(outputs[name])
    return outputs


def capture(root: Path, folder: Path) -> list[dict]:
    """Copy the complete result out of the temporary workspace or expose none of it."""
    outputs = _outputs(folder)
    if not outputs:
        return []
    store = state_path(root, 'bot-files')
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved, files = [], []
    try:
        for name, data in sorted(outputs.items()):
            path = store / uuid4().hex
            with open(path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
                saved.append(path)
                stream.write(data)
            files.append(dict(name=name, size=len(data), id=path.name, sha256=hashlib.sha256(data).hexdigest()))
    except OSError:
        for path in saved:
            path.unlink(missing_ok=True)
        raise
    return files


def visible(message: dict) -> list[dict]:
    rows = message.get('rem_files')
    if message.get('role') != 'assistant' or not isinstance(rows, list) or len(rows) > 5:
        return []
    result = []
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not re.fullmatch('[a-f0-9]{32}', row['id'])
                or not isinstance(row.get('sha256'), str) or not re.fullmatch('[a-f0-9]{64}', row['sha256'])
                or type(row.get('size')) is not int or not 0 < row['size'] <= LIMIT
                or not _filename(row.get('name'))):
            return []
        result.append({k: row[k] for k in ('id', 'name', 'size', 'sha256')})
    return result


def download(root: Path, messages: list[dict], key: str) -> dict:
    for message in reversed(messages):
        for item in message.get('files', []):
            if item['id'] != key:
                continue
            try:
                data = _bytes(state_path(root, 'bot-files/' + key), item['size'])
            except (RemError, OSError):
                break
            if len(data) == item['size'] and hashlib.sha256(data).hexdigest() == item['sha256']:
                return {**item, 'data': base64.b64encode(data).decode()}
    raise RemError('File unavailable')


def consultation(folder: Path, mail) -> dict | None:
    """Only a dedicated control file can request a consultation, never chat text."""
    import json
    path = folder / '.rem-consult.json'
    if folder.is_symlink():
        return {'status': 'invalid'}
    try:
        data = _bytes(path, 24576)
    except FileNotFoundError:
        return None
    except (OSError, RemError):
        return {'status': 'invalid'}
    path.unlink()
    try:
        request = json.loads(data)
    except (ValueError, RecursionError):
        return {'status': 'invalid'}
    if not isinstance(request, dict) or set(request) != {'to', 'text'}:
        return {'status': 'invalid'}
    return mail.send(**request)
