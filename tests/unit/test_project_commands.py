"""The `co project` commands as an agent runs them: JSON out, and a refusal that ends on the next command."""
import copy
import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import project_form, project_log, task_records

RECORD = "projects/harbour-search.md"


def run(root, *args, sent=None):
    text = sent if isinstance(sent, (str, bytes)) else json.dumps(sent, ensure_ascii=False)
    return CliRunner().invoke(app, ["project", "--root", str(root), *args], input=text)


def answer(root, *args, sent=None):
    result = run(root, *args, sent=sent)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


@pytest.fixture
def example():
    return copy.deepcopy(project_form.schema()["examples"][0])


def test_an_agent_starts_a_project_reads_it_and_finds_its_task(tmp_path, example, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reply = answer(tmp_path, "update", sent=example)
    assert reply["saved"] and reply["project"] == RECORD and len(reply["created"]) == 2
    assert answer(tmp_path, "show", "harbour-search")["goal"] == example["set"]["goal"]
    assert [row["project"] for row in answer(tmp_path, "show")["projects"]] == [RECORD]
    task = answer(tmp_path, "find", "search console")["results"][0]
    assert answer(tmp_path, "find", task["id"])["owner"] == "people/fern.md"
    assert answer(tmp_path, "find", "--in", "tasks", "--project", "harbour-search")["found"] == 2
    assert answer(tmp_path, "update", sent=example)["created"] == reply["created"]


def test_show_prints_one_entry_to_a_line(tmp_path, example):
    answer(tmp_path, "update", sent=example)
    lines = run(tmp_path, "show", "harbour-search").stdout.splitlines()
    assert sum('"id": "t-' in line for line in lines) == 2 and '  "status": "active",' in lines


@pytest.mark.parametrize("args, sent, says, following", [
    (["update"], "{", "not one JSON object", "co project update --help"),
    (["update"], {"project": RECORD}, "at: missing.", "co project update --help"),
    (["show", "nothing"], None, "There is no project 'nothing'.", "co project show"),
    (["find"], None, "Name the words", "co project find --help"),
    (["find", "t-01KD0000000000000000000001"], None, "No task", "co project find --help"),
])
def test_a_refusal_is_on_stderr_and_ends_on_the_next_command(tmp_path, args, sent, says, following):
    result = run(tmp_path, *args, sent=sent)
    assert result.exit_code == 1 and result.stdout == ""
    assert says in result.stderr and result.stderr.rstrip().endswith(f"Next: {following}")


def test_a_command_the_refusal_names_is_the_next_one(tmp_path, example):
    task_records.create(tmp_path, "An older task")
    assert run(tmp_path, "update", sent=example).stderr.rstrip().endswith("Next: co rem task migrate --sqlite --write")


def test_utf8_input_is_read_as_utf8_with_or_without_a_mark(tmp_path, example):
    example["set"]["name"] = "搜索排名"
    text = json.dumps(example, ensure_ascii=False).encode()
    answer(tmp_path, "update", sent=b"\xef\xbb\xbf" + text)
    assert project_log.states(tmp_path)[RECORD]["name"] == "搜索排名"
    assert not project_log.put(tmp_path, example)["new"]


def test_the_help_of_update_is_the_form_and_schema_prints_the_schema(tmp_path):
    result = CliRunner().invoke(app, ["project", "update", "--help"])
    assert result.exit_code == 0 and result.stdout.strip() == project_form.page()
    assert answer(tmp_path, "update", "--schema") == project_form.schema()


def test_without_a_notebook_nothing_is_made(tmp_path, example):
    missing = tmp_path / "none"
    assert "co rem init" in run(missing, "update", sent=example).stderr
    assert answer(missing, "show") == {"projects": []} and not missing.exists()


@pytest.fixture
def shareable(tmp_path, example, monkeypatch):
    from connectonion.network.trust import nodes
    from connectonion.rem.files import Notebook
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "home"))
    root = tmp_path / "rem"
    Notebook(root).write("people/fern.md", "# Fern\n")
    nodes.ensure(root, "people/fern", {"kind": "person"})
    answer(root, "update", sent=example)
    return root


def test_share_asks_the_owner_and_prints_what_may_be_passed_on_after_the_yes(shareable):
    from connectonion.rem import approvals
    share = ("share", "harbour-search", "--with", "people/fern.md")
    waiting = answer(shareable, *share)
    assert waiting["shared"] is False and "To Do" in waiting["waiting"] and "they_see" not in waiting
    approvals.approve(shareable, [row["id"] for row in approvals.outcomes(shareable, rows=(), prepared=())])
    done = answer(shareable, *share)
    assert done["shared"] is True and done["they_see"]["name"] == "Harbour search" and "Nothing was sent" in done["do"]
    assert answer(shareable, "show", "harbour-search")["shared_with"] == ["people/fern.md"]
    assert answer(shareable, *share, "--stop")["shared"] is False
    assert "shared_with" not in answer(shareable, "show", "harbour-search")


def test_share_refuses_a_reader_rem_does_not_know(shareable):
    result = run(shareable, "share", "harbour-search", "--with", "people/fren.md")
    assert result.exit_code == 1 and result.stdout == "" and "Did you mean people/fern.md?" in result.stderr
