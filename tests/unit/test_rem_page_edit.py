"""`co rem edit` and `co rem delete` change people and project pages in notebook.db (#3662)."""
import json
import shlex
import sys

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import map as rem_map, onboard, page_edit, page_store, page_versions, people_pages
from connectonion.rem.files import Notebook, RemError, maintenance_lock, state_path, write_json

ADA, ME = "people/ada.md", "people/me.md"


@pytest.fixture
def book(tmp_path):
    book = Notebook(tmp_path)
    book.stub_person(ME, "Sam Reed", ["sam@kiln.example"], email="sam@kiln.example")
    book.stub_person(ADA, "Ada Stone", ["ada@stone.example", "wxid_ada"], email="ada@stone.example")
    book.write("people/bo.md", "# Bo\n\nWorks with [Ada](./ada.md).\n")
    book.stub_project("projects/kiln.md", "kiln", ["/work/kiln"])
    (tmp_path / "orgs").mkdir()
    book.write("orgs/stone.md", "# Stone\n")
    write_json(state_path(tmp_path, "map.json"), {
        "owner": {"record": ME, "addresses": ["sam@kiln.example"]},
        "people": [{"record": ADA, "address": "ada@stone.example", "addresses": ["ada@stone.example", "ada@old.example"]}]})
    with maintenance_lock(tmp_path):
        pass
    assert page_store.stored(book.root, ADA)
    return book


def _co(book, *args, **options):
    return CliRunner().invoke(app, ["rem", "--root", str(book.root), "--json", *args], **options)


# ---- editing ----------------------------------------------------------------------------------------------

def test_an_edit_changes_the_page_and_its_file_and_can_be_undone(book):
    before = book.read(ADA)
    after = before.replace("Ada Stone", "Ada Stone-Li")
    assert page_edit.edit(book.root, ADA, after) == {"record": ADA, "changed": True}
    assert book.read(ADA) == after and (book.root / ADA).read_text(encoding="utf-8") == after
    assert not page_edit.edit(book.root, ADA, after)["changed"]
    page_versions.undo(book.root, ADA)
    assert book.read(ADA) == before


def test_an_edit_never_overwrites_a_change_made_while_the_editor_was_open(book):
    seen = book.read(ADA)
    book.write(ADA, seen + "\nNew tonight.\n")
    with pytest.raises(RemError, match="changed while you were editing"):
        page_edit.edit(book.root, ADA, seen + "\nMine.\n", seen=seen)
    assert "New tonight." in book.read(ADA)


@pytest.mark.parametrize("record, text, said", [
    (ADA, " \n", "co rem delete"), ("orgs/stone.md", "# New\n", "plain file"), ("people/none.md", "# New\n", "not found")])
def test_what_an_edit_refuses(book, record, text, said):
    with pytest.raises(RemError, match=said):
        page_edit.edit(book.root, record, text)


# ---- deleting ---------------------------------------------------------------------------------------------

def test_a_deleted_page_is_kept_and_comes_back_exactly(book):
    before = book.read(ADA)
    gone = page_edit.delete(book.root, ADA)
    assert not book.exists(ADA) and not (book.root / ADA).exists() and ADA not in book.list("people")
    assert (book.root / gone["kept"]).read_text(encoding="utf-8") == before
    assert page_edit.kept_out(book.root, "people") >= {"ada@stone.example", "ada@old.example", "wxid_ada"}
    page_edit.undelete(book.root, "ada stone")
    assert book.read(ADA) == before and not (book.root / gone["kept"]).exists()
    assert page_edit.deleted(book.root) == {}


def test_moving_the_file_back_also_undoes_a_delete(book):
    gone = page_edit.delete(book.root, ADA)
    (book.root / gone["kept"]).rename(book.root / ADA)
    with maintenance_lock(book.root):
        pass
    assert book.exists(ADA) and page_edit.deleted(book.root) == {}


def test_your_own_page_and_other_kinds_of_page_are_not_deleted(book):
    for record, said in ((ME, "your own page"), ("orgs/stone.md", "plain file")):
        with pytest.raises(RemError, match=said):
            page_edit.delete(book.root, record)
        assert book.exists(record)


def test_undoing_a_delete_that_never_happened_says_what_was_deleted(book):
    with pytest.raises(RemError, match="No page has been deleted"):
        page_edit.undelete(book.root, "Ada Stone")
    page_edit.delete(book.root, ADA)
    with pytest.raises(RemError, match=r'No deleted page is named "Cy".*Ada Stone \(people/ada.md\)'):
        page_edit.undelete(book.root, "Cy")


# ---- a deleted page is not made again ----------------------------------------------------------------------

def test_a_contact_source_does_not_make_a_deleted_person_again(book):
    rows = [{"address": "WXID_ada", "name": "Ada Stone", "sent": 9, "received": 9, "source_kind": "wechat"}]
    page_edit.delete(book.root, ADA)
    assert onboard._people(book, rows, True)["create"] == [] and not book.exists(ADA)
    page_edit.undelete(book.root, ADA)
    assert onboard._people(book, rows, True)["known"] == 1


