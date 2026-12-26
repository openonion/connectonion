"""beehiiv (#4267): list posts, turn a file into a draft newsletter, and read how a post did. It never publishes."""

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, mutation, request, text_file

beehiiv_app = group(
    "beehiiv",
    "beehiiv: draft a newsletter from a file, list your posts, and read how one did.",
    "in beehiiv open Settings > API, create a key that may read publications and posts, and write posts for draft, and "
    "save it with co env set BEEHIIV_API_KEY <key> --secret. draft needs beehiiv's Pro or Enterprise plan",
    "posts",
)

API = "https://api.beehiiv.com/v2"
Publication = typer.Option(None, help="Publication ID, such as pub_1a2b; needed only when the key reaches several")


def _beehiiv(path: str, body: dict = None, **params):
    """beehiiv's answer to one request. It says 202 while it still builds a new post, and that means wait and ask again."""
    for _ in range(6):
        answer = request(f"{API}/{path}", token=key("BEEHIIV_API_KEY"), method="POST" if body else "GET", body=body,
                         params=params, whole=True)
        if body or answer.status_code != 202:
            return answer.json()["data"]
        time.sleep(min(int(answer.headers.get("retry-after", 2)), 10))
    raise ExperimentError("beehiiv is still building this post. Wait a minute. Next: co beehiiv posts")


def _publication(wanted: Optional[str]) -> str:
    if wanted:
        if not re.fullmatch(r"pub_[0-9a-fA-F-]+", wanted):
            raise ExperimentError(f"{wanted} is not a publication ID; it starts with pub_. Next: co beehiiv posts --help")
        return wanted
    found = _beehiiv("publications", limit=100)
    if len(found) != 1:
        names = ", ".join(f"{one['id']} ({one['name']})" for one in found) or "none"
        raise ExperimentError(f"This key reaches these publications: {names}. Next: co beehiiv posts --publication <id>")
    return found[0]["id"]


def _first_line(error: ExperimentError) -> str:
    return str(error).split("\n")[0]


def _date(seconds: Optional[int]) -> Optional[str]:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


def _html(input_file: str) -> str:
    """The mail as HTML. A picture on this computer would arrive as an empty box, so it is refused."""
    text = text_file(input_file)
    if Path(input_file).suffix.lower() not in (".html", ".htm"):
        from markdown_it import MarkdownIt  # comes with rich

        text = MarkdownIt().enable("table").render(text)
    if not text.strip():
        raise ExperimentError(f"{input_file} is empty. Next: co beehiiv draft --help")
    local = [source for source in re.findall(r"""<img[^>]*\ssrc=["']([^"']*)""", text) if not source.startswith("https://")]
    if local:
        raise ExperimentError(f"Readers cannot see these pictures, which have no https:// address: {', '.join(local)}. "
                              "Next: put them online, or take them out and add them in beehiiv")
    return text


@beehiiv_app.command("posts", epilog="Example: co beehiiv posts --status draft")
def posts(
    status: str = typer.Option("all", help="draft, confirmed (published or scheduled), archived or all"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many, newest first"),
    publication: Optional[str] = Publication,
):
    """List posts, newest first, with ID, status, publish date and web address. Read-only."""
    if status not in ("draft", "confirmed", "archived", "all"):
        raise ExperimentError(f"--status {status} is unknown. Next: co beehiiv posts --status draft")
    found = _beehiiv(f"publications/{_publication(publication)}/posts", status=status, limit=limit, order_by="created",
                     direction="desc")
    emit([{"id": one["id"], "title": one["title"], "status": one["status"], "created": _date(one["created"]),
           "publish_date": _date(one.get("publish_date")), "web_url": one.get("web_url")} for one in found])


@beehiiv_app.command("draft", epilog='Example: co beehiiv draft "What shipped in December" --input-file post.md --yes')
def draft(
    title: str = typer.Argument(..., help="The post's title"),
    input_file: str = typer.Option(..., help="The post as Markdown, or HTML when the name ends in .html; - reads Markdown from stdin"),
    subtitle: Optional[str] = typer.Option(None, help="The line under the title"),
    publication: Optional[str] = Publication,
    yes: bool = typer.Option(False, help="Create the draft; otherwise preview"),
):
    """Turn a file into a draft post and print the link to its preview. Creates it only with --yes. co never publishes or mails it: that happens in beehiiv."""
    html = _html(input_file)
    place = f"publications/{_publication(publication)}"
    body = {"title": title, **({"subtitle": subtitle} if subtitle else {}), "status": "draft", "body_content": html}
    if not mutation(yes, "Create a beehiiv draft", body, target={"publication": _beehiiv(place)["name"]},
                    note="Nobody gets mail from this. The draft can be edited, published or deleted in beehiiv."):
        return
    try:
        made = _beehiiv(f"{place}/posts", body)
    except ExperimentError as error:
        if error.status != 403:
            raise
        raise ExperimentError(f"{_first_line(error)}\nNo draft was made. Creating one through the API needs beehiiv's Pro or "
                              "Enterprise plan and a key that may write posts. "
                              "Next: co beehiiv posts", 403) from None
    _built(place, made["id"])
    emit({"draft": made["id"], "published": False, "preview": made.get("preview_url")})


def _built(place: str, post: str) -> None:
    """beehiiv gives the ID first and builds the post afterwards, which can still fail."""
    try:
        _beehiiv(f"{place}/posts/{post}")
    except ExperimentError as error:
        if error.status == 404:
            raise ExperimentError(f"beehiiv took the post and then could not build it, so there is no draft. {_first_line(error)}"
                                  "\nNext: make the file simpler and run the same command again", 404) from None
        raise


@beehiiv_app.command("stats", epilog="Example: co beehiiv stats post_1a2b3c4d")
def stats(
    post: str = typer.Argument(..., help="Post ID from co beehiiv posts"),
    publication: Optional[str] = Publication,
):
    """Read how one post did: mails delivered, opened and clicked, unsubscribes, web views, and clicks for each link. Read-only."""
    if not re.fullmatch(r"post_[0-9a-fA-F-]+", post):
        raise ExperimentError(f"{post} is not a post ID; it starts with post_. Next: co beehiiv posts")
    found = _beehiiv(f"publications/{_publication(publication)}/posts/{post}", **{"expand[]": "stats"})
    numbers = found.get("stats")
    if not numbers:
        raise ExperimentError(f"beehiiv gave no numbers for {post}, whose status is {found['status']}. Only a published post "
                              "has them. Next: co beehiiv posts --status confirmed")
    emit({"id": post, "title": found["title"], "status": found["status"], "publish_date": _date(found.get("publish_date")),
          "email": numbers.get("email"), "web": numbers.get("web"),
          "links": [{"url": one["url"], "clicks": one.get("total_clicks"), "people": one.get("total_unique_clicks")}
                    for one in numbers.get("clicks") or []],
          "note": "open_rate and click_rate are percentages."})
