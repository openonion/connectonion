import json

import pytest

from connectonion.rem import tags
from connectonion.rem.files import Notebook
from connectonion.rem.config import prepare


@pytest.mark.parametrize("token,slug", [("[#sensitive]", "sensitive"), ("［SENSITIVE］", "sensitive"),
                                       ("[#personal]", "personal"), ("[private]", "personal"),
                                       ("[personal]", "personal")])
def test_privacy_spellings(token, slug):
    assert tags.privacy_marks("Example " + token) == {slug}


def test_migration_preserves_page_and_owner_changes(tmp_path):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    record = "knowledge/paper.md"
    original = "# Paper [private]\nMasked: 8\n\nA finding [sensitive].\n"
    book.write(record, original)
    assert tags.migrate_privacy(tmp_path) == [record]
    migrated = book.read(record)
    assert migrated.startswith("# Paper\n")
    assert tags.page_tags(migrated) == ["personal"]
    assert "Masked: 8" in migrated and "A finding [sensitive]." in migrated
    assert tags.migrate_privacy(tmp_path) == []
    assert tags.undo_privacy_migration(tmp_path) == [record]
    assert book.read(record) == original


def test_chip_changes_shared_snapshot_and_filters(tmp_path, monkeypatch):
    from connectonion.rem.reader import snapshot
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    prepare(tmp_path)
    record = "people/aster.md"
    Notebook(tmp_path).write(record, "# Aster Vale\n\n## Facts\n- Role: Moonlit cartographer\n")
    for label in ("私人", "敏感"):
        tags.edit_tag(tmp_path, record, label, True)
        owner = snapshot(tmp_path, local=True)
        assert tags.matching(owner["records"], owner["tags"], label) == [record]
    assert "Moonlit cartographer" not in json.dumps(snapshot(tmp_path))
    tags.edit_tag(tmp_path, record, "敏感", False)
    assert "Moonlit cartographer" in json.dumps(snapshot(tmp_path))
    assert "Moonlit cartographer" not in json.dumps(snapshot(tmp_path, public_only=True))


def test_line_presets_and_bots(tmp_path):
    from connectonion.rem.store_build import redact_text
    text = "# Weather Bot\n\n- Tags: sensitive\n\n- Rain [#personal]\n- Snow [#sensitive]\n"
    assert tags.page_privacy("bots/weather.md", text) == set()
    assert "Snow" not in redact_text(text, "shared")
    assert "Rain" in redact_text(text, "shared")
    assert "Rain" not in redact_text(text, "public")


def test_defaults_are_written_once_and_can_be_removed(tmp_path):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    defaults = {"devices/laptop.md": "sensitive", "orgs/family.md": "personal",
                "projects/journal-home.md": "personal"}
    for record in defaults:
        book.write(record, "# Page\n\n## Facts\n- Kind: personal\n")
    tags.migrate_privacy(tmp_path)
    for record, slug in defaults.items():
        assert slug in tags.page_tags(book.read(record))
        tags.edit_tag(tmp_path, record, slug, False)
        assert not tags.page_privacy(record, book.read(record))
    assert tags.migrate_privacy(tmp_path) == []
    book.write("devices/second.md", "# Second\n")
    assert tags.page_tags(book.read("devices/second.md")) == ["sensitive"]


def test_line_action_and_sticky_token(tmp_path):
    from connectonion.rem.page_review import merge_patch, retention_errors
    prepare(tmp_path)
    book = Notebook(tmp_path)
    record = "knowledge/quote.md"
    line = "- The fee is 20. [1]"
    book.write(record, "# Quote\n\n## Terms\n" + line + "\n")
    tags.edit_tag(tmp_path, record, "敏感", True, line)
    original = book.read(record)
    assert line + " [#sensitive]" in original
    result = merge_patch(original, "## Terms\n- Superseded: The fee is 20 — Updated [2]\n- The fee is 25. [2]\n")
    assert result.count("[#sensitive]") == 2
    assert retention_errors(original, original.replace("[#sensitive]", ""))
    tags.edit_tag(tmp_path, record, "敏感", False, line + " [#sensitive]")
    assert line in book.read(record) and "[#sensitive]" not in book.read(record)


def test_remote_cache_withholds_previous_page_after_edit(tmp_path, monkeypatch):
    from connectonion.rem import reader
    from connectonion.rem.files import RemError
    prepare(tmp_path)
    book = Notebook(tmp_path)
    record = "people/olin.md"
    book.write(record, "# Olin Finch\n\n## Facts\n- Role: Violet printer\n")
    monkeypatch.setattr(reader, "_spawn_refresh", lambda *args, **kwargs: True)
    assert reader.refresh(tmp_path, ("remote", "shared"))
    assert "Violet printer" in reader.page_record(tmp_path, record)["record"]["text"]
    tags.edit_tag(tmp_path, record, "sensitive", True)
    for name in (reader.REMOTE_PAGE, reader.SHARED_PAGE):
        assert reader.cached_page(tmp_path, name)[0] is None
    with pytest.raises(RemError):
        reader.page_record(tmp_path, record)
    assert reader.refresh(tmp_path, ("remote", "shared"))
    with pytest.raises(RemError):
        reader.page_record(tmp_path, record)


def test_shared_log_does_not_republish_a_covered_change(tmp_path):
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.reader import snapshot
    prepare(tmp_path)
    record = "knowledge/workshop.md"
    detail = "Violet printer address"
    Notebook(tmp_path).write(record, "# Workshop\n\n" + detail + " [#sensitive]\n")
    log = {"started_at": "2026-12-12T00:00:00+00:00", "phase": "investigate",
           "changed": [record], "claim_changes": [{"text": detail}], "outcome": "completed"}
    write_json(state_path(tmp_path, "runs/run_" + "0" * 32 + ".json"), log)
    assert detail not in json.dumps(snapshot(tmp_path))


def test_shared_citation_cannot_republish_a_covered_source(tmp_path):
    from connectonion.rem import reader, reviews
    prepare(tmp_path)
    book = Notebook(tmp_path)
    first, other = "knowledge/loom.md", "knowledge/press.md"
    secret = "Price of the violet ink"
    book.write(first, "# Loom\n\n" + secret + " [1]\n\n## Sources\n- [1] gmail:loom\n")
    book.write(other, "# Press\n\nPublic news.\n\n## Sources\n- [4] gmail:loom — " + secret + "\n")
    reviews.propose(tmp_path, "question", [other], "Check the price?", secret)
    tags.edit_tag(tmp_path, first, "sensitive", True)
    shared = json.dumps(reader.snapshot(tmp_path))
    assert "Public news" in shared
    assert secret not in shared
    tags.edit_tag(tmp_path, first, "sensitive", False)
    assert secret in json.dumps(reader.snapshot(tmp_path))


def test_investigation_must_preserve_a_page_privacy_tag():
    from connectonion.rem.page_review import retention_errors
    original = "# Edition\n\n- Tags: sensitive\n\nA new press.\n"
    assert retention_errors(original, original.replace("- Tags: sensitive\n", ""))
    assert not retention_errors(original, original.replace("new", "second"))
