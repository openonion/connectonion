"""Bots (#3707, #3601, #3636): role packs, the cards made from them, and where each Bot's work stands."""

import pytest

from connectonion.rem import bots, task_records
from connectonion.rem.files import Notebook, RemError

DEFAULTS = ["context_manager", "correspondence", "research", "product", "code"]


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "rem"
    path.mkdir()
    return path


def test_seven_packs_ship_five_of_them_defaults_with_the_chief_of_staff_first():
    packs = bots.packs()
    assert [pack["role"] for pack in packs] == DEFAULTS + ["marketing", "creator_ops"]
    assert [pack["name"] for pack in packs[:5]] == ["工作总管", "往来管家", "深度研究员", "产品大师", "代码高手"]
    assert [pack["default"] for pack in packs] == [True] * 5 + [False] * 2
    for pack in packs:
        assert pack["title"] and pack["icon"] and pack["version"] == 1 and "## First useful result" in pack["body"]


def test_provision_creates_the_defaults_once_and_never_rewrites_a_card(root):
    first = bots.provision(root)
    assert first == {"created": [f"bots/{bots.slug(role)}.md" for role in DEFAULTS], "kept": []}
    notebook = Notebook(root)
    renamed = notebook.read("bots/correspondence.md").replace("# 往来管家", "# 我的邮件助手")
    notebook.write("bots/correspondence.md", renamed)
    again = bots.provision(root)
    assert again["created"] == [] and len(again["kept"]) == 5
    assert notebook.read("bots/correspondence.md") == renamed


def test_an_optional_pack_comes_only_when_asked_and_an_unknown_one_is_refused(root):
    assert bots.provision(root, ["creator_ops"], defaults=False) == {"created": ["bots/creator-ops.md"], "kept": []}
    with pytest.raises(RemError, match="No role pack 'designer'"):
        bots.provision(root, ["designer"])


def test_a_card_is_a_header_for_code_and_a_body_for_the_bot(root):
    bots.provision(root, ["correspondence"], defaults=False)
    fields, body = bots.parse_card(Notebook(root).read("bots/correspondence.md"))
    assert fields["role"] == "correspondence" and fields["pack"] == 1 and fields["status"] == "active"
    assert fields["automations"] == [{"name": "Draft replies to what waits on you", "when": "Each night", "on": False}]
    assert body.startswith("# 往来管家 · Executive Assistant") and "## Notes" in body and "role:" not in body
    assert bots.parse_card("# Just a page\n") == ({}, "# Just a page\n")


def test_the_night_creates_the_defaults_once_and_a_deleted_bot_stays_deleted(root):
    assert len(bots.first_pass(root)["created"]) == 5
    Notebook(root).delete("bots/code.md")
    assert bots.first_pass(root) is None
    assert not (root / "bots/code.md").exists()


def test_the_night_leaves_a_notebook_that_already_has_a_bot_alone(root):
    bots.provision(root, ["research"], defaults=False)
    assert bots.first_pass(root) is None
    assert [row["record"] for row in bots.listing(root)] == ["bots/research.md"]


def test_each_bots_work_reads_needs_you_in_progress_planned_and_done(root):
    def handed(title):
        task = task_records.create(root, title, at="2026-12-01T09:00:00Z")["id"]
        task_records.append(root, task, "owner", "hand", bot="bots/code", at="2026-12-01T09:01:00Z")
        return task
    asking, working, planned, finished = (handed(title) for title in ("Asks", "Works", "Waits", "Finished"))
    task_records.ask(root, asking, "bots/code", "Which branch?", at="2026-12-01T09:02:00Z")
    task_records.append(root, working, "bots/code", "context", at="2026-12-01T09:03:00Z", name="c1")
    task_records.append(root, finished, "bots/code", "done", at="2026-12-01T09:04:00Z")
    task_records.create(root, "Nobody's", at="2026-12-01T09:05:00Z")
    states = {row["title"]: row["state"] for row in bots.bot_work(root)["bots/code.md"]}
    assert states == {"Asks": "needs_you", "Works": "in_progress", "Waits": "planned", "Finished": "done"}


def test_the_reader_shows_a_card_header_as_fields_and_its_body_as_the_page(root):
    from connectonion.rem import store
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    row = next(r for r in snapshot(root, local=True)["records"] if r["path"] == "bots/code.md")
    assert row["bot"]["role"] == "code" and row["title"] == "代码高手 · The Maintainer" and "role:" not in row["text"]
    store.refresh(root)
    page = store.get_record(root, "bots/code.md")
    assert page["bot"]["role"] == "code" and "role:" not in page["text"]


def test_the_command_lists_packs_creates_the_defaults_and_names_the_next_step(root):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    run = lambda *args: CliRunner().invoke(app, ["rem", "--root", str(root), "bots", *args])  # noqa: E731
    empty = run()
    assert empty.exit_code == 0 and "No Bots yet" in empty.output and "co rem bots provision" in empty.output
    assert "creator_ops  自媒体主编 · Managing Editor  optional" in run("packs").output
    made = run("provision")
    assert made.exit_code == 0 and "Created: bots/context-manager.md" in made.output and "bots list" in made.output
    assert "Created: none" in run("provision").output
    listed = run("list").output.splitlines()
    assert listed[0].startswith("bots/context-manager.md  工作总管") and len([line for line in listed if line.startswith("bots/")]) == 5
    assert run("provision", "--role", "nobody").exit_code != 0
