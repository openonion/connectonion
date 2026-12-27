"""Files that go with a handoff as they are: a PDF, a picture, a spreadsheet.

Code travels as a git patch (sessions.code_patch). A file the session made outside a repository, or
one git ignores, had no way to go: the recipient got the note about a PDF and not the PDF (2026-12-25).
`co handoff send --file` names it, the approved bundle records its name, size and sha256, and the bytes
are read again when it is sent, so a file that changed after the preview is refused, not sent.
"""

import base64
import hashlib
from pathlib import Path

# What one handoff carries, files and code together. The backend takes 60 MB of ciphertext, which
# leaves room for what git adds to a binary file and for the session copy (oo-api messages/drops.py).
LIMIT = 50 * 1024 * 1024


def human(size: int) -> str:
    return f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{max(1, size // 1024)} KB"


def read(paths: list[Path]) -> list[dict]:
    """[{path, name, size, sha256}], or ValueError naming the file that cannot go."""
    found = []
    for path in map(Path, paths):
        size = path.stat().st_size   # before reading: a 10 GB video is refused, not loaded
        if size > LIMIT:
            raise ValueError(f"{path.name} is {human(size)} ({size:,} bytes); a handoff carries at most {human(LIMIT)} ({LIMIT:,})")
        if path.name in [f["name"] for f in found]:
            raise ValueError(f"two files are called {path.name}; rename one")
        found.append({"path": str(path.resolve()), "name": path.name, "size": size, "sha256": _sha256(path.read_bytes())})
    total = sum(f["size"] for f in found)
    if total > LIMIT:
        raise ValueError(f"the files come to {human(total)} ({total:,} bytes); a handoff carries at most {human(LIMIT)} ({LIMIT:,})")
    return found


def listed(files: list[dict]) -> list[dict]:
    """What the bundle says of them: never the path on this machine."""
    return [{key: f[key] for key in ("name", "size", "sha256")} for f in files]


def text_of(file: dict) -> str | None:
    """Its text, for the credential check; None for one that is not text, which nothing here can check."""
    try:
        return Path(file["path"]).read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def pack(file: dict) -> str:
    """Its bytes for the sealed part of the handoff, or ValueError when they are not the approved ones."""
    path = Path(file["path"])
    data = path.read_bytes() if path.exists() else b""
    if _sha256(data) != file["sha256"]:
        raise ValueError(f"{path} {'changed since' if path.exists() else 'is gone; it was there at'} the preview")
    return base64.b64encode(data).decode()


def unpack(bundle: dict, packed: list[str]) -> list[bytes]:
    """The bytes of each file the bundle lists, in its order; ValueError unless they are what the sender approved."""
    found = [base64.b64decode(text) for text in packed]
    if [_sha256(data) for data in found] != [f["sha256"] for f in bundle.get("files") or []]:
        raise ValueError(f"the files for {bundle['id']} on the server differ from what the sender approved")
    return found


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
