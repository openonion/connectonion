"""Manual page merges through the public co rem command."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, read_json, state_path


@pytest.fixture
def notebook(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.write("people/alice.md", "# Alice\n\n## History\n- Led the launch. [1]\n\n"
                   "## Sources\n- [1] mail:launch\n\nInvestigation: investigated 2026-09-30\n")
    notebook.write("people/alice-copy.md", "# Alice copy\n\n## History\n- Met the design team. [1]\n\n"
                   "## Sources\n- [1] mail:design\n\nInvestigation: investigated 2026-10-01\n")
    notebook.write("people/bob.md", "# Bob\n\n## History\n- [Alice](./alice-copy.md) helped.\n")
    return notebook


def invoke(notebook, *args, json_output=False):
    prefix = ["rem", "--root", str(notebook.root)]
    if json_output:
        prefix.append("--json")
    return CliRunner().invoke(app, [*prefix, "merge", *args])


def test_merge_two_pages_combines_content_and_archives_old(notebook):
    result = invoke(notebook, "people/alice.md", "people/alice-copy.md", "-r", "same person")

    assert result.exit_code == 0, result.output
    page = notebook.read("people/alice.md")
    assert "- Led the launch. [1]" in page
    assert "- Met the design team. [2]" in page
    assert "- [2] mail:design" in page
    assert not notebook.exists("people/alice-copy.md")
    archived = notebook.root / ".state/archived/people/alice-copy.md"
    assert "Met the design team" in archived.read_text()
    assert read_json(state_path(notebook.root, "aliases.json"), {})["people/alice-copy.md"]["into"] == "people/alice.md"
    assert "[Alice](./alice.md)" in notebook.read("people/bob.md")
    assert "people/alice.md" in result.stdout
    assert ".state/archived/people/alice-copy.md" in result.stdout
    assert f"Next: co rem --root {notebook.root} show people/alice.md" in result.stdout


@pytest.mark.parametrize("missing", ["people/alice.md", "people/alice-copy.md"])
@pytest.mark.parametrize("json_output", [False, True])
def test_merge_missing_page_raises_clean_error(notebook, missing, json_output):
    (notebook.root / missing).unlink()

    result = invoke(notebook, "people/alice.md", "people/alice-copy.md", json_output=json_output)

    assert result.exit_code == 1
    if json_output:
        payload = json.loads(result.stdout)
        assert payload["ok"] is False
        assert f"Record not found: {missing}" in payload["data"]
        assert payload["next"].endswith(" search")
    else:
        assert f"Record not found: {missing}" in result.stderr
        assert "Next: co rem" in result.stderr and " search" in result.stderr
    assert not notebook.exists(missing)
    other = "people/alice-copy.md" if missing == "people/alice.md" else "people/alice.md"
    assert notebook.exists(other)
    assert not (notebook.root / ".state/archived/people/alice-copy.md").exists()


def test_merge_page_into_itself_raises_clean_error(notebook):
    before = notebook.read("people/alice.md")

    result = invoke(notebook, "people/alice.md", "people/alice.md")

    assert result.exit_code == 1
    assert "Choose two different pages to merge" in result.stderr
    assert "Traceback" not in result.output
    assert notebook.read("people/alice.md") == before
    assert read_json(state_path(notebook.root, "aliases.json"), {}) == {}


def test_merge_an_alias_of_the_kept_page_raises_clean_error(notebook):
    first = invoke(notebook, "people/alice.md", "people/alice-copy.md")
    assert first.exit_code == 0, first.output
    before = notebook.read("people/alice.md")

    result = invoke(notebook, "people/alice.md", "people/alice-copy.md")

    assert result.exit_code == 1
    assert "Choose two different pages to merge" in result.stderr
    assert notebook.read("people/alice.md") == before


def test_merge_json_output(notebook):
    result = invoke(notebook, "people/alice.md", "people/alice-copy.md", json_output=True)

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload == {
        "ok": True,
        "data": {"from": "people/alice-copy.md", "into": "people/alice.md",
                 "reason": "manual merge", "lines_merged": 1, "relinked": ["people/bob.md"],
                 "archived": ".state/archived/people/alice-copy.md"},
        "next": f"co rem --root {notebook.root} show people/alice.md",
    }
    assert "Next:" not in result.stdout


OLD, KEPT = "people/alice-copy.md", "people/alice.md"


def pages(notebook):
    return {record: notebook.saved(record) for record in notebook.list()}


def test_undo_puts_every_page_back_byte_for_byte(notebook):
    (notebook.root / OLD).write_bytes((notebook.root / OLD).read_bytes().replace(b"\n", b"\r\n"))
    before = pages(notebook)
    assert invoke(notebook, KEPT, OLD).exit_code == 0

    result = invoke(notebook, "--undo", OLD, json_output=True)

    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    assert data == {"restored": OLD, "kept": KEPT, "kept_restored": True, "relinked": ["people/bob.md"],
                    "links_unknown": False}
    assert pages(notebook) == before
    assert read_json(state_path(notebook.root, "aliases.json"), {}) == {}


def test_undo_keeps_what_was_written_after_the_merge(notebook):
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    notebook.write(KEPT, notebook.read(KEPT).replace("- Led the launch. [1]", "- Led the launch in May. [1]"))
    notebook.write("people/bob.md", notebook.read("people/bob.md") + "- New line.\n")
    later = notebook.read(KEPT)

    result = invoke(notebook, "--undo", OLD, json_output=True)

    assert json.loads(result.stdout)["data"]["kept_restored"] is False
    assert notebook.read(KEPT) == later
    assert notebook.read("people/bob.md").endswith("- [Alice](./alice-copy.md) helped.\n- New line.\n")


def test_undo_of_a_middle_page_takes_its_own_aliases_back(notebook):
    notebook.write("people/al.md", "# Al\n\n## History\n- Wrote once.\n")
    assert invoke(notebook, OLD, "people/al.md").exit_code == 0
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    assert invoke(notebook, "--undo", OLD).exit_code == 0

    table = read_json(state_path(notebook.root, "aliases.json"), {})
    assert {record: entry["into"] for record, entry in table.items()} == {"people/al.md": OLD}


def test_a_merge_made_before_undo_existed_still_gives_the_page_back(notebook):
    before = notebook.saved(OLD)
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    state_path(notebook.root, f"merge-undo/{OLD}.json").unlink()

    data = json.loads(invoke(notebook, "--undo", OLD, json_output=True).stdout)["data"]

    assert notebook.saved(OLD) == before
    assert (data["kept_restored"], data["links_unknown"]) == (False, True)


def test_an_undone_pair_is_never_judged_again(notebook):
    from connectonion.rem.same_person import ADDRESS_TIE, VERDICTS, _due
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    assert invoke(notebook, "--undo", OLD).exit_code == 0

    verdict = read_json(state_path(notebook.root, VERDICTS), {})[f"{OLD}|{KEPT}"]
    assert _due(notebook.root, verdict, ADDRESS_TIE + "alice@example.org") is False


def test_undo_refuses_when_the_old_name_is_a_page_again(notebook):
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    notebook.write(OLD, "# Alice copy\n\n## History\n- Mapped again.\n")

    result = invoke(notebook, "--undo", OLD)

    assert result.exit_code == 1 and "exists again" in result.stderr
    assert "Mapped again" in notebook.read(OLD)


def test_undo_refuses_a_page_never_merged_and_a_project(notebook):
    assert "nothing to undo" in invoke(notebook, "--undo", "people/bob.md").stderr
    for name in ("one", "two"):
        notebook.write(f"projects/{name}.md", f"# {name}\n\n## History\n- Started.\n")
    assert invoke(notebook, "projects/one.md", "projects/two.md").exit_code == 0
    assert "Only people merges can be undone" in invoke(notebook, "--undo", "projects/two.md").stderr


@pytest.mark.parametrize("args", [(), (KEPT,), (KEPT, "--undo", OLD)])
def test_merge_names_the_two_forms_when_the_pages_do_not_fit(notebook, args):
    result = invoke(notebook, *args)
    assert result.exit_code == 2 and "co rem merge" in result.output


def test_an_undo_cut_short_is_finished_by_running_it_again(notebook, monkeypatch):
    from connectonion.rem import same_person
    before = pages(notebook)
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    with monkeypatch.context() as cut:
        cut.setattr(same_person, "keep_apart", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt))
        invoke(notebook, "--undo", OLD)
    assert OLD in read_json(state_path(notebook.root, "aliases.json"), {})

    data = json.loads(invoke(notebook, "--undo", OLD, json_output=True).stdout)["data"]

    assert data["kept_restored"] is True and pages(notebook) == before
    assert read_json(state_path(notebook.root, "aliases.json"), {}) == {}


@pytest.mark.parametrize("old_first", [True, False])
def test_undo_identical_links_restores_the_right_team(notebook, old_first):
    record = "people/bob.md"
    first, second = (OLD, KEPT) if old_first else (KEPT, OLD)
    note = (f"# Bob\n\n## Team A\n- [Alice](./{Path(first).name}) helped.\n"
            f"## Team B\n- [Alice](./{Path(second).name}) helped.\n")
    notebook.write(record, note)
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    assert invoke(notebook, "--undo", OLD).exit_code == 0
    assert notebook.read(record) == note


def test_undo_leaves_edited_duplicate_links_alone(notebook):
    record = "people/bob.md"
    note = "# Bob\n\n## A\n- [Alice](./alice.md) helped.\n## B\n- [Alice](./alice-copy.md) helped.\n"
    notebook.write(record, note)
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    newer = notebook.read(record).replace("## B", "## New team")
    notebook.write(record, newer)
    result = invoke(notebook, "--undo", OLD, json_output=True)
    assert notebook.read(record) == newer
    assert json.loads(result.stdout)["data"]["links_unknown"] is True


def test_retry_old_undo_with_no_original_positions_keeps_other_teams_link(notebook):
    record = "people/bob.md"
    before = "# Bob\n\n## A\n- [Alice](./alice.md) helped.\n## B\n- [Alice](./alice-copy.md) helped.\n"
    notebook.write(record, before)
    assert invoke(notebook, KEPT, OLD).exit_code == 0
    receipt = state_path(notebook.root, f"merge-undo/{OLD}.json")
    data = read_json(receipt, {})
    data.pop("digests")
    data["lines"][record] = [line[:2] for line in data["lines"][record]]
    receipt.write_text(json.dumps(data))
    notebook.write(record, before)  # interrupted after restoring the link and before dropping the alias
    result = invoke(notebook, "--undo", OLD, json_output=True)
    assert notebook.read(record) == before
    assert json.loads(result.stdout)["data"]["links_unknown"] is True
