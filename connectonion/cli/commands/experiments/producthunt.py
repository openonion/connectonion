"""Product Hunt (#4236): launches and their comments, through its GraphQL API v2 with the user's own developer token.

The fields are those of the published reference, api-v2-docs.producthunt.com.
"""

import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx
import typer

from .api import ExperimentError, emit, group, key

API = "https://api.producthunt.com/v2/api/graphql"
TOKENS = "https://www.producthunt.com/v2/oauth/applications"
LAUNCH_DAY = ZoneInfo("America/Los_Angeles")  # every launch goes live at 12:01 AM Pacific Time
PAGES = 5  # of 20 comments each; a reply can stand under an old comment, so the newest page is not enough
CARD = "id slug name tagline url website votesCount commentsCount createdAt featuredAt"
LAUNCHES = f"""query($first: Int, $after: String, $topic: String, $since: DateTime, $featured: Boolean, $order: PostsOrder) {{
  posts(first: $first, after: $after, topic: $topic, postedAfter: $since, featured: $featured, order: $order) {{
    pageInfo {{ hasNextPage endCursor }} edges {{ node {{ {CARD} }} }} }} }}"""
SHOW = f"""query($id: ID, $slug: String) {{ post(id: $id, slug: $slug) {{ {CARD} description dailyRank weeklyRank
  reviewsRating reviewsCount topics(first: 10) {{ edges {{ node {{ name slug }} }} }} makers {{ name username }}
  productLinks {{ type url }} }} }}"""
SAID = "id body createdAt url votesCount parentId user { name username }"
COMMENTS = f"""query($id: ID, $slug: String, $after: String) {{ post(id: $id, slug: $slug) {{ name commentsCount
  comments(first: 20, after: $after, order: NEWEST) {{ pageInfo {{ hasNextPage endCursor }}
    edges {{ node {{ {SAID} replies(first: 10, order: NEWEST) {{ pageInfo {{ hasNextPage }}
      edges {{ node {{ {SAID} }} }} }} }} }} }} }} }}"""
TOPICS = "query($text: String) { topics(query: $text, first: 20, order: FOLLOWERS_COUNT) { edges { node { name slug postsCount } } } }"

producthunt_app = group(
    "producthunt",
    "Product Hunt: today's launches, one product, and its comments.",
    f"create an application at {TOKENS}, make a developer token there, then co env set PRODUCTHUNT_TOKEN <token> --secret. "
    "Product Hunt allows no commercial use of its API without its agreement; write to hello@producthunt.com for that",
    "today",
    writes="Read-only.",
)


def _items(connection: dict) -> list:
    return [edge["node"] for edge in connection["edges"]]


def _wait(response) -> str:
    seconds = response.headers.get("x-rate-limit-reset", "")
    return f"in {max(1, round(int(seconds) / 60))} minutes" if seconds.isdigit() else "in 15 minutes"


def ask(query: str, **variables) -> dict:
    """Run one GraphQL question and return its data."""
    response = httpx.post(API, json={"query": query, "variables": variables}, timeout=30,
                          headers={"Authorization": f"Bearer {key('PRODUCTHUNT_TOKEN')}", "Accept": "application/json"})
    if response.status_code == 429:
        raise ExperimentError(f"Product Hunt's limit for your token is used up. Next: run it again {_wait(response)}")
    if response.status_code == 401:
        raise ExperimentError(f"Product Hunt refused PRODUCTHUNT_TOKEN. Next: copy the developer token from {TOKENS} and "
                              "run co env set PRODUCTHUNT_TOKEN <token> --secret")
    try:
        answer = response.json()
    except ValueError:
        answer = {}
    errors = answer.get("errors") if isinstance(answer, dict) else None
    if errors or not response.is_success or not isinstance(answer, dict) or not answer.get("data"):
        said = errors[0].get("message") if errors and isinstance(errors[0], dict) else None
        raise ExperimentError(f"Product Hunt could not answer (HTTP {response.status_code}): {said or 'no reason given'}. "
                              "Next: run it again later, or co producthunt --help")
    return answer["data"]


def moment(value: str, now: datetime) -> datetime:
    """30m, 6h or 7d ago, or the start of a launch day given as YYYY-MM-DD."""
    ago = re.fullmatch(r"(\d{1,4})([mhd])", value)
    if ago:
        return now - timedelta(minutes=int(ago[1]) * {"m": 1, "h": 60, "d": 1440}[ago[2]])
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=LAUNCH_DAY)
    except ValueError:
        raise typer.BadParameter("--since is 30m, 6h, 7d, or a day such as 2026-12-24.") from None