def test_new_mail_does_not_make_a_deleted_person_again(book):
    row = {"address": "ada@old.example", "name": "Ada Stone", "mails": 9, "sent": 5, "received": 4}
    new = {**row, "address": "cy@glaze.example", "name": "Cy Glaze"}
    page_edit.delete(book.root, ADA)
    people_pages._new_pages(book.root, {"without_page": [row, new]}, {}, set())
    assert [person["title"] for person in book.people()] == ["Bo", "Cy Glaze", "Sam Reed"]


def test_the_map_does_not_make_a_deleted_page_again(book, monkeypatch):
    def correspondent(address, name):
        return {"address": address, "name": name, "mails": 9, "sent": 5, "received": 4, "first": "2026-12-01",
                "last": "2026-12-20", "boxes": ["gmail"]}
    monkeypatch.setattr(rem_map, "_mail_rows", lambda *args, **options: (
        [correspondent("ada@stone.example", "Ada Stone"), correspondent("cy@glaze.example", "Cy Glaze")], set()))
    page_edit.delete(book.root, ADA)
    report = rem_map.build_map(book.root, {}, {}, days=30)
    titles = [person["title"] for person in book.people()]
    assert "Cy Glaze" in titles and "Ada Stone" not in titles
    assert "ada@stone.example" in [row["address"] for row in report["without_page"]]


def test_a_deleted_project_is_not_made_again_from_its_folder(book):
    row = {"name": "kiln", "paths": ["/work/kiln"], "sessions": 3, "first": "2026-12-01", "last": "2026-12-20"}
    page_edit.delete(book.root, "projects/kiln.md")
    assert rem_map.file_project(book, "/work/kiln", dict(row)) == ("", False)
    assert book.list("projects") == []
    page_edit.undelete(book.root, "kiln")
    assert rem_map.file_project(book, "/work/kiln", dict(row)) == ("projects/kiln.md", False)


# ---- the commands -----------------------------------------------------------------------------------------

def test_an_agent_edits_and_deletes_with_the_commands(book, tmp_path_factory):
    before, copy = book.read(ADA), tmp_path_factory.mktemp("copy") / "ada.md"
    copy.write_text(before.replace("Ada Stone", "Ada Li"), encoding="utf-8")
    result = _co(book, "edit", "Ada Stone", "--body-file", str(copy))
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"]["changed"] and book.read(ADA).startswith("# Ada Li\n")
    assert _co(book, "edit", ADA, input=before).exit_code == 0 and book.read(ADA) == before      # standard input
    assert _co(book, "edit", ADA, "--undo").exit_code == 0 and book.read(ADA).startswith("# Ada Li\n")

    gone = json.loads(_co(book, "delete", "ada@stone.example").output)["data"]
    assert not book.exists(ADA)
    undo = shlex.split(gone["undo"])
    assert undo[-3:] == ["delete", ADA, "--undo"] and _co(book, *undo[-3:]).exit_code == 0
    assert book.exists(ADA)
    assert _co(book, "delete", "me").exit_code == 1 and book.exists(ME)


def _editor(tmp_path, monkeypatch, body):
    script = tmp_path / "editor.py"
    script.write_text("import pathlib, sys\npage = pathlib.Path(sys.argv[1])\n" + body, encoding="utf-8")
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{script}"')


def test_the_editor_gets_the_page_and_what_it_leaves_is_saved(book, tmp_path_factory, monkeypatch):
    from connectonion.cli.commands.rem_commands import _in_editor
    folder = tmp_path_factory.mktemp("editor")
    _editor(folder, monkeypatch, "page.write_bytes(page.read_bytes().replace(b'Ada Stone', b'Ada Li'))\n")
    before = book.read(ADA)
    saved = _in_editor(ADA, before, lambda text: page_edit.edit(book.root, ADA, text, seen=before))
    assert saved["changed"] and book.read(ADA) == before.replace("Ada Stone", "Ada Li")


def test_a_version_that_cannot_be_saved_is_kept(book, tmp_path_factory, monkeypatch):
    from connectonion.cli.commands.rem_commands import _in_editor
    folder = tmp_path_factory.mktemp("editor")
    _editor(folder, monkeypatch, "page.write_text('# My version\\n')\n")
    before = book.read(ADA)
    book.write(ADA, before + "\nNew tonight.\n")
    with pytest.raises(RemError, match="What you wrote is in") as refused:
        _in_editor(ADA, before, lambda text: page_edit.edit(book.root, ADA, text, seen=before))
    draft = str(refused.value).split("What you wrote is in ")[1]
    assert open(draft, encoding="utf-8").read() == "# My version\n" and "New tonight." in book.read(ADA)
