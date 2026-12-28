"""#4212: `co dropbox` listed folders and could neither search nor open a file."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
LINK = "https://dl.example/secret-link/file"
FOUND = {"metadata": {"name": "Lease.pdf", "size": 5}, "link": LINK}


@pytest.fixture
def dropbox(monkeypatch):
    """Dropbox's API answer and its download answer, both replaceable; asked holds every request."""
    state = {"api": httpx.Response(200, json=FOUND), "file": httpx.Response(200, content=b"bytes"), "asked": []}

    def respond(method, url, **kwargs):
        state["asked"].append((url.split("/2/files/")[-1], kwargs["json"]))
        return state["api"]

    class Download:
        def __enter__(self):
            return state["file"]

        def __exit__(self, *exc):
            return False

    def stream(method, url, **kwargs):
        assert url == LINK
        return Download()

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", {"DROPBOX_TOKEN": "by-hand"}.get)
    return state


def get(to):
    return runner.invoke(app, ["dropbox", "get", "/Contracts/Lease.pdf", "--to", str(to)])


def refused(result):
    assert isinstance(result.exception, api.ExperimentError), result.output
    assert "secret-link" not in str(result.exception) + result.output
    return str(result.exception)


def test_search_asks_for_the_words_inside_the_folder(dropbox):
    dropbox["api"] = httpx.Response(200, json={"matches": [], "has_more": False})
    result = runner.invoke(app, ["dropbox", "search", "lease 2026", "--path", "/Contracts", "--limit", "5"])
    assert json.loads(result.stdout) == {"matches": [], "has_more": False}
    assert dropbox["asked"] == [
        ("search_v2", {"query": "lease 2026", "options": {"max_results": 5, "path": "/Contracts"}})]


def test_search_without_a_folder_and_the_next_page(dropbox):
    assert runner.invoke(app, ["dropbox", "search", "lease"]).exit_code == 0
    assert runner.invoke(app, ["dropbox", "search", "--cursor", "next"]).exit_code == 0
    assert dropbox["asked"] == [("search_v2", {"query": "lease", "options": {"max_results": 20}}),
                                ("search/continue_v2", {"cursor": "next"})]


def test_search_for_nothing_asks_dropbox_nothing(dropbox):
    assert "Next: co dropbox search" in refused(runner.invoke(app, ["dropbox", "search"]))
    assert dropbox["asked"] == []


def test_get_saves_the_file_and_never_prints_the_link(dropbox, tmp_path):
    result = get(tmp_path)
    assert result.exit_code == 0, result.output
    assert dropbox["asked"] == [("get_temporary_link", {"path": "/Contracts/Lease.pdf"})]
    assert (tmp_path / "Lease.pdf").read_bytes() == b"bytes"
    assert json.loads(result.stdout) == {"saved": str(tmp_path / "Lease.pdf"), "bytes": 5}


def test_get_never_replaces_a_local_file(dropbox, tmp_path):
    (tmp_path / "Lease.pdf").write_text("mine")
    assert "File exists" in refused(get(tmp_path))
    assert (tmp_path / "Lease.pdf").read_text() == "mine"


def test_a_name_from_dropbox_stays_inside_the_folder(dropbox, tmp_path):
    dropbox["api"] = httpx.Response(200, json={**FOUND, "metadata": {"name": "../../escape.pdf"}})
    assert get(tmp_path).exit_code == 0
    assert [path.name for path in tmp_path.iterdir()] == ["escape.pdf"]


def test_a_missing_local_folder_is_one_message(dropbox, tmp_path):
    assert "No such file or directory" in refused(get(tmp_path / "missing" / "Lease.pdf"))


def test_a_refused_download_leaves_no_file(dropbox, tmp_path):
    dropbox["file"] = httpx.Response(410, request=httpx.Request("GET", LINK))
    assert "HTTP 410" in refused(get(tmp_path))
    assert not list(tmp_path.iterdir())


def test_a_download_cut_off_part_way_leaves_no_file(dropbox, tmp_path):
    def half():
        yield b"by"
        raise httpx.ReadError("connection lost")

    dropbox["file"] = httpx.Response(200, content=half())
    assert get(tmp_path).exit_code != 0
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("status,summary", [(401, "missing_scope/."), (409, "path/not_file/..")])
def test_dropbox_s_own_reason_is_shown(dropbox, tmp_path, status, summary):
    """Dropbox puts it in error_summary; without it a missing permission read as a wrong credential."""
    dropbox["api"] = httpx.Response(status, json={"error_summary": summary, "error": {".tag": "x"}})
    assert summary in refused(get(tmp_path))
