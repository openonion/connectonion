"""One EPUB from saved articles, for `co kindle` (#4367).

A saved page is seldom valid HTML and an EPUB must be valid XHTML, so nothing is repaired in place: the text
is written out again with the few tags a book needs, and whatever has no place in a book is not copied.
"""

import base64
import binascii
import hashlib
import re
import uuid
import zipfile
from datetime import datetime, timezone
from html import escape
from os.path import isfile
from pathlib import Path
from urllib.parse import quote, unquote, unquote_to_bytes, urljoin, urlsplit

import yaml
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .api import ExperimentError

DROPPED = ["script", "style", "noscript", "template", "nav", "button", "input", "select", "textarea", "iframe", "object",
           "embed", "video", "audio", "canvas", "svg", "title", "[hidden]"]
KEPT = {"a", "abbr", "b", "cite", "code", "del", "em", "i", "ins", "kbd", "mark", "q", "s", "small", "strong", "sub",
        "sup", "u"}
HEADINGS = {"h1": "h2", "h2": "h2", "h3": "h3", "h4": "h4", "h5": "h5", "h6": "h6"}
BLOCKS = [*HEADINGS, "p", "div", "ul", "ol", "li", "dl", "dt", "dd", "table", "caption", "thead", "tbody", "tfoot", "tr",
          "td", "th", "blockquote", "pre", "figure", "figcaption", "hr", "section", "article", "main", "header", "footer",
          "aside", "address", "center", "form", "fieldset", "details", "summary"]
