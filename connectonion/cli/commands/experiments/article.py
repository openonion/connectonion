"""One article made ready for sites that have no official way to publish by program (#4269). A person pastes and publishes."""

import re
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

import typer

from .api import ExperimentError, emit, group

article_app = group(
    "article",
    "Article: get one Markdown article ready for Juejin (掘金), CSDN and Zhihu (知乎), one folder for each site. A person "
    "pastes it into the site's editor and publishes.",
    "no account; it only reads and writes files here. Send a site only what fits its readers: the same text on many sites "
    "is what these sites act against. Their limits and AI rules, with links, are in docs/cli/article.md",
    "check post.md --for juejin,csdn",
    writes="Writes files on this computer only.",
)

# summary and tags are (fewest, most). Where each number comes from is in docs/cli/article.md. No site publishes a limit
# for titles that we could find, nor Zhihu one for its topics, so none is claimed here.
SITES = {
    "juejin": {"name": "Juejin (掘金)", "editor": "https://juejin.cn/editor/drafts/new", "file": "article.md",
               "summary": (50, 100), "tags": (1, 2), "ai": "Juejin's editor has no AI label that we know of; the line at the end says it"},
    "csdn": {"name": "CSDN", "editor": "https://editor.csdn.net/md", "file": "article.md",
             "summary": (0, 256), "tags": (0, 5), "ai": "choose the AI option under 创作声明 in the publish window"},
    "zhihu": {"name": "Zhihu (知乎)", "editor": "https://zhuanlan.zhihu.com/write", "file": "article.html",
              "ai": "tick 包含 AI 辅助创作 under 创作声明 in the publish settings"},
}
STARTS = {b"\xff\xd8\xff": "jpg", b"\x89PNG\r\n\x1a\n": "png", b"GIF8": "gif", b"RIFF": "webp"}
CODE = r"(?P<code>^ *(?P<fence>```+|~~~+)[^\n]*\n.*?(?:^ *(?P=fence)[`~]*[ \t]*$|\Z)|`+[^`\n]*`+)|"
TARGET = r"\(\s*(?:<(?P<long>[^>]+)>|(?P<short>[^)\s]+))(?:\s+[\"'][^\"'\n]*[\"'])?\s*\)"
AI_LINE = "本文由人工智能辅助创作。"

Article = typer.Argument(..., help="The article, a Markdown file. title, summary, tags, cover and original may stand in its front matter")
Sites = typer.Option(..., "--for", help=f"Sites, with commas between: {', '.join(SITES)}")
Title = typer.Option(None, help="Without it: title in the front matter, then the first # heading")
Summary = typer.Option(None, help="Juejin wants 50 to 100 characters, CSDN takes up to 256, Zhihu has none")
Tags = typer.Option(None, help="With commas between. Juejin wants 1 or 2, CSDN takes up to 5; for Zhihu they are topics (话题)")


def _here(target: str) -> bool:
    """Whether a link or picture points to this computer or this page, so nobody else can open it."""
    return not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]+:|//", target)


def _load(article: str) -> tuple:
    """(front matter, the Markdown under it)."""
    import yaml

    path = Path(article).expanduser()
    if not path.is_file():
        raise ExperimentError(f"There is no file {article}. Next: check the path")
    try:
        text = path.read_text(encoding="utf-8-sig")
        found = re.match(r"---\n(.*?)\n---\n", text, flags=re.DOTALL)
        meta = yaml.safe_load(found[1]) if found else {}
    except UnicodeDecodeError:
        raise ExperimentError(f"{path.name} is not UTF-8 text. Next: save it as Markdown in UTF-8") from None
    except yaml.YAMLError as error:
        line = f" in line {error.problem_mark.line + 2}" if getattr(error, "problem_mark", None) else ""
        raise ExperimentError(f"The front matter of {path.name} is not valid YAML{line}: {str(error).splitlines()[0]}. Next: "
                              "put quotes around a value that holds a colon") from None
    if not isinstance(meta, dict):
        found, meta = None, {}  # text between two rules, no front matter
    return meta, text[found.end():] if found else text


def _picture(path: Path) -> Optional[str]:
    """The kind of picture, from its first bytes, or None."""
    if not path.is_file():
        return None
    with path.open("rb") as handle:
        start = handle.read(12)
    return next((kind for sign, kind in STARTS.items() if start.startswith(sign)), None)


