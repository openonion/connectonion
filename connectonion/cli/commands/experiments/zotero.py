"""Zotero (#4218): search the research library on this computer, cite from it, and add a note to a paper."""

import html
import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

import httpx
import typer

from .api import ExperimentError, cache_name, emit, group, mutation, request, with_cached_token

zotero_app = group(
    "zotero",
    "Zotero: search your research library, read a paper's notes and files, and cite it as Zotero does.",
    "open Zotero on this computer, and in its Settings, Advanced, turn on 'Allow other applications on this computer "
    "to communicate with Zotero'. No account or key",
    'search "retrieval augmented generation"',
    writes="Read-only, except add-note, which previews until --yes; Zotero then asks its user in its own window.",
)
API = "http://127.0.0.1:23119/api"  # Zotero listens on this computer only
MINE = "users/0"
ANSWER_WAIT = 120  # seconds for the person at the computer to answer Zotero's question
SETTING = ("turn on 'Allow other applications on this computer to communicate with Zotero' in Zotero's Settings, "
           "Advanced")
KEY = typer.Argument(..., help="The item's 8-character key, as co zotero search shows it")


def zotero(path: str, **kwargs):
    """One request to the Zotero app, with the failures a person meets explained."""
    try:
        return request(f"{API}/{path}", **kwargs)
    except httpx.ConnectError:
        raise ExperimentError("Zotero is not running on this computer. Next: open Zotero, wait for its window, and "
                              "run the same command again") from None
    except ExperimentError as error:
        if error.status == 403 and kwargs.get("method", "GET") == "GET":
            raise ExperimentError(f"Zotero is open but does not let other programs in. Next: {SETTING}, and run the "
                                  "same command again", status=403) from None
        raise


def _item(key: str, **params) -> dict:
    if not re.fullmatch(r"[A-Z0-9]{8}", key):
        raise ExperimentError(f"{key} is not a Zotero key: those are 8 capital letters and digits. "
                              'Next: co zotero search "words from the title"')
    try:
        return zotero(f"{MINE}/items/{key}", params=params)
    except ExperimentError as error:
        if error.status == 404:
            raise ExperimentError(f"My Library in Zotero has no item {key}. Next: co zotero search "
                                  '"words from the title"', status=404) from None
        raise


def _paper(key: str, **params) -> dict:
    item = _item(key, **params)
    if item["data"]["itemType"] in ("note", "attachment", "annotation"):
        parent = item["data"].get("parentItem")
        step = f"co zotero show {parent}" if parent else 'co zotero search "words from the title"'
        raise ExperimentError(f"{key} is not a paper (Zotero type: {item['data']['itemType']}). Next: {step}")
    return item


def _text(markup: str) -> str:
    """Zotero's HTML as plain text, one line for each paragraph."""
    lines = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(p|div|li|h\d)>|<br\s*/?>", "\n", markup))).splitlines()
    return "\n".join(line.strip() for line in lines if line.strip())


def _names(data: dict) -> list:
    return [person.get("name") or f"{person.get('firstName', '')} {person['lastName']}".strip()
            for person in data.get("creators", [])]


def _row(item: dict) -> dict:
    """One line of a search. Zotero puts invisible direction marks around the names in "Watson and Crick"."""
    data, meta = item["data"], item["meta"]
    return {"key": item["key"], "type": data["itemType"], "title": data.get("title") or None,
            "creators": re.sub("[\u2068\u2069]", "", meta.get("creatorSummary", "")) or None,
            "year": (meta.get("parsedDate") or "")[:4] or None,
            "notes_and_files": meta.get("numChildren", 0)}


def _everywhere(words: str) -> list:
    """Papers that match in any field, note or saved PDF. Zotero answers with the note or the PDF itself, whose
    parent is the paper (a highlight's parent is a PDF), so this climbs until only papers are left."""
    papers, hits = {}, zotero(f"{MINE}/items", params={"q": words, "qmode": "everything"})
    while hits:
        papers.update({hit["key"]: hit for hit in hits if not hit["data"].get("parentItem")})
        above = {hit["data"]["parentItem"] for hit in hits if hit["data"].get("parentItem")} - set(papers)
        hits = zotero(f"{MINE}/items", params={"itemKey": ",".join(sorted(above))}) if above else []
    return list(papers.values())


@zotero_app.command("search", epilog='Example: co zotero search "retrieval augmented generation"')
def zotero_search(
    words: str = typer.Argument(..., help="Words that must all match, such as an author, a year or part of the title"),
    everywhere: bool = typer.Option(False, help="Also look in abstracts, DOIs, notes and the text of saved PDFs"),
    limit: int = typer.Option(20, min=1, max=100, help="How many papers to print"),
):
    """List the papers in My Library that match, with the key the other commands take. Looks at titles, creators and years. Read-only."""
    if not words.strip():
        raise ExperimentError('Give something to search for. Next: co zotero search "words from the title"')
    papers = _everywhere(words) if everywhere else zotero(f"{MINE}/items/top", params={"q": words})
    found = {"found": len(papers), "papers": [_row(paper) for paper in papers[:limit]]}
    if not papers:
        found["note"] = "Nothing in My Library matches. Do not make up a reference. " + (
            "Try fewer words." if everywhere else "--everywhere also looks in abstracts, DOIs, notes and PDFs.")
    emit(found)


