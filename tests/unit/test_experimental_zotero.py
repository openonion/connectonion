"""`co zotero` (#4218), offline: search, show, cite and add-note against answers shaped like Zotero 11's local API."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import zotero as module
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
HELIX, NOTE, PDF, MARK = "P9ZW3GTT", "CCGT3WZH", "8ZAG8HFH", "MARK2345"


def item(key, kind, summary="", **data):
    return {"key": key, "data": {"key": key, "itemType": kind, "tags": [], **data},
            "meta": {"creatorSummary": summary, "parsedDate": data.get("date", ""), "numChildren": 0}}


def entry(body):
    return f'<div class="csl-bib-body">\n  <div class="csl-entry">{body}</div>\n  <span class="Z3988" title="x"></span>\n</div>'


@pytest.fixture
def library(monkeypatch, tmp_path):
    """Zotero with one paper that has a note and a PDF. library.answers can be replaced; library.calls is what was asked."""
    pdf = tmp_path / "helix.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    paper = item(HELIX, "journalArticle", "\u2068Watson\u2069 and \u2068Crick\u2069", title="Molecular Structure", date="1953",
                 creators=[{"firstName": "J. D.", "lastName": "Watson"}, {"name": "A Group"}], collections=["A"])
    note = item(NOTE, "note", parentItem=HELIX, note="<p>Same helix &lt;as&gt; Lee</p><p>Second line</p>")
    file = item(PDF, "attachment", parentItem=HELIX, title="Full Text", linkMode="imported_file", contentType="application/pdf")
    mark = item(MARK, "annotation", parentItem=PDF)
    items = {one["key"]: one for one in (paper, note, file, mark)}
    mine = "/api/users/0/items"
    library = SimpleNamespace(calls=[], items=items, pdf=pdf, down=False, answers={
        ("GET", "/api/"): httpx.Response(200, text="ok", headers={"Zotero-Server-ID": "SERVER123456"}),
        ("GET", f"{mine}/top"): httpx.Response(200, json=[paper]),
        ("GET", f"{mine}/{HELIX}/children"): httpx.Response(200, json=[note, file]),
        ("GET", f"{mine}/{PDF}/file/view/url"): httpx.Response(200, text=pdf.as_uri()),
        ("POST", "/api/local/authorize"): httpx.Response(200, json={"key": "k" * 32, "remember": False}),
        ("POST", mine): httpx.Response(200, json={"successful": {"0": {"key": "NEWNOTE1"}}, "failed": {}}),
    })

    def respond(method, url, params=None, **kwargs):
        path = httpx.URL(url).path
        library.calls.append((method, path, {"params": params or {}, **kwargs}))
        if library.down:
            raise httpx.ConnectError("refused")
        answer = library.answers.get((method, path))
        if isinstance(answer, Exception):
            raise answer
        if answer is None and path == mine:
            wanted = params["itemKey"].split(",") if "itemKey" in params else library.hits
            answer = httpx.Response(200, json=[items[key] for key in wanted])
        key = path.rsplit("/", 1)[1]
        return answer or (httpx.Response(200, json=items[key]) if key in items else httpx.Response(404, text="Not found"))

    monkeypatch.setattr(httpx, "request", respond)
    return library


def run(*args):
    result = runner.invoke(app, ["zotero", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["zotero", *args])
    assert isinstance(result.exception, ExperimentError), result.exception
    return str(result.exception)


def writes(library):
    return [call for call in library.calls if call[0] == "POST" and call[1].endswith("/items")]


def test_a_search_gives_keys_and_names_without_zoteros_invisible_marks(library):
    assert run("search", "structure")["papers"] == [
        {"key": HELIX, "type": "journalArticle", "title": "Molecular Structure", "creators": "Watson and Crick",
         "year": "1953", "notes_and_files": 0}]


def test_nothing_found_tells_the_agent_not_to_make_up_a_reference(library):
    library.answers["GET", "/api/users/0/items/top"] = httpx.Response(200, json=[])
    found = run("search", "nothing")
    assert found["found"] == 0
    assert "Do not make up a reference" in found["note"] and "--everywhere" in found["note"]


@pytest.mark.parametrize("hits", [[NOTE], [PDF], [MARK], [HELIX, NOTE, MARK]])
def test_a_match_in_a_note_a_pdf_or_a_highlight_gives_the_paper_once(library, hits):
    library.hits = hits
    assert [paper["key"] for paper in run("search", "helix", "--everywhere")["papers"]] == [HELIX]


def test_the_limit_cuts_the_list_but_not_the_count(library):
    many = [item(f"AAAAAAA{n}", "book", title=str(n)) for n in range(5)]
    library.answers["GET", "/api/users/0/items/top"] = httpx.Response(200, json=many)
    found = run("search", "book", "--limit", "2")
    assert (found["found"], len(found["papers"])) == (5, 2)


def test_show_gives_notes_as_text_and_the_path_of_the_pdf(library):
    shown = run("show", HELIX)
    assert shown["creators"] == ["J. D. Watson", "A Group"]
    assert shown["notes"] == [{"key": NOTE, "text": "Same helix <as> Lee\nSecond line"}]
    assert shown["files"][0]["path"] == str(library.pdf)


def test_a_pdf_that_zotero_has_not_downloaded_has_no_path(library):
    library.pdf.unlink()
    file = run("show", HELIX)["files"][0]
    assert file["path"] is None and "open it once in Zotero" in file["note"]


def test_a_citation_is_zoteros_own_text(library):
    library.items[HELIX].update(citation="(Watson &amp; Crick, 1953)", bib=entry("Watson, J. D. (1953). <i>Nature</i>."))
    cited = run("cite", HELIX)
    assert (cited["in_text"], cited["reference"]) == ("(Watson & Crick, 1953)", "Watson, J. D. (1953). Nature.")
    assert "<i>Nature</i>" in cited["reference_html"] and "Z3988" not in cited["reference_html"]
    assert "numbering" not in cited and "missing" not in cited


def test_a_numbered_style_says_that_the_number_is_not_the_papers_own(library):
    body = '<div class="csl-left-margin">[1]</div><div class="csl-right-inline">J. D. Watson</div>'
    library.items[HELIX].update(citation="[1]", bib=entry(body))
    cited = run("cite", HELIX, "--style", "ieee")
    assert cited["reference"] == "[1] J. D. Watson"
    assert "put the paper's own number" in cited["numbering"]


def test_a_record_without_a_date_is_called_incomplete(library):
    library.items[HELIX].update(citation="(Watson, n.d.)", bib=entry("Watson (n.d.)"))
    library.items[HELIX]["data"]["date"] = ""
    assert run("cite", HELIX)["missing"] == ["date"]


def test_an_unknown_style_names_ones_that_exist(library):
    library.answers["GET", f"/api/users/0/items/{HELIX}"] = httpx.Response(400, text="Invalid style: nosuch")
    assert "--style apa" in refused("cite", HELIX, "--style", "nosuch")


def test_a_note_cannot_be_cited_and_its_paper_is_named(library):
    assert f"co zotero show {HELIX}" in refused("cite", NOTE)


def test_what_is_not_a_key_is_refused_before_zotero_is_asked(library):
    assert "not a Zotero key" in refused("show", "../items")
    assert library.calls == []


def test_an_unknown_key_sends_the_agent_back_to_search(library):
    assert "co zotero search" in refused("show", "ZZZZZZZZ")


def test_zotero_closed_and_the_setting_off_are_told_apart(library):
    library.answers["GET", "/api/users/0/items/top"] = httpx.Response(403, text="Local API is not enabled")
    assert "Settings, Advanced" in refused("search", "x")
    library.down = True
    assert "not running" in refused("search", "x")


def test_a_note_previews_and_writes_nothing(library):
    assert run("add-note", HELIX, "Read again")["target"] == {"key": HELIX, "title": "Molecular Structure"}
    assert all(call[0] == "GET" for call in library.calls)


def test_a_note_is_saved_as_escaped_paragraphs_under_the_paper(library):
    assert run("add-note", HELIX, "a < b\n\nsecond", "--yes")["added"] == "NEWNOTE1"
    (_, _, sent), = writes(library)
    assert sent["json"] == [{"itemType": "note", "parentItem": HELIX, "note": "<p>a &lt; b</p><p>second</p>"}]


@pytest.mark.parametrize("remember, questions", [(False, 2), (True, 1)])
def test_only_always_allow_is_kept_for_the_next_note(library, remember, questions):
    library.answers["POST", "/api/local/authorize"] = httpx.Response(200, json={"key": "k" * 32, "remember": remember})
    run("add-note", HELIX, "one", "--yes")
    run("add-note", HELIX, "two", "--yes")
    assert len([call for call in library.calls if call[1] == "/api/local/authorize"]) == questions


@pytest.mark.parametrize("answer, words", [
    (httpx.Response(403, json={"denied": True}), "pressed Deny"),
    (httpx.ReadTimeout("slow"), "Nobody answered"),
])
def test_without_permission_nothing_is_written(library, answer, words):
    library.answers["POST", "/api/local/authorize"] = answer
    assert words in refused("add-note", HELIX, "one", "--yes")
    assert writes(library) == []


def test_a_zotero_too_old_for_notes_says_which_one_is_needed(library):
    library.answers["GET", "/api/"] = httpx.Response(200, text="ok")
    assert "Zotero 10 or later" in refused("add-note", HELIX, "one", "--yes")


def test_the_key_from_zotero_is_never_printed(library):
    result = runner.invoke(app, ["zotero", "add-note", HELIX, "one", "--yes"])
    assert "k" * 32 not in result.output


def test_a_note_zotero_refuses_is_an_error(library):
    library.answers["POST", "/api/users/0/items"] = httpx.Response(
        200, json={"successful": {}, "failed": {"0": {"code": 400, "message": "Parent item not found"}}})
    assert "Parent item not found" in refused("add-note", HELIX, "one", "--yes")


def test_the_wait_is_long_enough_for_a_person(library):
    run("add-note", HELIX, "one", "--yes")
    asked = next(call for call in library.calls if call[1] == "/api/local/authorize")
    assert asked[2]["timeout"] == module.ANSWER_WAIT >= 60
