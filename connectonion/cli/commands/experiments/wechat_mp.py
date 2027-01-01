"""WeChat Official Account (#4271): save an article as a draft through WeChat's own API. A person publishes it."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation

wechat_mp_app = group(
    "wechat-mp",
    "WeChat Official Account (微信公众号): save an article with its pictures as a draft. A person publishes it.",
    "sign in at developers.weixin.qq.com, open your Official Account (公众号), copy its AppID and AppSecret, and save them "
    "with co env set WECHAT_MP_APP_ID <id> and co env set WECHAT_MP_APP_SECRET <secret> --secret. WeChat only answers "
    "internet addresses on the account's IP allowlist (IP 白名单); co wechat-mp check prints the address to add",
    "draft post.md --cover cover.png",
)

API = "https://api.weixin.qq.com/cgi-bin"
EDITOR = "https://mp.weixin.qq.com"
MB = 1024 * 1024
STARTS = {b"\xff\xd8\xff": "jpg", b"\x89PNG\r\n\x1a\n": "png", b"GIF8": "gif", b"BM": "bmp"}
REMOVED = ["script", "style", "iframe", "video", "audio", "form", "object", "embed"]
FIXES = {
    40001: "The AppID or AppSecret is wrong.",
    40013: "The AppID is wrong.",
    40125: "The AppSecret is wrong, or it was reset since you saved it.",
    40164: "Add this address to the account's IP allowlist (IP 白名单) at developers.weixin.qq.com.",
    40243: "The AppSecret is frozen. Unfreeze it at developers.weixin.qq.com and wait 10 minutes.",
    45009: "The account used up its calls for today.",
    48001: "WeChat does not let this account use the draft API. Paste the article at mp.weixin.qq.com by hand, or ask "
           "WeChat whether verifying the account opens it.",
    61004: "Add this computer's address to the account's IP allowlist (IP 白名单) at developers.weixin.qq.com.",
    89503: "The account's administrator was asked in WeChat to allow this address, and has to confirm.",
    89506: "The administrator refused this address. Ask them, then try again after 24 hours.",
    89507: "The administrator refused this address. Ask them, then try again after an hour.",
}


def _wechat(path: str, want: str, body: dict = None, files: dict = None, **params) -> dict:
    """An answer that holds the field want. WeChat says HTTP 200 to failures too and puts the reason in errcode.

    The body goes out as plain UTF-8: WeChat's reference forbids \\u escapes in titles, and httpx before 0.28 writes them.
    """
    content = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    response = httpx.post(f"{API}/{path}", params=params, content=content, files=files, timeout=60)
    try:
        answer = response.json()
    except ValueError:
        answer = None
    code = answer.get("errcode") if isinstance(answer, dict) else None
    if code:
        said = f"WeChat refused: {str(answer.get('errmsg'))[:300]} (code {code})."
        raise ExperimentError(f"{said} {FIXES.get(code, '')}\nNext: co wechat-mp check", status=code)
    if not isinstance(answer, dict) or not answer.get(want) and answer.get(want) != 0:
        raise ExperimentError(f"WeChat gave no usable answer (HTTP {response.status_code}). Next: co wechat-mp check")
    return answer


def _token() -> str:
    """WeChat hands out the same token until it expires, so asking each time costs nothing and signs nobody out."""
    return _wechat("stable_token", "access_token", {"grant_type": "client_credential", "appid": key("WECHAT_MP_APP_ID"),
                                                    "secret": key("WECHAT_MP_APP_SECRET")})["access_token"]


def _picture(path: Path, kinds: tuple, limit: int) -> tuple:
    """(name, bytes) for an upload. The name says what the bytes are, whatever the file is called."""
    if not path.is_file():
        raise ExperimentError(f"There is no picture {path}. Next: check the path; a picture in the article is looked up from the article's folder")
    data = path.read_bytes()
    kind = next((kind for start, kind in STARTS.items() if data.startswith(start)), "unknown")
    if kind not in kinds:
        raise ExperimentError(f"{path.name} is {kind}, and WeChat takes {', '.join(kinds)} here. Next: convert it")
    if len(data) >= limit:
        raise ExperimentError(f"{path.name} has {len(data) / MB:.1f} MB; WeChat's limit here is {limit // MB} MB. "
                              "Next: save it smaller")
    return f"picture.{kind}", data


def _read(article: str):
    """The article as an HTML tree."""
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt  # comes with rich

    path = Path(article).expanduser()
    if not path.is_file():
        raise ExperimentError(f"There is no file {article}. Next: co wechat-mp draft --help")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ExperimentError(f"{path.name} is not UTF-8 text. Next: save it as Markdown in UTF-8") from None
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)  # front matter is for a site generator
    return BeautifulSoup(MarkdownIt().enable(["table", "strikethrough"]).render(text), "html.parser")


def _title(soup, given: Optional[str]) -> str:
    """The title, taken out of the text when it stands there too: WeChat shows it above the article."""
    heading = soup.h1.get_text().strip() if soup.h1 else ""
    title = given or heading
    if not title:
        raise ExperimentError("The article has no # heading. Next: add --title <title>")
    if title == heading:
        soup.h1.decompose()
    return title


def _fit(soup) -> list:
    """Change what WeChat would drop without a word, and say what was changed."""
    changed = []
    for tag in soup.find_all(REMOVED):
        changed.append(f"removed <{tag.name}>")
        tag.decompose()
    for link in soup.find_all("a"):
        address = link.get("href", "")
        if urlparse(address).hostname == "mp.weixin.qq.com":
            continue
        if address.startswith(("http://", "https://")):
            if link.get_text().strip() != address:
                link.append(f" ({address})")
            changed.append(f"link written out as text: {address}")
        elif address:
            changed.append(f"link removed, its text stays: {address}")
        link.unwrap()
    return changed


def _pictures(soup, folder: Path) -> dict:
    """The article's own picture files, each once: {src: (name, bytes)}."""
    found = {}
    for picture in soup.find_all("img"):
        source = picture.get("src", "")
        if (urlparse(source).hostname or "").endswith(".qpic.cn"):
            continue  # WeChat already has it
        if "://" in source or source.startswith(("//", "data:")):
            raise ExperimentError(f"WeChat drops pictures from other sites: {source[:200]}. "
                                  "Next: save it next to the article and use its file name")
        found[source] = found.get(source) or _picture(folder / unquote(source), ("jpg", "png"), MB)
    return found


