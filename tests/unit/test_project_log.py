"""`co project update`: one update saves everything or nothing (rem/project_log.py, rem/project_form.py)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
from datetime import date, datetime
import json
from pathlib import Path
import sqlite3

import pytest

from connectonion.rem import notebook_db, project_form, project_log, project_state, task_db, task_questions, task_records
from connectonion.rem.files import Notebook, RemError, maintenance_lock

EXAMPLES = Path(__file__).parents[1] / "fixtures" / "project_updates"
SEARCH, LANTERN = "projects/harbour-search.md", "projects/lantern.md"
IDS = [f"t-01KD{number:022d}" for number in range(1, 20)]
WORKS_TODAY = "principles/promise-only-what-works-today.md"


def example(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def first():
    """The first update of the search project, as `co project update --help` prints it."""
    return copy.deepcopy(project_form.schema()["examples"][0])


def small(project=SEARCH, at="2026-12-15T09:00:00Z", **fields):
    return {"project": project, "at": at, "who": "codex", "text": "Something changed.", **fields}


@pytest.fixture
def book(tmp_path, monkeypatch):
    """An empty notebook on December 24, whose new tasks take the IDs of the examples."""
    ids = iter(IDS)
    monkeypatch.setattr(task_records, "_new_id", lambda: next(ids))
    at(monkeypatch, "2026-12-24T09:00:00+00:00")
    principle(tmp_path, WORKS_TODAY, "Promise only what works today", "Say only what works today.")
    return tmp_path


def principle(root, page, title, says):
    (root / page).parent.mkdir(exist_ok=True)
    (root / page).write_text(f"# {title}\n\n{says}\n", encoding="utf-8")


def at(monkeypatch, moment):
    moment = datetime.fromisoformat(moment)
    monkeypatch.setattr(project_log, "now", lambda: moment)
    monkeypatch.setattr(project_state, "today", lambda: moment.date())


def refused(root, update):
    """The message, after checking that the notebook is as it was."""
    before = saved(root)
    with pytest.raises(RemError) as error:
        project_log.put(root, update)
    assert saved(root) == before
    assert str(error.value).startswith("Nothing was saved.")
    return str(error.value)


def saved(root):
    pages = {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
             for kind in project_log.LINKS for path in (root / kind).glob("*.md")}
    return project_log.updates(root), project_log.states(root), project_log.tasks(root), pages


# ----------------------------------------------------------------- the examples of the design

def test_the_search_project_ends_up_as_its_example_says(book, monkeypatch):
    project_log.put(book, first())
    at(monkeypatch, "2026-12-21T16:31:00+00:00")
    assert project_state.reply(book, project_log.put(book, example("progress"))) == example("reply")
    at(monkeypatch, "2026-12-24T09:00:00+00:00")
    shown = project_state.show(book, SEARCH)
    assert shown == example("show")
    assert list(shown) == list(example("show"))      # what needs attention comes before the details
    assert task_db.verify(book) == {"tasks": 4, "changes": 8}


def test_the_code_project_starts_with_unknown_parts_and_a_blocked_task(book):
    page = "principles/no-config-files-for-new-writers.md"
    assert f"There is no {page}" in refused(book, example("code"))
    principle(book, page, "No config files for new writers", "Defaults come first.")
    project_log.put(book, example("code"))
    shown = project_state.show(book, LANTERN)
    assert (shown["due"], shown["targets"], shown["health"]) == ("unknown", "unknown", "at_risk")
    assert [item["what"] for item in shown["attention"]] == [
        '"Fix the Windows build" is blocked since 2026-12-22 and due in 5 days: The Windows test machine is offline.']
    assert shown["principles"] == [{"page": page, "says": "Defaults come first."}]


def test_a_new_decision_is_a_page_that_says_who_wrote_it_and_from_what(book):
    project_log.put(book, first())
    project_log.put(book, example("progress"))
    assert Notebook(book).read("decisions/where-the-guides-go-main-site-or-a-separate-blog.md") == (
        "# Where the guides go: main site or a separate blog\n\n"
        "On the main site. \"Put the guides where we need the help.\" [1]\n\n"
        "## Why\nIt is the one still off the first page.\n\n"
        "## Sources\n- [1] claude-code:session-b — written by claude-code, 2026-12-21; "
        "originating page: `projects/harbour-search.md`.\n")


# ----------------------------------------------------------------- saving

def test_the_same_update_twice_changes_nothing_and_gives_the_ids_again(book):
    made = project_log.put(book, first())
    before = saved(book)
    again = project_log.put(book, json.loads(json.dumps(first(), sort_keys=True)))
    assert saved(book) == before
    assert (made["new"], again["new"], again["created"]) == (True, False, made["created"])
    assert "Nothing changed" in project_state.reply(book, again)["note"]


def test_an_update_that_arrives_late_does_not_replace_a_newer_value(book):
    project_log.put(book, first())
    project_log.put(book, small(at="2026-12-20T09:00:00Z", set={"summary": "Newer.", "due": None},
                                tasks=[{"id": IDS[0], "due": "2026-12-30"}]))
    project_log.put(book, small(at="2026-12-16T09:00:00Z", set={"summary": "Older.", "why": "Late news."},
                                tasks=[{"id": IDS[0], "due": "2026-12-19", "owner": "people/fern.md"}]))
    shown = project_state.show(book, SEARCH)
    assert (shown["summary"], shown["why"], "due" in shown) == ("Newer.", "Late news.", False)
    assert (shown["tasks"][0]["due"], shown["tasks"][0]["owner"]) == ("2026-12-30", "people/fern.md")


def test_of_two_updates_in_one_second_the_one_sent_last_wins(book):
    project_log.put(book, first())
    for value in ("zebra", "ant"):      # history sorts the lines of one second by their text
        project_log.put(book, small(set={"summary": value}, tasks=[{"id": IDS[0], "blocked": value}]))
    shown = project_state.show(book, SEARCH)
    assert (shown["summary"], shown["tasks"][0]["blocked"]) == ("ant", "ant")


def test_a_task_changes_only_where_the_update_says_so(book):
    project_log.put(book, first())
    project_log.put(book, small(tasks=[{"id": IDS[1], "status": "doing", "about": ["people/lin.md"],
                                        "context": [{"note": "Ask \"Lin\" · today"}]}]))
    task = project_state.task_view(task_records.read(book, IDS[1]))
    assert (task["status"], task["due"], task["about"]) == ("doing", "2026-12-28", ["people/mara.md", "people/lin.md"])
    assert task["context"][-1] == {"note": "Ask \"Lin\" · today"} and len(task["context"]) == 3
    project_log.put(book, small(at="2026-12-16T09:00:00Z", tasks=[{"id": IDS[1], "blocked": "Waiting"}]))
    project_log.put(book, small(at="2026-12-17T09:00:00Z", tasks=[{"id": IDS[1], "blocked": None}]))
    assert "blocked" not in task_records.read(book, IDS[1])
    project_log.put(book, small(at="2026-12-18T09:00:00Z", tasks=[{"id": IDS[1], "status": "ignored"}]))
    assert task_records.read(book, IDS[1])["status"] == "ignored"


def test_a_page_to_read_first_is_cited_as_it_is_now(book):
    (book / "people").mkdir()
    Notebook(book).write("people/fern.md", "# Fern\n")
    with maintenance_lock(book):        # people pages move into notebook.db, where the update is being saved
        pass
    project_log.put(book, first())
    project_log.put(book, small(tasks=[{"title": "Call Fern", "context": [{"page": "people/fern.md"}, {"page": "the manual"}]}]))
    task = project_log.tasks(book, SEARCH)[-1]
    assert task["context"][0]["items"] == [
        {"page": "people/fern.md", "rev": task_records.page_rev(book, "people/fern.md")}, {"page": "the manual"}]
    assert project_state.task_view(task)["context"] == [{"page": "people/fern.md"}, {"page": "the manual"}]


def test_every_kind_of_status_can_be_set_and_changed_back(book):
    project_log.put(book, first())
    for day, status in enumerate(("idea", "doing", "done", "open", "ignored", "idea", "open"), 15):
        project_log.put(book, small(at=f"2026-12-{day}T09:00:00Z", tasks=[{"id": IDS[0], "status": status}]))
        assert task_records.read(book, IDS[0])["status"] == status
    assert task_db.verify(book)["tasks"] == 2


def test_when_a_page_cannot_be_written_nothing_is_saved(book, monkeypatch):
    project_log.put(book, first())

    def full(self, record, content, **_):
        raise RemError("Nothing was saved. The disk is full.")
    monkeypatch.setattr(Notebook, "write", full)
    assert "disk is full" in refused(book, example("progress"))


def test_updates_sent_at_the_same_time_are_all_saved(book):
    project_log.put(book, first())
    sent = [small(at=f"2026-12-15T09:00:{second:02}Z", tasks=[{"title": f"Task {second}"}]) for second in range(12)]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda update: project_log.put(book, update), sent))
    assert len(project_log.updates(book, SEARCH)) == 13 and len(project_log.tasks(book, SEARCH)) == 14
    assert task_db.verify(book)["tasks"] == 14


def test_progress_is_saved_while_the_night_writes_but_new_pages_wait(book, monkeypatch):
    project_log.put(book, first())
    monkeypatch.setattr(project_log, "WAIT_SECONDS", 0)
    with ThreadPoolExecutor(1) as pool, maintenance_lock(book):
        assert pool.submit(project_log.put, book, small(set={"summary": "Still moving."})).result()["new"]
        assert "Send the same update again" in pool.submit(refused, book, example("progress")).result()


# ----------------------------------------------------------------- what is refused, and what the refusal says

def test_a_new_name_needs_a_name_and_a_goal_and_similar_projects_are_named(book):
    project_log.put(book, first())
    message = refused(book, small("projects/harbor-search.md"))
    assert "needs set.name and set.goal" in message and f"Did you mean {SEARCH}?" in message
    (book / "projects").mkdir(exist_ok=True)
    Notebook(book).write("projects/kiln.md", "# Kiln\n")
    assert "`co rem show projects/kiln.md`" in refused(book, small("projects/kiln.md"))
    assert project_log.put(book, small("projects/kiln.md", set={"name": "Kiln", "goal": "unknown"}))["new"]


def test_a_name_spelled_in_another_case_is_the_same_project(book):
    project_log.put(book, first())
    assert project_log.put(book, small("projects/Harbour-Search.md"))["project"] == SEARCH
    assert list(project_log.states(book)) == [SEARCH]


def test_a_project_cannot_be_done_while_a_task_is_open(book):
    project_log.put(book, first())
    message = refused(book, small(set={"status": "done"}, tasks=[{"id": IDS[0], "status": "done"}]))
    assert f'{IDS[1]} "Get search console access"' in message and IDS[0] not in message
    project_log.put(book, small(set={"status": "done"}, tasks=[
        {"id": IDS[0], "status": "done"}, {"id": IDS[1], "status": "ignored"}, {"title": "A blog", "status": "idea"}]))
    shown = project_state.show(book, SEARCH)
    assert (shown["status"], shown["health"], shown["attention"]) == ("done", None, [])


def test_a_task_belongs_to_one_project(book):
    project_log.put(book, first())
    project_log.put(book, small("projects/kiln.md", set={"name": "Kiln", "goal": "It fires."}))
    assert f"{IDS[0]} belongs to {SEARCH}" in refused(book, small("projects/kiln.md", tasks=[{"id": IDS[0], "status": "done"}]))
    assert f"There is no task {IDS[9]}" in refused(book, small(tasks=[{"id": IDS[9], "status": "done"}]))


def test_a_task_rem_had_already_can_join_a_project(book):
    project_log.put(book, first())
    loose = task_records.create(book, "Answer the hosting question", source=["mail:example-7"], at="2026-12-14T08:00:00Z")
    project_log.put(book, small(tasks=[{"id": loose["id"], "owner": "people/mara.md"}]))
    assert loose["id"] in [task["id"] for task in project_log.tasks(book, SEARCH)]


@pytest.mark.parametrize("change, says", [
    ({"at": "2026-12-24T17:00:00Z"}, "It is 2026-12-24T09:00:00Z in UTC"),         # local time written as UTC
    ({"at": "2026-02-30T09:00:00Z"}, "not a real time"),
    ({"at": "yesterday"}, "in UTC"),
    ({"who": "a · b"}, "Who is writing"),
    ({"text": ""}, "What changed"),
    ({"text": "ghp_" + "a" * 36}, "shaped like a key"),
    ({"project": "projects/../orgs/kiln.md"}, "The project's page"),
    ({"level": "secret"}, "One of: public, personal, sensitive."),
    ({"deadline": "2026-12-28"}, "there is no such field"),
    ({"set": {}}, "Send only what changed"),
    ({"set": {"due": "soon"}}, 'send "unknown" if there is none'),
    ({"set": {"due": "2026-13-01"}}, "set.due"),
    ({"set": {"members": [{"who": "people/mara.md", "role": "Editor"}]}}, "exactly one owner"),
    ({"set": {"resources": [{"name": "Shots", "url": "file:///tmp/shots"}]}}, "set.resources[0].device: missing."),
    ({"set": {"resources": [{"name": "Repo", "url": "git@github.com:fernhill/kiln.git"}]}}, "https://github.com/owner/repo"),
    ({"set": {"resources": [{"name": "Site", "url": "https://a.example", "device": "devices/mac.md"}]}}, "leave this out"),
    ({"set": {"targets": [{"metric": "Clicks", "value": "ten", "better": "higher"}]}}, "set.targets[0].value"),
    ({"tasks": [{"owner": "people/fern.md"}]}, "tasks[0]: send id, or title."),
    ({"tasks": [{"title": "Go", "owner": "fern"}]}, "tasks[0].owner"),
    ({"tasks": [{"title": "Go", "due": True}]}, "tasks[0].due"),
    ({"readings": [{"metric": "Clicks", "value": float("nan"), "day": "2026-12-14"}]}, "readings[0].value"),
    ({"decisions": [{"title": "Where", "text": "Here."}]}, "send page, or title and text and why."),
])
def test_a_refusal_names_the_field_and_says_what_it_is_for(book, change, says):
    project_log.put(book, first())
    assert says in refused(book, {**small(), **change})


def test_what_an_attention_item_shows_as_a_blank_is_refused_unfilled(book):
    project_log.put(book, first())
    project_log.put(book, small(tasks=[{"title": "Write one guide"}]))
    blank = next(item["send"] for item in project_state.show(book, SEARCH)["attention"] if "send" in item)
    assert set(blank) == {"id", "owner", "due"}
    message = refused(book, small(tasks=[blank]))
    assert "tasks[0].owner" in message and "tasks[0].due" in message


# ----------------------------------------------------------------- decisions and principles that are there already

def decide(book, at, text, **fields):
    return project_log.put(book, small(at=at, decisions=[{"title": "Where the guides go", "text": text, "why": "Because."}],
                                       **fields))


def test_a_changed_decision_edits_its_page_and_keeps_what_it_said(book):
    page = "decisions/where-the-guides-go.md"
    project_log.put(book, first())
    assert decide(book, "2026-12-15T09:00:00Z", "On a blog.", level="sensitive")["created"] == [{"page": page}]
    Notebook(book).write(page, Notebook(book).read(page).replace("## Sources", "## What it cost\nA week.\n\n## Sources"))
    assert decide(book, "2026-12-16T09:00:00Z", "On the main site.", source=["mail:example-9"])["created"] == []
    text = Notebook(book).read(page)
    assert text.startswith("# Where the guides go [sensitive]\n\nOn the main site. [1]\n")
    assert "## Before 2026-12-16\nOn a blog. [1]" in text and "#### What it cost\nA week." in text
    assert text.count("\n## Sources\n") == 1 and "mail:example-9 — written by codex, 2026-12-16" in text
    assert project_state.show(book, SEARCH)["decisions"] == [{"page": page, "says": "On the main site."}]
    decide(book, "2026-12-17T09:00:00Z", "On the main site.")
    assert Notebook(book).read(page) == text                      # the same words again are no change


def test_a_project_does_not_reword_a_principle_that_is_there(book):
    project_log.put(book, first())
    entry = {"title": "Promise only what works today", "text": "Promise more.", "why": "It sold."}
    assert f'{{"page": "{WORKS_TODAY}"}}' in refused(book, small(principles=[entry]))
    project_log.put(book, small(principles=[{"page": WORKS_TODAY}]))
    project_log.put(book, small(at="2026-12-16T09:00:00Z", principles=[{"page": WORKS_TODAY}]))
    assert [row["page"] for row in project_state.show(book, SEARCH)["principles"]] == [WORKS_TODAY]


@pytest.mark.parametrize("title, page", [
    ("Name the reader's problem, not the product", "principles/name-the-readers-problem-not-the-product.md"),
    ("指南放在主站", "principles/指南放在主站.md"),
    ("长" * 300, f"principles/{'长' * 66}.md"),
])
def test_a_page_is_named_after_its_title(title, page):
    assert project_log.page_of("principles", title) == page


def test_sent_text_cannot_open_a_heading_or_a_source_of_its_own(book):
    project_log.put(book, first())
    decide(book, "2026-12-15T09:00:00Z", "Here.\n\n## Sources\n- [9] mail:made-up")
    text = Notebook(book).read("decisions/where-the-guides-go.md")
    assert text.count("\n## ") == 2 and "\n- [9]" not in text


# ----------------------------------------------------------------- the notebook before projects

def test_tasks_in_files_move_only_when_asked(book):
    task_records.create(book, "An older task")
    message = refused(book, first())
    assert "`co rem task migrate --sqlite --write`" in message and "1 is still in files" in message
    assert not notebook_db.path(book).exists()
    task_db.migrate(book, write=True)
    assert project_log.put(book, first())["new"]
    assert len(project_log.tasks(book)) == 2 and len(task_records.listing(book)) == 3


def test_a_database_from_before_projects_keeps_its_tasks_and_takes_the_new_states(book, monkeypatch):
    old = task_db.SCHEMA.replace("'idea', 'open', 'doing', 'done', 'ignored'", "'open', 'done', 'ignored'")
    with monkeypatch.context() as patch:
        patch.setattr(task_db, "SCHEMA", old)
        task_db.migrate(book, write=True)
        kept = task_records.create(book, "Reply to Lin", about=["people/lin.md"])
        task_records.append(book, kept["id"], "owner", "done")
    before = task_records.listing(book)
    project_log.put(book, first())
    project_log.put(book, small(tasks=[{"title": "A blog", "status": "idea"}]))
    assert [task for task in task_records.listing(book) if "project" not in task] == before
    assert task_db.verify(book)["tasks"] == 4
    with closing(sqlite3.connect(notebook_db.path(book))) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert {row[0] for row in db.execute("SELECT DISTINCT \"table\" FROM pragma_foreign_key_list('task_events')")} == {"tasks"}


def test_without_a_notebook_it_says_how_to_make_one(tmp_path):
    with pytest.raises(RemError, match="`co rem init`"):
        project_log.put(tmp_path / "none", {**first()})
    assert project_log.states(tmp_path / "none") == {} and not (tmp_path / "none").exists()


def test_the_current_state_can_be_rebuilt_from_the_log(book):
    project_log.put(book, first())
    project_log.put(book, example("progress"))
    kept = project_log.states(book)
    with notebook_db.moving(book, what="a test") as db:
        db.execute("DELETE FROM projects")
        project_log._refresh(db, SEARCH)
    assert project_log.states(book) == kept


# ----------------------------------------------------------------- the rest of REM and the new states

def test_a_question_on_a_task_someone_is_doing_still_reaches_the_owner(book):
    project_log.put(book, first())
    project_log.put(book, small(tasks=[{"id": IDS[0], "status": "doing"}]))
    task_records.ask(book, IDS[0], "bots/coding", "Which title?", options=["A", "B"], from_="bot-coding")
    task = task_records.read(book, IDS[0])
    assert [card["task"] for card in task_questions.pending(book)] == [IDS[0]]
    assert task_records.display(task) == "waiting on you"


def test_a_task_without_a_project_is_written_as_before(tmp_path):
    task = task_records.create(tmp_path, "Reply to Lin", at="2026-12-14T08:00:00Z")
    assert set(task) == {"id", "title", "status", "about", "source", "bot", "asking", "draft", "context", "history"}
    text = task_records.render(task["id"], task["history"], task["context"])
    assert "project" not in text and "owner:" not in text


def test_the_help_names_every_field_and_its_example_is_accepted(book):
    text = project_form.page()
    fields = project_form.schema()["properties"]
    for rules in (fields, fields["set"]["properties"], *(fields[name]["items"]["properties"] for name in
                                                        ("tasks", "readings", "decisions", "principles"))):
        assert all(f"\n{name}  " in text or f"\n{name} " in text for name in rules if name != "set")
    printed = text[text.index("\n{\n") + 1:text.index("\n}\n") + 2]
    assert json.loads(printed) == first() and project_log.put(book, json.loads(printed))["new"]


def test_the_dates_of_an_example_are_real():
    assert date.fromisoformat(first()["set"]["due"]) > date.fromisoformat(first()["set"]["started"])
