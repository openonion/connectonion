"""`co rem status` reads each whole-notebook scan once (#3514). Fictional data.

On the owner's notebook (1,352 people, 3,200 run records) the card took 26-32 s
warm and over ten minutes cold, silent until the end. The status payload ran
inside `tags.held`, but the card was drawn after it returned, so the run logs,
the queues and the night's outcomes were read again; the hollow-investigation
check and each queue were never cached at all. Counting the scans is the budget
that holds on any CI machine; the time cap only catches a return of the
quadratic case.
"""
import time

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import night, queue, service
from connectonion.rem.config import prepare
from connectonion.rem.files import state_path, write_json

pytestmark = pytest.mark.usefixtures("rem_clock")

PEOPLE = 1500
RUNS = 300


def _notebook(root):
    prepare(root)
    people = root / "people"
    people.mkdir(parents=True, exist_ok=True)
    for index in range(PEOPLE):
        (people / f"person-{index:04}.md").write_text(
            f"# Person {index}\n\n- Email: person{index}@example.org\n\n## Unknowns\n\n- Role\n",
            encoding="utf-8")
    for index in range(RUNS):
        write_json(state_path(root, f"runs/run_{index:032x}.json"), {
            "id": f"run_{index:032x}", "phase": "investigate", "outcome": "completed",
            "record": f"people/person-{index:04}.md", "started_at": f"2026-09-01T00:{index % 60:02}:00Z",
            "coverage": ["2 bodies read"]})


def _counting(monkeypatch, module, name, calls):
    original = getattr(module, name)

    def wrapper(*args, **kwargs):
        calls[name] = calls.get(name, 0) + 1
        return original(*args, **kwargs)
    monkeypatch.setattr(module, name, wrapper)


def test_status_reads_the_run_logs_queues_and_night_once(tmp_path, monkeypatch):
    _notebook(tmp_path)
    calls = {}
    # Each counts one real scan: the run records, one person page judged for a hollow
    # investigation, one queue's weights, the night's outcomes.
    for module, name in ((service, "_read_run_logs"), (queue, "_stamped_from_nothing"),
                         (queue, "weights"), (night, "listing")):
        _counting(monkeypatch, module, name, calls)
    started = time.monotonic()
    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "status"])
    elapsed = time.monotonic() - started
    assert result.exit_code == 0, result.output
    assert "co rem status" in result.output
    assert calls.get("_read_run_logs", 0) <= 1, calls
    # Every person page is judged once, not once per queue that asks (main: 3x).
    assert calls.get("_stamped_from_nothing", 0) <= PEOPLE, calls
    # One queue per category at most: people, projects, orgs, skills, topics.
    assert calls.get("weights", 0) <= len(queue.ALL), calls
    assert calls.get("listing", 0) <= 1, calls
    assert elapsed < 60, f"status took {elapsed:.1f}s on {PEOPLE} people"


def test_status_json_keeps_its_answer_under_the_hold(tmp_path):
    _notebook(tmp_path)
    runner = CliRunner()
    first = runner.invoke(app, ["rem", "--root", str(tmp_path), "--json", "status"])
    assert first.exit_code == 0, first.output
    assert '"ok": true' in first.output
    # Cached answers are copies: a second status in the same process sees the same queue.
    second = runner.invoke(app, ["rem", "--root", str(tmp_path), "--json", "status"])
    assert second.output == first.output
