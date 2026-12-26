"""`co rem investigate PAGE` and its steps: --enrich, --insights, --deepen, --quick, --rewrite, --undo (#3105, #4165).

The model is replaced at the module boundary (investigate.investigate,
muse.enrich and muse.muse); everything between the parser and the page is the real CLI.
"""

import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import page_versions
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook

PAGE = "people/avery.md"
BEFORE = ("# Avery Lin\n\n## Who they are\n- Avery leads design. [1]\n\n## Sources\n- [1] gmail:aaaaaaaaaaaa\n\n"
          "Investigation: investigated 2026-09-02 (gmail)\n")
APPENDED = BEFORE.replace("- Avery leads design. [1]", "- Avery leads design. [1]\n- Avery joined the board. [2]")


def invoke(root, *args):
    return CliRunner().invoke(app, ["rem", "--root", str(root), "--json", *args])


def _notebook(tmp_path, monkeypatch, calls):
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write(PAGE, BEFORE)

    def investigate(root, record, *args, mode="", **kwargs):
        calls.append(("investigate", mode))
        Notebook(root).write(record, APPENDED if mode != "rewrite" else "# Avery Lin\n\nRewritten whole.\n")
        return {"changed": [record], "usage": None, "mode": "write" if mode == "rewrite" else "append"}

    def enrich(root, record, *, runner=None, stage_progress=None):
        calls.append(("enrich", ""))
        return {"record": record, "changed": [], "page_chars": [1, 1], "report": "- open | a lead", "usage": None}
    monkeypatch.setattr("connectonion.rem.investigate.investigate", investigate)
    def muse(root, record, *, runner=None, stage_progress=None):
        calls.append(("muse", ""))
        return {"record": record, "changed": [], "page_chars": [1, 1], "report": "- one insight", "usage": None}
    monkeypatch.setattr("connectonion.rem.muse.enrich", enrich)
    monkeypatch.setattr("connectonion.rem.muse.muse", muse)
    return root


