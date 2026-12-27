"""`co project show` and `find`: where a project stands, what needs attention, and looking things up."""
from datetime import datetime
import json
from pathlib import Path
import subprocess

import pytest

from connectonion.rem import project_find, project_log, project_state, task_records
from connectonion.rem.files import Notebook, RemError, state_path, write_json

KILN = "projects/kiln.md"
MARA, FERN, CODING = "people/mara.md", "people/fern.md", "bots/coding.md"
TASK = "t-01KD0000000000000000000001"
QUIET_TASK = {"title": "Fire the kiln", "owner": CODING, "due": "unknown"}


@pytest.fixture
def book(tmp_path, monkeypatch):
    ids = iter(f"t-01KD{number:022d}" for number in range(1, 99))
    monkeypatch.setattr(task_records, "_new_id", lambda: next(ids))
    on(monkeypatch, "2026-12-24")
    return tmp_path


def on(monkeypatch, day):
    moment = datetime.fromisoformat(day + "T09:00:00+00:00")
    monkeypatch.setattr(project_log, "now", lambda: moment)
    monkeypatch.setattr(project_state, "today", lambda: moment.date())


def start(root, *tasks, at="2026-12-23", record=KILN, **fields):
    """A project of Mara's with nothing wrong, except for what is passed."""
    sent = {"name": "Kiln", "goal": "It fires.", "members": [{"who": MARA, "role": "owner"}], **fields}
    readings = sent.pop("readings", [])
    project_log.put(root, {"project": record, "at": f"{at}T09:00:00Z", "who": "codex", "text": "Started.", "set": sent,
                           "tasks": list(tasks), "readings": readings})
    return record


def later(root, at, **fields):
    project_log.put(root, {"project": KILN, "at": f"{at}T09:00:00Z", "who": "claude-code", "text": "More.", **fields})


def attention(root):
    return project_state.show(root, KILN)["attention"]


# ----------------------------------------------------------------- what needs attention

@pytest.mark.parametrize("task, what, do", [
    ({"due": "2026-12-21", "owner": CODING}, "is 3 days late.", "Finish it, or send a new date with the reason."),
    ({"due": "2026-12-24", "owner": MARA}, "is due today.", "Finish it, or send a new date with the reason. Ask people/mara.md about it."),
    ({"due": "2026-12-25", "owner": FERN}, "is due in 1 day.",
     "Finish it, or send a new date with the reason. To remind people/fern.md, ask people/mara.md first."),
    ({"due": "2026-12-31", "owner": CODING}, "is due in 7 days.", "Finish it, or send a new date with the reason."),
    ({"due": "2027-03-01", "owner": CODING, "blocked": "No gas."}, "is blocked since 2026-12-23: No gas.", "Look for another way forward."),
    ({"owner": CODING}, "has no date, so it can never show as late.", 'Send its date, or "unknown" if nobody set one.'),
    ({"due": "unknown"}, "has no owner, so nobody will do it.", 'Send who does it, or "unknown" if you looked and found nobody.'),
])
def test_a_task_is_listed_with_what_is_wrong_and_what_to_do(book, task, what, do):
    start(book, {"title": "Fire the kiln", **task})
    item, = attention(book)
    assert (item["task"], item["what"], item["do"]) == (TASK, f'"Fire the kiln" {what}', do)


@pytest.mark.parametrize("task", [
    {"due": "2027-01-01", "owner": CODING}, {"due": "unknown", "owner": "unknown"}, {"status": "idea"},
    {"status": "done", "due": "2026-12-01"}, {"status": "ignored", "due": "2026-12-01"}])
def test_nothing_is_listed_for_a_task_that_is_fine_over_or_only_an_idea(book, task):
    start(book, {"title": "Fire the kiln", **task})
    assert attention(book) == [] and project_state.show(book, KILN)["health"] == "on_track"


def test_the_day_a_task_was_blocked_comes_from_its_history(book):
    start(book, {**QUIET_TASK, "blocked": "No gas"}, at="2026-12-10")
    later(book, "2026-12-15", tasks=[{"id": TASK, "blocked": "Still no gas"}])
    assert "blocked since 2026-12-10: Still no gas." in attention(book)[0]["what"]
    later(book, "2026-12-16", tasks=[{"id": TASK, "blocked": None}])
    later(book, "2026-12-20", tasks=[{"id": TASK, "blocked": "The door is stuck"}])
    assert "blocked since 2026-12-20: The door is stuck." in attention(book)[0]["what"]


def test_someone_who_waits_more_than_two_weeks_is_named(book, monkeypatch):
    start(book, {**QUIET_TASK, "about": [CODING, FERN]}, at="2026-12-10")
    later(book, "2026-12-23")
    assert attention(book) == []                            # exactly 14 days
    on(monkeypatch, "2026-12-25")
    assert attention(book) == [{"task": TASK, "what": 'people/fern.md has waited for "Fire the kiln" since 2026-12-10, 15 days.',
                                "do": "Move it forward, or give it a date. To remind people/fern.md, ask people/mara.md first."}]
    assert project_state.show(book, KILN)["health"] == "at_risk"


