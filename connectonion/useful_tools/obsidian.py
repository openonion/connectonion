"""
Purpose: Discover Obsidian vaults, read selected Markdown, and preview-bound create/append/replace
LLM-Note:
  Dependencies: imports from [json, os, sys, pathlib, dataclasses, typing, yaml, _attachment_files] | imported by [cli/commands/obsidian_commands.py]
  Data flow: registry → vault records; explicit folders → filename index → selected Markdown → parsed notes, links and backlinks → list/read/search
  State/Effects: reads stay scoped; create/append/replace preview by default and publish one file only with yes plus expect
  Errors: ObsidianError for unavailable registry/directories or an incomplete note load; ValueError for unsafe scope, note paths or queries
"""

import json
import uuid
import os
import posixpath
import re
import shlex
import stat
import sys
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import cached_property
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Sequence
from urllib.parse import unquote

import yaml

from ._attachment_files import path_of_open_file

HELP = "co obsidian vaults --help"
EXCLUDED_DIRS = frozenset({".obsidian", ".trash", ".git"})


class ObsidianError(Exception):
    """What went wrong, the next command, and any selected files that could not load."""

    def __init__(self, message: str, next_step: str, *, failed_paths=None):
        super().__init__(message)
        self.next_step = next_step
        self.failed_paths = failed_paths


@dataclass(frozen=True)
class _Scope:
    """Canonical roots; readers must still skip excluded directories and symlinks."""

    vault_path: Path
    folders: tuple[Path, ...]
    excluded_dirs: frozenset[str] = EXCLUDED_DIRS


