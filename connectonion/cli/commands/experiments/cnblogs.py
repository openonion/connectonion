"""cnblogs, 博客园 (#4266): publish one Markdown file through the site's own API, and read its review."""

import re
from pathlib import Path
from typing import List, Optional

import httpx
import typer
import yaml

from .api import ExperimentError, emit, group, key, mutation, request

TOKENS = "https://account.cnblogs.com/settings/tokens"
POSTS = "https://i.cnblogs.com/posts"
cnblogs_app = group(
    "cnblogs",
    "cnblogs (博客园), a Chinese developer blog site: publish a Markdown file on your own blog, or save it as a draft.",
    f"create a Personal Access Token at {TOKENS}, then co env set CNBLOGS_TOKEN <token> --secret",
    "post ./post.md --draft",
    writes="Publishes or saves only with --yes.",
)

API = "https://i.cnblogs.com/openapi/v1"
REVIEW = {0: "waiting", 1: "approved", 2: "refused"}
START = 300  # characters of the text in a preview


def _cnblogs(path: str, body: dict) -> dict:
    """The value of one answer. The API wraps it in success and message."""
    try:
        response = request(f"{API}/{path}", method="POST", token=key("CNBLOGS_TOKEN"), body=body,
                           headers={"Authorization-Type": "pat"}, whole=True)
    except ExperimentError as error:
        if error.status not in (301, 302, 401):  # a redirect leads to the sign-in page
            raise
        raise ExperimentError(f"cnblogs refused CNBLOGS_TOKEN: it is wrong or has expired. Next: create one at {TOKENS}, "
                              "then co env set CNBLOGS_TOKEN <token> --secret", status=401) from None
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or "success" not in answer:
        raise ExperimentError("cnblogs gave an answer that is not from its API, so nobody knows what it did. "
                              f"Next: look at {POSTS} before you run this again")
    if not answer["success"] or not isinstance(answer.get("value"), dict):
        raise ExperimentError(f"cnblogs refused: {answer.get('message') or 'it gave no reason'}. Next: co cnblogs --help")
    return answer["value"]


def _read(path: str) -> tuple:
    """(front matter, the text after it)."""
    file = Path(path).expanduser()
    if file.suffix.lower() not in (".md", ".markdown"):
        raise ExperimentError(f"{path} is not a Markdown file (.md). Next: co cnblogs post ./post.md")
    try:
        text = file.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ExperimentError(f"{path}: no such file. Next: check the path") from None
    except UnicodeDecodeError:
        raise ExperimentError(f"{path} is not saved as UTF-8. Next: save it as UTF-8 and run this again") from None
    front, meta = re.match(r"---\n(.*?)\n---\n", text, re.S), {}
    if front:
        try:
            meta = yaml.safe_load(front[1])
        except yaml.YAMLError:
            raise ExperimentError(f"The front matter of {path} is not valid YAML. Next: correct the lines between the "
                                  "two --- at its top") from None
        meta = meta if isinstance(meta, dict) else {}
        text = text[front.end():]
    return meta, text.strip()


def _titled(title: Optional[str], text: str) -> tuple:
    """(title, text). The site shows the title above the post, so the same words are not repeated as a heading."""
    heading = re.match(r"# +(.+?)[ #]*(?:\n|$)", text)
    if heading and title in (None, heading[1]):
        return heading[1], text[heading.end():].strip()
    return title, text


def _body(title: str, text: str, tags, categories: list, summary: Optional[str], publish: bool, ai: bool) -> dict:
    """The request. isPublished and isAigc are always sent: left out, cnblogs publishes and shows no AI label."""
    tags = [str(one).strip() for one in (tags if isinstance(tags, list) else str(tags).split(","))]
    body = {"title": title, "body": text, "postFormat": "Markdown", "isPublished": publish, "isAigc": ai,
            "tags": tags, "categories": categories, "description": summary}
    return {name: value for name, value in body.items() if value not in (None, [])}


def _missing_pictures(text: str) -> list:
    """Pictures that are files on this computer. The API takes text only, so readers would see a gap."""
    found = re.findall(r"!\[[^\]]*\]\(\s*<?([^)>\s]+)", text) + re.findall(r"<img[^>]*\ssrc=[\"']([^\"']+)", text)
    return [one for one in found if not one.lower().startswith(("https://", "http://", "//", "data:"))]


