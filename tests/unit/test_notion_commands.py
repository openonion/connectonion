"""co notion (read-only) against a fake Notion (2025-09-03): reads, completeness, data sources, recovery.

LLM-Note: Tests for connectonion/cli/commands/notion_commands.py and notion_api.py. The fake
(tests/unit/notion_fake.py) answers the reads co notion makes and fails on anything else, so a
command that tried to change Notion would fail its test. Faults (429, 5xx, timeouts) are injected
per request to test recovery.
"""

import json
import re
import shlex
from pathlib import Path

import httpx
import pytest
from typer.main import get_command
from typer.testing import CliRunner

from connectonion.cli.commands import notion_api as api
from connectonion.cli.main import app
from tests.unit.notion_fake import FakeNotion, para, rich, uid

ROADMAP = uid(1)
CHILD = uid(2)
TASKS_DB, TASKS = uid(10), uid(11)
LEADS_DB, LEADS_A, LEADS_B = uid(20), uid(21), uid(22)
ROW = uid(30)

TASK_COLUMNS = {
    "Name": {"id": "title", "type": "title", "title": {}},
    "Status": {"id": "st", "type": "status", "status": {"options": [{"name": "Not started"}, {"name": "In progress"},
                                                                   {"name": "Done"}]}},
    "Tags": {"id": "tg", "type": "multi_select", "multi_select": {"options": [{"name": "docs"}, {"name": "q4"},
                                                                              {"name": "urgent"}]}},
    "Done": {"id": "dn", "type": "checkbox", "checkbox": {}},
    "Due": {"id": "du", "type": "date", "date": {}},
    "Points": {"id": "pt", "type": "number", "number": {}},
    "Owner": {"id": "ow", "type": "people", "people": {}},
    "Related": {"id": "rl", "type": "relation", "relation": {"data_source_id": TASKS}},
}


def task(title, status="Not started", tags=(), done=False, due=None, points=None, related=()):
    related = list(related)
    return {"Name": {"id": "title", "type": "title", "title": rich(title)},
            "Status": {"id": "st", "type": "status", "status": {"name": status}},
            "Tags": {"id": "tg", "type": "multi_select", "multi_select": [{"name": t} for t in tags]},
            "Done": {"id": "dn", "type": "checkbox", "checkbox": done},
            "Due": {"id": "du", "type": "date", "date": {"start": due, "end": None, "time_zone": None} if due else None},
            "Points": {"id": "pt", "type": "number", "number": points},
            "Owner": {"id": "ow", "type": "people", "people": [{"object": "user", "id": "user-ann", "name": "Ann"}]},
            "Related": {"id": "rl", "type": "relation", "relation": [{"id": r} for r in related[:25]],
                        "has_more": len(related) > 25, "_all": [{"id": r} for r in related]}}


@pytest.fixture
def notion(monkeypatch):
    fake = FakeNotion()
    fake.add_page(ROADMAP, "Roadmap", blocks=[
        {"type": "heading_1", "heading_1": {"rich_text": rich("Q4")}},
        para("Ship co notion."),
        {"type": "toggle", "toggle": {"rich_text": rich("Details")}, "children": [
            para("Nested line"), {"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rich("deeper")},
                                  "children": [para("deepest")]}]},
        {"type": "to_do", "to_do": {"rich_text": rich("Write tests"), "checked": True}},
        {"type": "table", "table": {"table_width": 2}, "children": [
            {"type": "table_row", "table_row": {"cells": [rich("Owner"), rich("Ann")]}}]},
        {"type": "image", "image": {"type": "file", "caption": rich("Architecture"),
                                    "file": {"url": "https://files.notion.test/arch.png",
                                             "expiry_time": "2026-10-24T01:00:00.000Z"}}},
        {"type": "ai_block", "ai_block": {}},
        {"type": "child_page", "child_page": {"title": "Notes"}, "id": CHILD},
    ])
    fake.add_page(CHILD, "Notes", parent={"type": "page_id", "page_id": ROADMAP}, blocks=[para("child text")])
    fake.add_database(TASKS_DB, "Tasks", [(TASKS, "Tasks", TASK_COLUMNS)], parent_page=ROADMAP)
    fake.add_row(TASKS, ROW, task("Write docs", "In progress", ("docs", "q4"), points=0,
                                  related=[uid(500 + i) for i in range(30)]))
    fake.add_database(LEADS_DB, "Leads", [(LEADS_A, "Current", TASK_COLUMNS), (LEADS_B, "Archive", TASK_COLUMNS)])
    monkeypatch.setattr(api, "_http", fake.client)
    monkeypatch.setattr(api, "_sleep", lambda seconds: fake.sent.append(("SLEEP", str(seconds), {})))
    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.delenv("NOTION_VERSION", raising=False)
    return fake


def run(*args, input=None):
    return CliRunner().invoke(app, ["notion", *args], input=input)


def writes(fake):
    return [s for s in fake.sent if s[0] in ("POST", "PATCH") and s[1] != "search" and not s[1].endswith("/query")]


def last_line(text):
    return text.strip().splitlines()[-1]


# -- links -----------------------------------------------------------------

@pytest.mark.parametrize("given, expected", [
    (ROADMAP, api.Target(ROADMAP)),
    (ROADMAP.replace("-", ""), api.Target(ROADMAP)),
    ("https://www.notion.so/acme/Roadmap-" + ROADMAP.replace("-", "") + "?pvs=4", api.Target(ROADMAP)),
    # A title made of hex letters must not be read into the id.
    ("https://www.notion.so/Cafe-Deadbeef-" + ROADMAP.replace("-", ""), api.Target(ROADMAP)),
    # A block anchor keeps the page as the object.
    ("https://www.notion.so/Roadmap-" + ROADMAP.replace("-", "") + "#" + CHILD.replace("-", ""),
     api.Target(ROADMAP, block=CHILD)),
    # A view parameter keeps the database as the object.
    ("https://www.notion.so/" + TASKS_DB.replace("-", "") + "?v=" + uid(99).replace("-", ""),
     api.Target(TASKS_DB, view=uid(99))),
    # A row opened in peek view over a database: the row is the object.
    ("https://www.notion.so/" + TASKS_DB.replace("-", "") + "?v=" + uid(99).replace("-", "") + "&p="
     + ROW.replace("-", "") + "&pm=s", api.Target(ROW, view=uid(99), peek=True)),
])
def test_links_name_the_object_notion_means(given, expected):
    assert api.parse_target(given) == expected


@pytest.mark.parametrize("given", ["roadmap", "", "https://www.notion.so/settings"])
def test_text_that_names_no_object_is_refused(given):
    with pytest.raises(api.NotionError):
        api.parse_target(given)


# -- identity --------------------------------------------------------------

def test_check_pins_the_api_version_and_names_the_workspace(notion):
    result = run("check")
    assert result.exit_code == 0, result.output
    request = notion.requests[0]
    assert request.headers["authorization"] == "Bearer ntn_test"
    assert request.headers["notion-version"] == "2025-09-03"
    assert "co agent" in result.stdout and "Acme" in result.stdout and "ws-acme" in result.stdout


def test_check_target_separates_a_valid_secret_from_an_unshared_page(notion):
    shared = run("check", "--target", ROADMAP)
    assert shared.exit_code == 0 and "Target shared: page Roadmap" in shared.stdout
    database = run("check", "--target", TASKS_DB)
    assert database.exit_code == 0 and "Target shared: data source Tasks" in database.stdout
    unshared = run("check", "--target", uid(77))
    assert unshared.exit_code == 1
    assert "Connected with the NOTION_API_KEY exported in your shell" in unshared.stdout
    assert "this key cannot read it" in unshared.stderr and "Content access" in unshared.stderr


def test_not_connected_names_how_to_make_and_save_a_key(notion, monkeypatch):
    monkeypatch.delenv("NOTION_API_KEY")
    monkeypatch.setattr("connectonion.environment.setting", lambda name: None)
    result = run("check")
    assert result.exit_code == 1 and "Notion is not connected" in result.stderr
    assert "Content access" in result.stderr and "app.notion.com/developers/connections" in result.stderr
    assert "personal access token" in result.stderr
    assert api.SET_KEY in result.stderr
    assert last_line(result.stderr) == f"Next: {api.SIGN_IN}" and not notion.sent


def test_a_rejected_key_says_so(notion):
    notion.fail("GET", "users/me", httpx.Response(401, json={"object": "error", "status": 401, "code": "unauthorized",
                                                             "message": "API token is invalid."}))
    result = run("check")
    assert result.exit_code == 1 and "Notion rejected the NOTION_API_KEY exported in your shell" in result.stderr
    assert last_line(result.stderr) == "Next: unset NOTION_API_KEY && co notion check"


def test_a_rejected_saved_key_names_how_to_replace_it(notion, monkeypatch):
    monkeypatch.delenv("NOTION_API_KEY")
    monkeypatch.setattr("connectonion.environment.setting", lambda name: "ntn_saved" if name == "NOTION_API_KEY" else None)
    notion.fail("GET", "users/me", httpx.Response(401, json={"object": "error", "status": 401, "code": "unauthorized",
                                                             "message": "API token is invalid."}))
    result = run("check")
    assert result.exit_code == 1 and "Notion rejected NOTION_API_KEY" in result.stderr
    assert last_line(result.stderr) == f"Next: {api.SIGN_IN}"


# -- search ----------------------------------------------------------------