def _portable(text: str, folder: Path) -> dict:
    """The article without anything that only works on this computer.

    A pasted text cannot carry a picture file, so each one becomes a numbered line that says where to put it.
    """
    pictures, changed, problems = {}, [], []

    def picture(match):
        source = match["long"] or match["short"] if not match["code"] else ""
        if match["code"] or not _here(source):
            return match[0]
        path = folder / unquote(source)
        kind = _picture(path)
        if not kind:
            problems.append(f"{source} is missing or is no jpg, png, gif or webp picture")
            return match[0]
        number = pictures.setdefault(path, (len(pictures) + 1, kind))[0]
        return f"【图 {number}：{match['text']}】" if match["text"] else f"【图 {number}】"

    def link(match):
        target = match["long"] or match["short"] if not match["code"] else ""
        if match["code"] or not _here(target):
            return match[0]
        changed.append(f"link removed, its text stays: {target}")
        return match["text"]

    flags = re.DOTALL | re.MULTILINE
    text = re.sub(CODE + r"!\[(?P<text>[^\]]*)\]" + TARGET, picture, text, flags=flags)
    text = re.sub(CODE + r"(?<!!)\[(?P<text>[^\[\]]+)\]" + TARGET, link, text, flags=flags)
    if not problems:
        problems = [f"{left} points to this computer. Write it as ![text](file) or [text](https://...)" for left in _left(text)]
    return {"text": text, "pictures": pictures, "changed": changed, "problems": list(dict.fromkeys(problems))}


def _html(text: str):
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt  # comes with rich

    soup = BeautifulSoup(MarkdownIt().enable(["table", "strikethrough"]).render(text), "html.parser")
    for tag in soup.find_all(["script", "style", "iframe"]):
        tag.decompose()
    return soup


def _left(text: str) -> list:
    """Pictures and links written as HTML or by reference, which the patterns above do not see."""
    found = [tag.get("src") or tag.get("href") for tag in _html(text).find_all(["img", "a"])]
    return [target for target in dict.fromkeys(found) if target and _here(target)]


def _plan(article: str, sites: str, given: dict) -> dict:
    """{site: its title, summary, tags, cover, text, pictures and every problem}. Front matter may hold a part for one site."""
    names = [name.strip().lower() for name in sites.split(",") if name.strip()]
    unknown = [name for name in names if name not in SITES]
    if unknown or not names:
        raise ExperimentError(f"No rules for {', '.join(unknown) or 'an empty list'}. Next: --for {','.join(SITES)}")
    meta, text = _load(article)
    folder = Path(article).expanduser().parent
    heading = re.match(r"\s*# (.+?)\s*#*\s*(?:\n|\Z)", text)
    plan = {}
    for name in names:
        own = meta.get(name) if isinstance(meta.get(name), dict) else {}
        fields = {**meta, **own, **{key: value for key, value in given.items() if value}}
        title = str(fields.get("title") or (heading[1] if heading else ""))
        body = text[heading.end():] if heading and heading[1] == title else text  # the site shows the title itself
        tags = fields.get("tags") or []
        tags = tags.split(",") if isinstance(tags, str) else tags if isinstance(tags, list) else [tags]
        site = {**_portable(body, folder), "title": title, "summary": str(fields.get("summary") or fields.get("description") or ""),
                "tags": [str(tag).strip() for tag in tags if str(tag).strip()], "original": fields.get("original"),
                "ai": fields.get("ai") is True, "cover": folder / str(fields["cover"]) if fields.get("cover") else None}
        site["problems"] += _problems(site, SITES[name])
        plan[name] = site
    return plan


def _problems(site: dict, rules: dict) -> list:
    found = []
    if not site["title"]:
        found.append("there is no title: add a # heading or --title")
    if not site["text"].strip():
        found.append("there is no text under the title")
    for field, unit in (("summary", "characters"), ("tags", "tags")):
        fewest, most = rules.get(field, (0, 10**9))
        if not fewest <= len(site[field]) <= most:
            wanted = f"{fewest} to {most}" if fewest else f"at most {most}"
            found.append(f"{field}: {rules['name']} takes {wanted} {unit}, and this has {len(site[field])}")
    if site["cover"] and not _picture(site["cover"]):
        found.append(f"cover {site['cover'].name} is missing or is no jpg, png, gif or webp picture")
    if site["original"] and not str(site["original"]).startswith(("http://", "https://")):
        found.append("original must be a web address that starts with https://")
    return found


