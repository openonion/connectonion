"""`co mentions` (#4270): find people who talk about a topic, and draft an answer. It never posts.

The searching itself is connectonion/inbox/mentions.py. main.py adds the inbox verbs every listener has: listen, receive,
consume, done, ls, chats, log and check.
"""

import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, text_file

mentions_app = group(
    "mentions",
    "Mentions: find people who talk about a topic on Hacker News, Bluesky or Reddit, and draft an answer.",
    "none for Hacker News. Bluesky needs BLUESKY_HANDLE and BLUESKY_APP_PASSWORD (co bluesky --help), Reddit an app that "
    "Reddit approved for this use (co reddit --help). Hacker News allows no generated or AI-edited text. On Bluesky a bot "
    "account may answer only people who tagged it. Reddit forbids automated spam and near-identical posts. X is not "
    "searched: it allows no automated replies based on keyword searches. The rules' addresses are in every answer",
    'find "AI agent framework" --on hn --since 7d',
    writes="Read-only on the sites: nothing is ever posted. It Writes only ~/.co/inbox/mentions.",
)
WORDS = typer.Argument(..., help='Words that must all appear, or a "quoted phrase" inside single quotes')
ON = typer.Option("hn", "--on", help="Comma-separated: hn, bluesky, reddit")


def _sites(names: str) -> list:
    from ....inbox.mentions import SITES

    chosen = list(dict.fromkeys(name.strip() for name in names.split(",")))
    if set(chosen) - set(SITES):
        raise typer.BadParameter("--on takes hn, bluesky and reddit, separated by commas.")
    return chosen


def _seconds(age: str, option: str, least: int = 60) -> int:
    from ....inbox.mentions import seconds

    try:
        length = seconds(age)
    except ValueError as error:
        raise typer.BadParameter(f"{option}: {error}") from None
    if length < least:
        raise typer.BadParameter(f"{option} must be at least {least // 60}m.")
    return length


def _look(site: str, words: str, since: float) -> tuple:
    from ....inbox.mentions import look

    try:
        return look(site, words, since)
    except ExperimentError:
        raise
    except ValueError as error:
        raise ExperimentError(f"{error}. Next: run it again later, or leave {site} out of --on") from None


@mentions_app.command("find", epilog="""Example: co mentions find '"ai agent" framework' --on hn,bluesky --since 7d""")
def find(
    words: str = WORDS, on: str = ON,
    since: str = typer.Option("7d", help="How far back: 6h, 7d, 30d"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Posts from each site, the newest first"),
):
    """Search now, save nothing. Read-only."""
    from ....inbox.mentions import RULES, matched
    from ....inbox.store import iso_utc

    start, posts, notes = time.time() - _seconds(since, "--since"), [], []
    for site in _sites(on):
        found, back_to = _look(site, words, start)
        posts += [{**post, "at": iso_utc(post["at"]), "matched": matched(words, post)} for post in found[::-1][:limit]]
        if len(found) > limit or back_to > start:
            notes.append(f"{site} has more than the {min(limit, len(found))} shown.")
    emit({"posts": posts, "notes": notes, "rules": {site: RULES[site] for site in _sites(on)}})


@mentions_app.command("watch", epilog='Example: co mentions watch "AI agent framework" --on hn,bluesky --every 30m')
def watch(words: str = WORDS, on: str = ON, every: str = typer.Option("30m", help="How often to look: 10m, 30m, 6h")):
    """Follow a topic. Searches once, so that a wrong login shows now, and Writes the topic to ~/.co/inbox/mentions. Only posts written after this are delivered."""
    from ....inbox import provider

    now, sites, pause = time.time(), _sites(on), _seconds(every, "--every", 600)
    week = {site: _look(site, words, now - 7 * 86400) for site in sites}
    provider("mentions").save({"words": words, "on": sites, "every": pause, "since": now, "looked": now,
                               "read": {}, "errors": {}}, new=True)
    emit({"watching": words, "on": sites, "every_seconds": pause,
          "posts_last_7_days": {site: f"{len(found)}{' or more' if back_to > now - 7 * 86400 else ''}"
                                for site, (found, back_to) in week.items()},
          "next": "co mentions receive"})


@mentions_app.command("unwatch", epilog='Example: co mentions unwatch "AI agent framework"')
def unwatch(words: str = typer.Argument(..., help="A topic exactly as co mentions watches shows it")):
    """Stop following a topic. Removes one local file; what is already queued stays."""
    from ....inbox import provider

    if not provider("mentions").unwatch(words):
        raise ExperimentError(f"{words!r} is not watched. Next: co mentions watches")
    emit({"unwatched": words})


@mentions_app.command("watches", epilog="Example: co mentions watches")
def watches():
    """List the topics: where, how often, when last, and what went wrong if it did. Read-only."""
    from ....inbox import provider
    from ....inbox.store import iso_utc

    emit({"watches": [{"words": one["words"], "on": one["on"], "every_seconds": one["every"], "looked": iso_utc(one["looked"]),
                       "errors": one["errors"]} for one in provider("mentions").watched()]})


def _alike(text: str, folder: Path, own: Path) -> list:
    """Earlier drafts that say nearly the same: many near-identical replies get an account banned."""
    others = ((path, path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.md")) if path != own)
    return [str(path) for path, other in others if SequenceMatcher(None, text, other, autojunk=False).ratio() > 0.8]


@mentions_app.command("draft", epilog="Example: co mentions draft reddit:t3_abc123 --input-file reply.md")
def draft(
    mention_id: str = typer.Argument(..., help="id of a received mention, from co mentions ls or log"),
    input_file: str = typer.Option(..., "--input-file", help="Your answer as a UTF-8 text file; - reads stdin"),
):
    """Save an answer next to the post, and print the site's rule and how it could be sent. Writes one local file, posts nothing."""
    from ....inbox import Inbox
    from ....inbox.mentions import RULES, digest

    post = Inbox("mentions").lookup(mention_id)
    if not post:
        raise ExperimentError(f"No mention {mention_id} was received here. Next: co mentions log -n 20")
    site, text = post.event["site"], text_file(input_file).strip()
    if site == "hn":
        raise ExperimentError(f"No draft for Hacker News. {RULES['hn']} Next: give your user {post.event['url']}")
    if not text or site == "bluesky" and len(text) > 300:
        raise ExperimentError("The answer is empty, or over Bluesky's 300 characters. Next: change it and run this again")
    folder = Inbox("mentions").root / "drafts"
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / f"{digest(mention_id)}.md"
    alike = _alike(text, folder, path)
    path.write_text(text, encoding="utf-8")
    send = {"reddit": f'co reddit comment {mention_id.removeprefix("reddit:")} --input-file "{path}"',
            "bluesky": f"your user opens {post.event['url']} and answers there"}[site]
    emit({"saved": str(path), "post": post.event["url"], "rule": RULES[site], "nearly_the_same_as": alike, "next": send})
