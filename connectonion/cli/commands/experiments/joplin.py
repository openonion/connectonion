"""Joplin (#4219): search the notes on this computer, read one, and add one."""

import re
from datetime import datetime
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, request, text_file

joplin_app = group(
    "joplin",
    "Joplin: search your notes, read one, and add one.",
    "open Joplin on this computer, turn on the Web Clipper service in its Options, Web Clipper, copy the token shown "
    "there, and save it as JOPLIN_TOKEN with co env set --secret",
    'search "tax"',
    writes="Read-only, except add, which previews until --yes.",
)
PORTS = range(41184, 41195)  # Joplin takes the first free one of these, and /ping tells it from another program
NOTE = typer.Argument(..., help="The note's 32-character ID, as co joplin search shows it")


def _address() -> str:
    for port in PORTS:
        address = f"http://127.0.0.1:{port}"
        try:
            if httpx.request("GET", f"{address}/ping", timeout=1).text == "JoplinClipperServer":
                return address
        except httpx.HTTPError:  # nothing there, or a program that is not Joplin: try the next one
            continue
    raise ExperimentError("Joplin is not answering on this computer. Next: open Joplin, and turn on 'Enable Web Clipper "
                          "Service' in its Options, Web Clipper")


def joplin(path: str, params: dict = None, **kwargs):
    token = key("JOPLIN_TOKEN")
    try:
        return request(f"{_address()}/{path}", params={"token": token, **(params or {})}, **kwargs)
    except ExperimentError as error:
        if error.status == 403:
            raise ExperimentError("Joplin refused the token. Copy it again from Joplin's Options, Web Clipper. "
                                  "Next: co env set JOPLIN_TOKEN <token> --secret", status=403) from None
        raise


def _notebooks() -> list:
    """Every notebook. Joplin gives 100 at a time."""
    found, page = [], 1
    while True:
        answer = joplin("folders", {"page": page, "limit": 100})
        found += answer["items"]
        if not answer["has_more"]:
            return found
        page += 1


def _when(milliseconds: int) -> Optional[str]:
    return datetime.fromtimestamp(milliseconds / 1000).astimezone().isoformat(timespec="minutes") if milliseconds else None


def _excerpt(body: str, words: str) -> str:
    """The first line that holds one of the words, else the first line."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    wanted = [word.lower() for word in words.split()]
    return next((line for line in lines if any(word in line.lower() for word in wanted)), lines[0] if lines else "")[:200]


@joplin_app.command("search", epilog='Example: co joplin search "tax"')
def joplin_search(
    words: str = typer.Argument(..., help='Words, or Joplin\'s own search syntax such as notebook:"Tax 2026" or tag:work'),
    limit: int = typer.Option(20, min=1, max=100, help="How many notes to print"),
):
    """List the notes that match, with the ID that show takes and the line that matched. Read-only."""
    if not words.strip():
        raise ExperimentError('Give something to search for. Next: co joplin search "tax"')
    fields = {"fields": "id,title,parent_id,updated_time,body", "limit": limit}
    notes = joplin("search", {"query": words, **fields})["items"]
    if not re.search(r'[:"*/]', words):
        # Joplin's index knows whole words only, and misses a note written seconds ago or by its terminal program.
        # A leading slash is Joplin's plain search, which reads the notes themselves.
        known = {note["id"] for note in notes}
        notes += [note for note in joplin("search", {"query": f"/{words}", **fields})["items"] if note["id"] not in known]
    names = {book["id"]: book["title"] for book in _notebooks()} if notes else {}
    found = {"notes": [{"id": note["id"], "title": note["title"], "notebook": names.get(note["parent_id"]),
                        "updated": _when(note["updated_time"]), "line": _excerpt(note["body"], words)}
                       for note in notes[:limit]]}
    if not notes:
        found["note"] = "No note matches. Several words must all be in one note. Try fewer, or part of a word."
    emit(found)


@joplin_app.command("show", epilog="Example: co joplin show c8fbe1aa924b42cf97568de7de3554ed")
def joplin_show(note_id: str = NOTE):
    """Print one note: its title, notebook, tags, dates and the whole text in Markdown. Read-only."""
    if not re.fullmatch(r"[0-9a-f]{32}", note_id):
        raise ExperimentError(f'{note_id} is not a note ID. Next: co joplin search "words from the note"')
    fields = "id,title,parent_id,created_time,updated_time,is_todo,todo_completed,source_url,deleted_time,encryption_applied,body"
    try:
        note = joplin(f"notes/{note_id}", {"fields": fields})
    except ExperimentError as error:
        if error.status == 404:
            raise ExperimentError(f'Joplin has no note {note_id}. Next: co joplin search "words from the note"',
                                  status=404) from None
        raise
    if note["encryption_applied"]:
        raise ExperimentError("This note is still encrypted on this computer. Next: open Joplin and enter the master "
                              "password it asks for")
    names = {book["id"]: book["title"] for book in _notebooks()}
    shown = {"id": note["id"], "title": note["title"], "notebook": names.get(note["parent_id"]),
             "tags": [tag["title"] for tag in joplin(f"notes/{note_id}/tags")["items"]],
             "created": _when(note["created_time"]), "updated": _when(note["updated_time"])}
    if note["is_todo"]:
        shown["done"] = bool(note["todo_completed"])
    if note["source_url"]:
        shown["source"] = note["source_url"]
    if note["deleted_time"]:
        shown["in_trash"] = True
    emit({**shown, "body": note["body"]})


def _notebook(name: str) -> dict:
    books = _notebooks()
    found = [book for book in books if name in (book["id"], book["title"])]
    if len(found) == 1:
        return found[0]
    if found:
        raise ExperimentError(f"Joplin has {len(found)} notebooks called {name}. Next: give one of these IDs to "
                              f"--notebook instead: {', '.join(book['id'] for book in found)}")
    raise ExperimentError(f"Joplin has no notebook called {name}. Next: use one of these with --notebook: "
                          + ", ".join(book["title"] for book in books[:30]))


@joplin_app.command("add", epilog='Example: co joplin add "Meeting" --file ./notes.md --notebook Work --yes')
def joplin_add(
    title: str = typer.Argument(..., help="The new note's title"),
    file: Optional[str] = typer.Option(None, "--file", "--input-file", help="Markdown file with the text, or - for stdin"),
    notebook: Optional[str] = typer.Option(None, help="Notebook name or ID; without it Joplin picks one"),
    yes: bool = typer.Option(False, help="Add the note; otherwise preview"),
):
    """Add a new note. Creates it only with --yes, then says which notebook it is in; otherwise previews."""
    body = {"title": title, "body": text_file(file) if file else ""}
    if notebook:
        body["parent_id"] = _notebook(notebook)["id"]
    if not mutation(yes, "Add a note to Joplin", body, {"notebook": notebook or "the one Joplin picks"},
                    note="The note syncs to the user's other devices. co cannot change or delete it; Joplin can."):
        return
    note = joplin("notes", method="POST", body=body)
    names = {book["id"]: book["title"] for book in _notebooks()}
    emit({"added": note["id"], "title": note["title"], "notebook": names.get(note["parent_id"])})