def _registry_path() -> Path:
    """Only the native registry for this platform; discovery never searches the disk."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/obsidian/obsidian.json"
    if sys.platform.startswith("linux"):
        return Path.home() / ".config/obsidian/obsidian.json"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if not appdata or not appdata.strip():
            raise ObsidianError("APPDATA is missing; cannot locate the Obsidian registry.", HELP)
        return Path(appdata) / "obsidian/obsidian.json"
    raise ObsidianError("Obsidian vault discovery supports macOS, Linux and Windows.", HELP)


def _registry_entries(data) -> list[dict]:
    """Unknown fields are harmless; paths and an optional boolean open flag must be usable."""
    if not isinstance(data, dict) or not isinstance(data.get("vaults", {}), dict):
        raise ObsidianError("The Obsidian registry must contain a vaults object.", HELP)
    entries = list(data.get("vaults", {}).values())
    for entry in entries:
        if not isinstance(entry, dict):
            raise ObsidianError("The Obsidian registry contains an invalid vault entry.", HELP)
        path = entry.get("path")
        if not isinstance(path, str) or not path.strip() or "\x00" in path:
            raise ObsidianError("A registered Obsidian vault has no valid path.", HELP)
        if not Path(path).is_absolute():
            raise ObsidianError("Registered Obsidian vault paths must be absolute.", HELP)
        if "open" in entry and not isinstance(entry["open"], bool):
            raise ObsidianError("A registered Obsidian vault has an invalid open flag.", HELP)
    return entries


def _read_vault_registry(registry_path: Path) -> list[dict]:
    """Missing registration is an empty result; a damaged file is never an empty success."""
    try:
        content = registry_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except UnicodeError:
        raise ObsidianError("The Obsidian registry is not valid UTF-8.", HELP) from None
    except OSError:
        raise ObsidianError("Cannot read the Obsidian registry. Check its permissions.", HELP) from None
    try:
        data = json.loads(content)
    except ValueError:
        raise ObsidianError("The Obsidian registry is not valid JSON.", HELP) from None
    return _registry_entries(data)


def discover_vaults() -> list[dict]:
    """Registered vaults only, including stale paths; no note contents are opened."""
    vaults = {}
    for entry in _read_vault_registry(_registry_path()):
        path = Path(entry["path"]).expanduser()
        try:
            path = path.resolve()
            available = path.is_dir()
        except (OSError, RuntimeError):
            path = Path(os.path.abspath(path))
            available = False
        # normcase uses the native Windows path rules; POSIX paths retain their case.
        key = os.path.normcase(str(path))
        if key in vaults:
            vaults[key]["open"] |= entry.get("open", False)
        else:
            vaults[key] = {"name": path.name or str(path), "path": str(path),
                           "available": available, "open": entry.get("open", False)}
    return sorted(vaults.values(), key=lambda v: (v["name"], v["path"]))


def _directory(path: Path) -> Path:
    """Require a readable directory, without opening any of its children."""
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_dir():
            raise ObsidianError("The selected Obsidian scope must be a directory.", HELP)
        if not os.access(resolved, os.R_OK | os.X_OK):
            raise ObsidianError("Cannot read the selected Obsidian directory.", HELP)
    except (OSError, RuntimeError):
        raise ObsidianError("The selected Obsidian directory is missing or unreadable.", HELP) from None
    return resolved


def _scope_folder(vault: Path, folder: str) -> Path:
    """Refuse excluded directories and every selected symlink, including links within the vault."""
    if not isinstance(folder, str) or not folder.strip() or "\x00" in folder:
        raise ValueError("Choose a non-empty vault-relative folder.")
    relative = Path(folder)
    if relative.root or relative.drive or ".." in relative.parts:
        raise ValueError("Folders must be vault-relative, without '..' traversal.")
    excluded = {os.path.normcase(name) for name in EXCLUDED_DIRS}
    current = vault
    for part in relative.parts:
        if os.path.normcase(part) in excluded:
            raise ValueError("The .obsidian, .trash and .git directories are always excluded.")
        current = current / part
        if current.is_symlink():
            raise ValueError("Obsidian folder scopes cannot follow symlinks.")
    selected = _directory(current)
    if selected != current or not selected.is_relative_to(vault):
        raise ValueError("The selected folder must remain inside the vault.")
    return selected


def _canonical_vault(vault_path: Path) -> Path:
    vault_path = Path(vault_path).expanduser()
    if vault_path.is_symlink():
        raise ValueError("Obsidian folder scopes cannot follow a symlink vault.")
    return _directory(vault_path)


def _validate_scope(vault_path: Path, folders: Sequence[str]) -> _Scope:
    """Validate all selections before removing overlap; '.' still carries the system exclusions."""
    if vault_path is None or not str(vault_path).strip():
        raise ValueError("Choose an explicit Obsidian vault path.")
    if not folders or isinstance(folders, (str, bytes)):
        raise ValueError("Choose folders explicitly; use '.' for the whole vault.")
    vault = _canonical_vault(vault_path)
    selected = {_scope_folder(vault, folder) for folder in folders}
    roots = []
    for path in sorted(selected, key=lambda p: (len(p.parts), str(p))):
        if not any(path.is_relative_to(root) for root in roots):
            roots.append(path)
    return _Scope(vault, tuple(roots))


# -- scope reads ----------------------------------------------------------

@dataclass(frozen=True)
class _VaultIndex:
    """Relative filenames only; resolving a link never opens its target."""

    paths: tuple[str, ...]

    @cached_property
    def by_path(self) -> dict[str, list[str]]:
        matches = {}
        for path in self.paths:
            matches.setdefault(os.path.normcase(path), []).append(path)
        return matches

    @cached_property
    def by_name(self) -> dict[str, list[str]]:
        matches = {}
        for path in self.paths:
            matches.setdefault(os.path.normcase(PurePosixPath(path).name), []).append(path)
        return matches


def _in_scope(scope: _Scope, path: Path) -> bool:
    return any(path.is_relative_to(root) for root in scope.folders)


@contextmanager
def _open_directory(path: Path):
    """Pin every directory component on POSIX, without following a replaced symlink."""
    if os.open not in os.supports_dir_fd:
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise OSError("The directory changed while reading it")
        yield None
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def list_vault_root(vault_path: Path) -> dict:
    """List immediate folders and Markdown filenames without reading or descending."""
    return _list_canonical_vault_root(_validate_scope(vault_path, (".",)).vault_path)


def _list_canonical_vault_root(vault: Path) -> dict:
    """Keep a navigation row's resolved vault fixed while listing its names."""
    folders, notes = [], []
    try:
        with _open_directory(vault) as descriptor, os.scandir(vault if descriptor is None else descriptor) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False) and entry.name.casefold() not in EXCLUDED_DIRS:
                    folders.append(entry.name)
                elif entry.name.lower().endswith(".md") and entry.is_file(follow_symlinks=False):
                    notes.append(entry.name)
    except OSError:
        raise ObsidianError("Cannot list the Obsidian vault directory. Check directory access.", HELP) from None
    def display_order(name):
        return name.startswith("."), name.casefold(), name
    return {"vault": str(vault), "folders": sorted(folders, key=display_order),
            "notes": sorted(notes, key=display_order)}


