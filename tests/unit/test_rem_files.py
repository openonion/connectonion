"""The notebook is plain files; its permission boundary is not a prompt."""


import time

import pytest

from connectonion.rem.config import prepare, read_config, set_config
from connectonion.rem.files import CATEGORIES, MAX_NOTE_BYTES, Notebook, RemError, maintenance_lock


def test_a_cited_page_line_yields_bare_names_and_addresses():
    """#1954: `Greta Holloway; greta.holloway@unsw.edu.au [2]` came back as one
    handle, `[2]` included, and went to Gmail as an address (677 wrong mails)."""
    from connectonion.rem.files import is_address, split_handles

    handles = split_handles(" Greta Holloway; `greta.holloway@unsw.edu.au` [2], Gret [W1]、Unknown")

    assert handles == ["Greta Holloway", "greta.holloway@unsw.edu.au", "Gret"]
    assert [h for h in handles if is_address(h)] == ["greta.holloway@unsw.edu.au"]
    assert not is_address("greta.holloway@unsw.edu.au [2]")


def test_the_roster_reads_aliases_without_their_citations(tmp_path):
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/greta.md", "Greta Holloway", ["gret"])
    page = notebook.read("people/greta.md")
    line = next(l for l in page.splitlines() if l.lstrip("- ").startswith("Also known as:"))
    notebook.write("people/greta.md", page.replace(
        line, "- Also known as: Greta Holloway; greta.holloway@unsw.edu.au [2], Gret [3]", 1))

    person = next(p for p in notebook.people() if p["path"] == "people/greta.md")

    assert person["aliases"] == ["Gret", "Greta Holloway", "greta.holloway@unsw.edu.au"]


def test_inspection_does_not_initialize(tmp_path):
    root = tmp_path / "rem"
    assert read_config(root)["model"] == "gpt-6-luna"
    assert Notebook(root).list() == []
    assert not root.exists()


def test_start_prepares_layout_without_overwriting(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    note = Notebook(root)
    note.write("people/alice.md", "# Alice\nA colleague.")
    set_config(root, ["model", "gpt-5.6-luna"])
    prepare(root)
    assert note.read("people/alice.md").endswith("A colleague.")
    assert read_config(root)["model"] == "gpt-5.6-luna"
    assert (root / "skills/approved").is_dir()
    assert (root / "notes").is_dir()
    assert not (root / ".git").exists()
    assert [path.name for path in root.rglob("*.db")] == ["notebook.db"]


NIGHT_TIMES = ["00:00", "01:00", "02:00", "03:00", "04:00", "05:00", "06:00", "17:00", "18:00", "19:00", "22:00", "23:00"]


def test_an_old_default_schedule_and_draft_cap_take_the_new_night_defaults(tmp_path):
    """The old six slots left 22:00-03:00 empty; an old notebook kept them, and 10 drafts a night."""
    import yaml
    prepare(tmp_path)
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text())
    saved["schedule"]["times"] = ["03:00", "04:00", "06:00", "17:00", "18:00", "19:00"]
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(saved))
    config = read_config(tmp_path)
    assert config["schedule"]["times"] == NIGHT_TIMES
    set_config(tmp_path, ["schedule.times", "03:00,04:00,06:00,17:00,18:00,19:00"])
    assert read_config(tmp_path)["schedule"]["times"] == ["03:00", "04:00", "06:00", "17:00", "18:00", "19:00"], \
        "times the owner set himself are kept"


def test_confirmed_times_and_atomic_validation(tmp_path):
    prepare(tmp_path)
    assert read_config(tmp_path)["schedule"]["times"] == NIGHT_TIMES
    old = (tmp_path / "config.yaml").read_bytes()
    with pytest.raises(RemError):
        set_config(tmp_path, ["model", "other", "schedule.times", "26:00"])
    assert (tmp_path / "config.yaml").read_bytes() == old


@pytest.mark.parametrize("name", [
    "../secret.md", "/tmp/secret.md", ".state/state.md", "config.yaml",
    "skills/approved/run.md", "skills/candidates/run.py", "people/../notes/a.md",
    "people/.hidden.md", "people/AGENTS.md", "people/SKILL.md",
])
def test_notebook_rejects_noncontent_targets(tmp_path, name):
    prepare(tmp_path)
    with pytest.raises(RemError):
        Notebook(tmp_path).write(name, "must not write")


