"""Where a maintenance batch should start, found without a model."""

import pytest

from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.leads import page_leads


def test_the_deepest_project_and_the_people_named_are_the_leads(tmp_path):
    """A real pass ran `rg` over 1,187 pages for six turns to find these, then timed out."""
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/home.md", "home", ["/Users/x"])
    notebook.stub_project("projects/connectonion.md", "connectonion", ["/Users/x/projects/connectonion"])
    notebook.stub_project("projects/other.md", "other", ["/Users/x/projects/other"])
    notebook.stub_person("people/briar.md", "Briar Chen", ["Briar"], email="briar@example.org")
    notebook.stub_person("people/corin.md", "Corin Marsh", ["欧弟"], email="corin@example.org")
    notebook.stub_person("people/al.md", "Al", [], email="al@example.org")
    items = [{"role": "extract", "project": "/Users/x/projects/connectonion/docs",
              "text": "Briar asked for the CRM export; 欧弟 reviewed it. Also: always test."}]
    leads = page_leads(notebook, items)
    assert leads[0] == "projects/connectonion.md"                 # the deepest, not the home directory
    assert "projects/home.md" not in leads and "projects/other.md" not in leads
    assert {"people/briar.md", "people/corin.md"} <= set(leads)       # by title word and by alias
    assert "people/al.md" not in leads                              # "Al" inside "always" is not Al


def test_a_page_already_written_from_what_points_at_it_has_nothing_new(tmp_path):
    """A page turn re-sends the page and the material, about 110k tokens, and two
    of three leads in a measured batch changed nothing (#1846). A page that has
    already read every message pointing at it -- it cites them, or `co rem
    projects write` wrote it from them -- gets no turn; one unread message and it does."""
    import json
    from connectonion.rem.files import state_path
    from connectonion.rem.leads import nothing_new
    from connectonion.rem.project_material import mark_written
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/briar.md", "Briar Chen", ["Briar"], email="briar@example.org")
    notebook.write("people/briar.md", notebook.read("people/briar.md").replace(
        "- (none yet)", "- [1] codex:s1:120 — 2026-09-07"))
    notebook.stub_project("projects/tallyho.md", "tallyho", ["/w/tallyho"])
    stored = state_path(tmp_path, "projects/tallyho/messages.jsonl")
    stored.parent.mkdir(parents=True)
    stored.write_text("".join(json.dumps({"source": source, "timestamp": stamp, "tool": "codex",
                                          "cwd": "/w/tallyho", "text": "ship"}) + "\n"
                              for source, stamp in (("codex:s2:10", "2026-09-06T00:00:00+00:00"),
                                                    ("codex:s2:50", "2026-09-08T00:00:00+00:00"))))
    mark_written(tmp_path, "projects/tallyho.md", "2026-09-06T00:00:00+00:00")
    read = {"source": "codex:s1:120", "text": "Briar sent the export"}
    elsewhere = {"source": "codex:s9:5", "project": "/w/kite", "text": "the kite logo is late"}
    assert nothing_new(notebook, "people/briar.md", [read, elsewhere])      # the other message is not about her
    assert not nothing_new(notebook, "people/briar.md", [read, {"source": "codex:s1:300", "text": "Briar again"}])
    assert nothing_new(notebook, "projects/tallyho.md",
                       [{"source": "codex:s2:10", "project": "/w/tallyho/src", "text": "ship"}, elsewhere])
    assert not nothing_new(notebook, "projects/tallyho.md",
                           [{"source": "codex:s2:50", "project": "/w/tallyho", "text": "ship"}])
    assert not nothing_new(notebook, "projects/tallyho.md", [elsewhere])  # nothing points at it: not for us to skip


def test_the_owner_is_not_a_lead_and_projects_are_found_by_name(tmp_path):
    """Every session is the owner's own, so the owner's name is in all of it; a
    real batch about One and ConnectOnion was pointed at the owner's other address.
    A project with folders is found by them alone (projects/browser, 2026-10-10..15)."""
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/me.md", "Ellis Yew", ["Ellis"], email="me@example.org")
    notebook.stub_person("people/me-too.md", "Ellis", [], email="me@other.example")
    notebook.stub_project("projects/one.md", "One", [])
    notebook.stub_project("projects/connectonion.md", "ConnectOnion", [])
    notebook.stub_project("projects/lark.md", "Lark", ["/w/lark"])
    write_json(state_path(tmp_path, "map.json"), {"owner": {"record": "people/me.md"},
                                                  "possible_own_addresses": [{"record": "people/me-too.md"}]})
    items = [{"role": "extract", "text": "Ellis wants the One bot in Lark; ConnectOnion needs a release. one more."}]
    leads = page_leads(notebook, items)
    assert set(leads) == {"projects/one.md", "projects/connectonion.md"}