def _note(draft: bool, ai: bool, missing: list) -> str:
    label = "" if ai else " It will carry no AI label: add --ai if AI wrote the text."
    gap = f" Readers will not see these pictures, which are only on this computer: {', '.join(missing)}." if missing else ""
    if draft:
        return f"Saves a draft that only you see, at {POSTS}.{label}{gap}"
    return ("Publishes on your public blog under your name, after a review by people at cnblogs. There is no command that "
            f"takes it back; you can delete it at {POSTS}.{label}{gap}")


@cnblogs_app.command("post", epilog="Example: co cnblogs post ./post.md  |  co cnblogs post ./post.md --tag agent --tag python --ai --draft --yes")
def post(
    file: str = typer.Argument(..., help="One Markdown file, saved as UTF-8"),
    title: Optional[str] = typer.Option(None, help="The title. Default: title in the front matter, or the first # heading"),
    tag: List[str] = typer.Option([], "--tag", help="A tag; repeat for more. Default: tags in the front matter"),
    category: List[str] = typer.Option([], "--category", help="The name of a category of your blog; repeat for more"),
    summary: Optional[str] = typer.Option(None, help="A short text that lists show under the title"),
    ai: bool = typer.Option(False, "--ai", help="Label the post as written by AI. Use it whenever AI wrote the text"),
    draft: bool = typer.Option(False, "--draft", help="Save it without publishing. Also when the front matter says draft: true"),
    yes: bool = typer.Option(False, "--yes", help="Publish or save it; without this, only show what would happen"),
):
    """Publish one Markdown file on your cnblogs blog, or save it as a draft. Shows what it would do until --yes. Publishes in public."""
    meta, text = _read(file)
    title, text = _titled(title or (str(meta["title"]) if meta.get("title") else None), text)
    if not title or not text:
        raise ExperimentError(f"{file} has no {'text' if title else 'title'}. Next: "
                              + ("write it first" if title else "add --title, or start the file with a # heading"))
    draft = draft or meta.get("draft") is True
    body = _body(title, text, tag or meta.get("tags") or [], category, summary, not draft, ai)
    missing = _missing_pictures(text)
    shown = {**body, "body": text[:START] + (f" ... ({len(text)} characters in all)" if len(text) > START else "")}
    if not mutation(yes, "save a draft on cnblogs" if draft else "publish on cnblogs", shown, note=_note(draft, ai, missing)):
        return
    try:
        made = _cnblogs("posts", body)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ExperimentError("cnblogs cannot be reached, so nothing was sent. Next: check the internet connection and "
                              "run this again") from None
    except httpx.HTTPError:
        raise ExperimentError("The connection ended without an answer, so the post may be there already. Next: look at "
                              f"{POSTS} before you run this again") from None
    after = f"Read it at {POSTS}" if draft else (
        f"co cnblogs status {made.get('postId')}. People review a post first and until then its address can answer 404: "
        "do not post it again")
    emit({"done": "draft saved" if draft else "sent for publishing", "id": made.get("postId"), "url": made.get("postUrl"),
          "pictures_missing": missing, "next": after})


@cnblogs_app.command("status", epilog="Example: co cnblogs status 19246558  |  co cnblogs status https://www.cnblogs.com/cmt/p/19246558")
def status(post_id: str = typer.Argument(..., help="The post's number, or its www.cnblogs.com address")):
    """Read whether a published post is waiting for review, approved or refused. Read-only."""
    if post_id.isdecimal():
        asked = {"PostId": int(post_id)}
    elif re.fullmatch(r"https://www\.cnblogs\.com/[\w-]+/(p|articles)/[\w-]+(\.html)?", post_id):
        asked = {"Url": post_id}
    else:
        raise typer.BadParameter(f"{post_id!r} is not a post number or an address such as https://www.cnblogs.com/name/p/123.")
    found = _cnblogs("posts/reviewStatus:check", asked)
    code = found.get("reviewStatus")
    emit({"id": found.get("postId"), "url": found.get("url"), "review": REVIEW.get(code, code), "said": found.get("description")})