def test_symlink_cannot_escape_notebook(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "people/escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(RemError):
        Notebook(root).write("people/escape/secret.md", "bad")
    assert not list(outside.iterdir())


def test_lock_serializes_all_writers(tmp_path):
    prepare(tmp_path)
    with maintenance_lock(tmp_path):
        with pytest.raises(RemError, match="busy"):
            with maintenance_lock(tmp_path):
                pytest.fail("two writers acquired the same notebook")
    with maintenance_lock(tmp_path):
        Notebook(tmp_path).write("notes/retry.md", "works")


def test_corrupt_state_is_not_silently_reset(tmp_path):
    prepare(tmp_path)
    (tmp_path / "config.yaml").write_text("model: [broken")
    with pytest.raises(RemError):
        read_config(tmp_path)


def test_unchanged_write_preserves_mtime(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    assert notebook.write("decisions/files.md", "Use Markdown") is True
    before = (tmp_path / "decisions/files.md").stat().st_mtime_ns
    assert notebook.write("decisions/files.md", "Use Markdown") is False
    assert (tmp_path / "decisions/files.md").stat().st_mtime_ns == before


def test_notebook_rejects_hardlinked_content(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    outside = tmp_path / "outside.md"
    outside.write_text("outside secret")
    (root / "people/linked.md").hardlink_to(outside)
    with pytest.raises(RemError):
        Notebook(root).read("people/linked.md")


def test_pages_refuse_secret_shaped_content(tmp_path):
    """With shell access the maintainer can read the whole disk; the notebook is its only
    write path, so a key pasted into a page is the exfiltration to stop."""
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    for secret in ("-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA", "token sk-abcdefghijklmnopqrstuvwxyz0123",
                   "AKIAIOSFODNN7EXAMPLE", "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "xoxb-1234-abcdefgh"):
        with pytest.raises(RemError, match="secret"):
            notebook.write("notes/a.md", f"# A\n{secret}\n")
    assert notebook.write("notes/a.md", "# A\nThe API key lives in keys.env, not here.\n")


def _person(root, path, body):
    (root / "people").mkdir(parents=True, exist_ok=True)
    (root / path).write_text(body, encoding="utf-8")


def test_the_roster_carries_what_it_takes_to_recognise_someone_again(tmp_path):
    """Literal search cannot bridge a changed letter; the roster is what can."""
    _person(tmp_path, "people/corin-marsh.md", "\n".join([
        "# Corin Marsh", "", "## Contact",
        "- Email: corin.work@example.org",
        "- Also known as: Corin, Odi, 欧迪, 周泽凯",
        "- Phone: Unknown",
        "", "## Who they are",
        "- OpenOnion partner running business development. [1]",
    ]))
    roster = Notebook(tmp_path).people()

    assert len(roster) == 1
    entry = roster[0]
    assert entry["path"] == "people/corin-marsh.md" and entry["title"] == "Corin Marsh"
    # The spelling a coding session would use is here even though it is not in the title.
    assert "Odi" in entry["aliases"] and "欧迪" in entry["aliases"]
    assert entry["emails"] == ["corin.work@example.org"]
    # The opening line says who they are, not what is missing from their contact card.
    assert "partner" in entry["summary"].lower()
    assert "Unknown" not in entry["summary"]


def test_an_address_written_inside_prose_is_read_as_an_address_not_the_prose(tmp_path):
    """A real page wrote "candidate `x@y` (case variant reported)"; splitting on
    commas handed that whole sentence back as an email."""
    _person(tmp_path, "people/simon.md", "\n".join([
        "# Simon", "", "## Contact",
        "- Email: candidate `andrewroth@coastalhomies.com.au` (case variant reported)",
        "", "## Who they are", "- A lead for outreach. [1]",
    ]))
    assert Notebook(tmp_path).people()[0]["emails"] == ["andrewroth@coastalhomies.com.au"]


def test_a_notebook_with_no_people_has_an_empty_roster(tmp_path):
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    assert Notebook(tmp_path).people() == []


def test_map_creates_the_page_with_its_structure_already_settled(tmp_path):
    """A shape asserted in a prompt is a request; a shape on disk is a fact."""
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    notebook = Notebook(tmp_path)

    assert notebook.stub_person("people/elodie.md", "Elodie (艾洛蒂)",
                                ["elodie", "艾洛蒂", "elodie526"]) is True
    page = notebook.read("people/elodie.md")

    for section in ("Facts", "Insight", "Open threads", "Uncertainties", "Sources",
                    *Notebook.PERSON_SECTIONS):
        assert f"## {section}" in page, section
    for label in Notebook.PERSON_CONTACT:
        assert f"- {label}: " in page, label
    # The handles it was given are on the page; everything else is a work item.
    assert "- Handles: elodie, 艾茅, elodie526" not in page
    assert "- Also known as: elodie, 艾洛蒂, elodie526" in page
    # Every section, plus the lead under the title.
    assert page.count("Unknown — not investigated yet") == len(Notebook.PERSON_SECTIONS) + 2  # + Insight


def test_a_person_page_opens_on_its_lead_before_the_contact_fields(tmp_path):
    """#1974: a real page opened on eight contact fields, its one open thread at
    line 33 and no last-contact date anywhere. The lead slot sits under the
    title, before `Contact`, with no heading of its own (#1580)."""
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/mia.md", "Mia Chen", ["mia@harbour.example"])

    lines = notebook.read("people/mia.md").splitlines()

    assert lines[:5] == ["# Mia Chen", "", Notebook.PERSON_LEAD, "", "## Facts"]   # #2068
    assert "Last contact:" in Notebook.PERSON_LEAD


def test_a_second_map_pass_does_not_overwrite_an_investigated_page(tmp_path):
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/elodie.md", "Elodie", ["elodie"])
    notebook.write("people/elodie.md", "# Elodie\n\n## Contact\n- Email: elodie526@example.com\n")

    assert notebook.stub_person("people/elodie.md", "Elodie", ["elodie"]) is False
    assert "elodie526@example.com" in notebook.read("people/elodie.md")


def test_the_roster_reads_a_page_that_has_only_been_mapped(tmp_path):
    """A mapped-but-uninvestigated person must still be recognisable, or the
    next batch creates a duplicate of someone the notebook already listed."""
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/corin-marsh.md", "Corin Marsh", ["Corin", "odi", "周泽凯"])

    entry = notebook.people()[0]
    assert entry["title"] == "Corin Marsh"
    assert "odi" in entry["aliases"] and "周泽凯" in entry["aliases"]


def test_an_organisation_page_has_its_own_shape_settled_when_it_is_created(tmp_path):
    """A company is not a person with different headings: what it holds is the deal,
    the people inside it, and the terms — none of which belong to any one contact."""
    from connectonion.rem.files import Notebook
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    assert notebook.stub_org("orgs/unsw.md", "UNSW", ["unsw.edu.au", "student.unsw.edu.au"],
                             people=["people/rowan-ashdown.md", "people/ingrid-falk.md"])
    page = notebook.read("orgs/unsw.md")
    assert page.startswith("# UNSW\n")
    for section in ("## Domains", "## Who they are", "## Our relationship", "## People here",
                    "## Terms", "## Open threads", "## Uncertainties", "## Sources"):
        assert section in page, section
    assert "- unsw.edu.au" in page and "- student.unsw.edu.au" in page
    assert "[rowan-ashdown](../people/rowan-ashdown.md)" in page   # the people are links, not copies
    assert page.count("Unknown — not investigated yet") >= 4
    assert notebook.stub_org("orgs/unsw.md", "UNSW", ["unsw.edu.au"]) is False   # never overwrites
    assert "orgs/unsw.md" in notebook.list() and "orgs/unsw.md" in notebook.list("orgs")


def test_an_organisation_page_joins_the_work_list_like_any_other(tmp_path):
    from connectonion.rem.files import Notebook
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_org("orgs/unsw.md", "UNSW", ["unsw.edu.au"])
    assert [p["path"] for p in notebook.unfinished()] == ["orgs/unsw.md"]


def test_a_digest_chunk_is_no_larger_than_one_investigate_turn():
    """A 300k chunk timed out in the same 600-second turn a 200k investigation fits in."""
    from connectonion.rem.config import default_config
    limits = default_config()["limits"]
    assert limits["extract_chars_per_batch"] <= limits["input_chars_per_batch"]


@pytest.mark.parametrize("stray", ["people/._alice.md", "people/.~lock.alice.md#", "people/.#alice.md",
                                   "notes/.obsidian/workspace.md", "people/.~lock.x#"])
def test_one_stray_file_from_an_editor_or_finder_does_not_break_the_notebook(tmp_path, stray):
    """macOS writes `._x.md` beside a page copied to a non-Apple disk; LibreOffice and
    Emacs leave lock files. Each one made every co rem command refuse the whole notebook."""
    prepare(tmp_path)
    note = Notebook(tmp_path)
    note.write("people/alice.md", "# Alice\nA colleague.")
    (tmp_path / stray).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / stray).write_bytes(b"\x00\x05\x16\x07 AppleDouble")
    assert note.list() == ["people/alice.md"]
    assert [hit["record"] for hit in note.search("colleague")] == ["people/alice.md"]


def test_a_page_over_one_megabyte_is_skipped_with_a_warning_naming_it(tmp_path, capsys):
    prepare(tmp_path)
    note = Notebook(tmp_path)
    note.write("people/alice.md", "# Alice\nA colleague.")
    (tmp_path / "notes/pasted-log.md").write_text("x" * (MAX_NOTE_BYTES + 1), encoding="utf-8")
    assert note.list() == ["people/alice.md"]
    assert note.list() == ["people/alice.md"]
    assert [hit["record"] for hit in note.search("colleague")] == ["people/alice.md"]
    warning = capsys.readouterr().err
    assert "notes/pasted-log.md" in warning and "1 MB" in warning
    assert warning.count("notes/pasted-log.md") == 1  # once, not once per listing
    with pytest.raises(RemError, match="notes/pasted-log.md"):
        note.read("notes/pasted-log.md")


def _broken(tmp_path, kind):
    """One page a whole-notebook command cannot use, made the way users make them."""
    if kind == "symlink":
        outside = tmp_path / "elsewhere.md"
        outside.write_text("# Elsewhere", encoding="utf-8")
        (tmp_path / "notes/linked.md").symlink_to(outside)
        return "notes/linked.md", "ymlink"
    if kind == "not-utf8":
        (tmp_path / "notes/latin1.md").write_bytes("# Caf\xe9".encode("latin-1"))
        return "notes/latin1.md", "UTF-8"
    (tmp_path / "notes/huge-export.md").write_text("x" * (MAX_NOTE_BYTES + 2), encoding="utf-8")
    return "notes/huge-export.md", "1 MB"


@pytest.mark.parametrize("kind", ["symlink", "not-utf8", "oversized"])
def test_a_page_the_notebook_cannot_use_is_skipped_by_name_and_refused_by_name(tmp_path, capsys, kind):
    """Whole-notebook commands skip it and say which file; naming that one file is still
    refused, and the refusal names it too, so the user knows what to fix."""
    prepare(tmp_path / "rem")
    root = tmp_path / "rem"
    note = Notebook(root)
    note.write("people/alice.md", "# Alice\nA colleague.")
    record, why = _broken(root, kind)
    assert note.list() == ["people/alice.md"]
    assert [hit["record"] for hit in note.search("colleague")] == ["people/alice.md"]
    assert all(row["path"] != record for row in note.unfinished())
    warning = capsys.readouterr().err
    assert record in warning and why in warning
    with pytest.raises(RemError, match=record):
        note.read(record)


def test_a_written_lead_is_what_the_roster_recognises_someone_by(tmp_path):
    """The lead is the page's first line of prose, so the maintainer matching a
    name in a session sees who the person is to the user, not a contact field."""
    _person(tmp_path, "people/mia.md", "\n".join([
        "# Mia Chen", "",
        "Mia leads Harbour Analytics' data platform and is the user's pilot client [1]. "
        "She owes the signed SOW by 3 October [2]. Last contact: 2026-09-10, her email [2].",
        "", "## Contact", "- Email: mia@harbour.example", "- Phone: Unknown",
    ]))

    summary = Notebook(tmp_path).people()[0]["summary"]

    assert summary.startswith("Mia leads Harbour Analytics")


def test_a_waiting_writer_gets_the_lock_while_other_threads_keep_taking_it(tmp_path):
    """The 1.9.2b2 first run: 48 workers saving mail one message at a time took the
    lock back-to-back, and three organisation pages waited ten minutes and failed."""
    import threading
    prepare(tmp_path)
    stop = threading.Event()

    def busy():
        while not stop.is_set():
            with maintenance_lock(tmp_path, wait=30):
                time.sleep(0.02)

    workers = [threading.Thread(target=busy) for _ in range(8)]
    for worker in workers:
        worker.start()
    time.sleep(0.2)
    try:
        with maintenance_lock(tmp_path, wait=3):
            pass
    finally:
        stop.set()
        for worker in workers:
            worker.join()


def test_a_mapped_person_is_not_also_known_by_their_addresses(tmp_path):
    """64 of 295 pages in the 1.9.2b3 run had an Also known as that only repeated
    the Email line: the map seeded every handle into both fields."""
    for name in CATEGORIES:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/mia.md", "Mia Chen", ["mia@harbour.example", "Mimi"])
    page = notebook.read("people/mia.md")

    assert "- Handles: mia@harbour.example, Mimi" in page
    assert "- Also known as: Mimi" in page
    notebook.stub_person("people/bo.md", "Bo", ["bo@quayside.example"])
    assert "- Also known as: Unknown" in notebook.read("people/bo.md")


def test_a_thread_that_lets_go_does_not_take_the_notebook_back_ahead_of_a_waiter(tmp_path):
    """#2370: the in-process gate was a plain threading.Lock, which CPython does not
    hand out in order. A thread that released and asked again won every time, and a
    waiter starved (1.9.2b2 first run; a flaky test on slow CI)."""
    import threading
    prepare(tmp_path)
    turns, waiting, got = [], threading.Event(), []

    def busy():
        for n in range(20):
            with maintenance_lock(tmp_path, wait=30):
                turns.append(n)
                if n == 0:
                    waiting.wait()
                    time.sleep(0.05)   # the waiter is queued now
                time.sleep(0.005)

    def waiter():
        waiting.set()
        with maintenance_lock(tmp_path, wait=30):
            got.append(len(turns))

    first = threading.Thread(target=busy)
    first.start()
    while not turns:
        time.sleep(0.001)
    second = threading.Thread(target=waiter)
    second.start()
    first.join()
    second.join()
    assert got[0] <= 2, f"the waiter got the notebook only after {got[0]} of 20 turns"



def test_repeated_page_passes_keep_only_the_latest_stamp_per_kind(tmp_path, monkeypatch):
    from connectonion.rem import files
    from connectonion.rem.queue import last_investigated
    from datetime import date

    notebook = Notebook(tmp_path)
    record = "people/alice.md"
    body = "# Alice\n\nA sourced fact [1].\n\n## Sources\n- [1] gmail:one\n\n"
    notebook.write(record, body + "Investigation: mapped 2026-09-01 · not investigated yet\n")
    monkeypatch.setattr(files, "_today", lambda root: "2026-10-01")
    notebook.note_pass(record, "written", "own messages: codex")
    notebook.note_investigation(record, "gmail")
    monkeypatch.setattr(files, "_today", lambda root: "2026-10-02")
    for _ in range(50):
        notebook.note_investigation(record, "outlook")
    notebook.note_pass(record, "enriched", "web")
    page = notebook.read(record)
    status = page.split("Investigation:", 1)[1].strip()
    assert status == ("mapped 2026-09-01 · written 2026-10-01 (own messages: codex) · "
                      "investigated 2026-10-02 (outlook) · enriched 2026-10-02 (web)")
    assert page.partition("Investigation:")[0] == body
    assert last_investigated(status) == date(2026, 10, 2)


def test_next_pass_compacts_legacy_status_without_losing_unknown_metadata(tmp_path, monkeypatch):
    from connectonion.rem import files

    notebook = Notebook(tmp_path)
    record = "projects/atlas.md"
    notebook.write(record, "# Atlas\n\nInvestigation: mapped 2026-09-01 · "
                   "investigated 2026-10-02 (gmail) · Requested investigation window: 90 days · "
                   "custom provenance note · investigated 2026-10-01 (codex)\n")
    monkeypatch.setattr(files, "_today", lambda root: "2026-10-03")
    notebook.note_pass(record, "written", "own messages: codex")
    assert notebook.read(record).split("Investigation:", 1)[1].strip() == (
        "mapped 2026-09-01 · investigated 2026-10-02 (gmail) · "
        "custom provenance note · written 2026-10-03 (own messages: codex)")


def test_first_page_pass_has_a_single_footer_and_terminal_newline(tmp_path, monkeypatch):
    from connectonion.rem import files

    notebook = Notebook(tmp_path)
    record = "projects/atlas.md"
    notebook.write(record, "# Atlas\n\nA fact.\n")
    monkeypatch.setattr(files, "_today", lambda root: "2026-10-03")
    notebook.note_pass(record, "written", "codex")
    assert notebook.read(record) == "# Atlas\n\nA fact.\n\nInvestigation: written 2026-10-03 (codex)\n"



def test_compaction_keeps_dated_metadata_outside_known_pass_verbs(tmp_path, monkeypatch):
    from connectonion.rem import files

    notebook = Notebook(tmp_path)
    record = "projects/atlas.md"
    original = ("# Atlas\n\nInvestigation: mapped 2026-09-01 · custom 2026-09-02 (first) · "
                "custom 2026-10-02 (second)\n")
    notebook.write(record, original)
    monkeypatch.setattr(files, "_today", lambda root: "2026-10-03")
    notebook.note_pass(record, "written", "codex")
    assert notebook.read(record) == original.rstrip() + " · written 2026-10-03 (codex)\n"


@pytest.mark.parametrize("zone, day", [("Pacific/Honolulu", "2026-11-05"), ("Pacific/Kiritimati", "2026-11-06")])
def test_page_stamps_use_the_notebook_day(tmp_path, monkeypatch, zone, day):
    from datetime import datetime, timezone
    from connectonion.rem import service

    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", zone])
    monkeypatch.setattr(service, "now", lambda: datetime(2026, 11, 6, 1, tzinfo=timezone.utc))
    book = Notebook(tmp_path)
    book.stub_person("people/robin.md", "Robin Hale")
    book.note_investigation("people/robin.md", "fixture")
    assert f"mapped {day}" in book.read("people/robin.md")
    assert f"investigated {day} (fixture)" in book.read("people/robin.md")


OLD_TIMES = ["03:00", "04:00", "06:00", "17:00", "18:00", "19:00"]


def _pin_old_default(root):
    """What a session restore left in a real notebook: the old default, marked as the owner's."""
    import json
    import yaml
    from connectonion.rem.files import state_path
    saved = yaml.safe_load((root / "config.yaml").read_text())
    saved["schedule"]["times"] = OLD_TIMES
    (root / "config.yaml").write_text(yaml.safe_dump(saved))
    state_path(root, "config-explicit.json").write_text(json.dumps(["schedule.times"]))
    state_path(root, "config-pin-checked.json").unlink(missing_ok=True)  # saved before this version


def test_a_pin_equal_to_the_old_default_takes_the_new_night_once_and_says_so(tmp_path):
    from connectonion.rem.config import migrate_schedule_pin
    from connectonion.rem.files import read_json, state_path
    prepare(tmp_path)
    _pin_old_default(tmp_path)
    assert read_config(tmp_path)["schedule"]["times"] == NIGHT_TIMES  # read alone already unpins
    migrate_schedule_pin(tmp_path)
    assert "schedule.times" not in read_json(state_path(tmp_path, "config-explicit.json"), [])
    [entry] = [__import__("json").loads(line) for line in state_path(tmp_path, "config-migrations.jsonl").read_text().splitlines()]
    assert entry["key"] == "schedule.times" and entry["from"] == OLD_TIMES and entry["to"] == NIGHT_TIMES
    migrate_schedule_pin(tmp_path)  # once
    assert len(state_path(tmp_path, "config-migrations.jsonl").read_text().splitlines()) == 1
    # Chosen again after the migration, the old times are his and stay.
    set_config(tmp_path, ["schedule.times", ",".join(OLD_TIMES)])
    assert read_config(tmp_path)["schedule"]["times"] == OLD_TIMES


def test_a_pin_that_differs_from_the_old_default_stays(tmp_path):
    from connectonion.rem.config import migrate_schedule_pin
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.times", "05:00,21:00"])
    migrate_schedule_pin(tmp_path)
    assert read_config(tmp_path)["schedule"]["times"] == ["05:00", "21:00"]


def test_the_dense_profile_runs_every_half_hour_overnight_and_explicit_times_win(tmp_path):
    from connectonion.rem.config import PROFILES
    prepare(tmp_path)
    assert read_config(tmp_path)["schedule"]["profile"] == "default"
    set_config(tmp_path, ["schedule.profile", "dense"])
    times = read_config(tmp_path)["schedule"]["times"]
    assert times == PROFILES["dense"] and times[0] == "00:00" and "22:00" in times and "07:00" in times
    assert len(times) == 19 and "07:30" not in times and "21:30" not in times
    set_config(tmp_path, ["schedule.profile", "default"])
    assert read_config(tmp_path)["schedule"]["times"] == NIGHT_TIMES
    set_config(tmp_path, ["schedule.times", "05:00,21:00", "schedule.profile", "dense"])
    assert read_config(tmp_path)["schedule"]["times"] == ["05:00", "21:00"]
    with pytest.raises(RemError, match="schedule.profile"):
        set_config(tmp_path, ["schedule.profile", "sparse"])