def test_search_for_databases_asks_for_data_sources_and_keeps_full_ids(notion):
    result = run("pages", "--type", "database", "--json")
    assert result.exit_code == 0, result.output
    assert notion.sent[-1][2]["filter"] == {"property": "object", "value": "data_source"}
    found = json.loads(result.stdout)
    assert {r["id"] for r in found["results"]} == {TASKS, LEADS_A, LEADS_B}
    assert all(r["type"] == "database" for r in found["results"])
    assert found["complete"] is True and "not a list of the whole workspace" in found["note"]


def test_search_pages_through_with_a_cursor(notion):
    first = run("pages", "--type", "page", "-n", "1")
    assert first.exit_code == 0 and "(more available)" in first.stdout
    cursor = re.search(r"--cursor (\S+)", last_line(first.stdout))[1]
    first_id = json.loads(run("pages", "--type", "page", "-n", "1", "--json").stdout)["results"][0]["id"]
    second = run("pages", "--type", "page", "-n", "1", "--cursor", cursor, "--json")
    assert json.loads(second.stdout)["results"][0]["id"] != first_id


def test_an_empty_search_does_not_claim_the_page_is_absent(notion):
    result = run("search", "nothing like this")
    assert "0 results" in result.stdout and "not a list of the whole workspace" in result.stdout
    assert last_line(result.stdout) == "Next: co notion check --target <the page's link>"


# -- co notion pages: everything shared, as co asana projects and co obsidian notes list ----

def test_pages_lists_everything_shared_with_one_search_and_no_query(notion):
    result = run("pages")
    assert result.exit_code == 0, result.output
    assert notion.sent[-1][:2] == ("POST", "search") and notion.sent[-1][2]["query"] == ""
    assert "Roadmap" in result.stdout and "Tasks" in result.stdout
    assert "shared items" in result.stdout and "not a list of the whole workspace" in result.stdout
    assert last_line(result.stdout).startswith("Next: co notion ")


@pytest.mark.parametrize("words", ["", "   "])
def test_an_empty_search_is_refused_and_points_at_pages(notion, words):
    """One command per job (review of #3039: notes and ls did the same thing): pages lists, search finds."""
    result = run("search", words)
    assert result.exit_code == 2 and not notion.sent
    assert "co notion pages" in result.output


def test_pages_type_narrows_to_databases(notion):
    found = json.loads(run("pages", "--type", "database", "--json").stdout)
    assert {r["type"] for r in found["results"]} == {"database"}
    assert notion.sent[-1][2]["filter"] == {"property": "object", "value": "data_source"}


def test_pages_continues_with_its_own_command(notion):
    first = run("pages", "--type", "page", "-n", "1")
    assert first.exit_code == 0 and "(more available)" in first.stdout
    assert re.match(r"Next: co notion pages --type page -n 1 --cursor \S+$", last_line(first.stdout))
    second = run(*last_line(first.stdout).split()[3:], "--json")
    assert second.exit_code == 0 and json.loads(second.stdout)["results"]


def test_pages_rejects_an_unknown_type_without_asking_notion(notion):
    result = run("pages", "--type", "folder")
    assert result.exit_code == 2 and "co notion pages --help" in result.output and not notion.sent


def test_nothing_shared_points_at_sharing_not_absence(notion, monkeypatch):
    monkeypatch.setattr(api, "search", lambda *a, **k: ([], ""))
    result = run("pages")
    assert result.exit_code == 0 and "0 shared items" in result.stdout
    assert last_line(result.stdout) == "Next: co notion check --target <the page's link>"


def test_check_points_at_pages(notion):
    assert last_line(run("check").stdout) == "Next: co notion pages"


# -- row numbers: a list is numbered, and page, db and columns take the number ------------

def test_pages_numbers_its_rows_and_hides_long_ids(notion):
    result = run("pages")
    assert result.exit_code == 0, result.output
    rows = [line for line in result.stdout.splitlines() if re.match(r"\s*\d+\. ", line)]
    assert rows and rows[0].lstrip().startswith("1. ")
    assert ROADMAP not in result.stdout and "Listing: " in result.stdout
    assert re.fullmatch(r"Next: co notion (page|columns) 1", last_line(result.stdout))


def test_ids_flag_shows_each_rows_id(notion):
    assert ROADMAP in run("pages", "--ids").stdout


def test_page_takes_a_row_number_from_the_last_list(notion):
    shown = json.loads(run("pages", "--type", "page", "--json").stdout)["results"]
    run("pages", "--type", "page")
    result = run("page", "1")
    assert result.exit_code == 0, result.output
    assert shown[0]["title"] in result.stdout
    assert ("GET", f"pages/{shown[0]['id']}") in [s[:2] for s in notion.sent]


def test_db_and_columns_take_a_database_row_number(notion):
    run("pages", "--type", "database")
    names = [line.split(None, 3)[-1] for line in run("pages", "--type", "database").stdout.splitlines()
             if re.match(r"\s*\d+\. ", line)]
    number = str(names.index("Tasks") + 1)
    assert "columns in Tasks" in run("columns", number).stdout
    listed = run("db", number)
    assert listed.exit_code == 0, listed.output
    assert "Write docs" in listed.stdout and ROW not in listed.stdout
    assert last_line(listed.stdout) == "Next: co notion page 1"
    # The rows just listed are now the last list: page 1 is the first row of Tasks.
    assert "Write docs" in run("page", "1").stdout


def test_a_listing_id_pins_rows_after_another_list(notion):
    first = run("pages", "--type", "page")
    token = re.search(r"Listing: ([0-9a-f]{32})", first.stdout)[1]
    title = json.loads(run("pages", "--type", "page", "--json").stdout)["results"][0]["title"]
    run("db", TASKS_DB)
    assert title in run("page", "1", "--listing", token).stdout


def test_a_row_number_without_a_list_is_a_usage_error(notion):
    result = run("page", "1")
    assert result.exit_code == 2 and "No recent Notion list" in result.output
    assert "Next: co notion pages" in result.output


def test_a_row_number_past_the_list_is_refused(notion):
    run("pages", "--type", "page")
    result = run("page", "99")
    assert result.exit_code == 2 and "Relist" in result.output


def test_row_numbers_belong_to_the_key_that_listed_them(notion):
    run("pages")
    notion.workspace = {**notion.workspace, "id": "another-bot"}
    result = run("page", "1")
    assert result.exit_code == 2 and "another account" in result.output


def test_json_saves_no_row_numbers(notion):
    found = json.loads(run("pages", "--json").stdout)
    assert "Listing" not in json.dumps(found)
    assert run("page", "1").exit_code == 2


def test_an_empty_list_forgets_the_old_numbers(notion, monkeypatch):
    run("pages")
    monkeypatch.setattr(api, "search", lambda *a, **k: ([], ""))
    run("pages")
    assert run("page", "1").exit_code == 2


# -- cursors: bound to the list they came from, as co gmail binds its mailbox cursors ----

def test_lists_default_to_one_full_request(notion):
    run("pages")
    assert notion.sent[-1][2]["page_size"] == 100


def test_a_cursor_continues_only_its_own_list(notion):
    first = run("pages", "--type", "page", "-n", "1")
    cursor = re.search(r"--cursor (\S+)", last_line(first.stdout))[1]
    assert "." in cursor
    assert run("pages", "--type", "page", "-n", "1", "--cursor", cursor).exit_code == 0
    other = run("pages", "--type", "page", "-n", "2", "--cursor", cursor)
    assert other.exit_code == 2 and "belongs to another list" in other.output
    assert run("search", "Road", "-n", "1", "--cursor", cursor).exit_code == 2


def test_a_bare_notion_cursor_is_refused(notion):
    result = run("pages", "--cursor", uid(999))
    assert result.exit_code == 2 and not [s for s in notion.sent if s[1] == "search"]


def test_db_cursor_is_bound_to_its_filter(notion):
    first = json.loads(run("db", TASKS_DB, "-n", "1", "--json").stdout)
    if first["next_cursor"]:
        moved = run("db", TASKS_DB, "-n", "1", "--where", "Status=Done", "--cursor", first["next_cursor"])
        assert moved.exit_code == 2


# -- page --md: a Markdown document -----------------------------------------

def test_page_md_is_a_markdown_document(notion):
    result = run("page", ROADMAP, "--md")
    assert result.exit_code == 0, result.output
    doc = result.stdout
    assert doc.startswith("---\ntitle: \"Roadmap\"\n")
    assert "\n# Roadmap\n" in doc and "\n## Q4\n" in doc
    assert "| Owner | Ann |\n| --- | --- |" in doc
    assert "![Architecture](https://files.notion.test/arch.png)" in doc
    assert f"[Notes](https://www.notion.so/{CHILD.replace('-', '')})" in doc
    assert "- [x] Write tests" in doc
    assert "*[unsupported block: ai_block]*" in doc
    assert "Next:" not in result.stdout and "Next: co notion pages" in result.stderr


def test_page_md_nests_list_children_under_their_item(notion):
    doc = run("page", ROADMAP, "--md").stdout
    assert "- Details\n\n  Nested line\n\n  - deeper\n\n    deepest" in doc


def test_page_md_keeps_bold_italic_code_and_links(notion):
    notion.set_blocks(CHILD, [{"type": "paragraph", "paragraph": {"rich_text": [
        {"type": "text", "plain_text": "bold ", "annotations": {"bold": True}},
        {"type": "text", "plain_text": "code", "annotations": {"code": True}},
        {"type": "text", "plain_text": " and ", "annotations": {}},
        {"type": "text", "plain_text": "site", "href": "https://example.test", "annotations": {"italic": True}}]}}])
    assert "**bold** `code` and [*site*](https://example.test)" in run("page", CHILD, "--md").stdout