def test_notes_route_to_the_project_they_name_and_say_which_names_have_no_page(tmp_path):
    """#1985: sessions typed in the workspace root matched no project folder, and
    ten of eleven project notes in one sync reached no page, silently."""
    from connectonion.rem.leads import named_projects, note_leads

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/connectonion.md", "connectonion", ["/Users/x/projects/connectonion"])
    notebook.stub_project("projects/chat.md", "O Chat", ["/Users/x/projects/oo-chat"])
    notes = ("## People\n- **Briar** — briar@example.org\n\n"
             "## Projects\n- **ConnectOnion** — co rem renamed from wiki\n"
             "- **oo-chat** — reader restyle\n- **Night Runner** — cron agent idea\n\n"
             "## Decisions\n- **Rename** — wiki becomes co rem\n")

    assert named_projects(notes) == ["ConnectOnion", "oo-chat", "Night Runner"]
    found, unrouted = note_leads(notebook, notes)
    assert found == ["projects/connectonion.md", "projects/chat.md"]   # by title, and by folder name
    assert unrouted == ["Night Runner"]


def test_a_project_lead_brings_its_agenda_page(tmp_path):
    """A moved due date reached projects/atlas.md and left agenda/atlas.md on the
    old date (2026-11-14): the agenda names the project, never the item, so no
    batch names it. It follows its project, by file name or by link, whatever
    source the batch came from; an agenda for another project stays out."""
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/atlas.md", "Atlas", [])
    notebook.stub_project("projects/kite.md", "Kite", [])
    notebook.write("agenda/atlas.md", "# Atlas agenda\n\n- 2026-11-27 ship the beta\n")
    notebook.write("agenda/launch-dates.md", "# Launch dates\n\nFor [Atlas](../projects/atlas.md).\n")
    notebook.write("agenda/kite.md", "# Kite agenda\n\n- 2026-12-01 logo\n")
    items = [{"role": "other", "source": "tick:T4@5", "text": "Atlas: the beta moved to 2026-11-27."}]

    leads = page_leads(notebook, items)

    assert leads == ["projects/atlas.md", "agenda/atlas.md", "agenda/launch-dates.md"]


