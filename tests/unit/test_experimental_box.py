"""`co box` (#4307), offline: Box's program is a stand-in with invented folders."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import native
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
CONTRACT = b"a whole contract"
OWNER = {"login": "bo@example.com"}
FOLDERS = {
    "0": [{"type": "folder", "id": "11", "name": "Finance", "owned_by": OWNER}, {"type": "file", "id": "5", "name": "notes.txt"}],
    "11": [{"type": "folder", "id": "22", "name": "2026", "owned_by": OWNER, "shared_link": {"effective_access": "open"}}],
    "22": [{"type": "file", "id": "101", "name": "Report.pdf", "size": 10, "modified_at": "2026-11-02T10:00:00-08:00"}],
}
PEOPLE = {"11": [{"accessible_by": {"type": "user", "login": "ada@example.com"}, "role": "editor"},
                 {"accessible_by": None, "invite_email": "eve@example.org", "role": "viewer"}], "22": []}


@pytest.fixture
def box(monkeypatch):
    """Box's program. error, when set, is what it answers instead; arrives is what a download brings."""
    fake = SimpleNamespace(calls=[], error=None, arrives=CONTRACT, installed=True, found=[], refuse_people=False)

    def answer(command, words):
        if command == "folders:items":
            return FOLDERS[words[0]]
        if command == "folders:collaborations":
            return PEOPLE[words[0]]
        if command == "files:get":
            return {"name": "contract.docx", "size": len(CONTRACT), "sha1": hashlib.sha1(CONTRACT).hexdigest()}
        if command == "files:upload":
            return {"type": "file", "id": "103", "name": Path(words[0]).name}
        return fake.found

    def run(words, **_):
        fake.calls.append(words[1:])
        command, rest = words[1], words[2:]
        if fake.error or (fake.refuse_people and command == "folders:collaborations"):
            return SimpleNamespace(returncode=2, stdout="", stderr=fake.error or "Unexpected API Response [403 Forbidden | x] no")
        if command == "files:download":
            side = next(word for word in rest if word.startswith("--destination=")).split("=", 1)[1]
            (Path(side) / "contract.docx").write_bytes(fake.arrives)
            return SimpleNamespace(returncode=0, stdout="", stderr="Downloaded file contract.docx")
        return SimpleNamespace(returncode=0, stdout=json.dumps(answer(command, rest)), stderr="")

    monkeypatch.setattr(native.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(native.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    return fake


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"new")
    return path


def ask(*words):
    result = runner.invoke(app, ["box", *map(str, words)])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["box", *map(str, words)])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def uploads(box):
    return [words for words in box.calls if words[0] == "files:upload"]


def test_a_path_is_walked_without_minding_capitals(box):
    found = ask("list", "/finance/2026")
    assert found["items"][0]["id"] == "101" and found["in_all"] == 1


def test_a_missing_folder_names_the_last_one_that_is_there(box):
    assert refused("list", "/Finance/2027") == 'There is no folder "2027" in /Finance. Next: co box list "/Finance"'


def test_a_path_without_a_slash_is_refused_before_box_is_asked(box):
    assert "is not a Box path" in refused("list", "Finance") and box.calls == []


def test_find_gives_the_folder_and_says_when_there_are_more(box):
    way = {"entries": [{"name": "All Files"}, {"name": "Finance"}, {"name": "2026"}]}
    box.found = [{"type": "file", "id": str(n), "name": f"contract {n}", "path_collection": way} for n in range(3)]
    found = ask("find", "contract", "--limit", "2")
    assert len(found["found"]) == 2 and found["there_are_more"] and found["found"][0]["folder"] == "/Finance/2026"


@pytest.mark.parametrize("said, step", [
    ("No default environment found. It looks like you haven't configured the Box CLI yet.", "box login --default-box-app"),
    ("Unexpected API Response [401 Unauthorized | x] unauthorized", "box login --default-box-app"),
    ("Unexpected API Response [404 Not Found | x] not_found", "co box find"),
    ("Unexpected API Response [403 Forbidden | x] access_denied", "ask the owner"),
])
def test_each_refusal_says_what_to_do_next(box, said, step):
    box.error = said
    reason, next_step = refused("get", "101").split(" Next: ")
    assert said.rstrip(".") in reason and step in next_step


def test_a_missing_program_says_how_to_get_it(box):
    box.installed = False
    assert "Next: npm install -g @box/cli" in refused("list")


def test_get_keeps_the_whole_file_and_nothing_else(box, tmp_path):
    ask("get", "102", "--output", tmp_path / "new")
    assert [path.name for path in (tmp_path / "new").iterdir()] == ["contract.docx"]
    assert (tmp_path / "new" / "contract.docx").read_bytes() == CONTRACT


def test_half_a_file_is_not_kept(box, tmp_path):
    box.arrives = CONTRACT[:8]
    assert "did not arrive whole" in refused("get", "102", "--output", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_get_does_not_replace_a_file(box, tmp_path):
    (tmp_path / "contract.docx").write_text("mine", encoding="utf-8")
    assert "is already there" in refused("get", "102", "--output", tmp_path)
    assert (tmp_path / "contract.docx").read_text(encoding="utf-8") == "mine"


def test_a_name_in_place_of_an_id_is_refused_before_box_is_asked(box):
    assert "is not a file ID" in refused("get", "contract.docx") and box.calls == []


def test_put_shows_everyone_who_can_see_the_folder_and_uploads_nothing(box, report):
    shown = ask("put", report, "--to", "/Finance")["body"]
    assert [one["who"] for one in shown["who_can_see_it"]] == ["bo@example.com", "ada@example.com", "eve@example.org"]
    assert shown["replaces"] is None and not uploads(box)


def test_people_and_links_of_every_folder_on_the_way_count(box, tmp_path):
    other = tmp_path / "other.pdf"
    other.write_bytes(b"x")
    who = ask("put", other, "--to", "/Finance/2026")["body"]["who_can_see_it"]
    assert {"who": "ada@example.com", "role": "editor", "through": "Finance"} in who
    assert {"who": "anyone with the link", "through": "2026"} in who


def test_a_hidden_list_of_people_is_said_and_does_not_stop_the_preview(box, report):
    box.refuse_people = True
    assert "Box does not show you this list" in str(ask("put", report, "--to", "/Finance")["body"]["who_can_see_it"])


def test_put_with_yes_uploads_into_the_folder(box, report):
    assert ask("put", report, "--to", "/Finance", "--yes")["new_version"] is False
    assert "--parent-id=11" in uploads(box)[0] and "--overwrite" not in uploads(box)[0]


def test_a_file_of_the_same_name_needs_replace(box, report):
    assert "Next: add --replace" in refused("put", report, "--to", "/Finance/2026", "--yes") and not uploads(box)
    assert ask("put", report, "--to", "/Finance/2026", "--replace")["body"]["replaces"]["id"] == "101"
    assert ask("put", report, "--to", "/Finance/2026", "--replace", "--yes")["new_version"] is True
    assert "--overwrite" in uploads(box)[0]


def test_a_missing_local_file_is_said_before_box_is_asked(box, tmp_path):
    assert "no such file" in refused("put", tmp_path / "gone.pdf", "--to", "/Finance") and box.calls == []
