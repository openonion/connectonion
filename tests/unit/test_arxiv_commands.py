"""co arxiv: ids in every form, arXiv's Atom answers as JSON, and a PDF that never replaces a file (#4093).

The Atom below is a recorded answer, shortened. Nothing here reaches arXiv.
"""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import arxiv_commands
from connectonion.cli.main import app

runner = CliRunner()

ENTRY = """<entry>
    <id>http://arxiv.org/abs/cs/9901001v1</id>
    <title>TDLeaf(lambda): Combining Temporal Difference Learning
  with Game-Tree Search</title>
    <updated>1999-01-05T00:56:54Z</updated>
    <summary>  In this paper we present TDLeaf(lambda).</summary>
    <category term="cs.LG" scheme="http://arxiv.org/schemas/atom"/>
    <category term="cs.AI" scheme="http://arxiv.org/schemas/atom"/>
    <published>1999-01-05T00:56:54Z</published>
    <arxiv:comment>5 pages</arxiv:comment>
    <arxiv:primary_category term="cs.LG"/>
    <author><name>Jonathan Baxter</name></author>
    <author><name>Andrew Tridgell</name></author>
  </entry>"""
ERROR = """<entry><id>http://arxiv.org/api/errors#start_must_be_non-negative</id>
    <title>Error</title><summary>start must be non-negative</summary></entry>"""


def feed(*entries, total=1):
    return (f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
            f'xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">'
            f'<opensearch:totalResults>{total}</opensearch:totalResults>{"".join(entries)}</feed>').encode()


@pytest.fixture
def arxiv(monkeypatch):
    """Answer every request with `arxiv.answer`; the requests made are in `arxiv.calls`."""
    class Fake:
        answer, status, calls = feed(ENTRY), 200, []

    fake = Fake()
    fake.calls = []

    def get(url, params=None, **kwargs):
        fake.calls.append((url, params))
        return httpx.Response(fake.status, content=fake.answer, headers={"content-type": "application/atom+xml"})

    monkeypatch.setattr(httpx, "get", get)
    return fake


def test_search_prints_papers_as_json_and_the_next_step_apart(arxiv):
    result = runner.invoke(app, ["arxiv", "search", "game tree", "--category", "cs.AI", "-n", "5", "--sort", "submitted"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    paper = data["papers"][0]
    assert data["total"] == 1
    assert paper["id"] == "cs/9901001v1"
    assert paper["title"] == "TDLeaf(lambda): Combining Temporal Difference Learning with Game-Tree Search"
    assert paper["authors"] == ["Jonathan Baxter", "Andrew Tridgell"]
    assert paper["abstract"] and paper["published"] == "1999-01-05T00:56:54Z"
    assert paper["categories"] == ["cs.LG", "cs.AI"] and paper["doi"] is None
    assert arxiv.calls[0][1] == {"search_query": "(all:game AND all:tree) AND cat:cs.AI", "start": 0,
                                 "max_results": 5, "sortBy": "submittedDate", "sortOrder": "descending"}
    assert "Next: co arxiv pdf cs/9901001v1" in result.stderr


@pytest.mark.parametrize("typed,sent", [
    ("agents", "all:agents"),
    ('"tool use" agents', 'all:"tool use" AND all:agents'),
    ("au:hinton AND ti:distillation", "au:hinton AND ti:distillation"),
])
def test_plain_words_must_all_match_and_arxiv_syntax_is_left_alone(typed, sent):
    assert arxiv_commands._query(typed, None) == sent


@pytest.mark.parametrize("typed,bare", [
    ("2401.01234", "2401.01234"), ("2401.01234v2", "2401.01234v2"), ("arXiv:2401.01234", "2401.01234"),
    ("cs/9901001", "cs/9901001"), ("math.GT/0309136v1", "math.GT/0309136v1"),
    ("https://arxiv.org/abs/2401.01234v1", "2401.01234v1"), ("https://arxiv.org/pdf/cs/9901001.pdf", "cs/9901001"),
])
def test_get_takes_an_id_in_every_form_people_paste(typed, bare, arxiv):
    result = runner.invoke(app, ["arxiv", "get", typed])
    assert result.exit_code == 0, result.output
    assert arxiv.calls[0][1]["id_list"] == bare


@pytest.mark.parametrize("typed", ["../../etc/passwd", "https://evil.example/abs/2401.01234", "2401"])
def test_what_is_not_an_id_never_reaches_a_url_or_a_filename(typed, arxiv):
    for command in ("get", "pdf"):
        assert runner.invoke(app, ["arxiv", command, typed]).exit_code == 2
    assert not arxiv.calls


def test_an_arxiv_error_says_what_arxiv_said_and_prints_no_paper(arxiv):
    arxiv.answer, arxiv.status = feed(ERROR), 400
    result = runner.invoke(app, ["arxiv", "search", "x"])
    assert result.exit_code == 1 and "HTTP 400): start must be non-negative." in result.stderr
    assert not result.stdout


def test_no_match_is_an_empty_list_and_an_unknown_id_is_an_error(arxiv):
    arxiv.answer = feed(total=0)
    assert json.loads(runner.invoke(app, ["arxiv", "search", "x"]).stdout) == {"total": 0, "start": 0, "papers": []}
    result = runner.invoke(app, ["arxiv", "get", "2401.99999"])
    assert result.exit_code == 1 and "no paper 2401.99999" in result.stderr


def test_rate_limiting_says_to_wait(arxiv):
    arxiv.status = 429
    result = runner.invoke(app, ["arxiv", "search", "x"])
    assert result.exit_code == 1 and "Wait a minute" in result.stderr and not result.stdout


def test_pdf_is_saved_flat_and_only_force_replaces_it(arxiv, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    arxiv.answer = b"%PDF-1.4 first"
    assert runner.invoke(app, ["arxiv", "pdf", "cs/9901001"]).exit_code == 0
    saved = tmp_path / "cs_9901001.pdf"
    assert saved.read_bytes() == b"%PDF-1.4 first"
    arxiv.answer = b"%PDF-1.4 second"
    refused = runner.invoke(app, ["arxiv", "pdf", "cs/9901001"])
    assert refused.exit_code == 1 and "--force" in refused.stderr
    assert saved.read_bytes() == b"%PDF-1.4 first" and len(arxiv.calls) == 1
    assert runner.invoke(app, ["arxiv", "pdf", "cs/9901001", "--force"]).exit_code == 0
    assert saved.read_bytes() == b"%PDF-1.4 second"


def test_an_html_page_is_not_saved_as_a_pdf(arxiv, tmp_path):
    arxiv.answer = b"<html>No PDF for this paper</html>"
    out = tmp_path / "paper.pdf"
    result = runner.invoke(app, ["arxiv", "pdf", "2401.01234", "--out", str(out)])
    assert result.exit_code == 1 and "did not return a PDF" in result.stderr
    assert not out.exists()