def test_page_md_says_a_partial_read_at_the_top(notion):
    doc = run("page", ROADMAP, "--md", "--max-blocks", "2").stdout
    assert "> **Incomplete:**" in doc.split("# Roadmap", 1)[1].split("\n\n")[1]


def test_page_md_and_json_together_is_a_usage_error(notion):
    assert run("page", ROADMAP, "--md", "--json").exit_code == 2 and not notion.sent


# -- cursors: bound to the list they came from, as co gmail binds its mailbox cursors ----

def test_a_cursor_from_one_list_is_refused_on_another(notion):
    first = run("pages", "--type", "page", "-n", "1")
    cursor = re.search(r"--cursor (\S+)", last_line(first.stdout))[1]
    wrong = run("search", "Road", "--type", "page", "-n", "1", "--cursor", cursor)
    assert wrong.exit_code == 2 and "belongs to another list" in wrong.output
    other_n = run("pages", "--type", "page", "-n", "2", "--cursor", cursor)
    assert other_n.exit_code == 2
    assert run("pages", "--type", "page", "-n", "1", "--cursor", cursor).exit_code == 0


def test_lists_ask_for_one_full_request_by_default(notion):
    run("pages")
    assert notion.sent[-1][2]["page_size"] == 100


# -- --md: the page as a Markdown document ------------------------------------

def _styled(text, **notes):
    return {"type": "text", "plain_text": text, "text": {"content": text},
            "annotations": {"bold": False, "italic": False, "strikethrough": False, "code": False, **notes}}


def test_md_is_a_markdown_document_with_front_matter(notion):
    result = run("page", ROW, "--md")
    assert result.exit_code == 0, result.output
    doc = result.stdout
    assert doc.startswith("---\ntitle: \"Write docs\"\n")
    assert '  "Status": "In progress"' in doc and "\n# Write docs\n" in doc
    assert "Next:" not in result.stdout and "Next: co notion pages" in result.stderr


def test_md_keeps_headings_lists_tables_links_and_styles(notion):
    notion.set_blocks(CHILD, [
        {"type": "paragraph", "paragraph": {"rich_text": [_styled("bold", bold=True), _styled(" and "),
                                                          _styled("code ", code=True)]}},
        {"type": "table", "table": {"table_width": 2}, "children": [
            {"type": "table_row", "table_row": {"cells": [rich("A"), rich("B")]}},
            {"type": "table_row", "table_row": {"cells": [rich("1"), rich("2|3")]}}]},
        {"type": "numbered_list_item", "numbered_list_item": {"rich_text": rich("first")},
         "children": [para("inside")]},
        {"type": "child_page", "child_page": {"title": "Sub"}, "id": ROADMAP},
    ])
    doc = run("page", CHILD, "--md").stdout
    assert "**bold** and `code` " in doc
    assert "| A | B |\n| --- | --- |\n| 1 | 2\\|3 |" in doc
    assert "1. first\n\n   inside" in doc
    assert f"[Sub](https://www.notion.so/{ROADMAP.replace('-', '')})" in doc


def test_md_of_the_roadmap_renders_its_blocks(notion):
    doc = run("page", ROADMAP, "--md").stdout
    assert "## Q4" in doc and "- [x] Write tests" in doc
    assert "![Architecture](https://files.notion.test/arch.png)" in doc
    assert "*[unsupported block: ai_block]*" in doc and "expire" in doc


def test_md_says_at_the_top_when_the_read_stopped(notion):
    doc = run("page", ROADMAP, "--md", "--max-blocks", "2").stdout
    assert "> **Incomplete:**" in doc.split("# Roadmap", 1)[1].split("\n\n")[1]


def test_md_and_json_together_is_a_usage_error(notion):
    assert run("page", ROW, "--md", "--json").exit_code == 2


# -- page ------------------------------------------------------------------

def test_page_reads_nested_blocks_tables_files_and_children(notion):
    result = run("page", ROADMAP)
    assert result.exit_code == 0, result.output
    out = result.stdout
    # The content is rendered as Markdown, as co obsidian renders a note: no raw # or | marks.
    assert out.startswith(f"Roadmap  {ROADMAP}\nEdited: ") and "Created: " in out.splitlines()[1]
    assert "\nQ4\n" in out and "# Q4" not in out and "• Details" in out
    assert "   Nested line" in out and "• deeper" in out and "deepest" in out
    assert re.search(r"Owner\s+Ann", out) and "| Owner |" not in out and "• [x] Write tests" in out
    assert "[image: Architecture]\n" in out                       # named in the content, its file listed once
    assert out.count("Architecture") == 2 and "File: Architecture (image; hosted by Notion" in out
    assert "[unsupported block: ai_block]" in out and "Not rendered (shown as [unsupported block])" in out
    assert "Notes (child page)" in out and CHILD not in out
    assert re.search(r"Child page:\n\s+1\.\s+Notes", out)
    assert "; complete" in out and not any(line != line.rstrip() for line in out.splitlines())


def test_a_limit_is_reported_and_never_presented_as_the_whole_page(notion):
    result = run("page", ROADMAP, "--max-blocks", "3", "--json")
    detail = json.loads(result.stdout)
    assert detail["coverage"]["complete"] is False and detail["coverage"]["blocks"] == 3
    shallow = json.loads(run("page", ROADMAP, "--depth", "1", "--json").stdout)
    assert shallow["coverage"]["complete"] is False and "deeper than 1" in shallow["coverage"]["stopped"][0]


def test_a_page_exactly_at_the_block_limit_is_complete(notion):
    result = run("page", CHILD, "--max-blocks", "1", "--json")
    detail = json.loads(result.stdout)
    assert detail["coverage"]["blocks"] == 1
    assert detail["coverage"]["complete"] is True


def test_server_html_failure_reports_the_status_and_next_step(notion):
    notion.fail("GET", "users/me", httpx.Response(502, text="<h1>Bad Gateway</h1>", headers={"content-type": "text/html"}), times=3)
    result = run("check")
    assert result.exit_code == 1
    assert "HTTP 502" in result.stderr
    assert "Next: co notion check" in result.stderr
    assert "Bad Gateway</h1>" not in result.stderr


def test_page_json_keeps_types_ids_and_empty_values(notion):
    detail = json.loads(run("page", ROW, "--json").stdout)
    props = detail["properties"]
    assert props["Points"] == {"id": "pt", "type": "number", "value": 0, "complete": True}
    assert props["Done"]["value"] is False and props["Due"]["value"] is None
    assert props["Tags"]["value"] == ["docs", "q4"]
    assert props["Owner"]["value"] == [{"id": "user-ann", "name": "Ann", "email": None}]
    assert detail["parent"] == "data_source" and detail["parent_id"] == TASKS


def test_a_relation_past_25_is_read_in_full(notion):
    props = json.loads(run("page", ROW, "--json").stdout)["properties"]
    assert len(props["Related"]["value"]) == 30
    assert any(path == f"pages/{ROW}/properties/rl" for _, path, _ in notion.sent)


def test_a_row_page_points_at_the_rest_of_its_database(notion):
    assert last_line(run("page", ROW).stdout) == f"Next: co notion db {TASKS}"


def test_a_page_with_child_pages_points_at_the_first_one(notion):
    assert last_line(run("page", ROADMAP).stdout) == "Next: co notion page 1"
    assert "child text" in run("page", "1").stdout


# -- what a page links to: relations by title, numbered with its child pages -----------------

def _linked_row(notion):
    notion.add_page(uid(60), "Quiz 1", parent={"type": "page_id", "page_id": ROADMAP})
    notion.add_page(uid(61), "Final Exam", parent={"type": "page_id", "page_id": ROADMAP})
    notion.add_row(TASKS, uid(62), task("Calculus 1", related=[uid(60), uid(61), uid(999)]))
    return uid(62)


def test_a_relation_shows_the_linked_pages_by_title_numbered_to_open(notion):
    row = _linked_row(notion)
    out = run("page", row).stdout
    assert re.search(r"Related \(3 linked\):\n\s+1\.\s+Quiz 1\n\s+2\.\s+Final Exam", out)
    assert "1 more not shown" in out and uid(60) not in out
    assert last_line(out) == "Next: co notion page 1"
    assert "Final Exam" in run("page", "2").stdout.splitlines()[0]


def test_page_json_names_the_linked_pages_and_keeps_every_id(notion):
    row = _linked_row(notion)
    detail = json.loads(run("page", row, "--json").stdout)
    assert detail["linked"]["Related"] == [{"id": uid(60), "title": "Quiz 1"}, {"id": uid(61), "title": "Final Exam"}]
    assert detail["properties"]["Related"]["value"] == [uid(60), uid(61), uid(999)]


def test_a_relation_no_page_of_which_is_readable_is_counted_not_guessed(notion):
    out = run("page", ROW).stdout
    assert "Related (30 linked): none this key can read" in out


def test_db_rows_show_a_relation_as_its_count(notion):
    row = _linked_row(notion)
    out = run("db", TASKS_DB).stdout
    assert "Related: 3 linked" in out and uid(60) not in out


def test_titles_are_read_for_at_most_25_linked_pages(notion, monkeypatch):
    from connectonion.cli.commands import notion_commands
    monkeypatch.setattr(notion_commands, "LINKED_TITLES", 1)
    row = _linked_row(notion)
    run("page", row)
    reads = [path for method, path, _ in notion.sent if method == "GET" and path in (f"pages/{uid(60)}", f"pages/{uid(61)}")]
    assert reads == [f"pages/{uid(60)}"]