def _limit(name: str, text: Optional[str], most: int) -> None:
    if len(text or "") > most:
        raise ExperimentError(f"The {name} has {len(text)} characters; WeChat takes {most}. Next: shorten it")


def _check_words(about: dict) -> None:
    for name, field, most in (("title", "title", 32), ("author", "author", 16), ("summary", "digest", 120)):
        _limit(name, about.get(field), most)
    original = about.get("content_source_url", "https://")
    if not original.startswith(("http://", "https://")):
        raise ExperimentError(f"--original {original} is no web address. Next: start it with https://")


def _save(about: dict, soup, pictures: dict, front: tuple) -> str:
    """Upload the pictures, put WeChat's addresses into the text, save the draft and return its ID."""
    token = _token()
    _drafts(token, 0, 1)  # an account that may not use drafts is refused here, before anything is uploaded
    for source, upload in pictures.items():
        address = _wechat("media/uploadimg", "url", files={"media": upload}, access_token=token)["url"]
        for picture in soup.find_all("img", src=source):
            picture["src"] = address
    thumb = _wechat("material/add_material", "media_id", files={"media": front}, access_token=token, type="image")
    article = {**about, "thumb_media_id": thumb["media_id"], "content": str(soup)}
    try:
        return _wechat("draft/add", "media_id", {"articles": [article]}, access_token=token)["media_id"]
    except httpx.HTTPError:
        raise ExperimentError("WeChat's answer never came, so the draft may exist already. Next: co wechat-mp drafts") from None


