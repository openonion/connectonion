"""Hacker News (#4237): the front page, a search, and one discussion. No account and no key."""

import html
import re
import time
from concurrent.futures import ThreadPoolExecutor

import typer

from .api import ExperimentError, emit, group, request

hn_app = group(
    "hn",
    "Hacker News: the front page, a search over stories or comments, and one discussion.",
    "none, there is no account and no key. The front page and discussions come from the official API, "
    "search from hn.algolia.com",
    'search "agent cli" --since 7d',
    writes="Read-only.",
)

OFFICIAL = "https://hacker-news.firebaseio.com/v0"
SEARCH = "https://hn.algolia.com/api/v1"
PAGE = "https://news.ycombinator.com/item?id="
SECONDS = {"h": 3600, "d": 86400, "w": 604800}


def _text(markup) -> str:
    """Hacker News HTML as plain text. A link keeps its full address; the page shows a shortened one."""
    text = re.sub(r'<a href="([^"]*)"[^>]*>.*?</a>', r"\1", markup or "", flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", text.replace("<p>", "\n\n"))).strip()


def _seconds(since: str) -> int:
    match = re.fullmatch(r"([1-9]\d*)([hdw])", since)
    if not match:
        raise typer.BadParameter(f"{since!r} is not a time like 12h, 7d or 2w.")
    return int(match[1]) * SECONDS[match[2]]


def _item_id(value: str) -> int:
    """The number from an item number or a news.ycombinator.com link."""
    match = re.fullmatch(r"(?:https?://news\.ycombinator\.com/item\?id=)?(\d+)(?:#\d*)?", value.strip())
    if not match:
        raise typer.BadParameter(f"{value!r} is not an item number or a news.ycombinator.com/item link.")
    return int(match[1])


def _official(item: int) -> dict:
    return request(f"{OFFICIAL}/item/{item}.json")


def _hit(hit: dict) -> dict:
    shared = {"id": int(hit["objectID"]), "by": hit["author"], "at": hit["created_at"], "discussion": PAGE + hit["objectID"]}
    if hit.get("comment_text"):
        return {**shared, "on_story": hit.get("story_title"), "story_id": hit.get("story_id"), "text": _text(hit["comment_text"])}
    return {**shared, "title": hit.get("title"), "url": hit.get("url"), "points": hit.get("points"),
            "comments": hit.get("num_comments"), "text": _text(hit.get("story_text")) or None}


@hn_app.command("top", epilog="Example: co hn top  |  co hn top -n 30")
def top(limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many stories")):
    """List the front page in its own order, with points, comment count and links. Read-only."""
    ids = request(f"{OFFICIAL}/topstories.json")[:limit]
    with ThreadPoolExecutor(8) as pool:
        stories = [story for story in pool.map(_official, ids) if story]
    emit({"stories": [{"id": story["id"], "title": story.get("title"), "url": story.get("url"), "by": story.get("by"),
                       "points": story.get("score"), "comments": story.get("descendants", 0),
                       "discussion": f"{PAGE}{story['id']}"} for story in stories]})


@hn_app.command("search", epilog='Example: co hn search "agent cli" --since 7d  |  co hn search \'"claude code" hooks\' --comments -n 5')
def search(
    query: str = typer.Argument(..., help='Words that must all appear, or a "quoted phrase"'),
    since: str = typer.Option(None, "--since", help="Only this recent, such as 12h, 7d or 2w. Also puts the newest first"),
    comments: bool = typer.Option(False, "--comments", help="Search comments instead of stories"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="Results per page"),
    page: int = typer.Option(1, "--page", min=1, help="Which page of results"),
):
    """Search stories, or comments with --comments. Best match first, or newest first with --since. Read-only."""
    newer = f"created_at_i>{int(time.time()) - _seconds(since)}" if since else None
    # Typo tolerance is on by default there, and answers a search for "connectonion" with every "connection".
    found = request(f"{SEARCH}/{'search_by_date' if since else 'search'}", params={
        "query": query, "tags": "comment" if comments else "story", "numericFilters": newer, "hitsPerPage": limit,
        "page": page - 1, "typoTolerance": "false", "advancedSyntax": "true"})
    answer = {"found": found["nbHits"], "page": page, "results": [_hit(hit) for hit in found["hits"]]}
    if not found["nbHits"]:
        answer["note"] = "Nothing matches these words exactly. Try fewer words" + (", or a longer --since." if since else ".")
    emit(answer)


@hn_app.command("show", epilog="Example: co hn show 8863  |  co hn show https://news.ycombinator.com/item?id=8863 -n 5")
def show(
    item: str = typer.Argument(..., metavar="ITEM_ID", help="A story or comment number, or its news.ycombinator.com link"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="How many top-level comments"),
):
    """Read a story and its top comments, in the page's order. Give a comment's ID to read the replies to it. Read-only."""
    number = _item_id(item)
    official = _official(number)
    if not official:
        raise ExperimentError(f"Hacker News has no item {number}. Next: co hn search --help")
    kids = official.get("kids", [])
    with ThreadPoolExecutor(8) as pool:
        # A deleted or flagged comment keeps its place in the list but has nothing to read.
        read = [kid for kid in pool.map(_official, kids[:limit]) if kid and kid.get("text") and not kid.get("dead")]
    emit({
        "id": number, "type": official["type"], "title": official.get("title"), "url": official.get("url"),
        "by": official.get("by"), "points": official.get("score"), "text": _text(official.get("text")) or None,
        "discussion": f"{PAGE}{number}", "comments_in_total": official.get("descendants"),
        "comments": [{"id": kid["id"], "by": kid["by"], "text": _text(kid["text"]), "replies": len(kid.get("kids", []))}
                     for kid in read],
        "top_level_left_out": max(0, len(kids) - limit),
    })