# -- data sources ----------------------------------------------------------

def test_columns_come_from_the_data_source(notion):
    result = run("columns", TASKS_DB, "--json")
    assert result.exit_code == 0, result.output
    found = json.loads(result.stdout)
    assert found["data_source"]["id"] == TASKS and found["data_source"]["database_id"] == TASKS_DB
    by_name = {c["name"]: c for c in found["columns"]}
    assert by_name["Status"]["options"] == ["Not started", "In progress", "Done"] and by_name["Status"]["id"] == "st"
    assert by_name["Owner"]["settable"] is True and by_name["Status"]["settable"] is True
    assert api.columns({"properties": {"Files": {"type": "files"}}})[0]["settable"] is False


def test_columns_points_at_a_filter_the_database_takes(notion):
    assert last_line(run("columns", TASKS_DB).stdout) == f'Next: co notion db {TASKS} --where "Status=Not started"'


def test_a_database_with_several_data_sources_is_never_guessed(notion):
    result = run("columns", LEADS_DB)
    assert result.exit_code == 1
    assert f"Current ({LEADS_A})" in result.stderr and f"Archive ({LEADS_B})" in result.stderr
    assert "--source" in result.stderr
    picked = json.loads(run("columns", LEADS_DB, "--source", "archive", "--json").stdout)
    assert picked["data_source"]["id"] == LEADS_B


def test_a_data_source_id_works_where_a_database_link_does(notion):
    assert json.loads(run("columns", TASKS, "--json").stdout)["data_source"]["id"] == TASKS


def test_db_filters_and_sorts_by_the_real_schema(notion):
    notion.add_row(TASKS, uid(31), task("Plan Q1", "Done", ("q4",), due="2026-11-01"))
    result = run("db", TASKS_DB, "--where", "status=done", "--where", "Tags~q4", "--sort", "-Due", "--json")
    assert result.exit_code == 0, result.output
    method, path, body = notion.sent[-1]
    assert path == f"data_sources/{TASKS}/query"
    assert body["filter"] == {"and": [{"property": "Status", "status": {"equals": "Done"}},
                                      {"property": "Tags", "multi_select": {"contains": "q4"}}]}
    assert body["sorts"] == [{"property": "Due", "direction": "descending"}]
    rows = json.loads(result.stdout)["rows"]
    assert [r["title"] for r in rows] == ["Plan Q1"]


@pytest.mark.parametrize("clause, says", [
    ("Priority=high", "No column 'Priority'"),
    ("Status=Blocked", "No Status option 'Blocked'"),
    ("Status>Done", "does not take >"),
    ("Owner=ann", "cannot filter on it"),
    ("edited>yesterday", "takes = > < >= <= and a date"),
])
def test_db_checks_filters_before_querying(notion, clause, says):
    result = run("db", TASKS_DB, "--where", clause)
    assert result.exit_code == 1 and says in result.stderr
    assert not any(path.endswith("/query") for _, path, _ in notion.sent)


def test_db_pages_through_with_a_cursor(notion):
    for i in range(3):
        notion.add_row(TASKS, uid(40 + i), task(f"Row {i}"))
    first = run("db", TASKS_DB, "-n", "2")
    assert "(more available)" in first.stdout and "--cursor" in last_line(first.stdout)
    cursor = re.search(r"--cursor (\S+)", last_line(first.stdout))[1]
    rest = json.loads(run("db", TASKS_DB, "-n", "2", "--cursor", cursor, "--json").stdout)
    assert len(rest["rows"]) == 2 and rest["complete"] is True


def test_a_read_waits_out_a_rate_limit_then_succeeds(notion):
    notion.fail("GET", f"pages/{ROADMAP}", httpx.Response(429, headers={"retry-after": "3"},
                                                          json={"object": "error", "status": 429,
                                                                "code": "rate_limited", "message": "slow down"}))
    result = run("page", ROADMAP)
    assert result.exit_code == 0, result.output
    assert ("SLEEP", "3.0", {}) in notion.sent


def test_a_rate_limit_that_persists_is_reported_not_looped(notion):
    notion.fail("GET", "users/me", httpx.Response(429, json={"object": "error", "status": 429, "code": "rate_limited",
                                                             "message": "slow"}), times=10)
    result = run("check")
    assert result.exit_code == 1 and "rate limiting" in result.stderr
    assert len([s for s in notion.sent if s[1] == "users/me"]) == api.READ_ATTEMPTS


# -- contracts -------------------------------------------------------------

def test_every_command_the_skill_names_exists():
    leaves = set(get_command(app).commands["notion"].commands)
    skill = (Path(__file__).resolve().parents[2] / "connectonion/useful_skills/co-notion/SKILL.md").read_text()
    named = set(re.findall(r"co notion ([a-z]+)", skill))
    assert named and named <= leaves


def test_f05_links_in_content_are_shown_with_their_targets(notion):
    notion.set_blocks(CHILD, [{"type": "paragraph", "paragraph": {"rich_text": [
        {"type": "text", "plain_text": "See ", "text": {"content": "See "}},
        {"type": "text", "plain_text": "the spec", "href": "https://spec.test/v1",
         "text": {"content": "the spec", "link": {"url": "https://spec.test/v1"}}},
        {"type": "text", "plain_text": "!", "href": "javascript:alert(1)", "text": {"content": "!"}}]}}])
    assert "See the spec (https://spec.test/v1)!" in run("page", CHILD).stdout      # rendered, target kept
    assert "See [the spec](https://spec.test/v1)!" in run("page", CHILD, "--md").stdout


def test_restricted_resource_is_a_missing_capability_not_an_unshared_page(notion):
    notion.fail("GET", f"pages/{ROADMAP}", httpx.Response(403, json={
        "object": "error", "status": 403, "code": "restricted_resource", "message": "Insufficient permissions"}))
    result = run("page", ROADMAP)
    assert result.exit_code == 1 and "lacks the capability" in result.stderr
    assert "this key cannot read it" not in result.stderr


def test_db_reports_notions_result_limit_instead_of_claiming_complete(notion):
    notion.query_cap = 3
    for i in range(5):
        notion.add_row(TASKS, uid(600 + i), task(f"Capped {i}"), edited=f"2026-10-0{i + 1}T00:00:00.000Z")
    found = json.loads(run("db", TASKS_DB, "-n", "100", "--json").stdout)
    assert found["capped"] is True and found["complete"] is False and found["next_cursor"] is None
    text = run("db", TASKS_DB, "-n", "100")
    assert "Notion stopped this query at 10,000 results" in text.stdout
    assert '--where "edited>' in last_line(text.stdout)


def test_db_keeps_the_cursor_when_notion_marks_the_first_page_incomplete(notion):
    """The mark may come before the last page: the next page is still offered, and nothing says complete."""
    notion.query_cap = 3
    notion.cap_marks_every_page = True
    for i in range(5):
        notion.add_row(TASKS, uid(600 + i), task(f"Capped {i}"), edited=f"2026-10-0{i + 1}T00:00:00.000Z")
    found = json.loads(run("db", TASKS_DB, "-n", "2", "--json").stdout)
    assert found["capped"] is True and found["complete"] is False and found["next_cursor"]
    assert "--cursor" in last_line(run("db", TASKS_DB, "-n", "2").stdout)


# -- reads stay reads ---------------------------------------------------------

def test_co_notion_has_these_commands():
    assert set(get_command(app).commands["notion"].commands) == {"check", "replace", "comment", "comments", "pages", "search", "page", "db", "columns",
                                                                 "changes", "show", "create", "append", "add", "update",
                                                                 "trash", "restore"}


def test_every_request_a_read_command_makes_is_a_read(notion):
    """GET, or the two POSTs Notion uses for reading: search and a data source query."""
    for args in (["check", "--target", ROADMAP], ["pages"], ["search", "road"], ["page", ROADMAP],
                 ["db", TASKS_DB, "--where", "Status=Done"], ["columns", TASKS_DB],
                 ["changes", "--since", "2026-01-01T00:00Z", "--json"], ["show", ROW, "--json"]):
        assert run(*args).exit_code == 0, args
    assert notion.sent
    assert all(method == "GET" or (method == "POST" and (path == "search" or path.endswith("/query")))
               for method, path, _ in notion.sent if method != "SLEEP")


def test_a_database_command_given_a_page_says_so_and_points_at_the_databases(notion):
    run("db", TASKS_DB)                     # the last list is now the rows of Tasks
    result = run("columns", "1")            # row 1 is a page, not a database
    assert result.exit_code == 1
    assert "Write docs is a page (a row of a database), not a database" in result.stderr
    assert last_line(result.stderr) == "Next: co notion pages --type database"


def test_a_page_shows_its_properties_under_a_heading_and_its_times_labelled(notion):
    out = run("page", ROW).stdout
    assert out.splitlines()[1].startswith("Edited: ") and "Created: " in out.splitlines()[1]
    assert "\nProperties\n  Status: In progress\n" in out and "No content." in out


