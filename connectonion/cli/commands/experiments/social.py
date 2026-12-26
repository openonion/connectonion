"""Post to social networks through their official APIs: Bluesky, Mastodon, Reddit, LinkedIn (#1819-#1822, #2005).

Every post is public, so every post previews first and goes out only with
--yes. Each network uses a credential its owner creates in that network's own
settings; nothing goes through an OpenOnion server. Meta (Facebook, Instagram,
Threads) is not here: its publishing permissions need Meta's app review first.
"""

import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, with_cached_token

bluesky_app = group(
    "bluesky",
    "Bluesky: who you are, your recent posts, and posting.",
    "save BLUESKY_HANDLE and an app password as BLUESKY_APP_PASSWORD (Settings > App passwords) with co env set --secret",
    "feed",
)
mastodon_app = group(
    "mastodon",
    "Mastodon: who you are and posting.",
    "save MASTODON_URL (your instance, https://...) and MASTODON_TOKEN (Preferences > Development > New application, "
    "write:statuses) with co env set --secret",
    "whoami",
)
reddit_app = group(
    "reddit",
    "Reddit: who you are and submitting a post.",
    "create a script app at reddit.com/prefs/apps, then save REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USERNAME "
    "and REDDIT_PASSWORD with co env set --secret",
    "whoami",
)
linkedin_app = group(
    "linkedin",
    "LinkedIn: who you are and posting to your own profile.",
    "save LINKEDIN_TOKEN, an access token with openid, profile and w_member_social from the LinkedIn developer "
    "portal's token tool, with co env set --secret (it lasts 60 days)",
    "whoami",
)

USER_AGENT = "connectonion-cli/1 (experimental)"


def _bluesky_host() -> str:
    from ....environment import load_environment, setting

    load_environment()
    host = (setting("BLUESKY_PDS") or "https://bsky.social").rstrip("/")
    if urlparse(host).scheme != "https":
        raise ExperimentError("BLUESKY_PDS must be an https:// address.")
    return host


def _bluesky_session() -> dict:
    return request(f"{_bluesky_host()}/xrpc/com.atproto.server.createSession", method="POST",
                   body={"identifier": key("BLUESKY_HANDLE"), "password": key("BLUESKY_APP_PASSWORD")})


