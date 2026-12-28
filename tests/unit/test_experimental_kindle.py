"""`co kindle` (#4367), offline: saved articles to one EPUB, and the mail that carries it. No mail leaves.

Whole books are checked with EPUBCheck by hand; here each file must parse as XML and hold only what a book may hold.
"""

import base64
import json
import zipfile
from email import message_from_bytes
from email.header import decode_header, make_header
from xml.etree import ElementTree

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.useful_tools.gmail import Gmail
from connectonion.useful_tools.outlook import Outlook

runner = CliRunner()
JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 30
PNG = b"\x89PNG\r\n\x1a\n" + b"picture" * 30
XHTML = "{http://www.w3.org/1999/xhtml}"
CLIPPED = """---
title: "稍后阅读"
source: "https://example.com/posts/later?id=3"
author:
  - "[[测试作者]]"
published: 2026-12-20
---
第一段，**加粗**，[链接](https://example.com/中文?a=1&b=2)。

![示意](<pics/示意 图.jpg>)

| 工具 | 数量 |
|---|---|
| 稍后读 | 128 |

1. 一
   - 嵌套

```python
if a < b: print("&")
```
"""


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A folder to work in, and a function that saves an article there."""
    monkeypatch.chdir(tmp_path)

    def save(name, content):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return name

    return save


def make(*articles, options=("--title", "Week 52", "--out", "week.epub")):
    result = runner.invoke(app, ["kindle", "make", *articles, *options])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    result = runner.invoke(app, ["kindle", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    assert "Next: " in str(result.exception)
    return str(result.exception)


def page(name="a1.xhtml", book="week.epub"):
    with zipfile.ZipFile(book) as opened:
        return opened.read(f"book/{name}").decode("utf-8")


def body():
    """What the book holds of a web page with this body, title and byline left out."""
    make("p.html", options=("--title", "t", "--out", "week.epub", "--force"))
    text = page()
    ElementTree.fromstring(text)
    return text.split("</h1>")[1].split("</body>")[0].strip()


def test_a_book_opens_with_a_contents_page_and_keeps_the_order_given(desk):
    answer = make(desk("b.md", "# Second & last\n\ntext"), desk("a.html", "<title>First</title><p>text"))
    with zipfile.ZipFile("week.epub") as book:
        first = book.infolist()[0]
        assert (first.filename, first.compress_type, book.read(first)) == ("mimetype", zipfile.ZIP_STORED, b"application/epub+zip")
        for name in book.namelist():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ElementTree.fromstring(book.read(name))
    links = [(link.get("href"), link.text) for link in ElementTree.fromstring(page("nav.xhtml")).iter(f"{XHTML}a")]
    assert links == [("a1.xhtml", "Second & last"), ("a2.xhtml", "First")]
    assert page("toc.ncx").index("Second &amp; last") < page("toc.ncx").index("First")
    assert '<spine toc="ncx"><itemref idref="nav"/><itemref idref="a1"/><itemref idref="a2"/>' in page("content.opf")
    assert answer["next"] == 'co kindle send "week.epub"'


def test_a_clipped_article_keeps_its_author_source_link_picture_table_and_code(desk):
    desk("pics/示意 图.jpg", JPEG)
    answer = make(desk("clip.md", CLIPPED))
    article, text = answer["articles"][0], page()
    assert (article["title"], article["author"], article["source"]) == ("稍后阅读", "测试作者", "example.com")
    assert article["link"] == "https://example.com/posts/later?id=3" and article["left_out"] == {}
    assert "测试作者 · example.com · 2026-12-20" in text and 'href="https://example.com/posts/later?id=3"' in text
    assert answer["language"] == "zh" and answer["pictures"] == 1 and 'alt="示意"' in text
    assert "<td>稍后读</td><td>128</td>" in text and "<li>嵌套</li>" in text
    assert "if a &lt; b: print(&quot;&amp;&quot;)" in text


def test_a_web_page_gives_its_title_author_and_link_and_loses_its_furniture(desk):
    answer = make(desk("p.html", """<html lang="en_GB"><head><meta property="og:title" content="Long title | Site">
        <meta name="author" content="A. Writer"><meta property="og:site_name" content="The Site">
        <link rel="canonical" href="https://example.com/one"></head><body><nav>Menu</nav>
        <article><p>A related story</p></article>
        <article><h1>One title</h1><form>The text itself<input value="secret"><button>Buy</button></form>
        <script>track()</script><style>p{}</style></article></body></html>"""))
    article = answer["articles"][0]
    assert [article[name] for name in ("title", "author", "source", "link")] == [
        "One title", "A. Writer", "The Site", "https://example.com/one"]
    assert answer["language"] == "en-GB" and "The text itself" in page()
    for gone in ("Menu", "related", "secret", "Buy", "track", "p{}"):
        assert gone not in page()
    assert page().count("One title") == 2  # the page's <title> and one heading


@pytest.mark.parametrize("comment", ["saved from url=(0024)https://example.com/saved ",
                                     "\n Page saved with SingleFile \n url: https://example.com/saved \n saved date: Sat"])
def test_the_address_a_browser_writes_into_a_saved_page_becomes_the_link(desk, comment):
    answer = make(desk("p.html", f"<!-- {comment}--><title>x</title><p>text"))
    assert answer["articles"][0]["link"] == "https://example.com/saved"


def test_a_chinese_page_in_the_old_encoding_without_a_closed_head_is_read(desk):
    html = '<html><head><meta http-equiv="Content-Type" content="text/html; charset=gb2312"><title>老网页</title><p>国标码的正文'
    answer = make(desk("old.html", html.encode("gbk")))
    assert answer["articles"][0]["title"] == "老网页" and "国标码的正文" in page()


@pytest.mark.parametrize("html, written", [
    ("<p>a<p>b<p>c", "<p>a</p>\n<p>b</p>\n<p>c</p>"),
    ("<ul><li>a<li>b<ul><li>c</ul><li>d</ul>", "<ul><li>a</li><li><p>b</p>\n<ul><li>c</li></ul></li><li>d</li></ul>"),
    ("<table><tr><td>1<td>2<tr><td>3<td>4</table>",
     "<table><tr><td>1</td><td>2</td></tr>\n<tr><td>3</td><td>4</td></tr>\n</table>"),
    ("<table><tr><td>mail laid out in a table</table>", "<p>mail laid out in a table</p>"),
    ("<a href='https://x.example/'><div><h3>Card</h3>text</div></a>", "<h3>Card</h3>\n<p>text</p>"),
    ("one<br><div>two</div>\x0cthree", "<p>one<br/></p>\n<p>two</p>\n<p>three</p>"),
])
def test_what_browsers_forgive_is_written_out_as_a_book_allows(desk, html, written):
    desk("p.html", html)
    assert body() == written


@pytest.mark.parametrize("href, kept", [
    ("https://example.com/a b?x=%E4%zz", "https://example.com/a%20b?x=%E4%25zz"),
    ("/more", "https://example.com/more"), ("mailto:me@example.com", "mailto:me@example.com"),
    ("javascript:alert(1)", None), ("#note", None), ("http://[", None), ("file:///etc/hosts", None),
])
def test_a_link_is_made_valid_and_only_web_and_mail_links_stay(desk, href, kept):
    html = f'<link rel="canonical" href="https://example.com/one"><p><a href="{href}">word</a>'
    desk("p.html", html)
    assert body().endswith(f'<p><a href="{kept}">word</a></p>' if kept else "<p>word</p>")


def test_pictures_that_stay_out_are_named_with_the_reason_and_leave_their_text(desk):
    desk("page_files/a.webp", b"RIFF1234WEBPVP8 " + b"x" * 200)
    desk("page_files/b.png", PNG)
    inside = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    answer = make(desk("p.html", f"""<p>x<img src="https://example.com/a.jpg" alt="A cat"><img src="page_files/a.webp?v=2">
        <img src="page_files/b.png"><img src="{inside}"><img src="gone.png"><img src="gone.png">
        <img src="https://ads.example/p" width="1" height="1"><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
        <img src="data:image/png;base64,iVBOR">"""))
    assert answer["articles"][0]["left_out"] == {"on the web, not fetched": ["https://example.com/a.jpg"],
                                                 "convert to JPEG or PNG first": ["page_files/a.webp?v=2"],
                                                 "no such file": ["gone.png", "data:image/png;base64"]}
    assert answer["pictures"] == 2 and '<a href="https://example.com/a.jpg">[picture: A cat]</a>' in page()
    assert "ads.example" not in page()


def test_a_picture_by_absolute_path_is_not_taken_from_this_computer(desk, tmp_path):
    desk("private.png", PNG)
    for source in (str(tmp_path / "private.png"), (tmp_path / "private.png").as_uri()):
        answer = make(desk("p.html", f'<p>x<img src="{source}">'), options=("--title", "t", "--out", "week.epub", "--force"))
        assert answer["pictures"] == 0


@pytest.mark.parametrize("text, language", [("Plain English words", "en"), ("これは日本語の文章です", "ja"),
                                            ("한국어 문장입니다", "ko"), ("这是中文，夹着 some words", "zh")])
def test_the_language_is_guessed_from_the_script_unless_it_is_given(desk, text, language):
    assert make(desk("a.md", text))["language"] == language
    assert make("a.md", options=("--title", "t", "--out", "b.epub", "--language", "fr"))["language"] == "fr"
    assert 'lang="fr"' in page(book="b.epub")


def test_bad_input_is_refused_before_a_book_is_written(desk):
    good, options = desk("a.md", "text"), ("--title", "t", "--out", "week.epub")
    assert "no such file" in failure("make", "gone.md", *options)
    assert "not Markdown or HTML" in failure("make", desk("a.pdf", b"%PDF"), *options)
    assert "not UTF-8" in failure("make", desk("b.md", "中文".encode("gbk")), *options)
    assert "not valid YAML" in failure("make", desk("c.md", "---\ntitle: a: b\n---\ntext"), *options)
    assert "no text" in failure("make", desk("d.html", "<div id=app></div><script>run()</script>"), *options)
    assert "language" in failure("make", good, *options, "--language", "zh CN")
    assert ".epub" in failure("make", good, "--title", "t", "--out", "week.pdf")
    assert not zipfile.is_zipfile("week.epub")


def test_a_book_that_exists_is_replaced_only_with_force(desk):
    make(desk("a.md", "text"))
    assert "--force" in failure("make", "a.md", "--title", "t", "--out", "week.epub")


@pytest.fixture
def mail(desk, monkeypatch):
    """Both accounts connected, a book ready, and the messages that would have left."""
    for name, value in {"KINDLE_EMAIL": "reader_x1@kindle.com", "OPENONION_API_KEY": "test-key",
                        "GOOGLE_ACCESS_TOKEN": "fake", "GOOGLE_EMAIL": "me@gmail.example", "GOOGLE_SCOPES": "gmail.send",
                        "MICROSOFT_ACCESS_TOKEN": "fake", "MICROSOFT_EMAIL": "me@outlook.example",
                        "MICROSOFT_SCOPES": "Mail.Send"}.items():
        monkeypatch.setenv(name, value)
    sent = []
    monkeypatch.setattr(Gmail, "send_raw", lambda self, raw: sent.append(base64.urlsafe_b64decode(raw)) or "id-1")
    monkeypatch.setattr(Outlook, "_request", lambda self, method, path, **kwargs: sent.append((path, kwargs["json"])) or {})
    make(desk("a.md", "text"), options=("--title", "t", "--out", "周末.epub"))
    return sent


def test_send_shows_address_file_size_and_the_approved_list_and_mails_nothing(mail):
    preview = json.loads(runner.invoke(app, ["kindle", "send", "周末.epub"]).stdout)
    assert preview["target"] == {"to": "reader_x1@kindle.com", "from": "me@gmail.example"}
    assert preview["body"]["attachment"] == "周末.epub" and "size_mb" in preview["body"]
    assert "me@gmail.example is on the approved senders list" in preview["note"] and mail == []


def test_yes_mails_the_book_itself_from_gmail(mail):
    result = runner.invoke(app, ["kindle", "send", "周末.epub", "--yes"])
    assert result.exit_code == 0, (result.output, result.exception)
    message = message_from_bytes(mail[0])
    book = message.get_payload()[1]
    assert message["To"] == "reader_x1@kindle.com" and str(make_header(decode_header(message["Subject"]))) == "周末"
    assert (book.get_content_type(), book.get_filename()) == ("application/epub+zip", "周末.epub")
    with open("周末.epub", "rb") as made:
        assert book.get_payload(decode=True) == made.read()


def test_yes_mails_the_book_from_outlook_when_asked(mail):
    result = runner.invoke(app, ["kindle", "send", "周末.epub", "--mail", "outlook", "--yes"])
    assert result.exit_code == 0, (result.output, result.exception)
    path, request = mail[0]
    assert path == "/me/sendMail" and request["message"]["attachments"][0]["contentType"] == "application/epub+zip"
    assert request["message"]["toRecipients"] == [{"emailAddress": {"address": "reader_x1@kindle.com"}}]


@pytest.mark.parametrize("address", ["me@example.com", "a@kindle.com,b@kindle.com", "me@kindle.com.example", "me@notkindle.com"])
def test_only_one_kindle_address_is_accepted(mail, monkeypatch, address):
    monkeypatch.setenv("KINDLE_EMAIL", address)
    assert "@kindle.com" in failure("send", "周末.epub", "--yes") and mail == []


def test_a_file_that_cannot_arrive_is_refused_before_mailing(mail, desk):
    assert "no such file" in failure("send", "gone.epub", "--yes")
    assert "does not take .md" in failure("send", desk("a.md", "text"), "--yes")
    assert "not an EPUB" in failure("send", desk("bad.epub", "text"), "--yes")
    big = desk("big.pdf", b"x" * 3_000_001)
    limit = desk("limit.pdf", b"x" * 25_000_000)
    preview = runner.invoke(app, ["kindle", "send", limit, "--mail", "outlook"])
    assert json.loads(preview.stdout)["body"]["size_mb"] == 25.0
    over = desk("over.pdf", b"x" * 25_000_001)
    assert "Outlook takes 25 MB" in failure("send", over, "--mail", "outlook", "--yes")
    assert json.loads(runner.invoke(app, ["kindle", "send", big]).stdout)["body"]["size_mb"] == 3.0
    assert "gmail or outlook" in failure("send", big, "--mail", "yahoo") and mail == []


def test_without_a_mail_account_send_says_which_sign_in_is_missing(mail, monkeypatch):
    monkeypatch.delenv("GOOGLE_ACCESS_TOKEN")
    assert "co auth google" in failure("send", "周末.epub", "--mail", "gmail")
    assert json.loads(runner.invoke(app, ["kindle", "send", "周末.epub"]).stdout)["target"]["from"] == "me@outlook.example"
    monkeypatch.delenv("MICROSOFT_ACCESS_TOKEN")
    assert "Neither gmail nor outlook is connected" in failure("send", "周末.epub")
