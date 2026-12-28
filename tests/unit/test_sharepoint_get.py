"""#4212: `co sharepoint files` named a file and nothing could open it."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
FILE = {"name": "Plan.docx", "size": 5, "file": {}, "@microsoft.graph.downloadUrl": "https://files.example/1"}


@pytest.fixture
def library(monkeypatch):
    """One Graph item, and what its download address sends."""
    asked = []

    def serve(item):
        def respond(method, url, **kwargs):
            asked.append(url)
            return httpx.Response(200, json=item)
        monkeypatch.setattr(httpx, "request", respond)

    class Download:
        def __enter__(self):
            return httpx.Response(200, content=b"bytes")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(httpx, "stream", lambda *args, **kwargs: Download())
    monkeypatch.setattr(api, "require_scopes", lambda *args: None)
    monkeypatch.setattr(api, "oauth_token", lambda provider: "token")
    return serve, asked


def get(tmp_path):
    return runner.invoke(app, ["sharepoint", "get", "b!drive", "01FILE", "--to", str(tmp_path)])


def test_get_saves_the_file_under_its_own_name(library, tmp_path):
    serve, asked = library
    serve(FILE)
    result = get(tmp_path)
    assert result.exit_code == 0, result.output
    assert asked == ["https://graph.microsoft.com/v1.0/drives/b%21drive/items/01FILE"]
    assert (tmp_path / "Plan.docx").read_bytes() == b"bytes"
    assert json.loads(result.stdout) == {"saved": str(tmp_path / "Plan.docx"), "bytes": 5}


def test_get_never_replaces_a_local_file(library, tmp_path):
    library[0](FILE)
    (tmp_path / "Plan.docx").write_text("mine")
    result = get(tmp_path)
    assert result.exit_code == 1
    assert "already exists" in str(result.exception) + result.output
    assert (tmp_path / "Plan.docx").read_text() == "mine"


def test_a_folder_is_not_downloaded_and_says_how_to_look_inside(library, tmp_path):
    library[0]({"name": "Reports", "folder": {"childCount": 2}})
    result = get(tmp_path)
    assert result.exit_code == 1
    assert "co sharepoint files 'b!drive' --folder 01FILE" in str(result.exception) + result.output
    assert not list(tmp_path.iterdir())


def test_a_name_from_the_server_stays_inside_the_folder(library, tmp_path):
    library[0]({**FILE, "name": "../../escape.docx"})
    inside = tmp_path / "in"
    inside.mkdir()
    assert get(inside).exit_code == 0
    assert [path.name for path in inside.iterdir()] == ["escape.docx"]


def test_a_missing_local_folder_is_one_line_not_a_traceback(library, tmp_path):
    library[0](FILE)
    result = get(tmp_path / "missing" / "Plan.docx")
    assert isinstance(result.exception, api.ExperimentError)
    assert "missing" in str(result.exception)
