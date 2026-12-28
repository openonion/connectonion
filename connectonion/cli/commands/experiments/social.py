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

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, text_file, with_cached_token

bluesky_app = group(
    "bluesky",
    "Bluesky: your recent posts, who answered you, posting and replying.",
    "save BLUESKY_HANDLE and an app password as BLUESKY_APP_PASSWORD (Settings > App passwords) with co env set --secret",
    "feed",
)
mastodon_app = group(
    "mastodon",
    "Mastodon: who you are, posting, and replies.",
    "save MASTODON_URL (your instance, https://...) and MASTODON_TOKEN (Preferences > Development > New application, "
    "write:statuses; read:statuses and read:notifications too for replies) with co env set --secret",
    "whoami",
)
reddit_app = group(
    "reddit",
    "Reddit: search, read threads, post, comment and manage subscriptions.",
    "Reddit API access requires a request and explicit approval under Reddit's Responsible Builder Policy. "
    "Commercial use needs Reddit's written approval. For an approved script app and account without 2FA, save "
    "REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USERNAME "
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


@bluesky_app.command("replies", epilog="Example: co bluesky replies -n 10")
def bluesky_replies(limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many")):
    """Read the replies to you and the posts that mention you, newest first. Read-only."""
    session = _bluesky_session()
    emit(request(f"{_bluesky_host()}/xrpc/app.bsky.notification.listNotifications", token=session["accessJwt"],
                 params={"reasons": ["reply", "mention"], "limit": limit}))


def _bluesky_record(text: str) -> dict:
    """A post record. Bluesky shows an address as plain text unless a facet marks it, in UTF-8 bytes."""
    links = []
    for found in re.finditer(r"https?://[^\s<>\"]+", text):
        address = found.group().rstrip(".,;:!?'")
        if address.endswith(")") and "(" not in address:
            address = address[:-1].rstrip(".,;:!?'")
        start = len(text[:found.start()].encode("utf-8"))
        links.append({"index": {"byteStart": start, "byteEnd": start + len(address.encode("utf-8"))},
                      "features": [{"$type": "app.bsky.richtext.facet#link", "uri": address}]})
    return {"$type": "app.bsky.feed.post", "text": text, **({"facets": links} if links else {}),
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}


def _bluesky_create(session: dict, record: dict):
    return request(f"{_bluesky_host()}/xrpc/com.atproto.repo.createRecord", method="POST",
                   token=session["accessJwt"],
                   body={"repo": session["did"], "collection": "app.bsky.feed.post", "record": record})


@bluesky_app.command("reply", epilog='Example: co bluesky reply at://did:plc:abc/app.bsky.feed.post/3kabc "Thanks!" --yes')
def bluesky_reply(
    uri: str = typer.Argument(..., help="Address of the post to answer: its uri from co bluesky replies or feed"),
    text: str = typer.Argument(..., help="Reply text, up to 300 characters"),
    yes: bool = typer.Option(False, help="Publish the reply; otherwise preview"),
):
    """Publishes a public reply to one Bluesky post only with --yes."""
    if not re.fullmatch(r"at://did:[^/\s]+/app\.bsky\.feed\.post/[^/\s]+", uri):
        raise typer.BadParameter("give the post's uri from co bluesky replies, like at://did:plc:abc/app.bsky.feed.post/3kabc")
    record = _bluesky_record(text)
    if mutation(yes, "Publish Bluesky reply", record, target={"uri": uri}):
        session = _bluesky_session()
        found = request(f"{_bluesky_host()}/xrpc/app.bsky.feed.getPosts", token=session["accessJwt"],
                        params={"uris": [uri]})["posts"]
        if not found:
            raise ExperimentError("That post is gone or hidden from you; nothing was published.\nNext: co bluesky replies")
        parent = {"uri": found[0]["uri"], "cid": found[0]["cid"]}
        thread = found[0]["record"].get("reply")   # a reply names the first post of its thread too
        emit(_bluesky_create(session, {**record, "reply": {"root": thread["root"] if thread else parent,
                                                           "parent": parent}}))


@bluesky_app.command("post", epilog='Example: co bluesky post "Shipped co maps today" --yes')
def bluesky_post(
    text: str = typer.Argument(..., help="Post text, up to 300 characters"),
    yes: bool = typer.Option(False, help="Publish the post; otherwise preview"),
):
    """Publishes a public Bluesky post only with --yes. A web address in it becomes a link."""
    record = _bluesky_record(text)
    if mutation(yes, "Publish Bluesky post", record):
        emit(_bluesky_create(_bluesky_session(), record))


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


@mastodon_app.command("replies", epilog="Example: co mastodon replies -n 10")
def mastodon_replies(
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=80, help="How many"),
    before: Optional[str] = typer.Option(None, help="id of the last one you have, for older ones"),
):
    """Read the replies to you and the posts that mention you, newest first. Read-only."""
    emit(_mastodon("notifications", params={"types[]": "mention", "limit": limit, "max_id": before}))


@mastodon_app.command("reply", epilog='Example: co mastodon reply <status-id> "Thanks!" --yes')
def mastodon_reply(
    status: str = typer.Argument(..., help="status.id from replies"),
    text: str = typer.Argument(..., help="Reply text"),
    yes: bool = typer.Option(False, help="Publish the reply; otherwise preview"),
):
    """Publishes a reply to one post only with --yes, to the same audience as that post."""
    post = _mastodon(f"statuses/{segment(status)}")
    # Mastodon tells people about a reply only when it names them, and a private post must not get a public answer.
    body = {"status": f"@{post['account']['acct']} {text}", "in_reply_to_id": post["id"],
            "visibility": post["visibility"], **({"spoiler_text": post["spoiler_text"]} if post["spoiler_text"] else {})}
    if mutation(yes, "Publish Mastodon reply", body, {"post": post.get("url")}):
        emit(_mastodon("statuses", method="POST", body=body))


def _reddit_error(error: ExperimentError) -> ExperimentError:
    message = " ".join(str(error).partition("\nNext:")[0].split())
    if error.status or "Next:" not in message:
        message += " Next: co reddit --help"
    return ExperimentError(message, status=error.status)


def _reddit(path: str, **kwargs):
    try:
        return _reddit_request(path, **kwargs)
    except ExperimentError as error:
        raise _reddit_error(error) from error
    except (httpx.HTTPError, ValueError) as error:
        raise ExperimentError("Reddit connection or JSON response failed. Check account state before retrying. "
                              "Next: co reddit --help") from error


def _reddit_request(path: str, **kwargs):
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


def _reddit_name(value: str, prefix: str) -> str:
    name = value.removeprefix(prefix)
    if not re.fullmatch(r"[\w-]+", name):
        raise ExperimentError(f"Expected one {prefix} name. Next: co reddit --help")
    return name


def _reddit_id(value: str, prefix: str) -> str:
    bare = value.removeprefix(prefix)
    if not re.fullmatch(r"[A-Za-z0-9]+", bare):
        raise ExperimentError(f"Invalid Reddit ID. Use a bare ID or {prefix} prefix. Next: co reddit --help")
    return bare


def _post_id(value: str) -> str:
    if "://" not in value:
        return _reddit_id(value, "t3_")
    try:
        parsed = urlparse(value)
    except ValueError as error:
        raise ExperimentError("Invalid Reddit URL. Next: co reddit --help") from error
    host = parsed.hostname or ""
    if parsed.scheme in ("http", "https"):
        if host == "redd.it":
            return _reddit_id(parsed.path.strip("/"), "t3_")
        if host == "reddit.com" or host.endswith(".reddit.com"):
            match = re.match(r"^/(?:r/[^/]+/|user/[^/]+/)?comments/([^/]+)", parsed.path)
            if match:
                return _reddit_id(match[1], "t3_")
    raise ExperimentError("Expected a Reddit post permalink or ID. Next: co reddit --help")


def _listing(path: str, limit: int, after: Optional[str], **params):
    emit(_reddit(path, params={"limit": limit, "after": after, "raw_json": 1, **params}))


@reddit_app.command("search", epilog='Example: co reddit search "cli tools" --subreddit Python --time week')
def reddit_search(
    query: str = typer.Argument(..., help="Search terms"),
    subreddit: Optional[str] = typer.Option(None, help="Restrict search to one subreddit"),
    sort: str = typer.Option("relevance", help="relevance, top, new or comments"),
    time: str = typer.Option("all", help="hour, day, week, month, year or all"),
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Maximum items per page"),
    after: Optional[str] = typer.Option(None, help="Previous page's data.after cursor"),
):
    """Search Reddit posts. Read-only."""
    if sort not in {"relevance", "top", "new", "comments"}:
        raise ExperimentError("Invalid search --sort. Next: co reddit search --help")
    if time not in {"hour", "day", "week", "month", "year", "all"}:
        raise ExperimentError("Invalid search --time. Next: co reddit search --help")
    if subreddit is None:
        _listing("search", limit, after, q=query, sort=sort, t=time)
    else:
        name = segment(_reddit_name(subreddit, "r/"))
        _listing(f"r/{name}/search", limit, after, q=query, sort=sort, t=time, restrict_sr="on")


@reddit_app.command("sub", epilog="Example: co reddit sub Python --sort new --limit 5")
def reddit_sub(
    name: str = typer.Argument(..., help="Subreddit name, with or without r/"),
    sort: str = typer.Option("hot", help="hot, new, top or rising"),
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Maximum items per page"),
    after: Optional[str] = typer.Option(None, help="Previous page's data.after cursor"),
):
    """Browse a subreddit. Read-only."""
    if sort not in {"hot", "new", "top", "rising"}:
        raise ExperimentError("Invalid subreddit --sort. Next: co reddit sub --help")
    _listing(f"r/{segment(_reddit_name(name, 'r/'))}/{sort}", limit, after)


@reddit_app.command("read", epilog="Example: co reddit read t3_abc123 --comments 20 --depth 3")
def reddit_read(
    post_id_or_url: str = typer.Argument(..., help="Post ID, Reddit permalink or redd.it URL"),
    comments: int = typer.Option(25, "--comments", "--limit", min=0, max=500, help="Comment limit"),
    depth: int = typer.Option(5, min=1, max=10, help="Levels of replies"),
):
    """Read a post and its nested comments as two Reddit listings. Read-only."""
    emit(_reddit(f"comments/{_post_id(post_id_or_url)}", params={"limit": comments, "depth": depth, "raw_json": 1}))


@reddit_app.command("user", epilog="Example: co reddit user spez --posts")
def reddit_user(
    name: str = typer.Argument(..., help="Username, with or without u/"),
    posts: bool = typer.Option(False, "--posts", help="List submitted posts"),
    comments: bool = typer.Option(False, "--comments", help="List comments"),
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Maximum items per page"),
    after: Optional[str] = typer.Option(None, help="Previous page's data.after cursor"),
):
    """Read a profile, or list that user's posts or comments. Read-only."""
    if posts and comments:
        raise ExperimentError("Choose either --posts or --comments. Next: co reddit user --help")
    path = "user/" + segment(_reddit_name(name, "u/"))
    if posts or comments:
        _listing(path + ("/submitted" if posts else "/comments"), limit, after)
    else:
        emit(_reddit(path + "/about", params={"raw_json": 1}))


@reddit_app.command("inbox", epilog="Example: co reddit inbox --limit 5")
def reddit_inbox(
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Maximum items per page"),
    after: Optional[str] = typer.Option(None, help="Previous page's data.after cursor"),
):
    """List inbox items without marking them as read. Read-only."""
    _listing("message/inbox", limit, after, mark="false")


@reddit_app.command("subscriptions", epilog="Example: co reddit subscriptions --limit 10")
def reddit_subscriptions(
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Maximum items per page"),
    after: Optional[str] = typer.Option(None, help="Previous page's data.after cursor"),
):
    """List the subreddits you subscribe to. Read-only."""
    _listing("subreddits/mine/subscriber", limit, after)


def _reddit_write(path: str, operation: str, form: dict, yes: bool):
    if not mutation(yes, operation, form):
        return
    answer = _reddit(path, method="POST", form=form)
    # Reddit can refuse a submission with HTTP 200.
    refused = (answer.get("json") or {}).get("errors") if isinstance(answer, dict) else None
    if refused:
        reasons = "; ".join(" ".join(str(part) for part in error if part) for error in refused)
        reasons = " ".join(reasons.split())[:300]
        outcome = "Nothing was published." if path != "api/subscribe" else "Subscription change refused."
        raise ExperimentError(f"Reddit refused the request: {reasons}. {outcome} Next: co reddit --help")
    emit(answer)


def _comment(target: str, text: Optional[str], input_file: Optional[str], yes: bool):
    if (text is None) == (input_file is None):
        raise ExperimentError("Give exactly one of --text or --input-file. Next: co reddit --help")
    try:
        body = text_file(input_file) if input_file is not None else text
    except ExperimentError as error:
        raise _reddit_error(error) from error
    if not body.strip():
        raise ExperimentError("Empty comment body. Next: co reddit --help")
    form = {"api_type": "json", "thing_id": target, "text": body}
    operation = "Publish Reddit reply" if target.startswith("t1_") else "Publish Reddit comment"
    _reddit_write("api/comment", operation, form, yes)


@reddit_app.command("comment", epilog='Example: co reddit comment t3_abc123 --text "Thanks!"')
def reddit_comment(
    post_id: str = typer.Argument(..., help="Post ID, with or without t3_"),
    text: Optional[str] = typer.Option(None, help="Comment body"),
    input_file: Optional[str] = typer.Option(None, help="UTF-8 file or - for stdin instead of --text"),
    yes: bool = typer.Option(False, "--yes", help="Publish the comment; otherwise preview"),
):
    """Publishes a comment on a post only with --yes."""
    _comment("t3_" + _reddit_id(post_id, "t3_"), text, input_file, yes)


@reddit_app.command("reply", epilog='Example: co reddit reply t1_def456 --text "Thanks!"')
def reddit_reply(
    comment_id: str = typer.Argument(..., help="Comment ID, with or without t1_"),
    text: Optional[str] = typer.Option(None, help="Reply body"),
    input_file: Optional[str] = typer.Option(None, help="UTF-8 file or - for stdin instead of --text"),
    yes: bool = typer.Option(False, "--yes", help="Publish the reply; otherwise preview"),
):
    """Publishes a reply to a comment only with --yes."""
    _comment("t1_" + _reddit_id(comment_id, "t1_"), text, input_file, yes)


@reddit_app.command("subscribe", epilog="Example: co reddit subscribe Python")
def reddit_subscribe(subreddit: str = typer.Argument(..., help="Community name, with or without r/"), yes: bool = typer.Option(False, "--yes", help="Subscribe; otherwise preview")):
    """Changes subscriptions by joining a subreddit only with --yes."""
    form = {"action": "sub", "sr_name": _reddit_name(subreddit, "r/")}
    _reddit_write("api/subscribe", "Subscribe to subreddit", form, yes)


@reddit_app.command("unsubscribe", epilog="Example: co reddit unsubscribe Python")
def reddit_unsubscribe(subreddit: str = typer.Argument(..., help="Community name, with or without r/"), yes: bool = typer.Option(False, "--yes", help="Unsubscribe; otherwise preview")):
    """Removes a subreddit from subscriptions only with --yes."""
    form = {"action": "unsub", "sr_name": _reddit_name(subreddit, "r/")}
    _reddit_write("api/subscribe", "Unsubscribe from subreddit", form, yes)


@reddit_app.command("post", epilog='Example: co reddit post test "Hello" --text "First post"')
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
    _reddit_write("api/submit", "Submit Reddit post", form, yes)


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