def test_without_a_project_lead_no_agenda_is_added(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.write("agenda/atlas.md", "# Atlas agenda\n\n- 2026-11-27 ship the beta\n")
    assert page_leads(notebook, [{"role": "other", "text": "nothing about a project"}]) == []


def test_an_agenda_two_projects_share_is_added_once(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/atlas.md", "Atlas", [])
    notebook.stub_project("projects/kite.md", "Kite", [])
    notebook.write("agenda/atlas.md", "# Atlas agenda\n\nAlso [Kite](../projects/kite.md).\n")
    items = [{"role": "other", "text": "Atlas and Kite both slipped a week."}]

    leads = page_leads(notebook, items)

    assert leads.count("agenda/atlas.md") == 1
    assert set(leads) == {"projects/atlas.md", "projects/kite.md", "agenda/atlas.md"}
    assert leads[-1] == "agenda/atlas.md"            # after every page the material named


def test_agendas_only_fill_the_room_left_and_never_push_out_a_named_page(tmp_path):
    from connectonion.rem.leads import MAX_LEADS
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    names = [f"Project{i:02d}" for i in range(MAX_LEADS)]
    for name in names:
        notebook.stub_project(f"projects/{name.lower()}.md", name, [])
        notebook.write(f"agenda/{name.lower()}.md", f"# {name} agenda\n\n- 2026-12-01 a date\n")
    items = [{"role": "other", "text": " ".join(names) + " all moved."}]

    leads = page_leads(notebook, items)

    assert len(leads) == MAX_LEADS
    assert all(lead.startswith("projects/") for lead in leads)       # every named project kept, no agenda squeezed in


def test_agendas_take_the_room_that_is_left(tmp_path):
    from connectonion.rem.leads import MAX_LEADS
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    names = [f"Project{i:02d}" for i in range(MAX_LEADS - 2)]
    for name in names:
        notebook.stub_project(f"projects/{name.lower()}.md", name, [])
        notebook.write(f"agenda/{name.lower()}.md", f"# {name} agenda\n")
    items = [{"role": "other", "text": " ".join(names) + " all moved."}]

    leads = page_leads(notebook, items)

    assert len(leads) == MAX_LEADS
    assert sum(lead.startswith("agenda/") for lead in leads) == 2
    assert sum(lead.startswith("projects/") for lead in leads) == MAX_LEADS - 2


def test_agendas_never_push_a_named_project_out_of_the_batch(tmp_path):
    """A batch reads only its first PAGES_PER_BATCH leads (service.py). With an agenda
    placed after its project, the fifth named project fell out of a five-page batch."""
    from connectonion.rem.service import PAGES_PER_BATCH
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    names = [f"Project{i:02d}" for i in range(PAGES_PER_BATCH)]
    for name in names:
        notebook.stub_project(f"projects/{name.lower()}.md", name, [])
        notebook.write(f"agenda/{name.lower()}.md", f"# {name} agenda\n")
    items = [{"role": "other", "text": " ".join(names) + " all moved."}]

    batch = page_leads(notebook, items)[:PAGES_PER_BATCH]

    assert sorted(batch) == sorted(f"projects/{name.lower()}.md" for name in names)


def test_one_named_project_still_brings_its_agenda_into_the_batch(tmp_path):
    from connectonion.rem.service import PAGES_PER_BATCH
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/atlas.md", "Atlas", [])
    notebook.write("agenda/atlas.md", "# Atlas agenda\n")
    items = [{"role": "other", "text": "Atlas: the beta moved to 2026-11-27."}]

    assert page_leads(notebook, items)[:PAGES_PER_BATCH] == ["projects/atlas.md", "agenda/atlas.md"]


@pytest.mark.parametrize("link", [
    "[[projects/atlas]]",
    "[[projects/atlas|the Atlas project]]",
    "[[projects/atlas#Dates]]",
    "[Atlas](../projects/atlas.md)",
])
def test_an_agenda_is_found_by_any_link_the_reader_follows(tmp_path, link):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/atlas.md", "Atlas", [])
    notebook.write("agenda/launch-dates.md", f"# Launch dates\n\nFor {link}.\n")
    items = [{"role": "other", "text": "Atlas: the beta moved to 2026-11-27."}]

    assert page_leads(notebook, items) == ["projects/atlas.md", "agenda/launch-dates.md"]


def test_a_never_investigated_page_matched_only_by_a_name_an_investigated_page_holds_is_not_a_lead(tmp_path):
    """#3537: mail about "Mia" went to two pages -- the investigated Mia Chen, whose
    aliases hold "Mia", and a chat-friend stub titled "Mia" with only a chat id. The
    stub's turn was accepted and the model copied Mia Chen's facts onto it, so People
    showed her twice with her messages split. The material belongs to the page that
    already knows that name; whether the stub is her too is the same-person pass's call."""
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/mia-chen.md", "Mia Chen", ["Mia"], email="mia@acme.example")
    notebook.write("people/mia-chen.md", notebook.read("people/mia-chen.md").replace(
        "not investigated yet", "investigated 2026-11-20"))
    notebook.stub_person("people/mia.md", "Mia", ["wxid_mia01"])
    notebook.stub_person("people/briar.md", "Briar", ["wxid_briar01"])
    items = [{"role": "extract", "text": "Mia asked to align on the Acme proposal; Briar is copied."}]
    leads = page_leads(notebook, items)
    assert "people/mia-chen.md" in leads
    assert "people/mia.md" not in leads
    assert "people/briar.md" in leads          # a stub nobody else claims the name of is still a lead


def test_a_stub_whose_own_chat_id_is_in_the_batch_stays_a_lead_beside_a_namesake(tmp_path):
    """Review of #3537: an investigated "David Lee" (alias David) and a chat stub "David" who is
    someone else. A batch from the stub's own chat carries his chat id; leaving him out handed his
    material only to David Lee, and the model would copy it into the wrong page."""
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/david-lee.md", "David Lee", ["David"], email="dlee@fernhill.example")
    notebook.write("people/david-lee.md", notebook.read("people/david-lee.md").replace(
        "not investigated yet", "investigated 2026-11-20"))
    notebook.stub_person("people/david.md", "David", ["wxid_david02"])
    items = [{"role": "extract", "source": "wechat:wxid_david02:41", "speaker": "wxid_david02",
              "text": "David says the boat is ready on Saturday."}]
    assert "people/david.md" in page_leads(notebook, items)
