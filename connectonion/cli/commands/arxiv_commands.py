"""co arxiv: search arXiv, read one paper's metadata, download its PDF (#4093). No login.

LLM-Note:
  Dependencies: imports from [typer, httpx (lazy), xml.etree, cli/typer_groups.py, command_tips.py] | imported by [cli/main.py] | tested by [tests/unit/test_arxiv_commands.py]
  Data flow: handler → _get(url) → arXiv's public API (Atom XML) → _paper(entry) → JSON on stdout, Next: tip on stderr
  State/Effects: search and get are read-only | pdf writes one local file and never replaces one without --force
  Errors: arXiv refusal, unknown id, a body that is not a PDF → message on stderr, Next: <command>, exit 1

arXiv asks API users to wait three seconds between requests. Each command
sends one request, so nothing here sleeps; the search help says it instead.
"""

import json
import re
import sys
from enum import Enum
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

import typer

from .. import style
from ..typer_groups import _OneSuggestion
from .command_tips import mark_next_step_named, selected_tip

API = "https://export.arxiv.org/api/query"
PDF = "https://arxiv.org/pdf/"
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
        "os": "http://a9.com/-/spec/opensearch/1.1/"}
# 2401.01234, 2401.01234v2, cs/9901001, math.GT/0309136v1
PAPER_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Z]{2})?/\d{7})(v\d+)?")
FIELDS = re.compile(r"\b(ti|au|abs|co|jr|cat|rn|id|all):")


class Sort(str, Enum):
    relevance = "relevance"
    submitted = "submitted"


arxiv_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="arXiv papers: search, read one paper's abstract and metadata, download its PDF. No login or key. "
         "search and get are Read-only and print JSON; pdf writes one local file.",
    short_help="arXiv papers: search, read metadata and abstracts, download PDFs. No login.",
    epilog='Example:  co arxiv search "tool use agents" --category cs.AI -n 5  |  co arxiv get 2401.01234  |  '
           "co arxiv pdf 2401.01234 --out paper.pdf",
)


def _next(command: str) -> None:
    """The Next: line, on stderr so stdout stays JSON."""
    style.console(stderr=True).print(style.markup(f"Next: {selected_tip(command)}"))
    mark_next_step_named()


def _fail(message: str, command: str) -> None:
    print(message, file=sys.stderr)
    _next(command)
    raise typer.Exit(1)


def _get(url: str, params: Optional[dict] = None):
    import httpx

    response = httpx.get(url, params=params, timeout=60, follow_redirects=True)
    if response.status_code in (429, 503):
        _fail(f"arXiv is limiting requests (HTTP {response.status_code}). Wait a minute, then run it again.",
              "co arxiv --help")
    if response.status_code == 404:
        _fail("arXiv has no such paper.", "co arxiv search --help")
    if response.is_error:
        _fail(f"arXiv refused the request (HTTP {response.status_code}){_reason(response)}", "co arxiv search --help")
    return response


def _reason(response) -> str:
    """arXiv explains a bad query in an Atom entry titled Error, sent with HTTP 400."""
    if "xml" not in response.headers.get("content-type", ""):
        return "."
    said = ElementTree.fromstring(response.content).findtext("a:entry/a:summary", "", ATOM)
    return f": {said.strip()}." if said else "."


def _paper_id(value: str) -> str:
    """The bare id from an id, arXiv:id, or an arxiv.org abs/pdf link."""
    bare = re.sub(r"^(https?://(www\.)?arxiv\.org/(abs|pdf)/|arxiv:)", "", value.strip(), flags=re.I)
    bare = bare.removesuffix(".pdf")
    if not PAPER_ID.fullmatch(bare):
        raise typer.BadParameter(f"{value!r} is not an arXiv id, such as 2401.01234, 2401.01234v2 or cs/9901001.")
    return bare


def _query(text: str, category: Optional[str]) -> str:
    """Plain words must all match; arXiv's own syntax (ti:, au:, AND) goes through as typed."""
    terms = text if FIELDS.search(text) else " AND ".join(f"all:{t}" for t in re.findall(r'"[^"]+"|\S+', text))
    return f"({terms}) AND cat:{category}" if category else terms


def _text(entry, path: str) -> Optional[str]:
    value = entry.findtext(path, namespaces=ATOM)
    return " ".join(value.split()) if value else None