def test_a_title_with_line_breaks_is_shown_on_one_line_and_kept_whole_in_json(notion):
    two_lines = "Why Do Humans Need Sleep?\nSleep is one of the most important processes."
    notion.add_page(uid(80), two_lines, parent={"type": "page_id", "page_id": ROADMAP},
                    edited="2026-11-24T00:00:00.000Z")
    one_line = "Why Do Humans Need Sleep? Sleep is one of the most important processes."
    listed = run("pages", "--type", "page").stdout
    assert re.search(r"\n\s*1\.\s+page\s+2026-11-24\s+" + re.escape(one_line) + "\n", listed)
    assert "\nSleep is one" not in listed
    shown = run("page", uid(80)).stdout
    assert shown.splitlines()[0] == f"{one_line}  {uid(80)}"
    doc = run("page", uid(80), "--md").stdout
    assert f"\n# {one_line}\n" in doc and 'title: "Why Do Humans Need Sleep?\\nSleep' in doc
    assert json.loads(run("page", uid(80), "--json").stdout)["title"] == two_lines


def test_md_keeps_backticks_inside_code(notion):
    from markdown_it import MarkdownIt
    from connectonion.cli.commands import notion_markdown as md
    span = md.inline([_styled("a`b", code=True)])
    assert MarkdownIt().parseInline(span)[0].children[0].content == "a`b"
    block = md.block_markdown({"type": "code", "code": {"language": "md",
                                                         "rich_text": [{"plain_text": "before\n```\nafter"}]}})
    tokens = [t for t in MarkdownIt().parse(block) if t.type == "fence"]
    assert len(tokens) == 1 and tokens[0].content == "before\n```\nafter\n"

# -- writes: preview first, --yes to change, read back --------------------------

def test_create_previews_the_exact_blocks_and_writes_nothing(notion):
    result = run("create", ROADMAP, "Meeting notes", "--text", "# Agenda\n\n- one\n- [ ] two\n\nplain words")
    assert result.exit_code == 0, result.output
    assert "Nothing changed in Notion" in result.stdout and not writes(notion)
    for line in ("# Agenda", "- one", "- [ ] two", "plain words"):
        assert "    " + line in result.stdout
    assert "heading_1 ×1" in result.stdout and "to_do ×1" in result.stdout


def test_create_then_read_back_shows_what_was_written(notion):
    created = run("create", ROADMAP, "Meeting notes", "--text", "-", "--yes", input="# Agenda\n\nfirst\n\nsecond\n")
    assert created.exit_code == 0, created.output
    new_id = re.search(r"Created Meeting notes (\S+)", created.stdout)[1]
    back = run("page", new_id, "--md")             # the exact blocks, in Markdown
    assert "## Agenda\n\nfirst\n\nsecond" in back.stdout
    shown = run("page", ROADMAP)
    assert re.search(r"\d+\.\s+Meeting notes", shown.stdout)
    assert new_id in [c["id"] for c in json.loads(run("page", ROADMAP, "--json").stdout)["coverage"]["child_pages"]]


def test_long_content_is_split_by_count_and_bytes_and_nothing_is_lost(notion):
    text = "\n\n".join("段落" * 600 + str(i) for i in range(260))   # 260 paragraphs of 3-byte characters
    blocks = api.text_blocks(text)
    parts = api.batches(blocks)
    assert sum(len(p) for p in parts) == len(blocks) == 260
    # Under the cap in both encodings httpx may use for the body.
    assert all(len(p) <= 100 and len(json.dumps(p).encode()) <= api.MAX_PAYLOAD_BYTES for p in parts)
    result = run("create", ROADMAP, "Long", "--text", "-", "--yes", input=text)
    assert result.exit_code == 0, result.output
    new_id = re.search(r"Created Long (\S+)", result.stdout)[1]
    assert len(notion.blocks[new_id]) == 260


