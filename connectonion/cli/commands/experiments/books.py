"""Free books (#4302): Project Gutenberg, the Internet Archive and Open Library in one search.

Gutenberg's website is for people, so its catalog and files come from the mirror that Gutenberg runs for programs. The
catalog says nothing about rights, and some of its books are in copyright, so get reads each book's own record first.
"""

import csv
import gzip
import hashlib
import html
import io
import json
import re
import time
import unicodedata
from enum import Enum
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import CONTACT, ExperimentError, emit, group, request, segment

books_app = group(
    "books",
    "Books that are free to read: search three libraries at once, and save one as an EPUB.",
    "none, no account. The first search downloads Project Gutenberg's catalog (6 MB), kept for a week",
    'search "sherlock holmes" --language en',
    writes="search and show only read; get writes one new file on this computer.",
)

MIRROR = "https://gutenberg.pglaf.org/cache/epub"
ARCHIVE = "https://archive.org"
OPEN_LIBRARY = "https://openlibrary.org"
FREE = 'possible-copyright-status:"NOT_IN_COPYRIGHT"'  # the scanning library's own mark, not an uploader's
# ISO 639-1 as Gutenberg writes it, then the code and the name that the other two use.
LANGUAGES = {"en": ("eng", "English"), "fr": ("fre", "French"), "de": ("ger", "German"), "es": ("spa", "Spanish"),
             "it": ("ita", "Italian"), "pt": ("por", "Portuguese"), "nl": ("dut", "Dutch"), "fi": ("fin", "Finnish"),
             "sv": ("swe", "Swedish"), "la": ("lat", "Latin"), "ru": ("rus", "Russian"), "zh": ("chi", "Chinese"),
             "ja": ("jpn", "Japanese")}
Language = Enum("Language", {code: code for code in LANGUAGES}, type=str)
Format = Enum("Format", {"epub": "epub", "txt": "txt", "pdf": "pdf"}, type=str)
GUTENBERG_FILES = {"epub": "-images-3.epub", "txt": ".txt"}
ARCHIVE_FILES = {"epub": "EPUB", "txt": "DjVuTXT", "pdf": "Text PDF"}
FIRST_BYTES = {"epub": b"PK", "pdf": b"%PDF", "txt": b""}
US_LAW = "Decided under United States law. Copyright differs by country, so the user's own may still protect it."
BOOK = typer.Argument(..., help="An ID from co books search, such as gutenberg:48320")


def _agent() -> dict:
    """Open Library allows 3 requests a second instead of 1 when a program names itself and a contact."""
    from ...._version import __version__

    return {"User-Agent": f"connectonion/{__version__} (co books; {CONTACT})"}


def _kept(name: str, days: int, fetch, check=bytes) -> bytes:
    """What fetch() gives, kept on this computer, so that asking again soon does not bother the library.

    check() reads it first: a busy library can answer with a web page, and that must not be kept for days."""
    from ....environment import global_config_dir

    path = global_config_dir() / "books" / hashlib.sha256(name.encode()).hexdigest()[:24]
    if not path.exists() or time.time() - path.stat().st_mtime > days * 86400:
        found = fetch()
        try:
            check(found)
        except (ValueError, KeyError, OSError, EOFError):
            raise ExperimentError("The library sent something that is not its usual answer. Next: wait a minute and run "
                                  "it again") from None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(found)
    return path.read_bytes()


def _json(url: str, need: str = None, **params) -> dict:
    """One answer kept for a day, if it holds the field that is needed."""
    return json.loads(_kept(url + json.dumps(params), 1, lambda: request(
        url, params=params, headers=_agent(), whole=True).content,
        lambda found: json.loads(found)[need] if need else json.loads(found)))


def _words(text: str) -> list:
    """Lower case, no accents, no punctuation: the words two libraries can agree on."""
    bare = "".join(one for one in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(one))
    return re.findall(r"\w+", bare.replace("'", "").replace("’", ""))


def _one(value) -> str:
    """The Internet Archive gives a text where there is one creator or title, and a list where there are more."""
    return str((value[0] if value else "") if isinstance(value, list) else value or "")


def _gutenberg(words: list, language: Optional[str]):
    packed = _kept("gutenberg catalog", 7, lambda: request(
        f"{MIRROR}/feeds/pg_catalog.csv.gz", headers=_agent(), whole=True, timeout=120).content, gzip.decompress)
    for row in csv.DictReader(io.StringIO(gzip.decompress(packed).decode("utf-8"), newline="")):
        if row["Type"] == "Text" and set(words) <= set(_words(f"{row['Title']} {row['Authors']}")) \
                and (not language or language in row["Language"].split("; ")):
            yield {"id": f"gutenberg:{row['Text#']}", "title": row["Title"], "author": row["Authors"].split("; ")[0]}