def which(post: str) -> dict:
    """An ID, a slug or a launch's address, as the variables of a question."""
    if "://" in post:
        link = urlparse(post)
        parts = link.path.strip("/").split("/")
        slug = parse_qs(link.query).get("launch", [""])[0] or (parts[1] if parts[0] == "posts" and len(parts) > 1 else "")
        if link.hostname not in ("www.producthunt.com", "producthunt.com") or not slug:
            raise typer.BadParameter("Use a launch's address, https://www.producthunt.com/posts/<slug>, or its slug or ID.")
        post = slug
    return {"id": post} if post.isdigit() else {"slug": post}


def _launches(since: datetime, topic: Optional[str], everything: bool, limit: int, after: Optional[str], order: str) -> dict:
    found = ask(LAUNCHES, first=limit, after=after, topic=topic, since=since.astimezone(timezone.utc).isoformat(),
                featured=None if everything else True, order=order)["posts"]
    page = found["pageInfo"]
    return {"since": since.isoformat(), "featured_only": not everything, "launches": _items(found),
            "next": page["endCursor"] if page["hasNextPage"] else None}


EVERYTHING = typer.Option(False, "--all", help="Include launches that Product Hunt did not feature")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=20, help="Launches to return")
AFTER = typer.Option(None, help="next from the previous answer")


@producthunt_app.command("today", epilog="Example: co producthunt today")
def today(everything: bool = EVERYTHING, limit: int = LIMIT, after: Optional[str] = AFTER):
    """List today's launches by rank. The day starts at midnight Pacific Time, as on Product Hunt. Read-only."""
    start = datetime.now(LAUNCH_DAY).replace(hour=0, minute=0, second=0, microsecond=0)
    emit(_launches(start, None, everything, limit, after, "RANKING"))


@producthunt_app.command("search", epilog="Example: co producthunt search --topic developer-tools --since 7d")
def search(
    topic: str = typer.Option(..., help="Topic slug, from co producthunt topics"),
    since: str = typer.Option("7d", help="30m, 6h, 7d, or a day such as 2026-12-24"),
    everything: bool = EVERYTHING, limit: int = LIMIT, after: Optional[str] = AFTER,
):
    """List a topic's launches, the most votes first. Product Hunt's API has no search by text. Read-only."""
    found = _launches(moment(since, datetime.now(timezone.utc)), topic, everything, limit, after, "VOTES")
    if not found["launches"]:
        print(f"Nothing found. A wrong slug looks the same. Next: co producthunt topics {topic.split('-')[0]}", file=sys.stderr)
    emit(found)


@producthunt_app.command("topics", epilog="Example: co producthunt topics developer")
def topics(text: str = typer.Argument(..., help="Part of the topic's name")):
    """Find the slug of a topic by its name. Read-only."""
    emit(_items(ask(TOPICS, text=text)["topics"]))


def _found(answer: dict, post: str) -> dict:
    if not answer.get("post"):
        raise ExperimentError(f"No launch {post!r} on Product Hunt. Next: copy its address from the site, or co producthunt today")
    return answer["post"]


@producthunt_app.command("show", epilog="Example: co producthunt show https://www.producthunt.com/posts/example")
def show(post: str = typer.Argument(..., help="Launch address, slug or ID")):
    """Read one launch: votes, rank, makers, topics and links. Read-only."""
    launch = _found(ask(SHOW, **which(post)), post)
    emit({**launch, "topics": _items(launch["topics"])})


@producthunt_app.command("comments", epilog="Example: co producthunt comments example --since 1h")
def comments(
    post: str = typer.Argument(..., help="Launch address, slug or ID"),
    since: Optional[str] = typer.Option(None, help="Only what was written since: 30m, 6h, 7d, or a day"),
):
    """Read a launch's comments and replies, the newest first. Read-only."""
    start = moment(since, datetime.now(timezone.utc)) if since else None
    chosen, said, after, cut = which(post), {}, None, False
    for _ in range(PAGES):
        launch = _found(ask(COMMENTS, **chosen, after=after), post)
        page = launch["comments"]
        for comment in _items(page):
            replies = comment.pop("replies")
            cut = cut or replies["pageInfo"]["hasNextPage"]
            said.update({one["id"]: one for one in (comment, *_items(replies))})
        after = page["pageInfo"]["endCursor"]
        if not page["pageInfo"]["hasNextPage"]:
            break
    else:
        cut = True
    when = lambda one: datetime.fromisoformat(one["createdAt"].replace("Z", "+00:00"))  # noqa: E731
    new = sorted((one for one in said.values() if not start or when(one) >= start), key=when, reverse=True)
    emit({"launch": launch["name"], "comments": new, "comments_read": len(said), "comments_total": launch["commentsCount"],
          "all_read": not cut})
