"""`co feed` and `co page` (#4268): wake an agent when a feed has a new item or a web page changes.

The watching itself is connectonion/inbox/web.py. main.py adds the inbox verbs every listener has: listen, receive,
consume, done, ls, chats, log and check.
"""

from typing import Optional
from urllib.parse import urljoin

import typer
from bs4 import BeautifulSoup

from .api import ExperimentError, emit, group

feed_app = group(
    "feed",
    "Feeds: read a blog, news or podcast feed now, or put each new item in an inbox that wakes an agent.",
    "none. co feed find SITE names the feeds a site offers, co feed watch follows one, co feed receive waits for the next item",
    "watch https://example.com/feed.xml",
    writes="Read-only on the web: it sends only GET requests, and Writes only ~/.co/inbox/feed.",
)
page_app = group(
    "page",
    "Web pages: put what changed on a page in an inbox that wakes an agent.",
    "none. co page watch follows a page, co page receive waits for the next change",
    "watch https://example.com/pricing --every 1h",
    writes="Read-only on the web: it sends only GET requests, and Writes only ~/.co/inbox/page.",
)
USUAL = ("feed", "feed.xml", "rss.xml", "atom.xml", "index.xml", "rss")
URL = typer.Argument(..., help="The address, starting with https://")


def _ask(question, *given, **more):
    """An address that cannot be read is the user's to fix, so it ends as one sentence and a next step."""
    from ....inbox.web import Unreadable

    try:
        return question(*given, **more)
    except Unreadable as error:
        raise ExperimentError(f"{error}. Next: check the address, or co feed find <site> for a site's feeds") from None


def _shown(one: dict) -> dict:
    """A watch without its memory: the text of a whole page or a thousand ids would drown the answer."""
    from ....inbox.store import iso_utc

    shown = {key: one[key] for key in ("url", "title", "part", "since", "changes", "error", "error_at") if one.get(key)}
    return {**shown, "every_seconds": one["every"], **({"looked": iso_utc(one["looked"])} if "looked" in one else {}),
            **({"items_known": len(one["seen"])} if "seen" in one else {})}


def _watch(name: str, url: str, every: Optional[str], **settings) -> None:
    from ....inbox import provider
    from ....inbox.web import Unreadable, seconds

    source = provider(name)
    try:
        pause = seconds(every or source.every)
    except Unreadable as error:
        raise ExperimentError(f"{error}. Next: co {name} watch {url} --every {source.every}") from None
    one = _ask(source.watch, url, pause, **settings)
    emit({"watching": _shown(one), "note": "What is there now counts as known. Only what comes after this is delivered, "
                                           f"while a listener runs. Next: co {name} receive"})


def _add_watch_commands(group_app: typer.Typer, name: str, example: str) -> None:
    """unwatch and watches, which are the same for a feed and a page."""
    @group_app.command("unwatch", epilog=f"Example: co {name} unwatch {example}")
    def unwatch(url: str = typer.Argument(..., help=f"A watched address, from co {name} watches")):
        """Stop following an address and forget what was seen there. Removes one local file; what is already queued stays."""
        from ....inbox import provider

        if not provider(name).unwatch(url):
            raise ExperimentError(f"{url} is not watched. Next: co {name} watches")
        emit({"unwatched": url})

    @group_app.command("watches", epilog=f"Example: co {name} watches")
    def watches():
        """List the watched addresses: how often each is read, when last, and what went wrong if it did. Read-only."""
        from ....inbox import provider

        emit({"watches": [_shown(one) for one in provider(name).watched()]})


@feed_app.command("watch", epilog="Example: co feed watch https://example.com/feed.xml  |  co feed watch https://example.com/feed.xml --every 1h")
def watch_feed(url: str = URL, every: Optional[str] = typer.Option(None, "--every", help="How often to look: 15m (default), 1h, 1d")):
    """Follow a feed. Reads it once now, and Writes to ~/.co/inbox/feed what is there, so that only newer items are delivered."""
    _watch("feed", url, every)


@page_app.command("watch", epilog='Example: co page watch https://example.com/pricing  |  co page watch https://example.com/pricing --part "#plans" --every 1d')
def watch_page(
    url: str = URL,
    every: Optional[str] = typer.Option(None, "--every", help="How often to look: 1h (default), 15m, 1d"),
    part: Optional[str] = typer.Option(None, "--part", help='Only what this CSS selector finds, such as "#plans", when '
                                                            "the rest of the page changes all the time"),
):
    """Follow the readable text of a page. Reads it once now, and Writes it to ~/.co/inbox/page, so that only later changes are delivered."""
    _watch("page", url, every, **({"part": part} if part else {}))


@feed_app.command("read", epilog='Example: co feed read https://example.com/feed.xml -n 5  |  co feed read https://example.com/feed.xml --search "agent"')
def read(
    url: str = URL,
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="How many items, in the feed's order"),
    search: Optional[str] = typer.Option(None, "--search", help="Only items with these words in the title or text"),
):
    """Print a feed's items now: title, link, date, text, and the sound file of a podcast. Saves nothing. Read-only."""
    from ....inbox.web import items, load

    title, found = _ask(lambda: items(load(url).content, url))
    if search:
        found = [item for item in found if search.lower() in f"{item['title']} {item['text']}".lower()]
    emit({"feed": title, "items": found[:limit], "more": max(0, len(found) - limit)})


@feed_app.command("find", epilog="Example: co feed find example.com")
def find(site: str = typer.Argument(..., help="A site or page, such as example.com")):
    """Name the feeds a site offers: the ones its page links to, or else a few usual addresses. Read-only."""
    from ....inbox.web import Unreadable, items, load

    answer = _ask(load, site if "://" in site else f"https://{site}")
    links = BeautifulSoup(answer.text, "html.parser").find_all("link", href=True, type=["application/rss+xml", "application/atom+xml"])
    feeds = [{"url": urljoin(str(answer.url), link["href"]), "title": link.get("title")} for link in links]
    for address in [] if feeds else [urljoin(str(answer.url), f"/{name}") for name in USUAL]:
        try:
            feeds.append({"url": address, "title": items(load(address).content, address)[0]})
        except Unreadable:  # most sites have none of these; the ones that answer are the result
            continue
    if not feeds:
        raise ExperimentError(f"{site} names no feed, and none is at the usual addresses. Next: co page watch {answer.url}")
    emit({"feeds": feeds})


_add_watch_commands(feed_app, "feed", "https://example.com/feed.xml")
_add_watch_commands(page_app, "page", "https://example.com/pricing")
