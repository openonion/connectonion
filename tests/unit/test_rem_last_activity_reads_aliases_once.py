"""Finding a person's last activity must not re-read the alias table per alias (#3523).

Measured on a real notebook: one `co rem next` read `aliases.json` 377,864 times
(once per alias of every person) and spent 155 s of its 184 s there.
"""
import json
from pathlib import Path

from connectonion.rem import merge, people_pages


def _notebook(root: Path) -> None:
    (root / ".state").mkdir(parents=True, exist_ok=True)
    aliases = {f"people/old-{index:03d}.md": {"into": "people/kept-person.md"} for index in range(200)}
    (root / ".state" / "aliases.json").write_text(json.dumps(aliases), encoding="utf-8")
    (root / ".state" / "map.json").write_text(json.dumps({"people": [
        {"record": "people/kept-person.md", "last": "2026-11-01T09:00:00+00:00"},
        {"record": "people/other-person.md", "last": "2026-10-01T09:00:00+00:00"},
    ]}), encoding="utf-8")


def test_last_activity_reads_the_alias_table_once(tmp_path, monkeypatch):
    _notebook(tmp_path)
    reads = []
    real_read_json = merge.read_json

    def counting_read_json(path, default):
        reads.append(str(path))
        return real_read_json(path, default)

    monkeypatch.setattr(merge, "read_json", counting_read_json)

    for _ in range(200):
        assert people_pages.last_activity(tmp_path, "people/kept-person.md").startswith("2026-11-01")
    assert len(reads) <= 2, f"the alias table was read {len(reads)} times for 200 lookups"


def test_a_merge_is_still_followed_after_the_table_changes(tmp_path):
    """The cache is keyed on the file: a new merge is followed without restarting the process."""
    _notebook(tmp_path)
    assert merge.resolve(tmp_path, "people/old-001.md") == "people/kept-person.md"
    (tmp_path / ".state" / "aliases.json").write_text(json.dumps({
        "people/old-001.md": {"into": "people/kept-person.md"},
        "people/kept-person.md": {"into": "people/final-person.md"}}), encoding="utf-8")
    assert merge.resolve(tmp_path, "people/old-001.md") == "people/final-person.md"
    assert merge.records_for(tmp_path, "people/final-person.md") >= {
        "people/old-001.md", "people/kept-person.md"}
