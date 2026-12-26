"""`co books` (#4302), offline: one search in three libraries, and a download only when the library says it is free.

The books are real, the answers are cut down to the fields read here.
"""

import csv
import gzip
import io
import json
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
CATALOG = [
    "Text# Type Issued Title Language Authors Subjects LoCC Bookshelves".split(),
    ["48320", "Text", "2015-02-22", "Adventures of Sherlock Holmes\r\nIllustrated", "en", "Doyle, Arthur Conan, 1859-1930", "", "PR", ""],
    ["5200", "Text", "2005-08-17", "Metamorphosis", "en", "Kafka, Franz, 1883-1924; Wyllie, David [Translator]", "", "PT", ""],
    ["1", "Sound", "2005-01-01", "Adventures of Sherlock Holmes", "en", "Doyle, Arthur Conan, 1859-1930", "", "PR", ""],
    ["2", "Text", "2005-01-01", "Les aventures de Sherlock Holmes", "fr", "Doyle, Arthur Conan, 1859-1930", "", "PR", ""],
]
ARCHIVE = [
    {"identifier": "adventuresofsher00doylrich", "title": "The Adventures of Sherlock Holmes", "year": 1892,
     "creator": ["Doyle, Arthur Conan, 1859-1930, author", "Somebody Else"], "language": "eng"},
    {"identifier": "ridpathlibraryu44ridpgoog", "title": "The Ridpath library", "creator": "John Clark Ridpath", "language": "eng"},
]
OPEN_LIBRARY = [
    {"key": "/works/OL262421W", "title": "Adventures of Sherlock Holmes", "author_name": ["Arthur Conan Doyle"],
     "first_publish_year": 1890, "ebook_access": "public", "edition_count": 9},
    {"key": "/works/OL1W", "title": "Sherlock Holmes: An Invented New Case", "author_name": ["A. Nybody"],
     "first_publish_year": 2011, "ebook_access": "borrowable", "edition_count": 3},
]


def record(title, rights):
    return httpx.Response(200, text=f"<rdf:RDF><dcterms:title>{title}</dcterms:title><pgterms:agent><pgterms:name>Doyle, Arthur "
                          f"Conan</pgterms:name></pgterms:agent><dcterms:rights>{rights}</dcterms:rights></rdf:RDF>")


def item(**about):
    names = {"EPUB": "scan one.epub", "Text PDF": "scan.pdf"}
    return httpx.Response(200, json={"metadata": {"title": "An Old Scan", "creator": "A. Writer", **about},
                                     "files": [{"name": name, "format": kind} for kind, name in names.items()]})


@pytest.fixture
def web(monkeypatch, tmp_path):
    """The three libraries, with answers a test can replace. web.calls holds every address asked and its headers."""
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    table = io.StringIO(newline="")
    csv.writer(table).writerows(CATALOG)
    web = SimpleNamespace(calls=[], folder=tmp_path / "books", answers={
        "pg_catalog.csv.gz": httpx.Response(200, content=gzip.compress(table.getvalue().encode())),
        "advancedsearch": httpx.Response(200, json={"response": {"docs": ARCHIVE}}),
        "search.json": httpx.Response(200, json={"docs": OPEN_LIBRARY}),
        "pg48320.rdf": record("Adventures of Sherlock Holmes &amp; more", "Public domain in the USA."),
        "pg5200.rdf": record("Metamorphosis", "Copyrighted. Read the copyright notice inside this book for details."),
        "pg48320-images-3.epub": httpx.Response(200, content=b"PK\x03\x04 a book"),
        "/download/": httpx.Response(200, content=b"PK\x03\x04 a scanned book"),
    })

    def respond(method, url, **kwargs):
        web.calls.append((url, kwargs))
        answer = next((answer for part, answer in web.answers.items() if part in url), httpx.Response(404))
        if isinstance(answer, Exception):
            raise answer
        return answer

    class Stream:
        def __init__(self, *args, **kwargs):
            self.answer = respond(*args, **kwargs)

        def __enter__(self):
            return self.answer

        def __exit__(self, *_):
            pass

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "stream", Stream)
    return web


