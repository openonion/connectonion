"""`co joplin` (#4219), offline: search, show and add against answers shaped like Joplin 3.7's Data API."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
TAX, WORK, GST, CALL = "a" * 32, "b" * 32, "1" * 32, "2" * 32


def note(note_id, title, body, **more):
    return {"id": note_id, "title": title, "body": body, "parent_id": TAX, "created_time": 1790000000000,
            "updated_time": 1790000000000, "is_todo": 0, "todo_completed": 0, "source_url": "", "deleted_time": 0,
            "encryption_applied": 0, **more}


@pytest.fixture
def notes(monkeypatch):
    """Joplin with two notebooks. notes.found maps a query to its notes; notes.calls is what was asked after /ping."""
    notes = SimpleNamespace(port=41184, calls=[], found={}, refuse=None, settings={"JOPLIN_TOKEN": "secret-token"}, all={
        GST: note(GST, "GST return", "# 2026\n\nQuarterly GST is due.\nKeep receipts."), CALL: note(CALL, "Call", "tax-free")},
        books=[{"id": TAX, "title": "Tax 2026"}, {"id": WORK, "title": "Work"}])

    def respond(method, url, params=None, **kwargs):
        address = httpx.URL(url)
        if address.port != notes.port:
            raise httpx.ConnectError("refused")
        if address.path == "/ping":
            return httpx.Response(200, text="JoplinClipperServer")
        notes.calls.append((method, address.path, params, kwargs))
        if notes.refuse:
            return notes.refuse
        if address.path == "/folders":
            start = (params["page"] - 1) * 100
            return httpx.Response(200, json={"items": notes.books[start:start + 100], "has_more": len(notes.books) > start + 100})
        if address.path == "/search":
            return httpx.Response(200, json={"items": notes.found.get(params["query"], []), "has_more": False})
        if method == "POST":
            return httpx.Response(200, json=note("3" * 32, **{"parent_id": WORK, **kwargs["json"]}))
        if address.path.endswith("/tags"):
            return httpx.Response(200, json={"items": [{"title": "money"}], "has_more": False})
        found = notes.all.get(address.path.rsplit("/", 1)[1])
        return httpx.Response(200, json=found) if found else httpx.Response(404, json={"error": "Not Found"})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: notes.settings.get(name))
    return notes


def run(*args, **kwargs):
    result = runner.invoke(app, ["joplin", *args], **kwargs)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["joplin", *args])
    assert isinstance(result.exception, ExperimentError), result.exception
    return str(result.exception)


def test_a_note_the_index_missed_is_found_by_reading_the_notes(notes):
    notes.found = {"/gst": [notes.all[GST]]}
    found, = run("search", "gst")["notes"]
    assert (found["title"], found["notebook"], found["line"]) == ("GST return", "Tax 2026", "Quarterly GST is due.")


def test_a_note_found_both_ways_is_listed_once_with_the_index_first(notes):
    notes.found = {"tax": [notes.all[CALL]], "/tax": [notes.all[GST], notes.all[CALL]]}
    assert [one["id"] for one in run("search", "tax")["notes"]] == [CALL, GST]


def test_the_limit_holds_for_both_searches_together(notes):
    notes.found = {"tax": [notes.all[CALL]], "/tax": [notes.all[GST]]}
    assert len(run("search", "tax", "--limit", "1")["notes"]) == 1


@pytest.mark.parametrize("query", ['notebook:"Tax 2026"', "tag:work", "quart*", "/gst"])
def test_joplins_own_syntax_is_passed_on_as_typed(notes, query):
    run("search", query)
    assert [call[2]["query"] for call in notes.calls if call[1] == "/search"] == [query]


def test_nothing_found_says_what_to_try(notes):
    found = run("search", "zzz")
    assert found["notes"] == [] and "Try fewer" in found["note"]


def test_show_gives_the_text_the_notebook_and_the_tags(notes):
    shown = run("show", GST)
    assert (shown["notebook"], shown["tags"]) == ("Tax 2026", ["money"])
    assert shown["body"].startswith("# 2026")
    assert "in_trash" not in shown and "done" not in shown


def test_a_note_in_the_trash_and_a_done_to_do_say_so(notes):
    notes.all[GST].update(deleted_time=1790000000000, is_todo=1, todo_completed=1790000000000)
    shown = run("show", GST)
    assert shown["in_trash"] is True and shown["done"] is True


def test_a_note_that_is_still_encrypted_says_what_to_do(notes):
    notes.all[GST].update(encryption_applied=1, title="", body="")
    assert "master password" in refused("show", GST)


def test_what_is_not_an_id_is_refused_before_joplin_is_asked(notes):
    assert "not a note ID" in refused("show", "../folders")
    assert notes.calls == []


def test_an_unknown_id_sends_the_agent_back_to_search(notes):
    assert "co joplin search" in refused("show", "f" * 32)


def test_joplin_on_a_later_port_is_found(notes):
    notes.port = 41187
    assert run("show", GST)["title"] == "GST return"


def test_joplin_closed_says_which_switch_to_turn_on(notes):
    notes.port = 9999
    assert "Web Clipper" in refused("search", "tax")


def test_a_refused_token_names_the_setting_and_is_not_printed(notes):
    notes.refuse = httpx.Response(403, json={"error": 'Invalid "token" parameter secret-token'})
    said = refused("search", "tax")
    assert "co env set JOPLIN_TOKEN" in said and "secret-token" not in said


def test_add_previews_and_sends_nothing(notes, tmp_path):
    text = tmp_path / "notes.md"
    text.write_text("# Agenda\n", encoding="utf-8")
    preview = run("add", "Meeting", "--file", str(text), "--notebook", "Work")
    assert preview["body"] == {"title": "Meeting", "body": "# Agenda\n", "parent_id": WORK}
    assert all(call[0] == "GET" for call in notes.calls)


def test_add_with_yes_sends_the_text_and_says_which_notebook_it_is_in(notes):
    added = run("add", "Meeting", "--file", "-", "--yes", input="税 and receipts")
    assert added == {"added": "3" * 32, "title": "Meeting", "notebook": "Work"}
    sent, = [call[3]["json"] for call in notes.calls if call[0] == "POST"]
    assert sent == {"title": "Meeting", "body": "税 and receipts"}


def test_an_unknown_notebook_is_refused_with_the_real_names(notes):
    assert "Tax 2026, Work" in refused("add", "Meeting", "--notebook", "Wrok", "--yes")
    assert all(call[0] == "GET" for call in notes.calls)


def test_two_notebooks_of_one_name_ask_for_an_id(notes):
    notes.books.append({"id": "c" * 32, "title": "Work"})
    assert "c" * 32 in refused("add", "Meeting", "--notebook", "Work", "--yes")


def test_a_notebook_beyond_the_first_hundred_is_found(notes):
    notes.books = [{"id": f"{n:032x}", "title": f"Book {n}"} for n in range(1, 151)]
    assert run("add", "Meeting", "--notebook", "Book 150")["body"]["parent_id"] == f"{150:032x}"
