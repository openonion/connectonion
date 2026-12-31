"""What `co rem` prints in a terminal, after the UI audit of 2026-10-15.

The audit read the owner's notebook through the CLI: status said 84 of 84
people written while investigate said 4 people unfinished, one of them an
investigated page; the People table was 158 columns of markdown links and
Luma relays; status never said what waited on the owner; `investigate all
--list` printed "0 s" and led with 0-session projects; `list projects` printed
file paths; and the CLI said "Organizations" where the reader said
"Organisations".
"""

import re
import json
from datetime import date, timedelta

from rich.text import Text
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json


def shows_host(host, text):
    """The host appears as its own token (not inside a longer name): what a reader sees after a link is shortened."""
    return re.search(r"(?<![\w.-])" + re.escape(host) + r"(?![\w-])", text) is not None


def invoke(root, *args):
    return CliRunner().invoke(app, ["rem", "--root", str(root), *args])


def _stamp(notebook, record, day):
    """Mark a page investigated on `day`, its Unknowns left as they are."""
    notebook.write(record, notebook.read(record).replace("not investigated yet\n", f"investigated {day} (gmail)\n"))


# ------------------------------------------------ #3: one census for status and investigate


def _projects(root):
    """Three projects: one never written, one written long ago with Unknowns left, one written today."""
    prepare(root)
    notebook = Notebook(root)
    for slug in ("atlas", "boreal", "cirrus"):
        notebook.stub_project(f"projects/{slug}.md", slug.title(), [f"/repo/{slug}"])
    _stamp(notebook, "projects/boreal.md", "2026-01-02")
    _stamp(notebook, "projects/cirrus.md", date.today().isoformat())
    write_json(state_path(root, "map.json"), {"people": [], "orgs": [], "projects": [
        {"record": f"projects/{slug}.md", "sessions": sessions}
        for slug, sessions in (("atlas", 0), ("boreal", 2), ("cirrus", 40))]})
    return notebook


def test_investigate_counts_what_status_counts_and_not_this_weeks_pages_as_unfinished(tmp_path):
    from connectonion.cli.commands.rem_status import notebook
    _projects(tmp_path)
    result = invoke(tmp_path, "--json", "investigate")
    assert result.exit_code == 0, result.output
    projects = json.loads(result.stdout)["data"]["projects"]
    census = notebook(tmp_path)["projects"]
    assert (projects["written"], projects["mapped"]) == (census["written"], census["mapped"]) == (2, 3)
    # Boreal is written and due another pass; Cirrus was read today and is neither.
    assert projects["to_refresh"] == 1
    assert projects["next"] == ["projects/boreal.md", "projects/atlas.md"]
    text = invoke(tmp_path, "investigate").output
    assert "Unfinished" not in text and "To refresh: 1" in text and "Written: 2" in text