def test_text_is_split_by_notions_utf16_measure():
    pieces = api.split_text("😀" * 1500)          # 3000 UTF-16 units
    assert [len(p.encode("utf-16-le")) // 2 for p in pieces] == [2000, 1000]
    with pytest.raises(api.NotionError):
        api.rich("x" * (api.MAX_TEXT * api.MAX_RICH_ITEMS + 1))


def test_a_write_that_stops_part_way_says_what_is_confirmed_and_resumes_without_duplicates(notion):
    text = "\n\n".join(f"p{i}" for i in range(150))
    notion.fail("PATCH", f"blocks/{ROADMAP}/children", httpx.Response(400, json={
        "object": "error", "status": 400, "code": "validation_error", "message": "temporary refusal"}), times=0)
    before = len(notion.blocks[ROADMAP])
    # Let the first batch land, refuse the second.
    calls = {"n": 0}
    original = notion.handle

    def second_refused(request):
        if request.method == "PATCH":
            calls["n"] += 1
            if calls["n"] == 2:
                return httpx.Response(400, json={"object": "error", "status": 400, "code": "validation_error",
                                                 "message": "temporary refusal"})
        return original(request)
    notion.handle = second_refused
    failed = run("append", ROADMAP, text, "--yes")
    assert failed.exit_code == 1
    assert "100 of 150 blocks are confirmed" in failed.stderr
    assert f"co notion append {ROADMAP} - --start-at 100 --yes" in failed.stderr
    notion.handle = original
    resumed = run("append", ROADMAP, "-", "--start-at", "100", "--yes", input=text)
    assert resumed.exit_code == 0, resumed.output
    added = [api.plain(b["paragraph"]["rich_text"]) for b in notion.blocks[ROADMAP][before:]]
    assert added == [f"p{i}" for i in range(150)]


def test_a_write_that_times_out_is_not_replayed(notion):
    notion.fail("PATCH", f"blocks/{ROADMAP}/children", httpx.ReadTimeout("slow"))
    result = run("append", ROADMAP, "one line", "--yes")
    assert result.exit_code == 1
    assert "0 of 1 blocks are confirmed" in result.stderr and "may or may not have been written" in result.stderr
    assert "may already be on the page: read it first" in result.stderr
    assert len([s for s in notion.sent if s[0] == "PATCH"]) == 1


def test_a_create_that_gets_a_5xx_is_unknown_not_failed(notion):
    notion.fail("POST", "pages", httpx.Response(502, json={"object": "error", "status": 502, "code": "bad_gateway",
                                                           "message": "Bad gateway"}))
    result = run("create", ROADMAP, "Twice?", "--yes")
    assert result.exit_code == 1 and "may or may not have been made" in result.stderr
    assert "Do not rerun blindly" in result.stderr
    assert len([s for s in notion.sent if s[:2] == ("POST", "pages")]) == 1


def test_append_to_an_anchored_link_appends_to_the_page(notion):
    link = "https://www.notion.so/Roadmap-" + ROADMAP.replace("-", "") + "#" + CHILD.replace("-", "")
    assert run("append", link, "x", "--yes").exit_code == 0
    assert writes(notion)[-1][1] == f"blocks/{ROADMAP}/children"


def styled_page(notion):
    """One paragraph in four pieces: plain, bold, a link, a mention; then a to-do and a nested line."""
    bold = {**rich("Friday")[0], "annotations": {"bold": True, "color": "red"}}
    link = {"type": "text", "plain_text": "the plan", "text": {"content": "the plan", "link": {"url": "https://a.test"}}}
    mention = {"type": "mention", "plain_text": "@Ann", "annotations": {"bold": False}, "mention": {
        "type": "user", "user": {"id": "user-ann", "name": "Ann", "person": {"email": "ann@example.com"}}}}
    page = uid(70)
    notion.add_page(page, "Launch", blocks=[
        {"type": "paragraph", "paragraph": {"rich_text": [*rich("Due "), bold, *rich(", see "), link, *rich(" by "), mention]}},
        {"type": "to_do", "to_do": {"rich_text": rich("Call the printer"), "checked": True}, "children": [para("ask about paper")]},
        para("same same"), para("aaa")])
    return page


def test_replace_previews_the_block_then_changes_only_that_passage(notion):
    page = styled_page(notion)
    preview = run("replace", page, "--old", "Friday", "--new", "Monday")
    assert preview.exit_code == 0 and not writes(notion)
    shown = " ".join(preview.stdout.split())      # the preview wraps at the terminal's width
    assert "Due Friday, see the plan by @Ann" in shown and "Due Monday, see the plan by @Ann" in shown
    done = CliRunner().invoke(app, shlex.split(last_line(preview.output).split("co ", 1)[1]))
    assert done.exit_code == 0, done.output
    (method, path, body), = writes(notion)
    assert (method, path) == ("PATCH", f"blocks/{notion.blocks[page][0]['id']}")
    items = body["paragraph"]["rich_text"]
    assert [i.get("text", {}).get("content") for i in items] == ["Due ", "Monday", ", see ", "the plan", " by ", None]
    assert items[1]["annotations"] == {"bold": True, "color": "red"}
    assert items[3]["text"]["link"] == {"url": "https://a.test"}
    assert items[5]["mention"] == {"type": "user", "user": {"id": "user-ann"}}
    assert "Due Monday, see" in run("page", page).stdout.replace("*", "")


def test_replace_across_styles_takes_the_first_ones_and_can_take_text_out(notion):
    page = styled_page(notion)
    assert run("replace", page, "--old", "Friday, see the", "--new", "Monday: the", "--yes").exit_code == 0
    items = writes(notion)[-1][2]["paragraph"]["rich_text"]
    assert [i["text"]["content"] for i in items[:3]] == ["Due ", "Monday: the", " plan"]
    assert items[1]["annotations"]["bold"] and items[2]["text"]["link"]
    assert run("replace", page, "--old", " the printer", "--new", "", "--yes").exit_code == 0
    assert writes(notion)[-1][2] == {"to_do": {"rich_text": [{"type": "text", "text": {"content": "Call"}}]}}
    assert notion.blocks[page][1]["to_do"]["checked"] is True
    assert run("replace", page, "--old", "about paper", "--new", "about ink", "--yes").exit_code == 0   # nested


@pytest.mark.parametrize("old, says", [
    ("Saturday", "is not on this page"), ("same", "on this page 2 times"), ("aa", "on this page 2 times"),
    ("by @Ann", "mention or an equation"), ("paper same", "is not on this page")])
def test_replace_changes_nothing_when_the_text_is_not_one_plain_passage(notion, old, says):
    result = run("replace", styled_page(notion), "--old", old, "--new", "x", "--yes")
    assert result.exit_code == 1 and says in " ".join(result.output.split()) and not writes(notion)


def test_replace_refuses_an_empty_old_a_long_page_and_a_block_too_big(notion, monkeypatch):
    page = styled_page(notion)
    assert run("replace", page, "--old", "", "--new", "x", "--yes").exit_code == 2
    long = run("replace", page, "--old", "Friday", "--new", "x" * 4500, "--yes")
    assert long.exit_code == 0, long.output
    assert [len(i["text"]["content"]) for i in writes(notion)[-1][2]["paragraph"]["rich_text"][1:4]] == [2000, 2000, 500]
    sent = len(writes(notion))
    monkeypatch.setattr(api, "MAX_RICH_ITEMS", 3)
    assert run("replace", page, "--old", "Due", "--new", "By", "--yes").exit_code == 1
    monkeypatch.setattr(api, "block_tree", lambda *a, **k: ([], {"complete": False, "stopped": "blocks"}))
    assert "too large to read whole" in " ".join(run("replace", page, "--old", "Due", "--new", "By", "--yes").output.split())
    assert len(writes(notion)) == sent


def test_add_previews_then_creates_a_row_in_the_data_source_and_reads_back(notion):
    preview = run("add", TASKS_DB, "Write docs 2", "--set", "status=in progress", "--set", "Tags=docs, Q4")
    assert preview.exit_code == 0 and "would add this row to Tasks" in preview.stdout and not writes(notion)
    done = run("add", TASKS_DB, "Write docs 2", "--set", "status=in progress", "--set", "Tags=docs, Q4",
               "--set", "Done=yes", "--set", "Due=2026-10-31..2026-11-02", "--set", "Points=3", "--yes")
    assert done.exit_code == 0, done.output
    (method, path, body), = writes(notion)
    assert body["parent"] == {"type": "data_source_id", "data_source_id": TASKS}
    assert body["properties"]["Status"] == {"status": {"name": "In progress"}}
    assert body["properties"]["Due"] == {"date": {"start": "2026-10-31", "end": "2026-11-02"}}
    new_id = re.search(r"Added Write docs 2 (\S+)", done.stdout)[1]
    props = json.loads(run("page", new_id, "--json").stdout)["properties"]
    assert props["Status"]["value"] == "In progress" and props["Tags"]["value"] == ["docs", "q4"]
    assert props["Points"]["value"] == 3


@pytest.mark.parametrize("assignment, says", [
    ("Priority=high", "No column 'Priority'"),
    ("Status=Blocked", "No Status option 'Blocked'. Valid: Not started, In progress, Done"),
    ("Points=three", "Points takes a number"),
    ("Points=nan", "Points takes a finite number"),
    ("Due=next week", "Due takes a date"),
    ("Done=maybe", "Done takes yes or no"),
    ("Owner=Nobody", "No member of this workspace is called 'Nobody'"),
    ("Owner=", "Owner takes names, emails or user ids"),
    ("Related=https://example.com/x", "has no Notion page or database id"),
    ("Related=" + uid(404), "Could not find object"),
    ("Status", "--set takes Name=value"),
    ("Name=Other", "give it as the second argument"),
])
def test_add_checks_every_value_before_anything_is_written(notion, assignment, says):
    result = run("add", TASKS_DB, "Write docs", "--set", assignment, "--yes")
    assert result.exit_code == 1 and says in result.stderr and not writes(notion)


def test_update_changes_only_the_named_fields_and_previews_old_to_new(notion):
    preview = run("update", ROW, "--set", "Status=Done", "--add", "Tags=urgent", "--remove", "Tags=q4", "--clear", "Points")
    assert preview.exit_code == 0, preview.output
    assert "In progress → Done" in preview.stdout and "docs, q4 → docs, urgent" in preview.stdout
    assert "0 → (empty)" in preview.stdout and not writes(notion)
    done = run("update", ROW, "--set", "Status=Done", "--add", "Tags=urgent", "--remove", "Tags=q4", "--clear", "Points",
               "--yes")
    assert done.exit_code == 0, done.output
    (method, path, body), = writes(notion)
    assert (method, path) == ("PATCH", f"pages/{ROW}")
    assert set(body["properties"]) == {"Status", "Tags", "Points"}
    props = json.loads(run("page", ROW, "--json").stdout)["properties"]
    assert props["Status"]["value"] == "Done" and props["Tags"]["value"] == ["docs", "urgent"]
    assert props["Points"]["value"] is None and len(props["Related"]["value"]) == 30


def test_update_refuses_a_column_named_twice_and_an_empty_request(notion):
    twice = run("update", ROW, "--set", "Tags=docs", "--add", "Tags=q4", "--yes")
    assert twice.exit_code == 1 and "named twice" in twice.stderr and not writes(notion)
    assert run("update", ROW).exit_code == 2


def test_a_plain_page_has_only_its_title_to_update(notion):
    assert run("update", ROADMAP, "--set", "title=Roadmap 2027", "--yes").exit_code == 0
    assert run("update", ROADMAP, "--set", "Status=Done").exit_code == 1


def test_f06_one_huge_block_is_split_before_preview_and_never_sent_over_the_cap(notion):
    text = "```\n" + "汉" * 180_000 + "\n```"
    blocks = api.text_blocks(text)
    assert len(blocks) > 1 and all(b["type"] == "code" for b in blocks)
    assert "".join(api.plain(b["code"]["rich_text"]) for b in blocks) == "汉" * 180_000
    assert all(api.weight({"children": p}) <= api.MAX_PAYLOAD_BYTES for p in api.batches(blocks))
    preview = run("append", ROADMAP, "-", input=text)
    assert f"code ×{len(blocks)}" in preview.stdout
    assert run("append", ROADMAP, "-", "--yes", input=text).exit_code == 0
    patches = [s for s in writes(notion) if s[0] == "PATCH"]
    assert all(len(r.content) <= api.REQUEST_LIMIT_BYTES for r in notion.requests if r.method == "PATCH")
    assert sum(len(b["children"]) for _, _, b in patches) == len(blocks)


def test_f06_a_title_too_large_for_one_request_is_refused_before_sending(notion):
    result = run("create", ROADMAP, "题" * 95_000, "--yes")
    assert result.exit_code == 1 and "Nothing was sent" in result.stderr
    assert not writes(notion)


def test_f06_a_new_pages_first_batch_leaves_room_for_its_properties(notion):
    blocks = api.text_blocks("\n\n".join("段" * 1900 for _ in range(60)))
    created = api.create_page(ROADMAP, "长" * 30_000, blocks)
    first = next(r for r in notion.requests if r.method == "POST" and r.url.path.endswith("/pages"))
    assert len(first.content) <= api.REQUEST_LIMIT_BYTES
    assert len(notion.blocks[created["id"]]) == len(blocks)


def test_a_first_block_that_does_not_fit_beside_the_title_is_appended_after_create(notion):
    blocks = api.text_blocks("文" * 60_000)          # fits a request alone, not beside the title below
    title = "题" * 25_000
    assert len(blocks) == 1 and api.weight(blocks[0]) <= api.BLOCK_LIMIT_BYTES
    created = api.create_page(ROADMAP, title, blocks)
    posts = [r for r in notion.requests if r.method in ("POST", "PATCH")]
    assert all(len(r.content) <= api.REQUEST_LIMIT_BYTES for r in posts)
    create = json.loads(posts[0].content)
    assert create["children"] == [] and posts[1].method == "PATCH"
    assert api.plain(notion.blocks[created["id"]][0]["paragraph"]["rich_text"]) == "文" * 60_000


def test_a_write_previews_from_a_row_number_and_its_next_line_uses_the_id(notion):
    run("db", TASKS_DB)
    preview = run("update", "1", "--set", "Status=Done")
    assert preview.exit_code == 0, preview.output
    assert last_line(preview.stdout) == f"Next: co notion update {ROW} --set Status=Done --yes"
    assert not writes(notion)


def test_yes_with_a_bare_row_number_is_refused(notion):
    run("db", TASKS_DB)
    result = run("update", "1", "--set", "Status=Done", "--yes")
    assert result.exit_code == 2 and "give the id the preview printed" in result.output
    assert not writes(notion)


def test_yes_with_a_row_and_its_listing_writes(notion):
    listed = run("db", TASKS_DB)
    token = re.search(r"Listing: ([0-9a-f]{32})", listed.stdout)[1]
    result = run("update", "1", "--set", "Status=Done", "--listing", token, "--yes")
    assert result.exit_code == 0, result.output
    assert "Status: Done" in run("page", ROW).stdout


def test_a_write_preview_shows_a_title_with_line_breaks_on_one_line(notion):
    notion.add_page(uid(81), "Sleep notes\nWeek 1", parent={"type": "page_id", "page_id": ROADMAP})
    preview = run("append", uid(81), "more").stdout
    assert "would append to Sleep notes Week 1" in preview and "\nWeek 1" not in preview


# -- text from standard input: the preview's Next line works when copied (as co asana comment) --

def _next_args(output):
    """The preview's Next command as arguments for run(): what a person or agent would copy."""
    words = shlex.split(last_line(output).removeprefix("Next: "))
    assert words[:2] == ["co", "notion"]
    return words[2:]


def test_one_line_from_stdin_goes_into_next_and_the_copied_command_writes_it(notion):
    preview = run("append", CHILD, "-", input="hello from stdin\n")
    assert preview.exit_code == 0, preview.output
    args = _next_args(preview.stdout)
    assert "hello from stdin" in args and "-" not in args and "pipe the same text" not in preview.stdout
    done = run(*args)                                   # no standard input this time
    assert done.exit_code == 0, done.output
    assert "hello from stdin" in run("page", CHILD, "--md").stdout


def test_lines_from_stdin_are_piped_again_and_next_says_so(notion):
    text = "# Notes\n- first\n- second\n"
    preview = run("append", CHILD, "-", input=text)
    assert "pipe the same text into the command below" in preview.stdout
    args = _next_args(preview.stdout)
    assert args[-2:] == ["-", "--yes"]
    assert run(*args).exit_code == 2                    # nothing piped: refused, nothing written
    assert run(*args, input=text).exit_code == 0
    assert "- first" in run("page", CHILD, "--md").stdout


def test_text_that_starts_with_a_dash_goes_after_double_dash(notion):
    preview = run("append", CHILD, "-", input="-1 point for style\n")
    assert " --yes -- " in last_line(preview.stdout)
    assert run(*_next_args(preview.stdout)).exit_code == 0
    assert "-1 point for style" in run("page", CHILD, "--md").stdout


def test_create_and_add_carry_one_line_of_stdin_text_too(notion):
    created = run("create", ROADMAP, "Stdin page", "--text", "-", input="body from stdin\n")
    args = _next_args(created.stdout)
    assert "--text=body from stdin" in args
    made = run(*args)
    new_id = re.search(r"([0-9a-f-]{36})", made.stdout)[1]
    assert "body from stdin" in run("page", new_id, "--md").stdout
    added = run("add", TASKS_DB, "Stdin row", "--text", "-", input="row body\n")
    assert "--text=row body" in _next_args(added.stdout) and run(*_next_args(added.stdout)).exit_code == 0


@pytest.mark.parametrize("fence, language", [
    ("py", "python"), ("Python", "python"), ("js", "javascript"), ("ts", "typescript"), ("sh", "shell"),
    ("bash", "bash"), ("yml", "yaml"), ("c++", "c++"), ("python title=x.py", "python"), ("", "plain text"),
    ("brainfuck", "plain text"),
])
def test_a_fence_language_is_sent_as_the_name_notion_takes(fence, language):
    (block,) = api.text_blocks(f"```{fence}\nprint(1)\n```")
    assert block["type"] == "code" and block["code"]["language"] == language


def test_a_short_fence_language_writes_and_the_preview_shows_what_is_sent(notion):
    text = "```py\nprint(1)\n```"
    preview = run("append", ROADMAP, text)
    assert preview.exit_code == 0 and "python" in preview.stdout and not writes(notion)
    done = run("append", ROADMAP, text, "--yes")
    assert done.exit_code == 0, done.output
    (method, path, body), = writes(notion)
    assert body["children"][0]["code"]["language"] == "python"


def test_a_new_tag_is_added_as_a_new_option_and_the_preview_marks_it(notion):
    preview = run("add", TASKS_DB, "Plan launch", "--set", "Tags=docs, launch")
    assert preview.exit_code == 0, preview.output
    assert "docs, launch (new option)" in preview.stdout and not writes(notion)
    done = run("add", TASKS_DB, "Plan launch", "--set", "Tags=docs, launch", "--yes")
    assert done.exit_code == 0, done.output
    (method, path, body), = writes(notion)
    assert body["properties"]["Tags"] == {"multi_select": [{"name": "docs"}, {"name": "launch"}]}


def test_update_adds_a_new_tag_but_removes_only_existing_ones_and_never_invents_a_status(notion):
    preview = run("update", ROW, "--add", "Tags=launch")
    assert preview.exit_code == 0 and "launch (new option)" in preview.stdout
    gone = run("update", ROW, "--remove", "Tags=nope", "--yes")
    assert gone.exit_code == 1 and "No Tags option 'nope'" in gone.stderr
    status = run("update", ROW, "--set", "Status=Blocked", "--yes")
    assert status.exit_code == 1 and "No Status option 'Blocked'" in status.stderr and not writes(notion)
    done = run("update", ROW, "--add", "Tags=launch", "--yes")
    assert done.exit_code == 0, done.output
    props = json.loads(run("page", ROW, "--json").stdout)["properties"]
    assert props["Tags"]["value"] == ["docs", "q4", "launch"]


# -- what REM reads: changes --since and show --json (#3249) -----------------------------

def test_changes_lists_pages_edited_since_oldest_first_and_stops_at_older_ones(notion):
    notion.add_page(uid(40), "Old", edited="2026-09-01T00:00:00.000Z")
    notion.add_page(uid(41), "Newer", edited="2026-11-02T10:05:00.000Z")
    notion.add_page(uid(42), "Newest", edited="2026-11-03T08:00:00.000Z")
    result = run("changes", "--since", "2026-11-01T00:00Z", "--json")
    assert result.exit_code == 0, result.output
    found = json.loads(result.stdout)
    assert [i["title"] for i in found["items"]] == ["Newer", "Newest"]
    assert found["since"].startswith("2026-11-01T00:00") and found["until"]
    assert set(found["items"][0]) == {"id", "time", "title", "parent", "link"}
    assert "Next: co notion show" in result.stderr


def test_changes_keeps_the_minute_since_falls_in(notion):
    notion.add_page(uid(41), "Same minute", edited="2026-11-02T10:05:00.000Z")
    found = json.loads(run("changes", "--since", "2026-11-02T10:05:20Z", "--json").stdout)
    assert [i["title"] for i in found["items"]] == ["Same minute"]


def test_changes_reads_again_the_minutes_notion_may_index_late(notion):
    """Search can list an edit after the read that should have found it: the next read looks back."""
    notion.add_page(uid(43), "Indexed late", edited="2026-11-02T09:58:00.000Z")
    notion.add_page(uid(44), "Long before", edited="2026-11-02T09:40:00.000Z")
    found = json.loads(run("changes", "--since", "2026-11-02T10:05:20Z", "--json").stdout)
    assert [i["title"] for i in found["items"]] == ["Indexed late"]
    assert found["since"].startswith("2026-11-02T10:05:20")


@pytest.mark.parametrize("since", ["2026-11-01", "yesterday", "2999-01-01T00:00Z"])
def test_changes_refuses_a_time_without_a_zone_or_in_the_future(notion, since):
    result = run("changes", "--since", since)
    assert result.exit_code == 2 and not notion.sent


def test_changes_that_would_not_end_says_incomplete_and_lists_nothing(notion, monkeypatch):
    from connectonion.cli.commands import notion_commands
    monkeypatch.setattr(notion_commands, "CHANGES_PAGE_LIMIT", 1)
    for n in range(150):
        notion.add_page(uid(1000 + n), f"P{n}", edited="2026-11-05T00:00:00.000Z")
    result = run("changes", "--since", "2026-11-01T00:00Z", "--json")
    assert result.exit_code == 1 and "incomplete" in result.stderr and not result.stdout.strip()


def test_show_json_is_the_shape_rem_reads(notion):
    result = run("show", ROW, "--json")
    assert result.exit_code == 0, result.output
    item = json.loads(result.stdout)
    assert {"id", "title", "text", "author", "author_id", "time", "link", "properties", "complete"} <= set(item)
    assert item["title"] == "Write docs" and item["author"] == "Ann" and item["author_id"] == "user-ann"
    assert item["properties"]["Status"] == "In progress" and item["complete"] is True


def test_show_never_guesses_an_author_this_key_cannot_read(notion):
    notion.users.clear()
    item = json.loads(run("show", ROW, "--json").stdout)
    assert item["author"] is None and item["author_id"] == "user-ann"


def test_show_says_when_the_page_was_not_read_whole(notion):
    from connectonion.cli.commands.notion_commands import _show_item
    shown = _show_item(api.read_page(ROADMAP, max_blocks=2))
    assert shown["complete"] is False and "[INCOMPLETE:" in shown["text"]


def test_a_deleted_or_unshared_page_exits_1(notion):
    assert run("show", uid(999)).exit_code == 1


def test_changes_and_show_print_a_title_with_line_breaks_on_one_line(notion):
    notion.add_page(uid(82), "Sleep\nWeek 1", edited="2026-11-24T00:00:00.000Z")
    assert "Sleep Week 1" in run("changes", "--since", "2026-11-20T00:00Z").stdout
    assert run("show", uid(82)).stdout.splitlines()[0] == f"Sleep Week 1  {uid(82)}"
    assert json.loads(run("show", uid(82), "--json").stdout)["title"] == "Sleep\nWeek 1"


def test_show_takes_a_row_number_from_the_last_list_as_its_help_says(notion):
    assert run("pages").exit_code == 0
    expected = json.loads(run("page", "1", "--json").stdout)["id"]
    result = run("show", "1", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["id"] == expected


# -- people and related pages ----------------------------------------------------------

BEN = uid(71)


@pytest.fixture
def people(notion):
    for id_, name, email in ((BEN, "Ben Okafor", "ben@example.com"), (uid(72), "Sam", "sam@example.com"),
                             (uid(73), "Sam", "sam2@example.com")):
        notion.users[id_] = {"object": "user", "id": id_, "type": "person", "name": name, "person": {"email": email}}
    notion.users["bot-1"] = {"object": "user", "id": "bot-1", "type": "bot", "name": "Sam"}
    return notion


def ids(body, column, kind):
    return [entry["id"] for entry in body["properties"][column][kind]]


@pytest.mark.parametrize("given", ["ben okafor", "BEN@example.com", BEN])
def test_a_person_is_set_by_name_email_or_id(people, given):
    preview = run("update", ROW, "--set", f"Owner={given}")
    assert "Ann → Ben Okafor" in preview.stdout and not writes(people)
    assert run("update", ROW, "--set", f"Owner={given}", "--yes").exit_code == 0
    (_, _, body), = writes(people)
    assert body["properties"] == {"Owner": {"people": [{"object": "user", "id": BEN}]}}


def test_two_people_with_one_name_are_never_guessed(people):
    result = run("update", ROW, "--set", "Owner=Sam", "--yes")
    assert result.exit_code == 1 and not writes(people)
    assert "2 people are called 'Sam'" in result.stderr and "sam2@example.com" in result.stderr


def test_adding_a_person_keeps_the_others_and_clearing_empties(people):
    preview = run("update", ROW, "--add", "Owner=Ben Okafor")
    assert "add Ben Okafor (1 → 2)" in preview.stdout
    assert run("update", ROW, "--add", "Owner=Ben Okafor", "--yes").exit_code == 0
    assert ids(writes(people)[-1][2], "Owner", "people") == ["user-ann", BEN]
    assert run("update", ROW, "--clear", "Owner", "--yes").exit_code == 0
    assert writes(people)[-1][2]["properties"] == {"Owner": {"people": []}}


def test_adding_a_related_page_keeps_all_thirty_past_notions_cut_at_25(notion):
    link = "https://www.notion.so/Roadmap-" + ROADMAP.replace("-", "") + "?pvs=4"
    preview = run("update", ROW, "--add", f"Related={link}", "--remove", f"Related={uid(503)}")
    assert "add Roadmap" in preview.stdout and "(30 → 30)" in preview.stdout and not writes(notion)
    command = shlex.split(last_line(preview.stdout).removeprefix("Next: "))
    assert run(*command[2:]).exit_code == 0
    (_, _, body), = writes(notion)
    assert ids(body, "Related", "relation") == [uid(500 + i) for i in range(30) if i != 3] + [ROADMAP]


def test_a_page_that_is_not_related_cannot_be_removed(notion):
    result = run("update", ROW, "--remove", f"Related={ROADMAP}", "--yes")
    assert result.exit_code == 1 and "cannot be removed" in result.stderr and not writes(notion)


def test_more_than_100_related_pages_are_refused_before_sending(notion):
    notion.add_row(TASKS, uid(31), task("Big", related=[uid(500 + i) for i in range(100)]))
    result = run("update", uid(31), "--add", f"Related={ROADMAP}", "--yes")
    assert result.exit_code == 1 and "at most 100" in result.stderr and not writes(notion)


def test_a_new_row_takes_people_and_related_pages(people):
    done = run("add", TASKS_DB, "Plan", "--set", "Owner=Ben Okafor", "--set", f"Related={ROADMAP}", "--yes")
    assert done.exit_code == 0, done.output
    (_, _, body), = writes(people)
    assert ids(body, "Owner", "people") == [BEN] and ids(body, "Related", "relation") == [ROADMAP]


# -- comments --------------------------------------------------------------------------

def block_link(notion):
    block = notion.blocks[ROADMAP][1]["id"]
    return block, "https://www.notion.so/Roadmap-" + ROADMAP.replace("-", "") + "#" + block.replace("-", "")


def test_comments_are_listed_by_thread_and_a_block_has_its_own(notion):
    first = notion.add_comment(ROADMAP, "Is this final?")
    notion.add_comment(ROADMAP, "Other topic", name="Ben")
    notion.add_comment(ROADMAP, "Yes", thread=first["discussion_id"], name="Ben")
    block, link = block_link(notion)
    notion.add_comment(block, "Which date?")
    shown = run("comments", ROADMAP).stdout
    assert shown.index("Ann: Is this final?") < shown.index("Ben: Yes") < shown.index("Ben: Other topic")
    assert "3 open comments" in shown and "Which date?" not in shown and "single blocks are not in this list" in shown
    data = json.loads(run("comments", link, "--json").stdout)
    assert data["block"] == block and [c["text"] for c in data["items"]] == ["Which date?"]


def test_more_than_one_request_of_comments_is_read(notion):
    for n in range(130):
        notion.add_comment(ROADMAP, f"c{n}")
    assert len(json.loads(run("comments", ROADMAP, "--json").stdout)["items"]) == 130


@pytest.mark.parametrize("on_block", [False, True])
@pytest.mark.parametrize("text", ["Looks good", "-1 from me"])
def test_a_comment_previews_and_its_next_line_sends_it(notion, on_block, text):
    block, link = block_link(notion)
    preview = run("comment", "--", link if on_block else ROADMAP, text)
    assert preview.exit_code == 0 and text in preview.stdout and not writes(notion)
    assert run(*shlex.split(last_line(preview.stdout).removeprefix("Next: "))[2:]).exit_code == 0
    (_, path, body), = writes(notion)
    assert path == "comments" and api.plain(body["rich_text"]) == text
    assert body["parent"] == ({"block_id": block} if on_block else {"page_id": ROADMAP})


def test_a_reply_goes_to_its_thread_and_an_unknown_thread_is_refused(notion):
    thread = notion.add_comment(ROADMAP, "Is this final?")["discussion_id"]
    assert run("comment", ROADMAP, "Yes", "--reply", thread, "--yes").exit_code == 0
    (_, _, body), = writes(notion)
    assert body["discussion_id"] == thread and "parent" not in body
    refused = run("comment", ROADMAP, "Yes", "--reply", uid(9), "--yes")
    assert refused.exit_code == 2 and "not an open thread" in refused.stderr + refused.stdout
    assert len(writes(notion)) == 1


def test_an_empty_comment_is_refused(notion):
    assert run("comment", ROADMAP, " ", "--yes").exit_code == 2 and not writes(notion)


def test_a_key_without_the_comment_permission_says_so(notion):
    notion.fail("GET", "comments", httpx.Response(403, json={"object": "error", "status": 403,
                "code": "restricted_resource", "message": "Insufficient permissions for this endpoint."}))
    result = run("comments", ROADMAP)
    assert result.exit_code == 1 and "off by default" in result.stderr


def test_a_comment_that_times_out_is_not_sent_twice(notion):
    notion.fail("POST", "comments", httpx.ReadTimeout("slow"))
    result = run("comment", ROADMAP, "Hi", "--yes")
    assert result.exit_code == 1 and "may or may not" in result.stderr and len(writes(notion)) == 1


# -- trash and restore -----------------------------------------------------------

def moves(notion):
    return [(path, body) for method, path, body in notion.sent if method == "PATCH"]


def test_trash_previews_then_moves_the_row_and_restore_brings_it_back(notion):
    preview = run("trash", ROW)
    assert preview.exit_code == 0 and moves(notion) == []
    assert "database row" in preview.stdout and "0 pages or databases" in preview.stdout
    assert last_line(preview.output) == f"Next: co notion trash {ROW} --yes"

    done = run("trash", ROW, "--yes")
    assert done.exit_code == 0 and notion.pages[ROW]["in_trash"] is True
    assert last_line(done.output) == f"Next: co notion restore {ROW}"

    assert run("restore", ROW).exit_code == 0 and notion.pages[ROW]["in_trash"] is True
    assert run("restore", ROW, "--yes").exit_code == 0 and notion.pages[ROW]["in_trash"] is False
    assert moves(notion) == [(f"pages/{ROW}", {"in_trash": True}), (f"pages/{ROW}", {"in_trash": False})]


def test_trash_counts_the_pages_inside_and_says_when_only_the_app_can_undo(notion):
    top = uid(80)
    notion.add_page(top, "Top", blocks=[para("a"), {"type": "child_page", "child_page": {"title": "In it"}}])
    shown = " ".join(run("trash", top).stdout.split())
    assert "1 pages or databases" in shown and "only in the Notion app" in shown
    done = run("trash", top, "--yes")
    assert "restore" not in last_line(done.output)
    refused = run("restore", top, "--yes")
    assert refused.exit_code == 1 and "cannot be restored" in " ".join(refused.output.split())


@pytest.mark.parametrize("verb", ["trash", "restore"])
def test_a_link_to_one_block_never_moves_its_page(notion, verb):
    link = "https://www.notion.so/Roadmap-" + ROADMAP.replace("-", "") + "#" + CHILD.replace("-", "")
    result = run(verb, link, "--yes")
    assert result.exit_code == 2 and "one block" in result.output
    assert notion.sent == []


def test_a_page_already_there_is_left_alone(notion):
    assert "not in Notion's Trash" in run("restore", ROW, "--yes").stdout
    notion.pages[ROW]["in_trash"] = True
    assert "already in Notion's Trash" in run("trash", ROW, "--yes").stdout
    assert moves(notion) == []


def test_a_row_number_with_yes_needs_its_listing_and_a_database_is_refused(notion):
    run("pages")
    assert run("trash", "1", "--yes").exit_code == 2
    assert run("trash", TASKS_DB, "--yes").exit_code == 1
    assert moves(notion) == []