PICTURES = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG": ("png", "image/png"), b"GIF8": ("gif", "image/gif")}
CSS = """body { margin: 0 5%; line-height: 1.5; }
img { max-width: 100%; }
pre { white-space: pre-wrap; font-size: 0.85em; }
table { border-collapse: collapse; }
td, th { border: 1px solid #999; padding: 0.3em; text-align: left; }
blockquote { margin: 1em 0 1em 1.5em; }
.from { font-size: 0.85em; }
"""
PAGE = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}">
<head><title>{title}</title><link rel="stylesheet" type="text/css" href="book.css"/></head>
<body>
{body}
</body>
</html>
"""


def _clean(text: str) -> str:
    """Escaped for XML, without the control characters that XML refuses."""
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text))


def _close_open_tags(soup) -> None:
    """HTML lets <p>, <li> and table cells go unclosed; the parser then puts each one inside the one before it."""
    for names, around in ((["li"], ["ul", "ol"]), (["tr"], ["table"]), (["td", "th"], ["tr"]),
                          (["p"], [name for name in BLOCKS if name != "p"])):
        for tag in soup.find_all(names):
            outer = tag.find_parent(names + around)
            if outer is not None and outer.name in names:
                for one in reversed([tag, *tag.next_siblings]):
                    outer.insert_after(one)


class Writer:
    """Writes one article's tags as XHTML. pictures collects the files for the book, left_out the pictures that
    stayed behind, by reason."""

    def __init__(self, folder: Path, link: str, pictures: dict):
        self.folder, self.link, self.pictures, self.left_out = folder, link, pictures, {}

    def blocks(self, nodes) -> str:
        """Paragraphs and other blocks. Text and inline tags between two blocks become a paragraph."""
        written, line = [], []

        def end_line():
            text = self.inline(line).strip()
            if re.sub(r"<br/>|\s", "", text):
                written.append(f"<p>{text}</p>")
            line.clear()

        for node in nodes:
            if isinstance(node, Tag) and (node.name in BLOCKS or node.find(BLOCKS)):
                end_line()
                written.append(self.block(node))
            else:
                line.append(node)
        end_line()
        return "\n".join(part for part in written if part)

    def block(self, tag) -> str:
        if tag.name in HEADINGS:
            text = self.inline(tag.children).strip()
            return f"<{HEADINGS[tag.name]}>{text}</{HEADINGS[tag.name]}>" if text else ""
        if tag.name in ("ul", "ol"):
            return self.list(tag)
        if tag.name == "table":
            return self.table(tag)
        if tag.name == "hr":
            return "<hr/>"
        if tag.name == "pre":
            for br in tag.find_all("br"):
                br.replace_with("\n")
            return f"<pre>{_clean(tag.get_text())}</pre>"
        inside = self.blocks(tag.children)
        return f"<blockquote>{inside}</blockquote>" if tag.name == "blockquote" and inside else inside

    def tight(self, nodes) -> str:
        """The same without <p> when it is one paragraph, as in most list items and table cells."""
        text = self.blocks(nodes)
        return text[3:-4] if text.startswith("<p>") and text.endswith("</p>") and text.count("<p>") == 1 else text

    def list(self, tag) -> str:
        items = [self.tight(child.children if isinstance(child, Tag) and child.name == "li" else [child])
                 for child in list(tag.children)]
        items = "".join(f"<li>{item}</li>" for item in items if item)
        start = tag.get("start", "") if tag.name == "ol" else ""
        start = f' start="{int(start)}"' if re.fullmatch(r"\d{1,6}", start) else ""
        return f"<{tag.name}{start}>{items}</{tag.name}>" if items else ""

    def table(self, tag) -> str:
        """Old pages and mail use tables to place text; those with one cell a row or a table inside are read as text."""
        rows = [row.find_all(["td", "th"], recursive=False) for row in tag.find_all("tr")]
        if tag.find("table") or max(map(len, rows), default=0) < 2:
            return self.blocks(tag.children)
        caption = tag.find("caption")
        written = f"<caption>{self.inline(caption.children)}</caption>" if caption else ""
        for row in rows:
            cells = ""
            for cell in row:
                spans = "".join(f' {name}="{int(cell[name])}"' for name in ("colspan", "rowspan")
                                if re.fullmatch(r"[1-9]\d?", cell.get(name, "")))
                cells += f"<{cell.name}{spans}>{self.tight(cell.children)}</{cell.name}>"
            written += f"<tr>{cells}</tr>\n" if cells else ""
        return f"<table>{written}</table>"

    def inline(self, nodes, in_link: bool = False) -> str:
        written = ""
        for node in nodes:
            if type(node) is NavigableString:
                written += re.sub(r"[ \t\r\n\f]+", " ", _clean(node))
            elif not isinstance(node, Tag):
                continue  # a comment, a doctype
            elif node.name == "br":
                written += "<br/>"
            elif node.name == "img":
                written += self.picture(node, in_link)
            elif node.name == "a":
                href = None if in_link else self.address(node.get("href"))
                text = self.inline(node.children, in_link or bool(href))
                written += f'<a href="{escape(href)}">{text}</a>' if href and text.strip() else text
            else:
                text = self.inline(node.children, in_link)
                written += f"<{node.name}>{text}</{node.name}>" if node.name in KEPT and text.strip() else text
        return written

    def address(self, href) -> str:
        """An http or mailto address as a book may hold it, else nothing. A relative one is taken from the article's."""
        try:
            whole = urljoin(self.link or "", (href or "").strip())
            parts = urlsplit(whole)
        except ValueError:  # what the page calls a link is no address, such as http://[
            return ""
        if (href or "").startswith("#") or not (parts.scheme == "mailto" or parts.scheme in ("http", "https") and parts.netloc):
            return ""
        return quote(re.sub(r"%(?![0-9A-Fa-f]{2})", "%25", whole), safe="%/:?#@!$&'()*+,;=~")

    def picture(self, img, in_link: bool) -> str:
        if {img.get("width"), img.get("height")} & {"0", "1"}:
            return ""  # a tracking pixel
        source, alt = img.get("src") or "", " ".join((img.get("alt") or "").split())
        if (not source or source.startswith("data:")) and img.get("data-src"):
            source = img["data-src"]  # the page never got round to loading it
        remote = "" if source.startswith("data:") else self.address(source)
        data = b"" if re.match(r"(https?:)?//", source) else self.picture_bytes(source)
        kind = next((kind for start, kind in PICTURES.items() if data.startswith(start)), None)
        if kind and len(data) < 100:
            return ""  # one pixel, waiting for a script to replace it
        if kind:
            name = f"{hashlib.sha256(data).hexdigest()[:16]}.{kind[0]}"
            self.pictures[name] = (kind[1], data)
            return f'<img src="{name}" alt="{_clean(alt)}"/>'
        why = "convert to JPEG or PNG first" if data else "on the web, not fetched" if remote else "no such file"
        name = source.split(",")[0] if source.startswith("data:") else source if data else remote or source
        if name not in self.left_out.setdefault(why, []):
            self.left_out[why].append(name)
        text = f"[picture: {_clean(alt)}]" if alt else "[picture]"
        return f'<a href="{escape(remote)}">{text}</a>' if remote and not in_link else text

    def picture_bytes(self, source: str) -> bytes:
        """A picture inside the page itself, or a file named relative to the article."""
        if source.startswith("data:"):
            header, _, data = source.partition(",")
            data = unquote_to_bytes(data)
            try:
                return base64.b64decode(data + b"===") if header.endswith(";base64") else data
            except binascii.Error:  # cut off when the page was saved; it is then listed as left out
                return b""
        name = Path(unquote(re.split(r"[?#]", source)[0]))
        path = self.folder / name
        return path.read_bytes() if not name.is_absolute() and isfile(path) else b""


