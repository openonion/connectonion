"""The first run stops when the provider's quota does, and the nights finish it (#2172)."""
import pytest

from connectonion.rem import daily, runner
from connectonion.rem.config import default_config, prepare
from connectonion.rem.files import Notebook, state_path, write_json


@pytest.mark.parametrize("said,spent", [
    ("You've hit your usage limit. Upgrade to Pro or try again in 3 days.", True),
    ("Claude AI usage limit reached|1765000000", True),
    ("You've reached your weekly limit", True),
    ("co ai did not complete (exit 1, outcome missing)", False),
    ("Candidate rejected: 400 characters over the limit", False),
    ("HTTP 429: too many requests, slow down", False),
])
def test_out_of_quota_is_told_apart_from_a_failed_page(monkeypatch, said, spent):
    monkeypatch.setattr("connectonion.rem.quota.read", lambda config: {"unknown": "no meter"})
    assert bool(runner.quota_spent(runner.RunFailed(said), default_config())) is spent


def test_codexs_own_meter_settles_a_failure_that_names_no_reason(monkeypatch):
    monkeypatch.setattr("connectonion.rem.quota.read", lambda config: {"used_percent": 100})
    assert runner.quota_spent(runner.RunFailed("exit 1"), default_config()) == "Codex"


def test_the_queue_stops_at_the_page_that_met_the_limit():
    from connectonion.cli.commands.rem_commands import _in_parallel
    ran = []

    def run(name):
        ran.append(name)
        if name == "b":
            raise runner.RunFailed("usage limit reached")
    jobs = [{"record": name, "mode": "full", "kind": "people", "run": lambda name=name: run(name)} for name in "abcd"]
    outcomes, stopped = _in_parallel(jobs, workers=1, gate=lambda: "", done=lambda job, outcome: [],
                                     spent=lambda error: "Codex" if "usage limit" in str(error) else "")
    assert ran == ["a", "b"] and stopped == "Codex ran out of quota"
    assert [(outcome["page"], outcome["outcome"]) for _, outcome in outcomes] == [("a", "accepted"), ("b", "failed")]


def _owner(tmp_path, footer):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.write("people/me.md", f"# Me\n\n## Sources\n- (none yet)\n\nInvestigation: {footer}\n")
    write_json(state_path(tmp_path, "map.json"), {"owner": {"record": "people/me.md", "addresses": ["me@example.test"]}})


def _run(tmp_path, name, started, **fields):
    write_json(state_path(tmp_path, f"runs/run_{name}.json"), {
        "id": f"run_{name}", "started_at": started, "finished_at": started, "phase": "investigate me",
        "record": "people/me.md", "outcome": "completed", **fields})


def test_a_night_reads_the_whole_month_when_only_the_quick_page_was_written(tmp_path, monkeypatch):
    from datetime import date
    monkeypatch.setattr(daily, "notebook_today", lambda root: date(2026, 12, 3))
    _owner(tmp_path, "investigated 2026-12-02")
    assert daily._owner_due(tmp_path)[0]["days"] == 2
    _run(tmp_path, "a", "2026-12-02T10:00:00+00:00", quick=True)
    assert daily._owner_due(tmp_path)[0]["days"] == daily.RETRY_DAYS
    # The whole page came after it: from then on, only what is new.
    _run(tmp_path, "b", "2026-12-02T11:00:00+00:00")
    assert daily._owner_due(tmp_path)[0]["days"] == 2


def test_the_night_after_the_whole_reading_goes_back_to_what_is_new(tmp_path, monkeypatch):
    from datetime import date
    monkeypatch.setattr(daily, "notebook_today", lambda root: date(2026, 12, 4))
    _owner(tmp_path, "investigated 2026-12-03")
    _run(tmp_path, "a", "2026-12-02T10:00:00+00:00", quick=True)
    assert daily._owner_due(tmp_path)[0]["days"] == 2


def test_catchup_takes_the_pages_the_first_run_left(tmp_path, monkeypatch):
    """The message names catchup, so it has to pick them up: mapped, never investigated, in a virtual night."""
    from connectonion.rem import catchup, native_round
    _owner(tmp_path, "mapped 2026-12-01 · not investigated yet")
    book = Notebook(tmp_path)
    book.stub_person("people/tess.md", "Tess", ["tess@example.test"], email="tess@example.test")
    book.stub_project("projects/atlas.md", "Atlas", paths=[str(tmp_path)])
    write_json(state_path(tmp_path, "map.json"), {
        "owner": {"record": "people/me.md", "addresses": ["me@example.test"]},
        "people": [{"record": "people/tess.md", "name": "Tess", "emails": ["tess@example.test"], "mails": 9, "sent": 4,
                    "received": 5}], "projects": [{"record": "projects/atlas.md", "sessions": 3}]})
    monkeypatch.setattr(native_round, "_admit_correspondents", lambda *args: {"listed": 0})
    for night in (None, 1):
        monkeypatch.setattr(catchup, "number", lambda root, night=night: night)
        for first in (True, False):
            queued = {job["record"] for job in native_round._jobs(tmp_path, first, [], {})}
            assert {"people/me.md", "people/tess.md", "projects/atlas.md"} <= queued, (night, first, queued)
