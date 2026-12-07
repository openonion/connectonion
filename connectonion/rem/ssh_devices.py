"""Literal device evidence from user SSH files. No SSH client or hostname lookup."""

import fnmatch
import ipaddress
import re
import shlex
import stat
from pathlib import Path

from .files import KEY_SHAPES

HOST = re.compile(r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,252}|[0-9a-fA-F:]+)\Z")
BRACKETED = re.compile(r"\[([^\]]+)\]:([0-9]{1,5})\Z")
DIRECTIVE = re.compile(r"^\s*([a-zA-Z]+)(?:\s*=\s*|\s+|$)(.*)$")
INCLUDE = re.compile(r"[a-zA-Z0-9_./+*?\[\]~-]+\Z")
FILE_LIMIT = 8 * 1024 * 1024
CONFIG_LIMIT = 128
CONFIG_ENTRIES = 2048
ROUTING = {"canonicalizehostname", "proxycommand", "proxyjump", "hostkeyalias"}


def hostname(value: str) -> str:
    if not HOST.fullmatch(value) or KEY_SHAPES.search(value):
        return ""
    if ":" in value:
        try:
            return str(ipaddress.IPv6Address(value))
        except ValueError:
            return ""
    return value.lower()


def endpoint(value: str) -> tuple[str, int] | None:
    """A literal known_hosts host token (or a plain host at the default SSH port)."""
    bracketed = BRACKETED.fullmatch(value)
    host, port = (bracketed[1], int(bracketed[2])) if bracketed else (value, 22)
    host = hostname(host)
    return (host, port) if host and 0 < port <= 65535 else None


def label(target: tuple[str, int]) -> str:
    host, port = target
    return host if port == 22 else f"[{host}]:{port}"


def _lines(path: Path, directory: Path):
    """Bounded regular files under .ssh only, with no symlinks or hardlinks."""
    try:
        relative = path.relative_to(directory)
        if any(part.is_symlink() for part in [directory, *(directory / p for p in relative.parents), path]):
            return
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > FILE_LIMIT:
            return
        with path.open("rb") as stream:
            data = stream.read(FILE_LIMIT + 1)
        if len(data) <= FILE_LIMIT:
            return data.decode("utf-8", errors="replace").split("\n")
    except OSError:
        return


def _includes(directory, value):
    if value.startswith("~") and not value.startswith("~/"):
        return []
    if value.startswith("~/"):
        value = str(directory.parent) + value[1:]
    pattern = Path(value)
    if not pattern.is_absolute():
        pattern = directory / pattern
    if not pattern.is_relative_to(directory):
        return []
    parts = pattern.relative_to(directory).parts
    if ".." in parts or any("**" in part for part in parts):
        return []
    # Walk each component without traversing directory symlinks. Restrict the
    # final component to config files, excluding common key and database names.
    paths = [directory]
    for part in parts:
        paths = sorted(child for path in paths if path.is_dir() and not path.is_symlink()
                       for child in path.iterdir() if fnmatch.fnmatchcase(child.name, part)
                       and not child.name.startswith("."))
        if len(paths) > CONFIG_LIMIT:
            return []
    return [p for p in paths if p.is_file() and not p.is_symlink()
            and not p.name.startswith(("id_", "known_hosts", "authorized_keys"))
            and p.suffix not in {".pem", ".key", ".pub", ".ppk"}]


def _matches(name, patterns):
    matched = lambda pattern: fnmatch.fnmatchcase(name, pattern.lower().replace("[", "[[]"))
    return (any(matched(p) for p in patterns if not p.startswith("!"))
            and not any(matched(p[1:]) for p in patterns if p.startswith("!")))


class Config:
    def __init__(self, directory):
        self.aliases = {}
        self.options = []
        self.files = 0
        self.uncertain = False
        self._parse(directory, directory / "config", ("*",), ())

    def _parse(self, directory, path, scope, stack):
        if path in stack or self.files >= CONFIG_LIMIT or len(stack) >= 16:
            self.uncertain = True
            return
        self.files += 1
        lines = _lines(path, directory)
        if lines is None:
            # A missing top-level config is ordinary. A refused Include may
            # have supplied endpoint settings before a later directive.
            self.uncertain |= bool(stack) or path.is_symlink() or path.exists()
            return
        for line in lines:
            if len(self.aliases) >= CONFIG_ENTRIES or len(self.options) >= CONFIG_ENTRIES:
                self.uncertain = True
                return
            match = DIRECTIVE.match(line)
            if not match:
                continue
            key, value = match[1].lower(), match[2]
            if key not in {"host", "match", "include", "hostname", "port", *ROUTING}:
                continue
            try:
                words = shlex.split(value, comments=True)
            except ValueError:
                self.uncertain = True
                continue
            if key == "host":
                scope = tuple(words)
                for word in words:
                    if hostname(word) and _matches(hostname(word), scope):
                        self.aliases.setdefault(word.lower(), word)
            elif key == "match":
                scope = ()
                self.uncertain = True
            elif key == "include":
                if scope == ("*",):
                    for word in words:
                        try:
                            paths = _includes(directory, word) if INCLUDE.fullmatch(word) else []
                        except OSError:
                            paths = []
                        if not paths:
                            self.uncertain = True
                        for child in paths:
                            self._parse(directory, child, scope, (*stack, path))
                elif scope:
                    self.uncertain = True
            elif len(words) == 1 and scope:
                self.options.append((scope, key, words[0]))
            elif scope:
                self.uncertain = True

    def target(self, alias):
        """Resolve endpoint equality only within a fully static user config."""
        if self.uncertain:
            return None
        options = {}
        for scope, key, value in self.options:
            if _matches(alias, scope):
                options.setdefault(key, value)
        if any(options.get(key, "none").lower() not in ("none", "no") for key in ROUTING):
            return None
        host, port = options.get("hostname", alias), options.get("port", "22")
        if re.fullmatch(r"[0-9]{1,5}", port):
            return endpoint(f"[{host}]:{port}")
        return None


def known_hosts(directory):
    """Only the first column of ordinary named host-key records is evidence."""
    targets = set()
    for line in _lines(directory / "known_hosts", directory) or ():
        columns = line.split(None, 3)
        if len(columns) < 3 or columns[0].startswith(("#", "@")):
            continue
        targets.update(target for word in columns[0].split(",") if (target := endpoint(word)))
    return sorted(targets)
