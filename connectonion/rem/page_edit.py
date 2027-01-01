"""Edit or delete a people or project page by the owner's word, or by an agent acting on it (#3662).

These pages live in `notebook.db` and their Markdown files are read-only copies, so a hand edit to the file changes
nothing. An edit keeps the text before it for one undo, the same one an investigation keeps. A deleted page goes to
`.state/archived/`, and the database remembers whose page it was, so the next map does not make it again.
"""

import json
from pathlib import Path

from . import page_store
from .files import Notebook, RemError, archive_path, maintenance_lock, read_json, state_path
from .page_versions import WAIT_SECONDS, _refresh, keep_previous


def check(book: Notebook, record: str) -> None:
    category = record.split("/", 1)[0]
    if category not in page_store.CATEGORIES or record.endswith(".policy.md"):
        raise RemError(f"{record} is not a people or project page. It is still a plain file: change or remove "
                       f"{book.root / record} itself")
    if not book.exists(record):
        raise RemError(f"Record not found: {record}; list the notebook for current record paths")


def edit(root: Path, record: str, text: str, *, seen: str | None = None) -> dict:
    """Replace the page's text. `seen` is the text the editor started from; a page changed since is left alone."""
    if not text.strip():
        raise RemError(f"The new text is empty, so {record} was not changed. co rem delete removes a page")
    with maintenance_lock(root, wait=WAIT_SECONDS):
        book = Notebook(root)
        check(book, record)
        before = book.read(record)
        if seen is not None and before != seen:
            raise RemError(f"{record} changed while you were editing it, so your version was not saved")
        changed = book.write(record, text)
        if changed:
            keep_previous(root, record, before, book.read(record))
    if changed:
        _refresh(root)
    return {"record": record, "changed": changed}


def _known_as(book: Notebook, record: str) -> list[str]:
    """What a map would find this page by: a person's addresses and handles, a project's folders."""
    if record.startswith("projects/"):
        from .map import _listed_paths
        return _listed_paths(book.read(record))
    from .investigate import page_handles
    mapped = [address for row in read_json(state_path(book.root, "map.json"), {}).get("people", [])
              if row.get("record") == record for address in row.get("addresses", [])]
    return sorted({handle.casefold() for handle in (*page_handles(book, record)[1], *mapped)})


def delete(root: Path, record: str) -> dict:
    """Take the page out of the notebook, and keep a map from making it again."""
    with maintenance_lock(root, wait=WAIT_SECONDS):
        book = Notebook(root)
        check(book, record)
        if record == (read_json(state_path(root, "map.json"), {}).get("owner") or {}).get("record"):
            raise RemError(f"{record} is your own page, which REM needs. Change it instead: `co rem edit me`")
        title = next((line[2:].strip() for line in book.read(record).splitlines() if line.startswith("# ")), "")
        mark = {"title": title, "known_as": _known_as(book, record)}
        kept = book.archive(record)
        page_store.mark_deleted(root, record, json.dumps(mark, ensure_ascii=False))
    _refresh(root)
    return {"record": record, "deleted": True, "kept": kept.relative_to(root).as_posix()}


def deleted(root: Path) -> dict[str, dict]:
    """{page the owner deleted: {title, known_as}}."""
    return {record: json.loads(mark) for record, mark in page_store.deleted(root).items()}


def kept_out(root: Path, category: str) -> set[str]:
    """The addresses, handles or folders of this category's deleted pages: a map makes no page for them."""
    return {name for record, mark in deleted(root).items() if record.startswith(category + "/") for name in mark["known_as"]}


def undelete(root: Path, name: str) -> dict:
    """Put a deleted page back, named by its path, file name, title, or an address or folder."""
    with maintenance_lock(root, wait=WAIT_SECONDS):
        gone, wanted = deleted(root), name.casefold()
        found = [name] if name in gone else [record for record, mark in gone.items() if wanted in {
            record.casefold(), Path(record).stem.casefold(), mark["title"].casefold(), *map(str.casefold, mark["known_as"])}]
        if len(found) != 1:
            listed = "; ".join(f"{gone[record]['title']} ({record})" for record in found or gone)
            raise RemError((f'More than one deleted page is named "{name}": ' if found else f'No deleted page is named "{name}". '
                            + ("Deleted pages: " if gone else "No page has been deleted")) + listed)
        record, book = found[0], Notebook(root)
        kept = archive_path(root, record)
        if not kept.is_file():
            raise RemError(f"{record} cannot be put back: its text is no longer in {kept.parent}")
        book._save(record, kept.read_bytes().decode("utf-8"))
        kept.unlink()
    _refresh(root)
    return {"record": record, "restored": True}