def _language(declared, text: str) -> str:
    """What the page says, else a guess from its script: a Kindle picks fonts and the dictionary by this."""
    declared = str(declared or "").strip().replace("_", "-")
    if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", declared):
        return declared
    han, kana, hangul = (len(re.findall(f"[{span}]", text)) for span in ("\u4e00-\u9fff", "\u3040-\u30ff", "\uac00-\ud7af"))
    if max(han, kana, hangul) * 5 < len(text):
        return "en"
    return "ko" if hangul > han else "ja" if kana * 10 > han else "zh"


def _markdown(path: Path) -> tuple:
    from markdown_it import MarkdownIt  # comes with rich

    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ExperimentError(f"{path} is not UTF-8 text. Next: save it again as UTF-8") from None
    front = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.DOTALL)
    try:
        about = yaml.safe_load(front[1]) if front else None
    except yaml.YAMLError as error:
        raise ExperimentError(f"{path}: the lines between --- at the top are not valid YAML: {error}\n"
                              "Next: put quotes around the value on that line") from None
    html = MarkdownIt("commonmark").enable(["table", "strikethrough"]).render(text[front.end():] if front else text)
    return BeautifulSoup(html, "html.parser"), about if isinstance(about, dict) else {}


def _web_page(path: Path) -> tuple:
    soup = BeautifulSoup(path.read_bytes(), "html.parser")

    def meta(*names):
        found = (soup.find("meta", {key: name}) for name in names for key in ("name", "property"))
        return next((tag["content"].strip() for tag in found if tag and tag.get("content", "").strip()), None)

    canonical = (soup.find("link", rel="canonical") or {}).get("href")
    # Chrome writes the address into a saved page as a comment, and so does the SingleFile extension.
    saved = next(filter(None, (re.search(r"(?:saved from url=\(\d+\)|\burl: )(https?:\S+)", text)
                               for text in soup.find_all(string=lambda text: isinstance(text, Comment)))), None)
    links = (canonical, meta("og:url"), saved and saved[1])
    title = soup.find("title")
    author = meta("author", "article:author")  # some pages name a profile address here
    return soup, {
        "page_title": meta("og:title") or (title.get_text() if title else None),
        "author": None if re.match("https?:", author or "") else author,
        "site": meta("og:site_name"),
        "link": next((link for link in links if re.match("https?://", link or "")), None),
        "published": (meta("article:published_time") or "")[:10],
        "lang": (soup.find("html") or {}).get("lang"),
    }


def _about(about: dict) -> dict:
    """The same names for what Markdown front matter, a clipper or a web page calls differently."""
    names = about.get("author") or about.get("authors") or []
    names = [re.sub(r"\[\[|\]\]", "", str(name)).strip() for name in (names if isinstance(names, list) else [names])]
    source = str(about.get("site") or about.get("source") or "")
    link = str(about.get("link") or about.get("url") or (source if re.match("https?:", source) else ""))
    if not re.match("https?://", link):
        link = ""
    if not source or re.match("https?:", source):
        source = re.sub(r"^https?://(www\.)?([^/?#]*).*", r"\2", link)
    return {"author": ", ".join(name for name in names if name), "source": source, "link": link,
            "published": str(about.get("published") or about.get("date") or "")}