def books(*args):
    result = runner.invoke(app, ["books", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["books", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def test_the_same_book_in_three_libraries_is_one_row(web):
    [first, *others] = books("search", "sherlock holmes", "--language", "en")["books"]
    assert first["copies"] == ["gutenberg:48320", "archive:adventuresofsher00doylrich"]
    assert first["open_library"]["page"].endswith("/works/OL262421W")
    assert (first["title"], first["year"]) == ("Adventures of Sherlock Holmes", 1890)
    assert [one["title"] for one in others] == ["Sherlock Holmes: An Invented New Case"]


def test_a_book_in_copyright_is_found_with_a_page_to_borrow_it_and_no_copy(web):
    book = books("search", "sherlock holmes")["books"][-1]
    assert book["copies"] == [] and book["open_library"]["access"] == "borrowable"


def test_only_texts_in_the_language_asked_for_are_listed(web):
    french = books("search", "Sherlock HOLMES", "--language", "fr")["books"]
    assert [copy for book in french for copy in book["copies"]] == ["gutenberg:2"]


def test_a_search_result_that_only_mentions_the_words_somewhere_inside_is_dropped(web):
    assert "ridpath" not in json.dumps(books("search", "sherlock"))


def test_the_same_search_again_asks_no_library(web):
    books("search", "sherlock holmes")
    assert len(web.calls) == 3     # one request for each library
    books("search", "Sherlock  Holmes!")
    assert len(web.calls) == 3


def test_every_request_names_co_and_a_contact(web):
    books("search", "sherlock holmes")
    books("get", "gutenberg:48320", "--output", str(web.folder))
    assert all("connectonion/" in sent["headers"]["User-Agent"] and "aaron@openonion.ai" in sent["headers"]["User-Agent"]
               for _, sent in web.calls)


def test_programs_stay_away_from_the_gutenberg_site_made_for_people(web):
    books("search", "sherlock holmes")
    books("get", "gutenberg:48320", "--output", str(web.folder))
    assert not [url for url, _ in web.calls if urlparse(url).hostname == "www.gutenberg.org"]


def test_two_libraries_still_answer_when_one_is_down(web):
    web.answers["search.json"] = httpx.Response(503)
    answer = books("search", "sherlock holmes")
    assert answer["books"][0]["copies"] and "Open Library did not answer (HTTP 503)" in answer["notes"][0]


@pytest.mark.parametrize("part", ["search.json", "advancedsearch", "pg_catalog.csv.gz"])
def test_a_web_page_in_place_of_an_answer_is_said_and_not_kept(web, part):
    usual, web.answers[part] = web.answers[part], httpx.Response(200, text="<html>Back soon</html>")
    assert "no usable answer" in books("search", "sherlock holmes")["notes"][0]
    web.answers[part] = usual
    assert "notes" not in books("search", "sherlock holmes")


def test_no_library_at_all_is_an_error(web):
    for part in ("search.json", "advancedsearch", "pg_catalog.csv.gz"):
        web.answers[part] = httpx.ConnectError("offline")
    assert "check the internet connection" in failure("search", "sherlock holmes")


def test_get_saves_a_public_domain_book_once(web):
    saved = books("get", "gutenberg:48320", "--output", str(web.folder))
    [file] = web.folder.iterdir()
    assert saved["file"] == str(file) and file.read_bytes().startswith(b"PK")
    assert file.name == "adventures-of-sherlock-holmes-more-48320.epub"
    assert saved["rights"] == "Public domain in the USA." and "United States law" in saved["note"]
    asked = len(web.calls)
    assert books("get", "gutenberg:48320", "--output", str(web.folder))["already_there"] is True
    assert len(web.calls) == asked


def test_a_gutenberg_book_in_copyright_is_not_saved_though_the_catalog_lists_it(web):
    assert books("search", "kafka metamorphosis")["books"][0]["copies"] == ["gutenberg:5200"]
    said = failure("get", "gutenberg:5200", "--output", str(web.folder))
    assert "Not saved: Metamorphosis. Rights: Copyrighted" in said and "gutenberg.org/ebooks/5200" in said
    assert not web.folder.exists() and not [url for url, _ in web.calls if ".epub" in url]


@pytest.mark.parametrize("about,saved", [
    ({"possible-copyright-status": "NOT_IN_COPYRIGHT"}, True),
    ({"licenseurl": "https://creativecommons.org/publicdomain/zero/1.0/"}, True),
    ({"possible-copyright-status": "NOT_IN_COPYRIGHT", "access-restricted-item": "true"}, False),
    ({"licenseurl": "https://example.org/all-rights-reserved"}, False),
    ({}, False),
])
def test_an_archive_item_is_saved_only_when_it_is_marked_free_and_not_lent(web, about, saved):
    web.answers["/metadata/"] = item(**about)
    if saved:
        assert books("get", "archive:old_scan", "--output", str(web.folder))["file"].endswith("an-old-scan-old_scan.epub")
        assert web.calls[-1][0] == "https://archive.org/download/old_scan/scan%20one.epub"
    else:
        assert "archive.org/details/old_scan" in failure("get", "archive:old_scan", "--output", str(web.folder))
        assert not web.folder.exists()


def test_a_licence_from_an_uploader_is_told_apart_from_a_librarys_mark(web):
    web.answers["/metadata/"] = item(licenseurl="https://creativecommons.org/licenses/by/4.0/")
    assert "uploader" in books("show", "archive:old_scan")["note"]


def test_a_web_page_instead_of_a_book_is_not_kept(web):
    web.answers["pg48320-images-3.epub"] = httpx.Response(200, text="<html>Please wait</html>")
    assert "What came back is no epub file" in failure("get", "gutenberg:48320", "--output", str(web.folder))
    assert list(web.folder.iterdir()) == []


@pytest.mark.parametrize("args,said", [
    (["show", "gutenberg:../../etc/passwd"], "is not a book ID"),
    (["show", "48320"], "is not a book ID"),
    (["show", "archive:a/b"], "is not a book ID"),
    (["search", "?!"], "at least one word"),
])
def test_what_is_no_book_is_refused_before_anything_is_asked(web, args, said):
    assert said in failure(*args)
    assert not web.calls


def test_a_format_the_library_does_not_have_names_the_ones_it_has(web):
    assert "--format epub or txt" in failure("get", "gutenberg:48320", "--format", "pdf")


def test_an_item_the_archive_does_not_know_says_so(web):
    web.answers["/metadata/"] = httpx.Response(200, json={})
    assert "has no item nothing_here" in failure("show", "archive:nothing_here")