def _archive(words: list, language: Optional[str]):
    """Its search also looks into descriptions, so what has the words nowhere in title or creator is dropped here."""
    found = _json(f"{ARCHIVE}/advancedsearch.php", need="response", q=f"({' '.join(words)}) AND {FREE} AND mediatype:texts", rows=100,
                  output="json", **{"fl[]": "identifier,title,creator,year,language"})
    for book in found["response"]["docs"]:
        title, author = _one(book.get("title")), _one(book.get("creator"))
        if set(words) <= set(_words(f"{title} {author}")) \
                and (not language or _one(book.get("language")) in (language, *LANGUAGES[language])):
            yield {"id": f"archive:{book['identifier']}", "title": title, "author": author, "year": book.get("year")}


def _open_library(words: list, language: Optional[str]):
    """Open Library lists books and holds no files, so its rows say where to read or borrow one."""
    query = " ".join(words) + (f" language:{LANGUAGES[language][0]}" if language else "")
    for book in _json(f"{OPEN_LIBRARY}/search.json", need="docs", q=query, limit=20,
                      fields="key,title,author_name,first_publish_year,ebook_access,edition_count")["docs"]:
        yield {"title": book["title"], "author": _one(book.get("author_name")), "year": book.get("first_publish_year"),
               "open_library": {"access": book.get("ebook_access"), "editions": book.get("edition_count"),
                                "page": OPEN_LIBRARY + book["key"]}}


def _same(book: dict) -> tuple:
    """Two libraries' rows are one book when the title before any subtitle and the author's last name agree."""
    title = _words(re.split(r"[:;\n]", book["title"])[0])
    author = _words(book["author"].split(",")[0])
    return tuple(title[1:] if title[:1] in (["the"], ["a"], ["an"]) else title), author[-1] if author else ""


def _merged(found: list) -> list:
    rows = {}
    for book in found:
        row = rows.setdefault(_same(book), {"title": " ".join(book["title"].split()), "author": book["author"], "year": None,
                                            "copies": [], "open_library": None})
        row["year"] = min((int(year) for year in (row["year"], book.get("year")) if year), default=None)
        row["open_library"] = row["open_library"] or book.get("open_library")
        row["copies"] += [book["id"]] if "id" in book else []
    return sorted(rows.values(), key=lambda row: -len({one.split(":")[0] for one in row["copies"]}))


@books_app.command("search", epilog='Example: co books search "sherlock holmes" --language en')
def search(words: str = typer.Argument(..., help="Words from the title and the author's name"),
           language: Optional[Language] = typer.Option(None, "--language", help="Only books in this language"),
           limit: int = typer.Option(10, "--limit", "-n", min=1, max=50, help="How many books")):
    """Find a book in Project Gutenberg, the Internet Archive and Open Library; the same book is one row. copies are the IDs that co books show and get take; where there are none, open_library says whether the book can be borrowed, and its page. Read-only."""
    asked = _words(words)
    if not asked:
        raise ExperimentError('Give at least one word. Next: co books search "sherlock holmes"')
    found, notes = [], []
    for name, library in (("Open Library", _open_library), ("Project Gutenberg", _gutenberg), ("Internet Archive", _archive)):
        try:
            found += library(asked, language and language.value)
        except (ExperimentError, httpx.HTTPError) as error:  # two libraries are still an answer
            status = getattr(error, "status", None)
            what = f"HTTP {status}" if status else type(error).__name__ if isinstance(error, httpx.HTTPError) else "no usable answer"
            notes.append(f"{name} did not answer ({what}), so its books are missing here.")
    if len(notes) == 3:
        raise ExperimentError(" ".join(notes) + " Next: check the internet connection and repeat the command")
    rows = _merged(found)
    emit({"books": rows[:limit], "more": max(0, len(rows) - limit), **({"notes": notes} if notes else {})})


def _gutenberg_book(number: str) -> dict:
    """One book's own record, which holds the rights that the catalog leaves out."""
    record = _kept(f"gutenberg {number}", 7, lambda: request(
        f"{MIRROR}/{number}/pg{number}.rdf", headers=_agent(), whole=True).content).decode("utf-8")

    def field(name):
        value = re.search(rf"<{name}(?: [^>]*)?>([^<]*)</{name}>", record)
        return " ".join(html.unescape(value[1]).split()) if value else None

    rights = field("dcterms:rights")
    free = (rights or "").startswith("Public domain")
    return {"title": field("dcterms:title"), "author": field("pgterms:name"), "rights": rights, "free": free,
            "note": US_LAW if free else "Gutenberg may give it away, and does not say that others may.",
            "page": f"https://www.gutenberg.org/ebooks/{number}",
            "files": {kind: f"{MIRROR}/{number}/pg{number}{end}" for kind, end in GUTENBERG_FILES.items()}}


