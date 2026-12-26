"""WordPress (#4377): put a Markdown article on your site as a draft, publish it, change it and put it back."""

import mimetypes
import shlex
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, own_server, request, text_file

wordpress_app = group(
    "wordpress",
    "WordPress: write an article on your own site, as a draft first.",
    "save WORDPRESS_URL (the address of your site), WORDPRESS_USERNAME and WORDPRESS_APP_PASSWORD with co env set, the "
    "last one with --secret. Make the application password at the bottom of your WordPress profile page. It can do "
    "whatever its user can, so a separate user with the Editor role is safer than an administrator",
    "draft ./article.md",
    writes="draft Creates a draft at once, which visitors do not see. Everything that visitors see waits for --yes.",
)

LISTED = "publish,future,draft,pending,private"
TABLE = '<!-- wp:table -->\n<figure class="wp-block-table"><table class="has-fixed-layout">\n'
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".heic", ".svg", ".bmp", ".ico")
Item = typer.Argument(..., min=1, help="ID from pages or draft")
Title = typer.Option(None, help="Title; without it, the file's first # heading")


def wordpress(path: str, params: dict = None, **kwargs):
    """One WordPress REST request. ?rest_route= works on every site; /wp-json/ needs pretty permalinks."""
    address = own_server("WORDPRESS_URL")
    login = httpx.BasicAuth(key("WORDPRESS_USERNAME"), key("WORDPRESS_APP_PASSWORD"))
    try:
        return request(f"{address}/", params={"rest_route": f"/wp/v2/{path}", "context": "edit", **(params or {})},
                       auth=login, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ExperimentError("The site at WORDPRESS_URL is not answering. Check that it opens in a browser. "
                              "Next: co env set WORDPRESS_URL <address>") from None
    except httpx.TransportError:
        raise ExperimentError("WordPress did not finish its answer, and a change may still have been made. "
                              "Next: co wordpress pages") from None
    except ExperimentError as error:
        if error.status == 401:
            raise ExperimentError("WordPress did not accept this user with this application password. The "
                                  "password for signing in to the site does not work here, and WordPress turns "
                                  "application passwords off on a site without https. Next: make one on your profile "
                                  "page, then co env set WORDPRESS_APP_PASSWORD <password> --secret", 401) from None
        if not 300 <= (error.status or 0) < 400:
            raise
    except ValueError:  # a web page instead of JSON
        pass
    raise ExperimentError("WORDPRESS_URL answered, but not as WordPress. Use the address your browser ends up at, with "
                          "https and www if they are there. Next: co env set WORDPRESS_URL <address>")


def _find(item: int) -> tuple:
    """A post or a page: they share one row of IDs and live at two addresses."""
    for kind in ("posts", "pages"):
        try:
            return f"{kind}/{item}", wordpress(f"{kind}/{item}")
        except ExperimentError as error:
            if error.status != 404:
                raise
    raise ExperimentError(f"There is no post or page {item} on this site. Next: co wordpress pages")


def _about(post: dict) -> dict:
    return {"id": post["id"], "type": post["type"], "status": post["status"], "title": post["title"]["raw"],
            "link": post["link"], "version": post["modified_gmt"]}


def _article(file: str) -> tuple:
    """The heading that is the title, and the Markdown tokens of the rest."""
    from markdown_it import MarkdownIt  # rich, a dependency of co, always brings it

    markdown = MarkdownIt().enable(["table", "strikethrough"])
    # WordPress turns a line break inside a paragraph into <br>; in Markdown it is only a space.
    markdown.add_render_rule("softbreak", lambda *_: " ")
    # A table gets its lines from the theme only when it is a table block, written the way the editor writes one.
    markdown.add_render_rule("table_open", lambda *_: TABLE)
    markdown.add_render_rule("table_close", lambda *_: "</table></figure>\n<!-- /wp:table -->\n")
    tokens = markdown.parse(text_file(file))
    for cell in tokens:
        if cell.type in ("th_open", "td_open") and cell.attrs:
            side = cell.attrs.pop("style").removeprefix("text-align:")
            cell.attrs.update({"class": f"has-text-align-{side}", "data-align": side})
    title = None
    if tokens and tokens[0].type == "heading_open" and tokens[0].tag == "h1":
        title = "".join(part.content for part in tokens[1].children)  # The theme prints it, without Markdown marks.
        tokens = tokens[3:]
    return title, markdown, tokens


def _pictures(tokens: list, folder: Path) -> list:
    """(token, file) for every picture that is a file here. One with a web address or its data inside stays as it is."""
    images = [child for token in tokens for child in token.children or [] if child.type == "image"]
    found = [(image, folder / unquote(image.attrs["src"])) for image in images
             if not image.attrs["src"].startswith(("http://", "https://", "data:"))]
    # An upload is public at once, and an article from somebody else can name any file on this computer.
    others = [str(path) for _, path in found if path.suffix.lower() not in PICTURES]
    if others:
        raise ExperimentError(f"The article shows files that are not pictures: {', '.join(others)}. Nothing was sent. "
                              "Next: remove them from the article")
    missing = [str(path) for _, path in found if not path.is_file()]
    if missing:
        raise ExperimentError(f"The article shows pictures that are not there: {', '.join(missing)}. "
                              "Next: correct their paths, which start at the article's folder")
    return found


def _upload(pictures: list) -> list:
    """Uploads each file once and points the article at it. The class lets WordPress offer smaller sizes to phones."""
    media = {}
    for image, path in pictures:
        if path not in media:
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            try:
                media[path] = wordpress("media", method="POST", form={"alt_text": image.content},
                                        files={"file": (path.name, path.read_bytes(), kind)}, timeout=120)
            except ExperimentError as error:
                raise ExperimentError(f"The picture {path.name} was not taken, so the text was not sent. {error}",
                                      error.status) from None
        image.attrs.update(src=media[path]["source_url"], **{"class": f"wp-image-{media[path]['id']}"})
    return [one["source_url"] for one in media.values()]


def _load(file: str, title: Optional[str]) -> tuple:
    """(title or None, pictures, a function that gives the HTML), checked before anything is sent."""
    path = Path(file).expanduser()
    if not path.is_file():
        raise ExperimentError(f"{file}: no such file. Next: check the path")
    if path.suffix.lower() in (".html", ".htm"):
        text = text_file(file)
        return title, [], lambda: text
    if path.suffix.lower() not in (".md", ".markdown"):
        raise ExperimentError(f"{file} is not a Markdown (.md) or HTML (.html) file. Next: co wordpress draft article.md")
    heading, markdown, tokens = _article(file)
    return title or heading, _pictures(tokens, path.parent), lambda: markdown.renderer.render(tokens, markdown.options, {})


@wordpress_app.command("pages", epilog="Example: co wordpress pages --search pricing")
def pages(
    search: Optional[str] = typer.Option(None, help="Words to find in the title or the text"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many posts, and how many pages"),
):
    """List the site's posts and pages, drafts included, last changed first. Read-only."""
    # Asked first, because the lists answer a wrong password and a small role alike: "Invalid parameter(s): status".
    if not wordpress("users/me")["capabilities"].get("edit_others_pages"):
        raise ExperimentError("Listing drafts and pages needs a user with the Editor role. Next: change the role on the "
                              "site's Users page")
    found = []
    for kind in ("posts", "pages"):
        found += wordpress(kind, {"search": search, "per_page": limit, "status": LISTED, "orderby": "modified"})
    emit([_about(post) for post in sorted(found, key=lambda post: post["modified_gmt"], reverse=True)])


@wordpress_app.command("read", epilog="Example: co wordpress read 42")
def read(item: int = Item):
    """Read one post or page: its HTML as WordPress stores it, and the version that update asks for. Read-only."""
    post = _find(item)[1]
    emit({**_about(post), "content": post["content"]["raw"]})


@wordpress_app.command("draft", epilog='Example: co wordpress draft ./article.md --title "What we learned"')
def draft(
    file: str = typer.Argument(..., help="Markdown file, or .html"),
    title: Optional[str] = Title,
    page: bool = typer.Option(False, "--page", help="Make a page instead of a post"),
):
    """Creates a draft from a Markdown file and uploads its pictures. Visitors do not see the draft, but anyone with a picture's address can open the picture."""
    title, pictures, html = _load(file, title)
    if not title:
        raise ExperimentError(f'{file} has no # heading to use as the title. Next: co wordpress draft {file} --title "..."')
    uploaded = _upload(pictures)
    post = wordpress("pages" if page else "posts", method="POST",
                     body={"title": title, "content": html(), "status": "draft"})
    emit({**_about(post), "preview": f"{post['link']}&preview=true", "pictures": uploaded,
          "next": f"Open preview in a browser signed in to the site, then co wordpress publish {post['id']}"})


@wordpress_app.command("update", epilog="Example: co wordpress update 42 ./article.md --version 2026-12-26T09:30:00 --yes")
def update(
    item: int = Item,
    file: str = typer.Argument(..., help="Markdown file, or .html, that replaces the whole text"),
    version: str = typer.Option(..., help="version from read or draft; refused when somebody changed the text since"),
    title: Optional[str] = Title,
    yes: bool = typer.Option(False, help="Replace the text; otherwise preview"),
):
    """Changes the whole text of a post or page with --yes. Saves the old text to a file here first and prints the command that puts it back."""
    title, pictures, html = _load(file, title)
    address, post = _find(item)
    if post["modified_gmt"] != version:
        raise ExperimentError(f"{item} was changed on the site since you read it (version {post['modified_gmt']}). "
                              f"Next: co wordpress read {item}")
    seen = "Visitors see this at once." if post["status"] == "publish" else "This is not published, so no visitor sees it."
    if not mutation(yes, "Replace the text on WordPress", {"title": title or post["title"]["raw"], "content": html()},
                    target=_about(post), note=f"{seen} The old text is saved to a file in this folder first."):
        return
    backup = Path(f"wordpress-{item}-{version.replace(':', '')}.html")
    backup.write_bytes(post["content"]["raw"].encode())
    uploaded = _upload(pictures)
    body = {"content": html(), **({"title": title} if title else {})}
    after = wordpress(address, method="POST", body=body)
    back = shlex.join(["co", "wordpress", "update", str(item), str(backup), "--version", after["modified_gmt"],
                       "--title", post["title"]["raw"], "--yes"])
    emit({**_about(after), "pictures": uploaded, "old_text": str(backup), "put_back": back})


def _set_status(item: int, status: str, yes: bool, note: str) -> None:
    address, post = _find(item)
    if post["status"] == status:
        raise ExperimentError(f"Nothing to change: the status of {item} is {status} already. Next: co wordpress read {item}")
    about = {**_about(post), "address_when_published": post["permalink_template"]
             .replace("%postname%", post["generated_slug"]).replace("%pagename%", post["generated_slug"])}
    if mutation(yes, f"Change {post['status']} to {status} on WordPress", {"status": status}, target=about, note=note):
        emit(_about(wordpress(address, method="POST", body={"status": status})))


@wordpress_app.command("publish", epilog="Example: co wordpress publish 42 --yes")
def publish(item: int = Item, yes: bool = typer.Option(False, help="Publish it; otherwise preview")):
    """Publishes a draft with --yes, so that everyone can read it; otherwise shows its title and the address it will have."""
    _set_status(item, "publish", yes, "Everyone can read it at once, and a site with a newsletter or feed may send it "
                f"out, which cannot be taken back. co wordpress unpublish {item} takes it off the site again.")


@wordpress_app.command("unpublish", epilog="Example: co wordpress unpublish 42 --yes")
def unpublish(item: int = Item, yes: bool = typer.Option(False, help="Take it off the site; otherwise preview")):
    """Changes a published post or page back to a draft with --yes. Its address then answers Not found; the text stays."""
    _set_status(item, "draft", yes, f"Links to it stop working until co wordpress publish {item}.")