def _file(attachment: dict) -> dict:
    """Where a file is. Zotero names a place even for a file it has not downloaded, so look whether it is there."""
    data = attachment["data"]
    entry = {"key": attachment["key"], "title": data.get("title"), "type": data.get("contentType") or None}
    if data["linkMode"] == "linked_url":
        return {**entry, "url": data["url"]}
    address = zotero(f"{MINE}/items/{attachment['key']}/file/view/url", raw=True)
    path = url2pathname(urlparse(address).path)
    if not Path(path).is_file():
        return {**entry, "path": None, "note": "Not on this computer yet. Next: open it once in Zotero"}
    return {**entry, "path": path}


@zotero_app.command("show", epilog="Example: co zotero show AYHG4PMQ")
def zotero_show(key: str = KEY):
    """Print one paper: every field Zotero has, its abstract, the notes attached to it, and where its files are on this computer. Read-only."""
    data = _paper(key)["data"]
    children = zotero(f"{MINE}/items/{key}/children")
    hidden = ("version", "relations", "collections", "creators", "tags")
    emit({**{name: value for name, value in data.items() if value and name not in hidden},
          "creators": _names(data), "tags": [tag["tag"] for tag in data["tags"]],
          "notes": [{"key": child["key"], "text": _text(child["data"]["note"])}
                    for child in children if child["data"]["itemType"] == "note"],
          "files": [_file(child) for child in children if child["data"]["itemType"] == "attachment"]})


@zotero_app.command("cite", epilog="Example: co zotero cite AYHG4PMQ --style apa")
def zotero_cite(
    key: str = KEY,
    style: str = typer.Option("apa", help="A style's name in Zotero's style repository, such as apa, ieee, nature or "
                                          "modern-language-association"),
):
    """Print the citation for the text and the entry for the reference list, both written by Zotero itself. Names what the paper's record lacks. Read-only."""
    try:
        paper = _paper(key, include="data,citation,bib", style=style)
    except ExperimentError as error:
        if error.status == 400:
            raise ExperimentError(f"Zotero has no style called {style} and could not download one. Names look like apa, "
                                  "ieee or modern-language-association. Next: co zotero cite "
                                  f"{key} --style apa", status=400) from None
        raise
    entry = re.sub(r"\s*<span class=\"Z3988\".*?</span>", "", paper["bib"], flags=re.S)
    cited = {"style": style, "in_text": _text(paper["citation"]), "reference": " ".join(_text(entry).split("\n")),
             "reference_html": entry}
    missing = [name for name in ("title", "creators", "date") if not paper["data"].get(name)]
    if "csl-left-margin" in entry:
        cited["numbering"] = ("This style numbers papers in the order the text cites them. Zotero was asked about one "
                              "paper, so it says 1: put the paper's own number in both places.")
    if missing:
        cited["missing"] = missing
        cited["note"] = "Zotero's record lacks these, so the citation is incomplete. Fill them in Zotero, do not guess."
    emit(cited)


def _permission(server: str) -> dict:
    """Ask Zotero for a key to write with. Zotero shows its own window with Allow, Always Allow and Deny."""
    typer.echo(f"Zotero is asking its user in its own window. Waiting up to {ANSWER_WAIT} seconds.", err=True)
    try:
        answer = zotero("local/authorize", method="POST", body={"appName": "co (ConnectOnion)"},
                        headers={"Zotero-Server-ID": server}, timeout=ANSWER_WAIT)
    except httpx.TimeoutException:
        raise ExperimentError("Nobody answered Zotero's question, so nothing was saved. Next: close that window in "
                              "Zotero, and run the same command again when its user is at the computer") from None
    except ExperimentError as error:
        if error.status == 403:
            raise ExperimentError("Zotero's user pressed Deny, so nothing was saved. Next: ask them before trying "
                                  "again", status=403) from None
        raise
    # Allow gives a key for one write, Always Allow one to keep.
    return {"access_token": answer["key"], "expires_in": 10 * 365 * 86400 if answer["remember"] else 1}


@zotero_app.command("add-note", epilog='Example: co zotero add-note AYHG4PMQ "Uses the same dataset as Lee 2024" --yes')
def zotero_add_note(
    key: str = KEY,
    text: str = typer.Argument(..., help="The note as plain text; each line becomes a paragraph"),
    yes: bool = typer.Option(False, help="Save the note; otherwise preview"),
):
    """Attach a new note to a paper. Creates it only with --yes, once the person at the computer has pressed Allow in Zotero's own window; otherwise previews."""
    if not text.strip():
        raise ExperimentError(f'The note is empty. Next: co zotero add-note {key} "what you want to remember"')
    paper = _paper(key)
    if not mutation(yes, "Add a note to a paper in Zotero", {"note": text}, {"key": key, "title": paper["data"].get("title")},
                    note="Zotero opens a window that asks its user to allow this, unless they chose Always Allow before. "
                         "The note then syncs to their other devices. To undo, delete it in Zotero."):
        return
    server = zotero("", whole=True).headers.get("Zotero-Server-ID")
    if not server:
        raise ExperimentError("This Zotero can be read but not written to: notes need Zotero 10 or later. Next: update "
                              "it under Help, Check for Updates")
    markup = "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())

    def save(permission: str):
        return zotero(f"{MINE}/items", method="POST", body=[{"itemType": "note", "parentItem": key, "note": markup}],
                      headers={"Zotero-Server-ID": server, "Zotero-API-Key": permission})

    # A refused key means nothing was written, so asking once more is safe.
    saved = with_cached_token(cache_name("zotero", server), lambda: _permission(server), save, retry=True)
    if saved["failed"]:
        raise ExperimentError(f"Zotero did not save the note: {saved['failed']['0']['message']} Next: co zotero show {key}")
    emit({"added": saved["successful"]["0"]["key"], "to": key, "title": paper["data"].get("title")})