@pytest.mark.parametrize("better, values, listed", [
    ("lower", (18, 31), True), ("lower", (31, 18), False), ("higher", (31, 18), True), ("higher", (18, 18), False)])
def test_a_number_that_moves_away_from_its_target_is_listed(book, better, values, listed):
    start(book, targets=[{"metric": "Cracks", "value": 10, "better": better}], readings=[
        {"metric": "Cracks", "value": value, "day": f"2026-12-{day}"} for value, day in zip(values, (20, 23))])
    whats = [item["what"] for item in attention(book)]
    assert whats == ([f"Cracks went from {values[0]} to {values[1]}, away from its target of 10."] if listed else [])


def test_two_weeks_without_news_or_a_measurement_are_listed(book):
    start(book, at="2026-12-10", targets=[{"metric": "Cracks", "value": 1, "better": "lower"},
                                          {"item": "Door", "metric": "Heat", "value": 5, "better": "higher"}],
          readings=[{"metric": "Cracks", "value": 4, "day": "2026-12-09"}])
    assert [item["what"] for item in attention(book)] == [
        "Cracks was last measured on 2026-12-09, 15 days ago.", "No update since 2026-12-10, 14 days ago.",
        "Door, Heat has a target and was never measured."]
    assert attention(book)[2]["send"] == {"readings": [{"item": "Door", "metric": "Heat", "value": "NUMBER", "day": "YYYY-MM-DD"}]}


def test_the_most_pressing_five_are_listed_in_order(book):
    start(book, {"title": "No date", "owner": CODING}, {**QUIET_TASK, "title": "Stuck", "blocked": "No gas"},
          {"title": "Soon", "owner": CODING, "due": "2026-12-28"}, {"title": "Late", "owner": CODING, "due": "2026-12-20"},
          {"title": "Nothing"}, due="2026-12-26")
    assert [item["what"].split('"')[1] if "task" in item else "project" for item in attention(book)] == [
        "Late", "project", "Soon", "Stuck", "No date"]


def test_a_paused_project_asks_for_nothing(book):
    start(book, {"title": "Late", "due": "2026-12-01"}, status="paused")
    assert attention(book) == [] and project_state.active(book) == []


# ----------------------------------------------------------------- health

@pytest.mark.parametrize("fields, health", [
    ({}, "on_track"), ({"due": "2026-12-20"}, "off_track"), ({"due": "2026-12-31"}, "at_risk"), ({"due": "2027-01-01"}, "on_track"),
    ({"at": "2026-11-24"}, "on_track"), ({"at": "2026-11-23"}, "quiet"), ({"status": "dropped"}, None)])
def test_health_is_worked_out(book, fields, health):
    start(book, **fields)
    assert project_state.show(book, KILN)["health"] == health


@pytest.mark.parametrize("issue, health", [
    ({"labels": [{"name": "bug"}]}, "at_risk"), ({"labels": []}, "on_track"),
    ({"labels": [], "milestone": {"dueOn": "2026-12-20T00:00:00Z"}}, "off_track")])
def test_health_uses_the_github_issues_rem_read_last(book, issue, health):
    start(book, resources=[{"name": "Kiln", "url": "https://github.com/fernhill/kiln.git", "kind": "repo"}])
    write_json(state_path(book, "code/fernhill__kiln/repository.json"), {"issues": [
        {"url": "https://github.com/fernhill/kiln/issues/3", "title": "Cracks", "state": "OPEN", "updatedAt": "2026-12-22T00:00:00Z", **issue}]})
    assert project_state.show(book, KILN)["health"] == health


# ----------------------------------------------------------------- which project, and how much of it

def test_a_project_is_found_by_its_page_its_short_name_or_its_name(book):
    start(book, name="The big kiln")
    for name in (KILN, "kiln", "Kiln", "the big kiln"):
        assert project_state.resolve(book, name) == KILN
    with pytest.raises(RemError, match="Did you mean projects/kiln.md?"):
        project_state.resolve(book, "kilns")
    start(book, record="projects/other.md", name="kiln")
    with pytest.raises(RemError, match="2 projects are called"):
        project_state.resolve(book, "kiln")


def test_a_project_page_without_updates_is_named(book):
    (book / "projects").mkdir()
    Notebook(book).write("projects/oven.md", "# Oven\n")
    with pytest.raises(RemError, match="`co rem show projects/oven.md`"):
        project_state.resolve(book, "oven")


def test_the_folder_you_are_in_names_its_project(book, tmp_path_factory):
    repo, shots = tmp_path_factory.mktemp("repo"), tmp_path_factory.mktemp("shots of it")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/Fernhill/kiln.git"], check=True)
    (repo / "src").mkdir()
    start(book, resources=[{"name": "Kiln", "url": "https://github.com/fernhill/kiln", "kind": "repo"}])
    start(book, record="projects/shots.md", name="Shots", resources=[
        {"name": "Shots", "url": shots.as_uri(), "kind": "folder", "device": "devices/mac.md"}])
    assert project_state.here(book, repo / "src") == [KILN]
    assert project_state.here(book, shots) == ["projects/shots.md"]
    assert project_state.here(book, shots.parent) == []