def test_page_alone_appends_without_the_web_step(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    for extra in ([], ["--quick"]):
        calls.clear()
        result = invoke(root, "investigate", PAGE, *extra)
        assert result.exit_code == 0, result.output
        assert calls == [("investigate", "")]


def test_enrich_runs_after_the_append_and_the_old_command_says_it_moved(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    result = invoke(root, "investigate", PAGE, "--enrich")
    assert result.exit_code == 0, result.output
    assert calls == [("investigate", ""), ("enrich", "")]
    assert json.loads(result.stdout)["data"]["enrich"]["leads"] == "- open | a lead"
    calls.clear()
    moved = CliRunner().invoke(app, ["rem", "--root", str(root), "enrich", PAGE])
    assert moved.exit_code == 0, moved.output
    assert calls == [("investigate", ""), ("enrich", "")]
    assert "co rem investigate KIND NAME --enrich" in moved.output  # kind first, then name (#3140)


def test_enrich_still_runs_when_there_is_nothing_new_to_append(tmp_path, monkeypatch):
    from connectonion.rem.investigate import NothingNew
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)

    def nothing(root, record, *args, mode="", **kwargs):
        calls.append(("investigate", mode))
        raise NothingNew("Nothing new for Avery Lin since 2026-09-02.")
    monkeypatch.setattr("connectonion.rem.investigate.investigate", nothing)
    result = invoke(root, "investigate", PAGE, "--enrich")
    assert result.exit_code == 0, result.output
    assert calls == [("investigate", ""), ("enrich", "")]


def test_a_rewrite_that_lost_a_source_waits_until_accepted_and_can_be_undone(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    result = invoke(root, "investigate", PAGE, "--rewrite")
    assert result.exit_code == 0, result.output
    assert calls == [("investigate", "rewrite")]
    said = json.loads(result.stdout)
    assert said["data"]["rewrite"]["lost"] == ["Dropped source id the page had: gmail:aaaaaaaaaaaa"]
    assert said["next"].endswith(f"investigate {PAGE} --accept-rewrite")
    assert Notebook(root).read(PAGE) == BEFORE
    assert page_versions.waiting_rewrite(root, PAGE)
    accepted = invoke(root, "investigate", PAGE, "--accept-rewrite")
    assert accepted.exit_code == 0, accepted.output
    assert Notebook(root).read(PAGE).startswith("# Avery Lin\n\nRewritten whole.")
    undone = invoke(root, "investigate", PAGE, "--undo")
    assert undone.exit_code == 0, undone.output
    assert Notebook(root).read(PAGE) == BEFORE


def test_an_append_can_be_undone_and_a_discarded_draft_is_gone(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    assert invoke(root, "investigate", PAGE).exit_code == 0
    assert Notebook(root).read(PAGE) == APPENDED
    assert invoke(root, "investigate", PAGE, "--undo").exit_code == 0
    assert Notebook(root).read(PAGE) == BEFORE
    assert invoke(root, "investigate", PAGE, "--rewrite").exit_code == 0
    assert invoke(root, "investigate", PAGE, "--discard-rewrite").exit_code == 0
    assert page_versions.waiting_rewrite(root, PAGE) is None
    refused = invoke(root, "investigate", PAGE, "--accept-rewrite")
    assert refused.exit_code != 0 and "No rewrite draft" in refused.output


def test_the_page_steps_need_one_page(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    for flag in ("--enrich", "--rewrite", "--undo", "--accept-rewrite"):
        result = invoke(root, "investigate", "people", flag)
        assert result.exit_code != 0 and "one page" in result.output, (flag, result.output)
    assert calls == []


def test_insights_runs_last_and_the_old_command_studies_the_page_alone(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    result = invoke(root, "investigate", PAGE, "--insights")
    assert result.exit_code == 0, result.output
    assert calls == [("investigate", ""), ("muse", "")]
    assert json.loads(result.stdout)["data"]["insights"] == {
        "changed": "no", "page_chars": "1 -> 1", "result": "- one insight"}
    calls.clear()
    assert invoke(root, "investigate", PAGE, "--insights", "--enrich").exit_code == 0
    assert calls == [("investigate", ""), ("enrich", ""), ("muse", "")]
    calls.clear()
    old = invoke(root, "muse", "avery")
    assert old.exit_code == 0, old.output
    assert calls == [("muse", "")]
    assert json.loads(old.stdout)["data"] == {"page": PAGE, "changed": "no", "page_chars": "1 -> 1", "result": "- one insight"}
    assert f"`co rem muse` is now `co rem --root {root} investigate {PAGE} --insights`" in old.stderr


def test_a_later_step_that_fails_leaves_the_append_and_its_undo(tmp_path, monkeypatch):
    from connectonion.rem.files import RemError
    root = _notebook(tmp_path, monkeypatch, [])

    def fail(*args, **kwargs):
        raise RemError("the study failed")
    monkeypatch.setattr("connectonion.rem.muse.muse", fail)
    assert invoke(root, "investigate", PAGE, "--insights").exit_code == 1
    assert Notebook(root).read(PAGE) == APPENDED
    assert invoke(root, "investigate", PAGE, "--undo").exit_code == 0
    assert Notebook(root).read(PAGE) == BEFORE


def test_deepen_is_the_round_the_old_command_ran(tmp_path, monkeypatch):
    slots = []

    def slot(root, *, records=None, pages=None, stage=None, say=None):
        slots.append((records, pages))
        return {"rounds": [], "picked": [], "stopped": "", "left": 0}
    root = _notebook(tmp_path, monkeypatch, [])
    monkeypatch.setattr("connectonion.rem.depth.slot", slot)
    for new, old, said in [(["all", "--deepen"], ["deepen"], "all --deepen"),
                           (["all", "--deepen", "--limit", "2"], ["deepen", "--pages", "2"], "all --deepen --limit 2"),
                           ([PAGE, "--deepen"], ["deepen", "avery"], f"{PAGE} --deepen")]:
        slots.clear()
        now, before = invoke(root, "investigate", *new), invoke(root, *old)
        assert now.exit_code == before.exit_code == 0, now.output + before.output
        assert slots[0] == slots[1] and now.stdout == before.stdout
        assert "is now" not in now.stderr
        assert f"`co rem deepen` is now `co rem --root {root} investigate {said}`" in before.stderr


@pytest.mark.parametrize("words, said", [
    (["people", "--deepen"], "--deepen needs one page or all"),
    (["--deepen"], "--deepen needs one page or all"),
    (["all", "--deepen", "--list"], "--deepen does not take --list"),
    ([PAGE, "--deepen", "--enrich"], "--deepen does not take --enrich"),
    ([PAGE, "--deepen", "--limit", "1"], "--deepen does not take --limit"),
    (["people", "--insights"], "--insights needs one page"),
    (["skills/catalog/x.md", "--insights"], "--insights applies to people, orgs and projects pages"),
    ([PAGE, "--rewrite", "--insights"], "--rewrite works alone"),
])
def test_a_step_that_does_not_fit_is_refused_before_any_work(tmp_path, monkeypatch, words, said):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    Notebook(root).write("skills/catalog/x.md", "# X\n")
    result = invoke(root, "investigate", *words)
    assert result.exit_code == 1 and said in json.loads(result.stdout)["data"], result.output
    assert calls == [] and Notebook(root).read(PAGE) == BEFORE


def test_a_person_the_map_did_not_find_gets_a_page_and_is_investigated(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    unknown = invoke(root, "investigate", "person", "Mei Lin")
    assert unknown.exit_code == 1 and "--email ADDRESS" in json.loads(unknown.stdout)["data"]
    assert calls == [] and not Notebook(root).exists("people/mei-lin.md")
    made = invoke(root, "investigate", "person", "Mei Lin", "--email", "mei@harbourlabs.example")
    assert made.exit_code == 0, made.output
    assert calls == [("investigate", "")] and Notebook(root).exists("people/mei-lin.md")


def test_the_words_that_start_a_page_leave_an_existing_one_alone_and_stub_only_makes_it(tmp_path, monkeypatch):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    assert invoke(root, "investigate", "person", "Avery Lin", "--email", "new@example.org").exit_code == 0
    assert Notebook(root).read(PAGE) == APPENDED and Notebook(root).list("people") == [PAGE]
    calls.clear()
    old = invoke(root, "stub", "org", "Harbour Labs", "--domain", "harbourlabs.example")
    assert old.exit_code == 0 and calls == [], old.output
    assert json.loads(old.stdout)["data"] == {"record": "orgs/harbour-labs.md", "created": True}
    assert "investigate org 'Harbour Labs' --domain harbourlabs.example`" in old.stderr


@pytest.mark.parametrize("words", [["person", "Avery Lin", "--domain", "x.example"], ["people", "--email", "a@x.example"],
                                   ["project", "Tide", "--person", "people/avery.md"]])
def test_a_word_that_starts_another_kind_of_page_is_refused(tmp_path, monkeypatch, words):
    calls = []
    root = _notebook(tmp_path, monkeypatch, calls)
    result = invoke(root, "investigate", *words)
    assert result.exit_code == 1 and "goes with one" in json.loads(result.stdout)["data"] and calls == []


def test_a_rewrite_that_keeps_every_source_is_saved_and_undo_brings_the_old_page_back(tmp_path, monkeypatch):
    """#4165: work that stays in the notebook asks nobody, and can be taken back."""
    root = _notebook(tmp_path, monkeypatch, [])
    shorter = BEFORE.replace("- Avery leads design. [1]", "- Leads design. [1]")

    def rewrite(root, record, *args, mode="", **kwargs):
        Notebook(root).write(record, shorter)
        return {"changed": [record], "usage": None, "mode": "write"}
    monkeypatch.setattr("connectonion.rem.investigate.investigate", rewrite)
    result = invoke(root, "investigate", PAGE, "--rewrite")
    assert result.exit_code == 0, result.output
    said = json.loads(result.stdout)
    assert said["data"]["rewrite"]["saved"] is True and said["next"].endswith(f"show {PAGE}")
    assert Notebook(root).read(PAGE) == shorter and page_versions.waiting_rewrite(root, PAGE) is None
    assert invoke(root, "investigate", PAGE, "--undo").exit_code == 0
    assert Notebook(root).read(PAGE) == BEFORE