def read_article(path: Path, pictures: dict) -> dict:
    """One article as XHTML, with its title, author, source and link where the file has them."""
    markdown = path.suffix.lower() in (".md", ".markdown")
    if not markdown and path.suffix.lower() not in (".html", ".htm", ".xhtml"):
        raise ExperimentError(f"{path} is not Markdown or HTML. Next: save the article as .md or .html")
    if not path.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    soup, about = _markdown(path) if markdown else _web_page(path)
    for tag in soup.select(", ".join(DROPPED)):
        tag.decompose()
    _close_open_tags(soup)
    root = max(soup.find_all("article"), key=lambda tag: len(tag.get_text()), default=None) or soup.find("main") \
        or soup.find("body") or soup
    headings = root.find_all("h1")
    heading = headings[0] if headings and (markdown or len(headings) == 1) else None
    shown = " ".join(heading.get_text().split()) if heading else ""
    title = " ".join(str(about.get("title") or shown or about.get("page_title") or path.stem).split())
    if shown == title:
        heading.decompose()  # the book prints the title itself
    known = _about(about)
    writer = Writer(path.parent, known["link"], pictures)
    text = root.get_text()
    body = writer.blocks(root.children)
    if not body:
        raise ExperimentError(f"{path} has no text to read. A page that builds itself with a script is empty when saved "
                              "as source. Next: save it from the browser after it has loaded, or save the text as .md")
    return {"title": title, **known, "lang": _language(about.get("lang") or about.get("language"), text),
            "characters": len("".join(text.split())), "left_out": writer.left_out, "body": body}


def _article_page(article: dict) -> str:
    byline = " · ".join(_clean(article[name]) for name in ("author", "source", "published") if article[name])
    address = escape(Writer(Path(), "", {}).address(article["link"]))
    link = f'<p class="from"><a href="{address}">{address}</a></p>' if address else ""
    byline = f'<p class="from">{byline}</p>' if byline else ""
    title = _clean(article["title"])
    return PAGE.format(lang=article["lang"], title=title, body=f"<h1>{title}</h1>\n{byline}\n{link}\n{article['body']}")


def _package(title: str, lang: str, book_id: str, articles: list, pictures: dict) -> str:
    """content.opf: what the book is, every file in it, and the order to read them."""
    authors = dict.fromkeys(article["author"] for article in articles if article["author"])
    about = "".join(f"<dc:creator>{_clean(name)}</dc:creator>" for name in authors)
    files = "".join(f'<item id="a{n}" href="a{n}.xhtml" media-type="application/xhtml+xml"/>\n'
                    for n in range(1, len(articles) + 1))
    files += "".join(f'<item id="p{name[:16]}" href="{name}" media-type="{kind}"/>\n'
                     for name, (kind, _) in pictures.items())
    order = "".join(f'<itemref idref="a{n}"/>' for n in range(1, len(articles) + 1))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book" xml:lang="{lang}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="book">{book_id}</dc:identifier><dc:title>{_clean(title)}</dc:title><dc:language>{lang}</dc:language>{about}
<meta property="dcterms:modified">{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</meta>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="css" href="book.css" media-type="text/css"/>
{files}</manifest>
<spine toc="ncx"><itemref idref="nav"/>{order}</spine>
<guide><reference type="toc" title="{_clean(title)}" href="nav.xhtml"/></guide>
</package>
"""


def write_book(out: Path, title: str, lang: str, articles: list, pictures: dict) -> None:
    """The EPUB 3 file, with the older contents list (toc.ncx) beside the new one for old readers."""
    book_id = f"urn:uuid:{uuid.uuid4()}"
    names = [(f"a{n}.xhtml", _clean(article["title"])) for n, article in enumerate(articles, 1)]
    entries = "".join(f'<li><a href="{name}">{text}</a></li>\n' for name, text in names)
    contents = f'<nav epub:type="toc" id="toc"><h1>{_clean(title)}</h1>\n<ol>\n{entries}</ol></nav>'
    points = "".join(f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{text}</text></navLabel>'
                     f'<content src="{name}"/></navPoint>\n' for n, (name, text) in enumerate(names, 1))
    files = {
        "META-INF/container.xml": '<?xml version="1.0"?>\n<container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>',
        "book/content.opf": _package(title, lang, book_id, articles, pictures),
        "book/nav.xhtml": PAGE.format(lang=lang, title=_clean(title), body=contents),
        "book/toc.ncx": '<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" '
        f'version="2005-1"><head><meta name="dtb:uid" content="{book_id}"/></head>'
        f"<docTitle><text>{_clean(title)}</text></docTitle><navMap>{points}</navMap></ncx>",
        "book/book.css": CSS,
    }
    files.update({f"book/a{n}.xhtml": _article_page(article) for n, article in enumerate(articles, 1)})
    files.update({f"book/{name}": data for name, (_, data) in pictures.items()})
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)  # must be first and not compressed
        for name, data in files.items():
            book.writestr(name, data)
