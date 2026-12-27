"""`co rem status` must not pay for the same scan or the same stat twice (#3523).

Measured on a real notebook (1.4 GB copy, 2,008 pages): `status` re-resolved the notebook
root on every one of its ~39,000 page reads. These tests pin the contract that came out of
that profile, and the card's saved payload (#3523).
"""
from pathlib import Path

from connectonion.rem import files as rem_files
from connectonion.rem import tags


def test_a_held_build_resolves_the_notebook_root_once(tmp_path, monkeypatch):
    """39,082 page reads in one status run each resolved the root; inside `held` it is resolved once."""
    for name in ("people/one-person.md", "people/two-person.md"):
        page = tmp_path / name
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("# One\n\n- Kind: person\n", encoding="utf-8")

    calls = []
    real_resolve = Path.resolve

    def counting_resolve(self, *args, **kwargs):
        calls.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)

    book = rem_files.Notebook(tmp_path)
    with tags.held(tmp_path):
        for _ in range(50):
            assert book.read("people/one-person.md")
            assert book.list("people")
    # The notebook's own root is resolved once when it is constructed; the 100 reads add none.
    assert len(calls) <= 4, f"a held build resolved the root {len(calls)} times"


def _notebook(root: Path) -> None:
    """The smallest notebook `status` reads: a prepared config and one person page."""
    from connectonion.rem.config import prepare

    prepare(root)
    page = root / "people" / "one-person.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("# One Person\n\n- Kind: person\n\n## Facts\n\n- Email: one@example.com\n", encoding="utf-8")


def test_the_card_serves_the_saved_payload_until_the_notebook_changes(tmp_path, monkeypatch):
    """The card is a projection of one notebook version: unchanged notebook, no second scan (#3523)."""
    from connectonion.rem import service, stages

    _notebook(tmp_path)
    scans = []
    real_counts = stages._counts

    def counting_counts(root):
        scans.append(root)
        return real_counts(root)

    monkeypatch.setattr(stages, "_counts", counting_counts)

    first = service.status(tmp_path, include_quota=True, cached=True)
    assert first["root"] == str(tmp_path)
    assert len(scans) == 1

    second = service.status(tmp_path, include_quota=True, cached=True)
    assert second == first
    assert len(scans) == 1, "an unchanged notebook was scanned again for the card"

    # Any write moves the version: the next card is computed from the notebook as it now is.
    rem_files.atomic_write(tmp_path / "people" / "two-person.md", "# Two Person\n\n- Kind: person\n")
    service.status(tmp_path, include_quota=True, cached=True)
    assert len(scans) == 2, "a write did not invalidate the saved card"


def test_the_night_keeps_the_exact_payload(tmp_path, monkeypatch):
    """Work decisions never read the card's saved answer: `cached` is the card's call only."""
    from connectonion.rem import service, stages

    _notebook(tmp_path)
    scans = []
    real_counts = stages._counts
    monkeypatch.setattr(stages, "_counts", lambda root: (scans.append(root), real_counts(root))[1])

    service.status(tmp_path, include_quota=True)
    service.status(tmp_path, include_quota=True)
    assert len(scans) == 2, "an uncached call served a saved payload"


def test_the_daily_cap_does_not_compute_the_whole_status_for_one_date(tmp_path, monkeypatch):
    """`daily_cap` needs the notebook's date, not five scans over the notebook (#3523).

    A round start called it twice, and each call built the entire status payload just to
    read `date`; on the owner's notebook that was ~3 s a call.
    """
    from connectonion.rem import service
    from connectonion.rem.config import prepare

    prepare(tmp_path)

    def refuse(*args, **kwargs):
        raise AssertionError("daily_cap computed the whole status payload")

    monkeypatch.setattr(service, "status", refuse)
    cap = service.daily_cap(tmp_path)
    assert cap["limit"] == service.read_config(tmp_path)["limits"]["runner_calls_per_day"]
    assert cap["used"] == 0 and cap["remaining"] == cap["limit"]


def test_the_card_saves_nothing_where_there_is_no_notebook(tmp_path):
    """Looking at a notebook that was never started must not start it (#3550 broke the look rule)."""
    from connectonion.rem import service

    root = tmp_path / "not initialized"
    service.status(root, cached=True, include_coverage=False)
    assert not root.exists()


def test_one_status_checks_each_page_and_builds_the_to_do_list_once(tmp_path, monkeypatch):
    """The stage line and the coverage row each checked every page's translation, and the card rebuilt the to-do
    list the night summary had just built: on a notebook of 1,244 readable pages, most of a 44 second status."""
    from connectonion.cli.commands.rem_status import card
    from connectonion.rem import service, today, translate

    _notebook(tmp_path)
    monkeypatch.setattr(translate, "languages", lambda root: ["zh"])
    checked, built = [], []
    real_current, real_queue = translate.current, today._queue
    monkeypatch.setattr(translate, "current", lambda root, record, language:
                        checked.append((record, language)) or real_current(root, record, language))
    monkeypatch.setattr(today, "_queue", lambda *args, **kwargs: built.append(1) or real_queue(*args, **kwargs))

    value = service.status(tmp_path)
    card(tmp_path, value, " ".join)

    assert checked and len(checked) == len(set(checked)), "a page's translation was checked twice"
    assert len(built) == 1
    row = value["translation_coverage"]["zh"]
    waiting = next(stage["waiting"] for stage in value["stages"] if stage["name"] == "Translate")
    assert waiting == row["queued"] == row["total"] - row["translated"] == 1