def _walk_files(path: Path, descriptor=None):
    """Enumerate filenames once, skipping system directories and all symlinks."""
    excluded = {os.path.normcase(name) for name in EXCLUDED_DIRS}
    with os.scandir(descriptor if descriptor is not None else path) as entries:
        for entry in entries:
            if entry.is_symlink():
                continue
            child = path / entry.name
            if entry.is_dir(follow_symlinks=False):
                if os.path.normcase(entry.name) in excluded:
                    continue
                if descriptor is None:
                    with _open_directory(child) as handle:
                        yield from _walk_files(child, handle)
                else:
                    handle = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                     dir_fd=descriptor)
                    try:
                        yield from _walk_files(child, handle)
                    finally:
                        os.close(handle)
            elif entry.is_file(follow_symlinks=False):
                yield child


def _build_scope_index(scope: _Scope) -> _VaultIndex:
    """Index filenames, including attachments, inside the selected folders."""
    paths = []
    try:
        for folder in scope.folders:
            with _open_directory(folder) as descriptor:
                paths.extend(path.relative_to(scope.vault_path).as_posix()
                             for path in _walk_files(folder, descriptor))
    except (OSError, RuntimeError):
        raise ObsidianError("Cannot complete the Obsidian filename index. Check directory access.", HELP) from None
    return _VaultIndex(tuple(sorted(paths)))


def _resolve_note_path(scope: _Scope, note_path: str) -> str:
    """Refuse unsafe paths before loading any note in the selected scope."""
    if not isinstance(note_path, str) or not note_path.strip() or "\x00" in note_path:
        raise ValueError("Choose a non-empty vault-relative Markdown path.")
    relative = PurePosixPath(note_path)
    native = Path(note_path)
    if "\\" in note_path:
        raise ValueError("Use forward slashes in vault-relative note paths.")
    if relative.is_absolute() or native.root or native.drive or ".." in relative.parts or ".." in native.parts:
        raise ValueError("Note paths must be vault-relative, without '..' traversal.")
    if relative.suffix.lower() != ".md":
        raise ValueError("Choose a Markdown (.md) note.")
    if not _in_scope(scope, scope.vault_path / relative):
        raise ValueError("The requested note is outside the selected folders.")
    current = scope.vault_path
    excluded = {os.path.normcase(name) for name in scope.excluded_dirs}
    for part in relative.parts:
        if os.path.normcase(part) in excluded:
            raise ValueError("The .obsidian, .trash and .git directories are always excluded.")
        current = current / part
        if current.is_symlink():
            raise ValueError("Obsidian note reads cannot follow symlinks.")
    try:
        if current.resolve(strict=True) != current or not current.is_file():
            raise OSError
    except (OSError, RuntimeError):
        raise ObsidianError(f"Cannot find or read note {relative.as_posix()!r}.", HELP) from None
    return relative.as_posix()


def _read_markdown(scope: _Scope, path: Path) -> tuple[str, int]:
    """Authorize the open handle before reading; keep UTF-8 content and newline bytes intact."""
    key = _resolve_note_path(scope, path.relative_to(scope.vault_path).as_posix())
    path = scope.vault_path / key
    with _open_directory(path.parent) as parent:
        flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
        descriptor = os.open(path.name if parent is not None else path, flags, dir_fd=parent)
        with os.fdopen(descriptor, "r", encoding="utf-8", newline="") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or path_of_open_file(stream) != path:
                raise OSError("The note changed location while opening it")
            content = stream.read()
            after = os.fstat(stream.fileno())
            if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                raise OSError("The note changed while reading it")
    return content, before.st_mtime_ns


# -- explicit writes ------------------------------------------------------

def _write_target(scope: _Scope, note_path: str, operation: str) -> Path:
    """Validate one path, including a missing leaf, without indexing the vault."""
    if (not isinstance(note_path, str) or not note_path.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in note_path)):
        raise ValueError("Choose a non-empty vault-relative Markdown path.")
    relative = PurePosixPath(note_path)
    if ("\\" in note_path or relative.is_absolute() or PureWindowsPath(note_path).drive
            or ".." in relative.parts or relative.suffix.lower() != ".md"):
        raise ValueError("Choose a vault-relative .md path with forward slashes and no '..' traversal.")
    if sys.platform == "win32" and any(char in '<>:"|?*' for char in note_path):
        # Not only invalid names: 'A.md:x.md' would write a hidden stream inside A.md.
        raise ValueError('Windows note names cannot contain < > : " | ? or *.')
    current = scope.vault_path
    excluded = {name.casefold() for name in scope.excluded_dirs}
    for part in relative.parts:
        current /= part
        if part.casefold() in excluded or current.is_symlink():
            raise ValueError("Obsidian writes cannot use symlinks or .obsidian, .trash and .git directories.")
    if not _in_scope(scope, current):
        raise ValueError("The requested note is outside the selected folders.")
    if _directory(current.parent) != current.parent:
        raise ValueError("The note's parent directory changed. Choose the path again.")
    if operation == "create" and current.exists():
        raise ObsidianError("The note already exists; create never overwrites it.", "co obsidian read --help")
    if operation != "create" and not current.is_file():
        raise ObsidianError(f"The note does not exist or is not a regular file; {operation} never creates it.",
                            "co obsidian create --help")
    if operation != "create" and (not current.stat().st_mode & 0o222 or not os.access(current, os.W_OK)):
        raise ObsidianError("The note is read-only. Check its file permissions first.",
                            f"co obsidian {operation} --help")
    # Windows matches any letter case; resolving keeps the note's own spelling when it is replaced.
    return current if operation == "create" else current.resolve(strict=True)