def _paper(entry) -> dict:
    paper = _text(entry, "a:id").split("/abs/", 1)[1]
    primary = entry.find("arxiv:primary_category", ATOM)
    return {
        "id": paper,
        "title": _text(entry, "a:title"),
        "authors": [_text(author, "a:name") for author in entry.findall("a:author", ATOM)],
        "abstract": _text(entry, "a:summary"),
        "published": _text(entry, "a:published"),
        "updated": _text(entry, "a:updated"),
        "primary_category": primary.get("term") if primary is not None else None,
        "categories": [c.get("term") for c in entry.findall("a:category", ATOM)],
        "comment": _text(entry, "arxiv:comment"),
        "journal_ref": _text(entry, "arxiv:journal_ref"),
        "doi": _text(entry, "arxiv:doi"),
        "url": f"https://arxiv.org/abs/{paper}",
        "pdf": f"{PDF}{paper}",
    }


def _feed(params: dict) -> tuple[int, list]:
    root = ElementTree.fromstring(_get(API, params).content)
    return int(root.findtext("os:totalResults", "0", ATOM)), [_paper(e) for e in root.findall("a:entry", ATOM)]


def _emit(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


@arxiv_app.command("search", epilog='Example:  co arxiv search "tool use agents" --category cs.AI -n 5  |  '
                                    'co arxiv search "au:hinton AND ti:distillation" --sort submitted')
def search(
    query: str = typer.Argument(..., help='Words that must all match, a "quoted phrase", or arXiv syntax (ti:, au:, abs:)'),
    category: Optional[str] = typer.Option(None, "--category", help="Only this arXiv category, such as cs.AI"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="Papers per page"),
    start: int = typer.Option(0, "--start", min=0, help="Papers to skip, for the next page"),
    sort: Sort = typer.Option(Sort.relevance, "--sort", help="Best match first, or newest submission first"),
):
    """Search arXiv and print matching papers, with abstracts, as JSON. Read-only. arXiv asks for 3 seconds between requests."""
    total, papers = _feed({"search_query": _query(query, category), "start": start, "max_results": limit,
                           "sortBy": "submittedDate" if sort is Sort.submitted else "relevance",
                           "sortOrder": "descending"})
    _emit({"total": total, "start": start, "papers": papers})
    _next(f"co arxiv pdf {papers[0]['id']}" if papers else "co arxiv search --help")


@arxiv_app.command("get", epilog="Example:  co arxiv get 2401.01234  |  co arxiv get cs/9901001")
def get(paper: str = typer.Argument(..., metavar="ARXIV_ID", help="Paper id with or without version, or its arxiv.org link")):
    """Print one paper's title, authors, abstract, categories, dates and links as JSON. Read-only."""
    bare = _paper_id(paper)
    _, papers = _feed({"id_list": bare, "max_results": 1})
    if not papers:
        _fail(f"arXiv has no paper {bare}.", "co arxiv search --help")
    _emit(papers[0])
    _next(f"co arxiv pdf {papers[0]['id']}")


@arxiv_app.command("pdf", epilog="Example:  co arxiv pdf 2401.01234  |  co arxiv pdf cs/9901001 --out td-leaf.pdf")
def pdf(
    paper: str = typer.Argument(..., metavar="ARXIV_ID", help="Paper id with or without version, or its arxiv.org link"),
    out: Optional[Path] = typer.Option(None, "--out", help="File to write; default is the id plus .pdf in this folder"),
    force: bool = typer.Option(False, "--force", help="Replace the file if it exists"),
):
    """Download a paper's PDF. Writes one local file, and refuses to replace an existing one without --force."""
    bare = _paper_id(paper)
    target = (out or Path(bare.replace("/", "_") + ".pdf")).expanduser()
    if target.exists() and not force:
        _fail(f"{target} already exists. Add --force to replace it, or choose another --out.", "co arxiv pdf --help")
    data = _get(PDF + bare).content
    if not data.startswith(b"%PDF"):
        _fail(f"arXiv did not return a PDF for {bare}; it may offer only the source.", f"co arxiv get {bare}")
    target.write_bytes(data)
    _emit({"id": bare, "file": str(target.resolve()), "bytes": len(data)})
    _next(f"co arxiv get {bare}")