def test_an_investigated_person_with_new_mail_is_to_refresh_not_unwritten(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/corin.md", "Corin Marsh", ["corin@example.org"], email="corin@example.org")
    _stamp(notebook, "people/corin.md", (date.today() - timedelta(days=2)).isoformat())
    write_json(state_path(tmp_path, "map.json"), {"orgs": [], "projects": [], "people": [
        {"record": "people/corin.md", "address": "corin@example.org", "addresses": ["corin@example.org"],
         "mails": 274, "sent": 9, "last": date.today().isoformat(), "classification": "unassessed"}]})
    people = json.loads(invoke(tmp_path, "--json", "investigate").stdout)["data"]["people"]
    assert people["next"] == ["people/corin.md"]
    assert (people["written"], people["mapped"], people["to_refresh"]) == (1, 1, 1)


def test_status_names_only_pages_its_command_would_write(tmp_path):
    """The owner's company is now written from their side, so status must offer its investigation."""
    from connectonion.cli.commands.rem_status import next_to_write, notebook
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.write("people/avery.md", "# Avery Lin\n\n- Company: Mara Labs\n\nInvestigation: investigated 2026-10-01\n")
    book.stub_org("orgs/mara.md", "Mara Labs", ["maralabs.example"], [])
    book.stub_skill("skills/catalog/demo.md", "demo", "/s/demo/SKILL.md")
    write_json(state_path(tmp_path, "map.json"), {"owner": {"record": "people/avery.md", "addresses": ["avery@maralabs.example"]},
                                                  "people": [], "projects": [], "orgs": []})
    assert notebook(tmp_path)["orgs"] == {"mapped": 1, "written": 0}
    assert next_to_write(tmp_path, notebook(tmp_path), scheduled=True) == ("1 organisations page queued for tonight", [])
    assert next_to_write(tmp_path, notebook(tmp_path)) == ("1 organisations page not written", ["investigate", "orgs"])


# ------------------------------------------------ #7: the People table


def _row(name, **fields):
    return {"record": f"people/{name.lower()}.md", "name": name, "company": "", "role": "", "phone": "",
            "emails": [], "last_contact": "2026-10-14", "mails": 3, "open_threads": 1, "written": 1, **fields}


def test_the_table_reads_as_words_fits_the_terminal_and_never_shows_a_relay(monkeypatch):
    from connectonion.cli.commands.rem_table import draw
    monkeypatch.setenv("COLUMNS", "100")
    rows = [_row("Corin Marsh", company="[OpenOnion](../orgs/openonion.md)", role="Co-founder",
                 emails=["usr-fixture0000000@user.luma-mail.com", "corin.marsh@example.com"]),
            _row("Arjun Desai", company="[University of New South Wales](../orgs/unsw.md)",
                 role="Project owner, Group P115 of COMP3900 at UNSW", emails=["s.lee@student.unsw.edu.au"],
                 phone="0491570159 [sensitive]"),
            _row("Luma Guest", emails=["usr-abc@user.luma-mail.com"])]
    lines = Text.from_markup(draw(rows)).plain.splitlines()
    assert all(len(line) <= 100 for line in lines), lines
    assert "Status" not in lines[0] and "written" not in "\n".join(lines)   # the same on every row
    corin = next(line for line in lines if line.startswith("Corin Marsh"))
    assert "OpenOnion" in corin and "](" not in corin and "[" not in corin
    assert "corin.marsh@" in corin and "luma-mail" not in "\n".join(lines)


def test_the_table_hides_private_text_cells(monkeypatch):
    from connectonion.cli.commands.rem_table import draw
    monkeypatch.setenv("COLUMNS", "100")
    for field in ("name", "company", "role", "phone"):
        for label in ("sensitive", "SENSITIVE", "personal", "PeRsOnAl"):
            row = _row("Corin Marsh")
            row[field] = f"0491570156 [{label}] [5]"
            lines = Text.from_markup(draw([row])).plain.splitlines()
            assert "(private)" in lines[1].split()
            assert "0491570156" not in "\n".join(lines)
            assert label.lower() not in "\n".join(lines).lower()


def test_the_table_keeps_status_when_rows_differ(monkeypatch):
    from connectonion.cli.commands.rem_table import draw
    monkeypatch.setenv("COLUMNS", "200")
    lines = Text.from_markup(draw([_row("Corin"), _row("Gret", written=0)])).plain.splitlines()
    assert "Status" in lines[0] and any(line.rstrip().endswith("mapped") for line in lines)


# ------------------------------------------------ #5: list prints names


def test_list_projects_prints_titles_with_the_path_beside_them(tmp_path):
    notebook = _projects(tmp_path)
    notebook.write("projects/atlas.md", notebook.read("projects/atlas.md").replace("# Atlas", "# Atlas Platform"))
    lines = invoke(tmp_path, "search", "--in", "projects").output.splitlines()
    atlas = next(line for line in lines if "projects/atlas.md" in line)
    assert atlas.startswith("Atlas Platform") and atlas.index("Atlas Platform") < atlas.index("projects/atlas.md")
    assert json.loads(invoke(tmp_path, "--json", "search", "--in", "projects").stdout)["data"][0].startswith("projects/")


# ------------------------------------------------ #10: what waits on you, the budget, the last run


THREADS = ("## Open threads\n- Ellis owes Corin the signed contract by 2026-10-20. [1]\n"
           "- Corin promised the deck. [2]\n- Unknown — not investigated yet\n\n")


def test_open_threads_are_counted_as_the_reader_counts_them(tmp_path):
    from connectonion.rem.census import direction, open_threads
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_person("people/me.md", "Ellis Yew", ["me@example.org"], email="me@example.org")
    book.stub_person("people/corin.md", "Corin Marsh", ["corin@example.org"], email="corin@example.org")
    page = book.read("people/corin.md")
    book.write("people/corin.md", page.replace(page[page.index("## Open threads"):page.index("## ", page.index(
        "## Open threads") + 3)], THREADS))
    write_json(state_path(tmp_path, "map.json"), {"owner": {"record": "people/me.md", "addresses": []}})
    assert open_threads(tmp_path, as_of=date(2026, 10, 19)) == {"open": 2, "mine": 1, "theirs": 1, "other": 0, "quiet": 0}
    assert direction("The user needs to reply to Mara") == "mine"
    assert direction("None identified") == "plain"


def test_status_leads_with_what_waits_on_you_and_keeps_budget_to_two_lines(tmp_path, monkeypatch):
    from connectonion.cli.commands import rem_status
    for name in ("_notebook", "_today", "_mailboxes", "_archive"):
        monkeypatch.setattr(rem_status, name, lambda *a, **k: [])
    monkeypatch.setattr(rem_status, "_header", lambda *a: ["co rem status"])
    monkeypatch.setattr("connectonion.rem.census.open_threads", lambda root, found=None: {"open": 159, "mine": 31})
    value = {"investigation_quota": {"spent_points": 0.1, "budget_points": 35},
             "codex_week": "0% used on pro; resets Thu 22 Oct 17:24"}
    plain = Text.from_markup(rem_status.card(tmp_path, value, lambda arguments: "")).plain.splitlines()
    assert plain[2] == "Waiting on you   33 of 161 open items"
    budget = plain.index(next(line for line in plain if line.startswith("Budget")))
    assert plain[budget + 1].strip() == "Codex week 0% used on pro · resets Thu 22 Oct 17:24"
    assert plain[budget + 2] == ""
    verbose = Text.from_markup(rem_status.card(tmp_path, value, lambda arguments: "", verbose=True)).plain
    assert "1% of your Codex week" in verbose


def test_the_last_run_is_the_last_one_that_finished(tmp_path, monkeypatch):
    from zoneinfo import ZoneInfo
    from connectonion.cli.commands import rem_status
    prepare(tmp_path)
    write_json(state_path(tmp_path, "runs/run_" + "a" * 32 + ".json"), {
        "id": "run_" + "a" * 32, "started_at": "2026-10-15T08:01:43+00:00", "phase": "sync",
        "outcome": "completed", "changed": ["people/corin.md"]})
    write_json(state_path(tmp_path, "runs/run_" + "b" * 32 + ".json"), {
        "id": "run_" + "b" * 32, "started_at": "2026-10-15T08:05:22+00:00", "phase": "daily-update",
        "outcome": "running", "changed": [], "host": "another-machine"})
    monkeypatch.setattr(rem_status, "_zone", lambda root: ZoneInfo("Australia/Sydney"))
    lines = Text.from_markup("\n".join(rem_status._last_runs(tmp_path))).plain.splitlines()
    assert lines[0] == "Last run         sync · completed"
    assert lines[1].strip() == "2026-10-15 19:01 · 1 page changed"
    assert lines[2].strip() == "daily-update running since 19:05"


def test_the_last_run_says_the_model_and_effort_its_worker_ran_at(tmp_path, monkeypatch):
    from zoneinfo import ZoneInfo
    from connectonion.cli.commands import rem_status
    prepare(tmp_path)
    write_json(state_path(tmp_path, "runs/run_" + "a" * 32 + ".json"), {
        "id": "run_" + "a" * 32, "started_at": "2026-10-15T08:01:43+00:00", "phase": "daily-update",
        "outcome": "completed", "changed": [], "model": "gpt-6-luna", "effort": "medium", "speed": "fast"})
    monkeypatch.setattr(rem_status, "_zone", lambda root: ZoneInfo("Australia/Sydney"))
    lines = Text.from_markup("\n".join(rem_status._last_runs(tmp_path))).plain.splitlines()
    assert lines[1].strip() == "2026-10-15 19:01 · 0 pages changed · gpt-6-luna at medium effort, fast"


# ------------------------------------------------ #4: investigate all --list


def test_the_list_ranks_by_evidence_and_gives_a_skill_no_unit(tmp_path):
    _projects(tmp_path)
    Notebook(tmp_path).stub_skill("skills/catalog/demo.md", "demo", "/s/demo/SKILL.md")
    result = invoke(tmp_path, "investigate", "all", "--list")
    assert result.exit_code == 0, result.output
    order = [line.strip() for line in result.output.splitlines() if line.startswith("  ")]
    assert order[0].startswith("projects/cirrus.md  (40 sessions") and order[0].endswith("skipped: this week)")
    assert order.index(next(line for line in order if line.startswith("projects/atlas.md"))) > 0
    assert "skills/catalog/demo.md  (not investigated)" in order and " s," not in result.output
    # A run still takes the pages not read this week, heaviest first.
    data = json.loads(invoke(tmp_path, "--json", "investigate", "all", "--list").stdout)["data"]["order"]
    assert [row["path"] for row in data if not row["recent"]][:2] == ["projects/boreal.md", "projects/atlas.md"]


# ------------------------------------------------ #6: one spelling


def test_the_cli_says_organisations_as_the_reader_does(tmp_path):
    from pathlib import Path
    import connectonion.cli.commands as commands
    prepare(tmp_path)
    status = invoke(tmp_path, "status").output
    assert "Organisations" in status and "Organizations" not in status
    for name in ("rem_help.md", "rem_status.py", "rem_output.py", "rem_commands.py"):
        assert "rganization" not in (Path(commands.__file__).parent / name).read_text(), name
    assert "rganization" not in CliRunner().invoke(app, ["rem", "init", "--help"]).output


def test_status_counts_setup_when_only_quiet_threads_remain(tmp_path, monkeypatch):
    from connectonion.cli.commands.rem_status import _waiting
    monkeypatch.setattr("connectonion.rem.census.open_threads", lambda root, found=None: {
        "mine": 0, "theirs": 0, "other": 0, "quiet": 3, "open": 0})
    assert "2 of 2 open items" in Text.from_markup("\n".join(_waiting(tmp_path, {}))).plain


# ------------------------------------------------ rc35 hunt: "Your day" printed [sensitive] text and full links


def test_status_hides_sensitive_day_plan_text_and_full_links_unless_asked(tmp_path, monkeypatch):
    from connectonion.cli.commands import rem_status
    for name in ("_notebook", "_today", "_mailboxes", "_archive", "_waiting"):
        monkeypatch.setattr(rem_status, name, lambda *a, **k: [])
    monkeypatch.setattr(rem_status, "_header", lambda *a: ["co rem status"])
    value = {"day_plan": {"text": "Your day (2026-11-20); 10:00–10:30 Studio lease — https://meet.example.com/abc-defg-hij; "
                                  "Proposed: The landlord may sell the building [sensitive] [4]"},
             "calendar": {"text": "Calendar: Ivy's private diary https://calendar.example.com/ical/secret-token/basic.ics"}}
    plain = Text.from_markup(rem_status.card(tmp_path, value, lambda arguments: "")).plain
    assert "landlord" not in plain and "[hidden]" in plain
    assert "abc-defg-hij" not in plain and "secret-token" not in plain
    assert shows_host("meet.example.com", plain) and shows_host("calendar.example.com", plain) and "Studio lease" in plain
    shown = Text.from_markup(rem_status.card(tmp_path, value, lambda arguments: "", show_private=True)).plain
    assert "landlord" in shown and "abc-defg-hij" in shown


def test_status_offers_show_private_in_its_help(tmp_path):
    out = CliRunner().invoke(app, ["rem", "status", "--help"]).output
    assert "co rem --json status" in out and "Keep it private" in out
    assert "--show-private" in out