def _write_snapshot(scope: _Scope, path: Path, operation: str) -> tuple[bytes, tuple]:
    if operation == "create":
        return b"", ()
    if path.stat(follow_symlinks=False).st_nlink != 1:
        raise ObsidianError("Cannot change a note with a hard link; choose an independent file.",
                            f"co obsidian {operation} --help")
    content, modified = _read_markdown(scope, path)
    info = path.stat(follow_symlinks=False)
    if info.st_nlink != 1 or info.st_mtime_ns != modified:
        raise OSError("The note changed while reading it")
    return content.encode("utf-8"), (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _write_version(scope: _Scope, path: Path, operation: str, content: str, before: bytes, identity: tuple) -> str:
    """Bind a copied confirmation to the operation, scope, input and original version."""
    selection = [operation, str(scope.vault_path), path.relative_to(scope.vault_path).as_posix(),
                 sorted(str(folder) for folder in scope.folders), content, sha256(before).hexdigest(), identity,
                 [(folder.stat().st_dev, folder.stat().st_ino)
                  for folder in (scope.vault_path, *scope.folders, path.parent)]]
    return sha256(json.dumps(selection, ensure_ascii=False).encode("utf-8")).hexdigest()


def _append_bytes(before: bytes, content: bytes) -> bytes:
    if not content:
        return before
    separator = b""
    if before and not before.endswith((b"\n", b"\r")):
        separator = b"\r\n" if b"\r\n" in before else b"\n"
    return before + separator + content


def _replace_bytes(before: bytes, old: str, content: str) -> bytes:
    """Swap the one place that says `old`; none or several is refused, never guessed."""
    wanted = old.encode("utf-8")
    first = before.find(wanted)
    if first == -1:
        raise ObsidianError("The note does not contain that text. Copy it from the note as it is written there.",
                            "co obsidian read --help")
    if before.find(wanted, first + 1) != -1:
        raise ObsidianError("The note contains that text more than once. Give more of the line, so only one place matches.",
                            "co obsidian replace --help")
    return before[:first] + content.encode("utf-8") + before[first + len(wanted):]


def _check_write_current(scope, path, parent, operation, content, before, identity, version):
    """Recheck the lexical path and pinned directory before publishing a staged file."""
    _write_target(scope, path.relative_to(scope.vault_path).as_posix(), operation)
    if parent is not None:
        current, pinned = path.parent.stat(), os.fstat(parent)
        if (current.st_dev, current.st_ino) != (pinned.st_dev, pinned.st_ino):
            raise OSError("The parent directory changed before writing")
    if (_write_snapshot(scope, path, operation) != (before, identity)
            or _write_version(scope, path, operation, content, before, identity) != version):
        raise ObsidianError("The note or scope changed after preview; preview again.",
                            f"co obsidian {operation} --help")


@contextmanager
def _locked_directory(path: Path, operation: str):
    """Keep other CLI writers out of one folder; external editors do not share this lock."""
    lock = None
    with _open_directory(path) as parent:
        try:
            if parent is None:
                # Windows has no directory handles here. It deletes this file on close, even after a crash.
                lock = os.open(path / ".co-note.lock", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY)
            else:
                import fcntl
                fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, FileExistsError):
            raise ObsidianError("Another CLI write is active in this folder. Preview again after it finishes.",
                                f"co obsidian {operation} --help") from None
        try:
            yield parent
        finally:
            if lock is not None:
                os.close(lock)


