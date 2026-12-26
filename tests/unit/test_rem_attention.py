"""`co rem status` opens with what an agent should look at first: at most five things, each with what to do (#4165)."""

import json
from datetime import date

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import attention as subject
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json

TODAY = date(2026, 12, 24)


@pytest.fixture
def root(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr("connectonion.rem.service.notebook_today", lambda root: TODAY)
    return tmp_path


def rows(monkeypatch, *found):
    base = {"closed": False, "record": "people/quinn.md", "title": "Quinn Ash", "quiet": False}
    monkeypatch.setattr("connectonion.rem.today.queue", lambda root: [{**base, **row} for row in found])


def failed(root, name, **receipt):
    write_json(state_path(root, f"tasks/do-{name}/receipt.json"),
               {"id": name, "result": "failed", "by": "rem", "attempt": 1, "title": "Harbour Labs", "exit_code": 0,
                "text": "Compare the two hosting offers. [1]", "reason": "The page needed a sign-in", **receipt})


def test_the_order_is_what_stops_rem_then_broken_tasks_then_the_oldest_late_item(root, monkeypatch):
    rows(monkeypatch, {"bucket": "theirs", "due": "2026-12-18", "text": "Quinn owes you the signed form. [2]"},
         {"bucket": "mine", "due": "2026-12-01", "text": "You owe Quinn the review"},
         {"bucket": "mine", "due": "2026-12-28", "text": "You owe Quinn a call"})
    failed(root, "abc")
    found = subject.attention(root, "Background needs attention — launchd job is not loaded; run `co rem start`", ["start"])
    assert [row["next"] for row in found["attention"]] == [["start"], ["task", "status", "abc"], ["show", "people/quinn.md"],
                                                           ["show", "people/quinn.md"]]
    said = [row["what"] for row in found["attention"]]
    assert said[0].startswith("launchd job is not loaded")
    assert said[1] == '"Harbour Labs: Compare the two hosting offers." failed twice: The page needed a sign-in.'
    assert said[2] == "Quinn Ash: You owe Quinn the review. It was due 2026-12-01, 23 days ago."
    assert said[3] == "Quinn Ash: Quinn owes you the signed form. It was due 2026-12-18, 6 days ago."
    assert "only with the owner's yes" in found["attention"][3]["do"]


def test_what_waits_on_the_owner_is_a_number_and_five_things_are_the_most(root, monkeypatch):
    rows(monkeypatch, *({"bucket": "mine", "due": f"2026-12-0{day}", "text": f"You owe Quinn item {day}"} for day in range(1, 8)),
         {"bucket": "mine", "due": "", "text": "Which venue do you want?"})
    found = subject.attention(root, "Scheduled with systemd; next slot 07:00", ["logs"])
    assert len(found["attention"]) == 5 and found["waiting_for_owner"] == 8
    assert "venue" not in json.dumps(found)


@pytest.mark.parametrize("receipt", [{"attempt": 0}, {"result": "stopped"}, {"dismissed": True}, {"result": "completed"}])
def test_a_task_somebody_else_has_in_hand_is_not_listed(root, monkeypatch, receipt):
    """The night's own second try, the owner's Stop, a dismissed failure and finished work need nobody."""
    rows(monkeypatch)
    failed(root, "abc", **receipt)
    assert subject.attention(root, "", ["logs"]) == {"attention": [], "waiting_for_owner": 0}


def test_status_prints_them_first_and_ends_on_the_first_ones_command(root, monkeypatch):
    rows(monkeypatch)
    failed(root, "abc")
    monkeypatch.setattr("connectonion.rem.census.open_threads", lambda *a, **k: {"mine": 0, "theirs": 0, "other": 0, "quiet": 0, "open": 0})
    said = CliRunner().invoke(app, ["rem", "--root", str(root), "status", "--json"])
    assert said.exit_code == 0, said.output
    value = json.loads(said.stdout)
    [item] = value["data"]["attention"]
    assert set(item) == {"what", "do", "next"} and item["next"] == value["next"] == f"co rem --root {root} task status abc"
    card = CliRunner().invoke(app, ["rem", "--root", str(root), "status"]).stdout
    assert card.index("Look at first") < card.index("Waiting on you") and "failed twice" in " ".join(card.split())
