"""
Purpose: What the vault holds, as an agent may know it: a name, an account and a site, never a value
LLM-Note:
  Dependencies: imports from [re, dataclasses, pathlib, rem/files.py, rem/schedule.default_root] | imported by [cli/commands/vault_commands.py, cli/browser_agent/vault_fill.py] | tested by [tests/unit/test_vault_entries_and_sites.py]
  Data flow: keys/<name>.md pages of the REM notebook → the Service, Account and Link facts → Entry
  State/Effects: read-only; never opens the Keychain
  Errors: VaultError with the next command when there is no notebook or no such entry
"""

import re
from dataclasses import dataclass
from pathlib import Path


class VaultError(Exception):
    """A refusal in words an agent can act on. Never carries a value."""


@dataclass(frozen=True)
class Entry:
    name: str      # the page's file name, and the Keychain item's
    service: str
    account: str
    link: str      # the site it was saved for, or ""


def _fact(page: str, field: str) -> str:
    found = re.search(rf"(?m)^- {field}: *(.*?) *$", page)
    value = found.group(1) if found else ""
    return "" if value == "Unknown" else value


def _entry(book, record: str) -> Entry:
    page = book.read(record)
    name = record.removeprefix("keys/").removesuffix(".md")
    return Entry(name, _fact(page, "Service"), _fact(page, "Account"), _fact(page, "Link"))


def _notebook(root: Path | None):
    from ..rem.files import Notebook
    from ..rem.schedule import default_root
    root = Path(root) if root else default_root()
    if not root.is_dir():
        raise VaultError("There is no REM notebook on this computer, so nothing is saved on its Keys page. "
                         "Next: co rem init")
    return Notebook(root)


def find(query: str = "", root: Path | None = None) -> list[Entry]:
    """Entries whose name, service, account or site contains every word of `query`."""
    book = _notebook(root)
    words = query.lower().split()
    found = [_entry(book, record) for record in sorted(book.list("keys"))]
    return [e for e in found
            if all(word in f"{e.name} {e.service} {e.account} {e.link}".lower() for word in words)]


def get(name: str, root: Path | None = None) -> Entry:
    book = _notebook(root)
    record = f"keys/{name}.md"
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name or "") or not book.exists(record):
        raise VaultError(f"No entry is named {name!r}. Next: co vault find <site>")
    return _entry(book, record)