def _report(plan: dict) -> dict:
    return {name: {"ready": not site["problems"], "problems": site["problems"], "title": site["title"],
                   "characters": {"title": len(site["title"]), "summary": len(site["summary"]), "text": len(site["text"])},
                   "tags": site["tags"], "pictures": len(site["pictures"]), "changed": site["changed"]}
            for name, site in plan.items()}


def _write(folder: Path, site: dict, rules: dict) -> list:
    """One site's folder, and what the person does with it."""
    folder.mkdir(parents=True)
    end = [f"原文链接：{site['original']}"] if site["original"] else []
    text = "\n\n".join([site["text"].strip(), *end, *([AI_LINE] if site["ai"] else [])]) + "\n"
    if rules["file"].endswith(".html"):
        text = f'<!doctype html>\n<meta charset="utf-8">\n<title>co article</title>\n{_html(text)}'
    files = {"title.txt": site["title"], rules["file"]: text}
    files.update({f"{field}.txt": value for field, value in (("summary", site["summary"]), ("tags", "\n".join(site["tags"])))
                  if value and (field in rules or field == "tags")})
    for name, content in files.items():
        (folder / name).write_text(content, encoding="utf-8", newline="\n")
    for path, (number, kind) in site["pictures"].items():
        (folder / f"picture-{number}.{kind}").write_bytes(path.read_bytes())
    if site["cover"]:
        (folder / f"cover.{_picture(site['cover'])}").write_bytes(site["cover"].read_bytes())
    copy = "Open article.html in a browser, select all, copy, and paste it" if rules["file"].endswith("html") else \
        "Paste the text of article.md"
    steps = [f"Open {rules['editor']} and sign in", f"{copy} into the editor, and title.txt as the title"]
    if site["pictures"]:
        steps.append(f"Replace each line 【图 1】 to 【图 {len(site['pictures'])}】 with the picture of that number")
    given = [name for name in ("summary.txt", "tags.txt") if name in files] + (["the cover"] if site["cover"] else [])
    if given:
        steps.append(f"Fill in {', '.join(given)} in the publish window")
    if site["ai"]:
        steps.append(f"AI label: {rules['ai']}")
    return [*steps, "Read the preview and publish"]


@article_app.command("check", epilog="Example: co article check post.md --for juejin")
def check(article: str = Article, sites: str = Sites, title: Optional[str] = Title, summary: Optional[str] = Summary,
          tags: Optional[str] = Tags):
    """Check an article against each site's known limits and name every problem. Exits with 1 when there is one. Read-only."""
    plan = _plan(article, sites, {"title": title, "summary": summary, "tags": tags})
    emit(_report(plan))
    if any(site["problems"] for site in plan.values()):
        raise typer.Exit(1)


@article_app.command("prepare", epilog="Example: co article prepare post.md --for juejin,csdn,zhihu --original https://example.com/post --ai")
def prepare(
    article: str = Article, sites: str = Sites, title: Optional[str] = Title, summary: Optional[str] = Summary,
    tags: Optional[str] = Tags,
    cover: Optional[str] = typer.Option(None, help="Cover picture"),
    original: Optional[str] = typer.Option(None, help="Address of the first publication, added as the last line"),
    ai: bool = typer.Option(False, "--ai", help="AI wrote or helped: adds a line that says so and names the site's own label. China's rules require this since September 2025"),
    out: Optional[str] = typer.Option(None, help="New folder to write; without it, the article's name plus -ready, next to the article"),
):
    """Writes one folder for each site with title, summary, tags, pictures and the text in the format its editor takes, and prints the steps for the person. Nothing leaves this computer."""
    given = {"title": title, "summary": summary, "tags": tags, "original": original, "ai": ai,
             "cover": str(Path(cover).expanduser().resolve()) if cover else None}
    plan = _plan(article, sites, given)
    wrong = [f"{name}: {problem}" for name, site in plan.items() for problem in site["problems"]]
    if wrong:
        raise ExperimentError("Nothing was written.\n" + "\n".join(wrong) + "\nNext: correct these, then run it again")
    path = Path(article).expanduser()
    target = Path(out).expanduser() if out else path.with_name(path.stem + "-ready")
    if target.exists():
        raise ExperimentError(f"{target} exists already, and it may hold your changes. Next: --out <a new folder>")
    report = {name: {"folder": str(target / name), "changed": site["changed"], "steps": _write(target / name, site, SITES[name])}
              for name, site in plan.items()}
    emit({**report, **({} if ai or any(site["ai"] for site in plan.values()) else
                       {"note": "If AI wrote or helped with this, prepare it again with --ai."})})