def test_old_closed_tasks_and_readings_are_left_out_with_the_command_that_finds_them(book):
    start(book, *({"title": f"Task {number}", "status": "done"} for number in range(12)), QUIET_TASK,
          readings=[{"metric": "Cracks", "value": number, "day": f"2026-12-{number:02}"} for number in range(1, 15)])
    shown = project_state.show(book, KILN)
    assert len(shown["tasks"]) == 11 and [row["value"] for row in shown["readings"]] == list(range(5, 15))
    assert shown["older"]["tasks"].startswith("2 closed: co project ") and shown["older"]["readings"].startswith("4: co project ")
    assert project_state.counted(project_log.tasks(book, KILN)) == "12 of 13 done"


def test_every_active_project_is_listed_with_what_needs_attention(book):
    start(book, {"title": "Late", "owner": CODING, "due": "2026-12-20"})
    start(book, record="projects/over.md", name="Over", status="done")
    row, = project_state.active(book)
    assert (row["project"], row["health"], len(row["attention"])) == (KILN, "off_track", 1)


def test_no_notebook_has_no_projects(tmp_path):
    assert project_state.active(tmp_path / "none") == [] and project_state.here(tmp_path / "none", tmp_path) == []


# ----------------------------------------------------------------- find

@pytest.fixture
def full(book):
    (book / "principles").mkdir()
    Notebook(book).write("principles/measure-twice.md", "# Measure twice\n\nThe glaze taught us.\n")
    start(book, {"title": "Mix the GLAZE", "owner": FERN, "due": "2026-12-28", "context": [{"note": "Lin has the recipe."}]},
          {**QUIET_TASK, "status": "idea"}, resources=[{"name": "Glaze notes", "url": "https://docs.example/9", "kind": "doc"}],
          readings=[{"metric": "Glaze left", "value": 3, "day": "2026-12-01"}])
    later(book, "2026-12-24", decisions=[{"title": "Which glaze", "text": "The blue one.", "why": "It holds."}])
    start(book, {"title": "Glaze the oven"}, record="projects/oven.md", name="Oven")
    task_records.create(book, "A glaze task of no project")
    return book


def found(root, words="", **filters):
    return [(row["in"], row.get("title") or row.get("text") or row.get("page") or row.get("name") or row.get("metric"))
            for row in project_find.find(root, words, **filters)["results"]]


def test_find_looks_in_everything_rem_saved_about_projects(full):
    assert found(full, "glaze") == [
        ("tasks", "Mix the GLAZE"), ("tasks", "Glaze the oven"), ("readings", "Glaze left"), ("resources", "Glaze notes"),
        ("decisions", "Which glaze"), ("principles", "Measure twice")]
    assert found(full, "lin has the") == [("tasks", "Mix the GLAZE")]
    assert found(full, "nothing like it") == []


@pytest.mark.parametrize("filters, rows", [
    ({"project": KILN, "words": "glaze", "kind": "tasks"}, [("tasks", "Mix the GLAZE")]),
    ({"status": "idea"}, [("tasks", "Fire the kiln")]),
    ({"owner": FERN}, [("tasks", "Mix the GLAZE")]),
    ({"kind": "readings", "since": "2026-12-02"}, []),
    ({"kind": "updates", "since": "2026-12-24"}, [("updates", "More.")]),
    ({"kind": "decisions", "project": "projects/oven.md"}, []),
    ({"kind": "decisions", "project": KILN}, [("decisions", "Which glaze")])])
def test_find_only_filters_without_words(full, filters, rows):
    assert found(full, filters.pop("words", ""), **filters) == rows


@pytest.mark.parametrize("filters, says", [
    ({}, "Name the words"), ({"kind": "pages"}, "--in takes tasks"), ({"status": "late"}, "--status takes idea"),
    ({"since": "last week"}, "--since takes a day"), ({"kind": "readings", "owner": FERN}, "--owner looks only in tasks")])
def test_find_says_what_a_filter_takes(full, filters, says):
    with pytest.raises(RemError, match=says):
        project_find.find(full, "", **filters)


def test_a_result_says_how_to_open_it_and_a_task_opens_with_its_history(full):
    row = project_find.find(full, "Mix the glaze")["results"][0]
    assert row["open"].startswith("co project --root ") and row["open"].endswith(f"find {row['id']}")
    task = project_find.one_task(full, row["id"])
    assert (task["project"], task["owner"], len(task["history"])) == (KILN, FERN, 2)
    decision = project_find.find(full, "blue one", kind="decisions")["results"][0]
    assert decision["projects"] == [KILN] and decision["open"].endswith("show decisions/which-glaze.md")


def test_the_usual_notebook_needs_no_root_in_a_command(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert project_state.command(tmp_path / ".co/rem", "rem", "show", "decisions/a.md") == "co rem show decisions/a.md"


def test_many_results_are_cut_and_the_reply_says_so(book):
    start(book, *({"title": f"Task {number}"} for number in range(60)))
    result = project_find.find(book, "", kind="tasks")
    assert (result["found"], len(result["results"])) == (60, 50) and result["more"].startswith("10 more.")
    assert json.dumps(result)