@bluesky_app.command("feed", epilog="Example: co bluesky feed -n 10")
def bluesky_feed(limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many posts")):
    """Read your own recent posts. Read-only."""
    session = _bluesky_session()
    emit(request(f"{_bluesky_host()}/xrpc/app.bsky.feed.getAuthorFeed", token=session["accessJwt"],
                 params={"actor": session["did"], "limit": limit}))


@bluesky_app.command("post", epilog='Example: co bluesky post "Shipped co maps today" --yes')
def bluesky_post(
    text: str = typer.Argument(..., help="Post text, up to 300 characters"),
    yes: bool = typer.Option(False, help="Publish the post; otherwise preview"),
):
    """Publishes a public Bluesky post only with --yes."""
    record = {"$type": "app.bsky.feed.post", "text": text,
              "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
    if mutation(yes, "Publish Bluesky post", record):
        session = _bluesky_session()
        emit(request(f"{_bluesky_host()}/xrpc/com.atproto.repo.createRecord", method="POST",
                     token=session["accessJwt"],
                     body={"repo": session["did"], "collection": "app.bsky.feed.post", "record": record}))


def _mastodon(path: str, **kwargs):
    base = key("MASTODON_URL").rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query:
        raise ExperimentError("MASTODON_URL must be your instance's https:// address, with no path.")
    return request(f"{base}/api/v1/{path}", token=key("MASTODON_TOKEN"), **kwargs)


@mastodon_app.command("whoami", epilog="Example: co mastodon whoami")
def mastodon_whoami():
    """Read the account the token belongs to. Read-only."""
    emit(_mastodon("accounts/verify_credentials"))


@mastodon_app.command("post", epilog='Example: co mastodon post "Shipped co maps today" --visibility unlisted --yes')
def mastodon_post(
    text: str = typer.Argument(..., help="Post text"),
    visibility: str = typer.Option("public", help="public, unlisted, private or direct"),
    yes: bool = typer.Option(False, help="Publish the post; otherwise preview"),
):
    """Publishes a Mastodon post only with --yes."""
    if visibility not in {"public", "unlisted", "private", "direct"}:
        raise typer.BadParameter("visibility must be public, unlisted, private or direct")
    body = {"status": text, "visibility": visibility}
    if mutation(yes, "Publish Mastodon post", body):
        emit(_mastodon("statuses", method="POST", body=body))


def _reddit(path: str, **kwargs):
    username = key("REDDIT_USERNAME")
    fetch = lambda: request(  # noqa: E731
        "https://www.reddit.com/api/v1/access_token", method="POST",
        form={"grant_type": "password", "username": username, "password": key("REDDIT_PASSWORD")},
        auth=httpx.BasicAuth(key("REDDIT_CLIENT_ID"), key("REDDIT_CLIENT_SECRET")),
        headers={"User-Agent": USER_AGENT})
    reads = kwargs.get("method", "GET") == "GET"
    return with_cached_token(cache_name("reddit", username), fetch, lambda token: request(
        f"https://oauth.reddit.com/{path}", token=token, headers={"User-Agent": USER_AGENT}, **kwargs), retry=reads)


@reddit_app.command("whoami", epilog="Example: co reddit whoami")
def reddit_whoami():
    """Read the account the app signs in as. Read-only."""
    emit(_reddit("api/v1/me"))


@reddit_app.command("post", epilog='Example: co reddit post test "Hello" --text "First post" --yes')
def reddit_post(
    subreddit: str = typer.Argument(..., help="Subreddit name, without r/"),
    title: str = typer.Argument(..., help="Post title"),
    text: Optional[str] = typer.Option(None, help="Body of a text post"),
    url: Optional[str] = typer.Option(None, help="Link, for a link post"),
    yes: bool = typer.Option(False, help="Submit the post; otherwise preview"),
):
    """Publishes a public Reddit post, text or link, only with --yes."""
    if bool(text) == bool(url):
        raise typer.BadParameter("give exactly one of --text or --url")
    form = {"sr": subreddit.removeprefix("r/"), "title": title, "kind": "self" if text else "link",
            "api_type": "json", **({"text": text} if text else {"url": url})}
    if mutation(yes, "Submit Reddit post", form):
        answer = _reddit("api/submit", method="POST", form=form)
        # Reddit answers a refused post with HTTP 200 and the reasons in json.errors.
        refused = ((answer.get("json") or {}).get("errors") or []) if isinstance(answer, dict) else []
        if refused:
            reasons = "; ".join(" ".join(str(part) for part in error if part) for error in refused)[:300]
            raise ExperimentError(f"Reddit did not post it: {reasons}. Nothing was published.")
        emit(answer)


# LinkedIn retires each version about a year after it ships; 202611 ends on 2027-11-16.
# https://learn.microsoft.com/en-us/linkedin/marketing/integrations/migrations
LINKEDIN_VERSION = "202611"
# Posts are "little text": LinkedIn reads these as markup unless a backslash precedes them.
_LITTLE_TEXT = re.compile(r"(?<!\S)#[^\W_]+|[|{}@\[\]()<>#\\*_~]")


def _little_text(text: str) -> str:
    """The text exactly as typed once LinkedIn reads it; a #hashtag stays a hashtag."""
    return _LITTLE_TEXT.sub(lambda m: m[0] if len(m[0]) > 1 else "\\" + m[0], text)


def _linkedin(path: str, **kwargs):
    return request(f"https://api.linkedin.com/{path}", token=key("LINKEDIN_TOKEN"), **kwargs)


@linkedin_app.command("whoami", epilog="Example: co linkedin whoami")
def linkedin_whoami():
    """Read the member the token belongs to. Read-only."""
    emit(_linkedin("v2/userinfo"))


@linkedin_app.command("post", epilog='Example: co linkedin post "Shipped co maps today" --yes')
def linkedin_post(
    text: str = typer.Argument(..., help="Post text"),
    yes: bool = typer.Option(False, help="Publish the post; otherwise preview"),
):
    """Publishes a public post on your own LinkedIn profile only with --yes; prints its ID."""
    body = {"commentary": text, "visibility": "PUBLIC", "lifecycleState": "PUBLISHED",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "isReshareDisabledByAuthor": False}
    if mutation(yes, "Publish LinkedIn post", body):
        member = _linkedin("v2/userinfo")["sub"]
        emit(_linkedin("rest/posts", method="POST",
                       body={**body, "author": f"urn:li:person:{segment(member)}", "commentary": _little_text(text)},
                       headers={"LinkedIn-Version": LINKEDIN_VERSION, "X-Restli-Protocol-Version": "2.0.0"}))