def _archive_book(name: str) -> dict:
    item = _json(f"{ARCHIVE}/metadata/{name}")
    about = item.get("metadata")
    if not about:
        raise ExperimentError(f"The Internet Archive has no item {name}. Next: co books search <title>")
    marked = about.get("possible-copyright-status") == "NOT_IN_COPYRIGHT"
    licence, lent = _one(about.get("licenseurl")), about.get("access-restricted-item") == "true"
    files = {kind: f"{ARCHIVE}/download/{name}/{segment(one['name'])}" for kind, called in ARCHIVE_FILES.items()
             for one in item.get("files", []) if one.get("format") == called and one.get("private") != "true"}
    return {"title": _one(about.get("title")), "author": _one(about.get("creator")) or None,
            "rights": "Lent out for a time" if lent else "NOT_IN_COPYRIGHT" if marked else licence or None,
            "free": not lent and (marked or urlparse(licence).hostname in ("creativecommons.org", "www.creativecommons.org")),
            "note": US_LAW if marked else "The licence is what the uploader wrote; the Internet Archive does not check it."
            if licence else "The Internet Archive does not say that this is free of copyright.",
            "page": f"{ARCHIVE}/details/{name}", "files": files}


LIBRARIES = {"gutenberg": (r"\d+", _gutenberg_book), "archive": (r"[A-Za-z0-9_.-]+", _archive_book)}


def _book(book: str) -> dict:
    library, _, name = book.partition(":")
    pattern, read = LIBRARIES.get(library, ("(?!)", None))
    if not re.fullmatch(pattern, name, re.ASCII):
        raise ExperimentError(f"{book} is not a book ID. Next: co books search <title>, and use one of its copies")
    return {"id": book, **read(name)}


@books_app.command("show", epilog="Example: co books show gutenberg:48320  |  co books show archive:adventuresofsher00doylrich")
def show(book: str = BOOK):
    """Show one copy: what the library says about its rights, whether co books get will save it, and its files. Read-only."""
    emit(_book(book))


def _save(url: str, target: Path) -> None:
    """Download beside the target first, so that a broken download never looks like a book."""
    part = target.with_name(target.name + ".part")
    with httpx.stream("GET", url, headers=_agent(), follow_redirects=True, timeout=60) as answer:
        if not answer.is_success:
            raise ExperimentError(f"The library has no such file now (HTTP {answer.status_code}). Next: try another "
                                  "--format, or another copy from co books search")
        with part.open("wb") as out:
            for chunk in answer.iter_bytes():
                out.write(chunk)
    with part.open("rb") as saved:
        good = saved.read(4).startswith(FIRST_BYTES[target.suffix[1:]])
    if not good:
        part.unlink()
        raise ExperimentError(f"What came back is no {target.suffix[1:]} file. Next: try another copy from co books search")
    part.replace(target)


@books_app.command("get", epilog="Example: co books get gutenberg:48320 --format epub --output ./books")
def get(book: str = BOOK,
        kind: Format = typer.Option(Format.epub, "--format", help="pdf only from the Internet Archive. A Kindle takes epub"),
        output: Path = typer.Option(Path("."), "--output", "-o", help="The folder to save in; it is made if needed")):
    """Save one book, only if the library itself marks it as public domain or openly licensed. An Internet Archive EPUB is made by a machine from a scan, so prefer a gutenberg: copy. Writes one new file."""
    found = _book(book)
    if not found["free"]:
        raise ExperimentError(f"Not saved: {found['title']}. Rights: {(found['rights'] or 'not stated').rstrip('.')}. {found['note']} "
                              f"Next: read or borrow it at {found['page']}, or pick another copy")
    url = found["files"].get(kind.value)
    if not url:
        raise ExperimentError(f"{book} has no {kind.value} file. Next: --format {' or '.join(found['files']) or 'none'}")
    name = "-".join([*_words(found["title"] or "book")[:8], book.split(":")[1]])
    target = output.expanduser() / f"{name}.{kind.value}"
    already = target.exists()
    if not already:
        target.parent.mkdir(parents=True, exist_ok=True)
        _save(url, target)
    emit({"file": str(target), "bytes": target.stat().st_size, "already_there": already,
          **{name: found[name] for name in ("title", "author", "rights", "note", "page")}})