def _drafts(token: str, offset: int, count: int) -> dict:
    return _wechat("draft/batchget", "total_count", {"offset": offset, "count": count, "no_content": 1},
                   access_token=token)


@wechat_mp_app.command("check", epilog="Example: co wechat-mp check")
def check():
    """Try the saved AppID and AppSecret and ask whether this account's drafts can be read. Names the address to allow when WeChat refuses this computer. Read-only."""
    total = _drafts(_token(), 0, 1)["total_count"]
    emit({"account": key("WECHAT_MP_APP_ID"), "key_works": True, "drafts": total,
          "note": "WeChat has no question that tells whether the account is verified, so this does not know it."})


@wechat_mp_app.command("drafts", epilog="Example: co wechat-mp drafts -n 5")
def drafts(limit: int = typer.Option(10, "--limit", "-n", min=1, max=20, help="How many drafts"),
           offset: int = typer.Option(0, min=0, help="How many to skip")):
    """List the account's drafts with title, summary, time and WeChat's temporary link to read each one. Read-only."""
    found = _drafts(_token(), offset, limit)
    emit({"total": found["total_count"], "drafts": [
        {"id": one.get("media_id"), "updated": datetime.fromtimestamp(one.get("update_time") or 0, timezone.utc).isoformat(),
         "articles": [{name: part.get(name) for name in ("title", "author", "digest", "url")}
                      for part in (one.get("content") or {}).get("news_item") or []]}
        for one in found.get("item") or []]})


@wechat_mp_app.command("draft", epilog="Example: co wechat-mp draft post.md --cover cover.png --author 小葱 --yes")
def draft(
    article: str = typer.Argument(..., help="The article, a Markdown file. Its pictures are files next to it"),
    cover: str = typer.Option(..., help="Cover picture: jpg, png, gif or bmp under 10 MB"),
    title: Optional[str] = typer.Option(None, help="Up to 32 characters; without it, the article's first # heading"),
    author: Optional[str] = typer.Option(None, help="Up to 16 characters"),
    summary: Optional[str] = typer.Option(None, help="Up to 120 characters; without it, WeChat takes the first 54 of the text"),
    original: Optional[str] = typer.Option(None, help="Address behind Read more (阅读原文), the one outside link WeChat keeps"),
    yes: bool = typer.Option(False, help="Upload the pictures and save the draft; otherwise preview"),
):
    """Save a Markdown article as a new draft. Uploads its pictures and creates the draft only with --yes. co never publishes: a person reads the draft in WeChat and does that."""
    soup = _read(article)
    about = {"title": _title(soup, title), "author": author, "digest": summary, "content_source_url": original}
    about = {name: value for name, value in about.items() if value}
    _check_words(about)
    changed = _fit(soup)
    pictures = _pictures(soup, Path(article).expanduser().parent)
    front = _picture(Path(cover).expanduser(), ("jpg", "png", "gif", "bmp"), 10 * MB)
    if not soup.get_text().strip() and not pictures:
        raise ExperimentError(f"{article} has nothing under its title. Next: write the text, then run this again")
    _limit("article as HTML", str(soup), 19_999)
    body = {**about, "cover": cover, "pictures": [unquote(source) for source in pictures], "characters": len(str(soup)), "changed": changed}
    if not mutation(yes, "Save a WeChat Official Account draft", body, target={"account": key("WECHAT_MP_APP_ID")},
                    note="Readers see nothing until a person publishes the draft in WeChat. Every run makes a new draft, and "
                         "the cover stays in the account's picture library. Both can be deleted there."):
        return
    made = _save(about, soup, pictures, front)
    emit({"draft": made, "published": False, "title": about["title"], "pictures": len(pictures), "changed": changed,
          "next": f"A person opens {EDITOR}, looks at the draft (草稿箱) and publishes it. The API has no field for a label on "
                  "AI-made content, so they set it there."})