def _commit_note(scope: _Scope, path: Path, operation: str, data: bytes, before: bytes,
                 identity: tuple, content: str, version: str) -> None:
    """Stage the complete result; ordinary staging failures leave the original intact."""
    with _locked_directory(path.parent, operation) as parent:
        # Names are relative to the pinned directory; without one (Windows) they are full paths.
        folder = path.parent if parent is None else Path()
        staged, target = folder / f".co-note-{uuid.uuid4().hex}.tmp", folder / path.name
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(staged, flags, 0o600, dir_fd=parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            _check_write_current(scope, path, parent, operation, content, before, identity, version)
            if operation == "create" and parent is None:
                os.rename(staged, target)   # Windows refuses a name that exists; POSIX would overwrite it
                staged = None
            elif operation == "create":
                os.link(staged, target, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                os.chmod(staged, stat.S_IMODE(os.stat(target, dir_fd=parent, follow_symlinks=False).st_mode),
                         dir_fd=parent)
                os.replace(staged, target, src_dir_fd=parent, dst_dir_fd=parent)
                staged = None
        finally:
            if staged is not None:
                os.unlink(staged, dir_fd=parent)


def _change_scope_note(scope: _Scope, note_path: str, content: str, *,
                       operation: str, yes: bool, expect: str | None, old: str | None = None) -> dict:
    """Prepare or apply one change using the already validated scope."""
    if not isinstance(content, str):
        raise ValueError("Give note content as text, or use '-' to read standard input.")
    if operation == "replace" and (not old or any(ord(char) < 32 or ord(char) == 127 for char in old)):
        raise ValueError("Give the text to replace as part of one line, not empty and without line breaks or tabs.")
    if (yes and expect is None) or (expect is not None and (not yes or re.fullmatch(r"[0-9a-f]{64}", expect) is None)):
        raise ValueError("Use --expect with --yes and the unchanged hash from the preview's Next command.")
    try:
        if any(ord(char) < 32 or ord(char) == 127 for char in str(scope.vault_path)
               + "".join(str(folder) for folder in scope.folders)):
            raise ValueError("Write scopes must not contain control characters; choose a single-line path.")
        path = _write_target(scope, note_path, operation)
        before, identity = _write_snapshot(scope, path, operation)
        bound = content if old is None else json.dumps([old, content])   # the confirmation covers both texts
        version = _write_version(scope, path, operation, bound, before, identity)
        if expect is not None and version != expect:
            raise ObsidianError("The target, scope or content changed after preview; preview again.",
                                f"co obsidian {operation} --help")
        if operation == "replace":
            data = _replace_bytes(before, old, content)
        else:
            data = content.encode("utf-8") if operation == "create" else _append_bytes(before, content.encode("utf-8"))
        changed = operation == "create" or data != before
        if yes and changed:
            _commit_note(scope, path, operation, data, before, identity, bound, version)
        return {"preview": not yes, "operation": operation, "path": path.relative_to(scope.vault_path).as_posix(),
                "vault": str(scope.vault_path), "expect": version, "changed": changed,
                "bytes_before": len(before), "bytes_after": len(data), "sha256": sha256(data).hexdigest(),
                **({"content": content} if not yes else {}), **({"old": old} if old and not yes else {})}
    except (OSError, UnicodeError) as error:
        raise ObsidianError(f"Cannot {operation} this note ({type(error).__name__}). Check its path and permissions. "
                            "If execution was interrupted, inspect the note before retrying.",
                            "co obsidian read --help") from None


def create_note(vault_path: Path, note_path: str, content: str, *, folders: Sequence[str],
                yes: bool = False, expect: str | None = None) -> dict:
    """Preview a UTF-8 note; yes plus the preview token creates it without overwriting."""
    scope = _validate_scope(vault_path, folders)
    return _change_scope_note(scope, note_path, content, operation="create", yes=yes, expect=expect)


def append_note(vault_path: Path, note_path: str, content: str, *, folders: Sequence[str],
                yes: bool = False, expect: str | None = None) -> dict:
    """Preview an append; yes plus the preview token retains the old bytes and adds text."""
    scope = _validate_scope(vault_path, folders)
    return _change_scope_note(scope, note_path, content, operation="append", yes=yes, expect=expect)


def replace_in_note(vault_path: Path, note_path: str, old: str, content: str, *, folders: Sequence[str],
                    yes: bool = False, expect: str | None = None) -> dict:
    """Preview replacing text that occurs exactly once; yes plus the preview token writes it."""
    scope = _validate_scope(vault_path, folders)
    return _change_scope_note(scope, note_path, content, operation="replace", yes=yes, expect=expect, old=old)


# -- Markdown -------------------------------------------------------------

def _yaml_value(value, ancestors=frozenset()):
    """Convert safe YAML dates to ISO strings and refuse non-JSON or recursive values."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (str, bool, int, float)):
        json.dumps(value, allow_nan=False)
        return value
    if id(value) in ancestors:
        raise ValueError("Recursive YAML properties are not supported")
    parents = ancestors | {id(value)}
    if isinstance(value, list):
        return [_yaml_value(item, parents) for item in value]
    if isinstance(value, dict):
        return {str(_yaml_value(key, parents)): _yaml_value(item, parents) for key, item in value.items()}
    raise ValueError("YAML properties must contain JSON-compatible values")


def _frontmatter(content: str) -> tuple[dict, int]:
    lines = content.splitlines(keepends=True)
    if not lines or lines[0].lstrip("\ufeff").rstrip("\r\n \t") != "---":
        return {}, 0
    for end in range(1, len(lines)):
        if lines[end].rstrip("\r\n \t") in {"---", "..."}:
            data = yaml.safe_load("".join(lines[1:end]))
            if data is not None and not isinstance(data, dict):
                raise ValueError("Frontmatter must be a YAML mapping")
            return _yaml_value(data or {}), sum(len(line) for line in lines[:end + 1])
    raise ValueError("Frontmatter has no closing delimiter")


def _without_code(body: str) -> str:
    """Blank code while preserving offsets, so extracted links retain their original raw text."""
    lines, fence = [], None
    for line in body.splitlines(keepends=True):
        marker = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        in_code = fence is not None or line.startswith(("    ", "\t"))
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif marker:
            fence = marker[1]
            in_code = True
        lines.append(re.sub(r"[^\r\n]", " ", line) if in_code else line)
    text = "".join(lines)
    return re.sub(r"(`+)(?!`)(.*?)(?<!`)\1(?!`)",
                  lambda match: re.sub(r"[^\r\n]", " ", match[0]), text, flags=re.S)


def _extract_tags(content: str, body_offset: int, frontmatter: dict) -> list[str]:
    """Properties first, then body tags; preserve the first spelling of each tag."""
    candidates = []
    for field in ("tags", "tag"):
        value = frontmatter.get(field, [])
        if isinstance(value, str):
            value = re.split(r"[\s,]+", value.strip())
        if isinstance(value, list):
            candidates.extend(item.lstrip("#") for item in value if isinstance(item, str) and item.lstrip("#"))
    body = _without_code(content[body_offset:])
    body = re.sub(r"(?:[a-zA-Z][\w+.-]*://|mailto:|www\.)[^\s<>]+", " ", body)
    body = re.sub(r"(?m)^ {0,3}#{1,6}(?:[ \t]+|$)[^\r\n]*", "", body)
    body = re.sub(r"!?\[\[[^\]\r\n]*\]\]|!?\[[^\]\r\n]*\]\([^\r\n]*?\)", " ", body)
    for match in re.finditer(r"(?<![\w/#\\])#([\w/\-\u0080-\U0010ffff]+)", body):
        characters = []
        for char in match[1]:
            if char not in "_-/" and unicodedata.category(char)[0] not in "LNMS":
                break
            characters.append(char)
        tag = "".join(characters).rstrip("/")
        if tag and not tag.isdecimal():
            candidates.append(tag)
    unique = {}
    for tag in candidates:
        unique.setdefault(tag.casefold(), tag)
    return list(unique.values())


def _closing(text: str, start: int, opening: str, closing: str) -> int | None:
    """Find a balanced Markdown label or destination, respecting escaped delimiters."""
    depth, index = 1, start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _extract_links(content: str, body_offset: int) -> list[dict]:
    """Keep wiki and inline Markdown links in source order, without expanding embeds."""
    raw_body = content[body_offset:]
    body = _without_code(raw_body)
    links, index = [], 0
    while index < len(body):
        start = index
        embedded = body[index:index + 2] == "!["
        if embedded:
            index += 1
        if body[index:index + 1] != "[" or (start and body[start - 1] == "\\"):
            index = start + 1
            continue
        if body[index:index + 2] == "[[":
            end = body.find("]]", index + 2)
            if end < 0 or "\n" in body[index:end]:
                index = start + 1
                continue
            target, separator, alias = raw_body[index + 2:end].partition("|")
            alias = alias if separator else None
            end += 2
        else:
            label = _closing(body, index, "[", "]")
            end = _closing(body, label + 1, "(", ")") if label is not None and body[label + 1:label + 2] == "(" else None
            if end is None:
                index = start + 1
                continue
            alias = raw_body[index + 1:label]
            destination = raw_body[label + 2:end].strip()
            match = re.fullmatch(r'<(.*?)>(?:\s+["\x27].*["\x27])?|(.+?)(?:\s+["\x27].*["\x27])?', destination, re.S)
            target = (match[1] if match[1] is not None else match[2]) if match else destination
            end += 1
        target, separator, anchor = target.partition("#")
        links.append({"raw": raw_body[start:end], "target": target, "alias": alias,
                      "anchor": anchor if separator else None, "embedded": embedded,
                      "target_kind": "note", "resolved_path": None, "resolution": "unresolved"})
        index = end
    return links


def _parse_markdown(content: str, relative_path: str, mtime_ns: int) -> dict:
    """The filename is the title; full source content is returned only once."""
    frontmatter, offset = _frontmatter(content)
    return {"note_key": relative_path, "path": relative_path,
            "title": PurePosixPath(relative_path).stem, "content": content, "body_offset": offset,
            "frontmatter": frontmatter, "tags": _extract_tags(content, offset, frontmatter),
            "links": _extract_links(content, offset), "backlinks": [],
            "modified_at": datetime.fromtimestamp(mtime_ns / 1_000_000_000, timezone.utc).isoformat(),
            "mtime_ns": mtime_ns}


def _link_candidates(target: str, index: _VaultIndex) -> list[str]:
    """An omitted extension means Markdown; attachment extensions must be explicit."""
    wanted = {os.path.normcase(target)}
    if PurePosixPath(target).suffix.lower() != ".md":
        wanted.add(os.path.normcase(target + ".md"))
    return sorted({path for name in wanted for path in index.by_path.get(name, [])})


def _resolve_link(link: dict, source: str, index: _VaultIndex, scope: _Scope) -> None:
    target = link["target"]
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("//"):
        link["resolution"] = "external"
        link["target_kind"] = "attachment"
        return
    wiki = link["raw"].lstrip("!").startswith("[[")
    target = target if wiki else unquote(re.sub(r"\\([\\() ])", r"\1", target))
    suffix = PurePosixPath(target).suffix.lower()
    link["target_kind"] = "note" if not suffix or suffix == ".md" else "attachment"
    if not target:
        candidates = [source]
    elif not wiki:
        key = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
        candidates = [] if key == ".." or key.startswith(("../", "/")) else _link_candidates(key, index)
    elif "/" in target:
        key = posixpath.normpath(target)
        candidates = [] if key == ".." or key.startswith(("../", "/")) else _link_candidates(key, index)
    else:
        local = posixpath.join(posixpath.dirname(source), target)
        candidates = _link_candidates(local, index)
        if not candidates:
            names = {target, target + ".md"} if suffix != ".md" else {target}
            names = {os.path.normcase(name) for name in names}
            candidates = sorted({path for name in names for path in index.by_name.get(name, [])})
    if len(candidates) > 1:
        link["resolution"] = "ambiguous"
    elif candidates:
        path = candidates[0]
        if not _in_scope(scope, scope.vault_path / path):
            link["resolution"] = "out_of_scope"
            return
        link["resolved_path"] = path
        link["target_kind"] = "note" if PurePosixPath(path).suffix.lower() == ".md" else "attachment"
        link["resolution"] = "resolved"


def _resolve_links(notes: list[dict], index: _VaultIndex, scope: _Scope) -> None:
    """Use root paths, then same-directory names, then unique names in the selection."""
    for note in notes:
        for link in note["links"]:
            _resolve_link(link, note["path"], index, scope)


def _build_backlinks(notes: list[dict]) -> None:
    by_path = {note["path"]: note for note in notes}
    for note in notes:
        note["backlinks"] = []
    for source in notes:
        for index, link in enumerate(source["links"]):
            target = by_path.get(link["resolved_path"])
            if target is not None and link["resolution"] == "resolved" and link["target_kind"] == "note":
                target["backlinks"].append({"source_path": source["path"], "link_index": index})


def _load_scope_notes(scope: _Scope) -> list[dict]:
    """All-or-error: parse each selected note once and report every bad file together."""
    index = _build_scope_index(scope)
    notes, failed = [], []
    for key in index.paths:
        if PurePosixPath(key).suffix.lower() != ".md":
            continue
        try:
            content, mtime_ns = _read_markdown(scope, scope.vault_path / key)
            notes.append(_parse_markdown(content, key, mtime_ns))
        except (OSError, UnicodeError, ValueError, yaml.YAMLError, ObsidianError, RecursionError):
            failed.append(key)
    if failed:
        raise ObsidianError("Cannot load Obsidian notes: " + ", ".join(failed), HELP, failed_paths=failed)
    _resolve_links(notes, index, scope)
    _build_backlinks(notes)
    return notes


def _load_notes(vault_path: Path, *, folders: Sequence[str]) -> list[dict]:
    return _load_scope_notes(_validate_scope(vault_path, folders))


def _select_note(notes: list[dict], ref: str) -> dict:
    path_reference = "/" in ref or ref.lower().endswith(".md")
    found = [note for note in notes if note["path" if path_reference else "title"] == ref]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ObsidianError(f"No note {ref!r} in the selected folders.", HELP)
    raise ObsidianError(f"Several notes are named {ref!r}: " + ", ".join(note["path"] for note in found), HELP)


def list_notes(vault_path: Path, *, folders: Sequence[str]) -> list[dict]:
    """Read selected Markdown notes, with properties and links; the vault stays unchanged."""
    return _load_notes(vault_path, folders=folders)


def read_note(vault_path: Path, ref: str, *, folders: Sequence[str]) -> dict:
    """Read a relative path or exact filename title, with backlinks from the same scope."""
    return _read_scope_note(_validate_scope(vault_path, folders), ref)


def _read_scope_note(scope: _Scope, ref: str) -> dict:
    """Keep the caller's validated paths instead of resolving the vault again."""
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("Choose a note path or filename title.")
    if "/" in ref or "\\" in ref or ref.lower().endswith(".md") or Path(ref).is_absolute():
        ref = _resolve_note_path(scope, ref)
    return _select_note(_load_scope_notes(scope), ref)


# -- search ---------------------------------------------------------------

def _property_text(value) -> list[str]:
    if isinstance(value, dict):
        return [text for key, item in value.items() for text in [str(key), *_property_text(item)]]
    if isinstance(value, list):
        return [text for item in value for text in _property_text(item)]
    return [str(value)]


def _search_fields(note: dict) -> dict[str, list[str]]:
    return {"title": [note["title"]], "body": [note["content"][note["body_offset"]:]],
            "tags": note["tags"], "frontmatter": _property_text(note["frontmatter"]),
            "links": [text for link in note["links"] for text in (link["target"], link["alias"]) if text]}


def _field_matches(field: str, values: list[str], term: str) -> bool:
    folded = term.casefold()
    if field == "tags":
        folded = folded.lstrip("#")
        return any(value.casefold() == folded or value.casefold().startswith(folded + "/") for value in values)
    return any(folded in value.casefold() for value in values)


def _match_query(note: dict, terms: list[str]) -> list[str]:
    """Every term must match this note, across the five supported fields."""
    fields = _search_fields(note)
    matches = [{field for field, values in fields.items() if _field_matches(field, values, term)} for term in terms]
    if not all(matches):
        return []
    return [field for field in fields if any(field in match for match in matches)]


def _make_excerpt(note: dict, terms: list[str], fields: list[str]) -> str:
    """Map folded positions back to source characters, including expansions such as ß → ss."""
    values = _search_fields(note)
    body = values["body"][0]
    folded = body.casefold()
    hits = [(folded.find(term.casefold()), len(term.casefold())) for term in terms if term.casefold() in folded]
    if hits:
        positions = [index for index, char in enumerate(body) for _ in char.casefold()]
        start, length = min(hits)
        return body[max(0, positions[start] - 80):positions[start + length - 1] + 81]
    for field in fields:
        for value in values[field]:
            if any(_field_matches(field, [value], term) for term in terms):
                return value
    return ""


def search_notes(vault_path: Path, query: str, *, folders: Sequence[str]) -> list[dict]:
    """Search selected notes with AND terms or quoted phrases; title matches come first."""
    return _search_scope_notes(_validate_scope(vault_path, folders), query)


def _search_scope_notes(scope: _Scope, query: str) -> list[dict]:
    """Search within an already selected scope without following a new vault target."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Choose a non-empty search query.")
    terms = shlex.split(query)
    if not terms or any(not term for term in terms):
        raise ValueError("Choose a non-empty search query.")
    hits = []
    for note in _load_scope_notes(scope):
        fields = _match_query(note, terms)
        if fields:
            hits.append({key: note[key] for key in ("note_key", "path", "title", "modified_at")}
                        | {"matched_fields": fields, "excerpt": _make_excerpt(note, terms, fields)})
    return sorted(hits, key=lambda hit: ("title" not in hit["matched_fields"], hit["path"]))
