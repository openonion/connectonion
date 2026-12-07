import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import push_review, task_db, task_questions, task_records


def person(name, role, *, projects=(), interactions=0, last="2026-12-07"):
    return {"person": f"people/{name}", "name": name, "role": role, "projects": list(projects),
            "interactions": interactions, "last_contact": last,
            "topics": {"Product": "auto", "Fundraising": "ask", "Family": "never"}}


@pytest.mark.parametrize("sqlite", [False, True])
def test_rank_persist_and_respect_both_caps(tmp_path, sqlite):
    if sqlite:
        task_db.migrate(tmp_path, write=True)
    proposals = [person("One", "client", interactions=1000), person("Two", "acquaintance", interactions=8000),
                 person("Three", "partner", projects=["projects/joint"]), person("Four", "partner")]

    def run():
        return push_review.stage(tmp_path, proposals, night="2026-12-07", chinese=True)
    first = run()
    assert first["pending"] == 3
    assert [card["task"] for card in task_questions.pending(tmp_path)] == first["created"]
    assert [task_records.read(tmp_path, task)["about"][0] for task in first["created"]] == [
        "people/Three.md", "people/Four.md", "people/One.md"]
    assert push_review.stage(tmp_path, proposals, night="2026-12-08")["created"] == []
    assert run()["created"] == []
    card = next(card for card in task_questions.pending(tmp_path) if card["task"] == first["created"][0])
    assert card["options"] == ["推送", "不推送"]
    assert "先问你 · Fundraising" in card["question"]
    task_questions.answer(tmp_path, card["task"], card["revision"], "不推送")
    assert run()["created"] == []
    next_night = push_review.stage(tmp_path, proposals, night="2026-12-08")
    remaining, = next_night["created"]
    assert task_records.read(tmp_path, remaining)["about"] == ["people/Two.md"]
    assert not list(tmp_path.rglob("flows.jsonl"))
    assert not list(tmp_path.rglob("*.policy.md"))


def test_only_material_change_reopens_a_review(tmp_path):
    candidate = person("One", "client", interactions=2)
    push_review.stage(tmp_path, [candidate], night="2026-12-07")
    card, = task_questions.pending(tmp_path)
    task_questions.answer(tmp_path, card["task"], card["revision"], "Push")
    candidate.update(interactions=20, last_contact="2026-12-08", topics={"New topic": "auto"})
    assert push_review.stage(tmp_path, [candidate], night="2026-12-08")["created"] == []
    candidate.update(projects=["projects/joint"])
    assert push_review.stage(tmp_path, [candidate], night="2026-12-06")["created"] == []
    assert push_review.stage(tmp_path, [candidate], night="2026-12-07")["created"] == []
    assert len(push_review.stage(tmp_path, [candidate], night="2026-12-09")["created"]) == 1
    assert push_review.stage(tmp_path, [candidate], night="2026-12-10")["created"] == []


def test_two_nights_cannot_use_the_same_slot_concurrently(tmp_path):
    proposals = [person(str(index), "client") for index in range(6)]

    def run(night):
        return push_review.stage(tmp_path, proposals, night=night)["created"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, ["2026-12-07", "2026-12-08"]))
    assert len(task_questions.pending(tmp_path)) == 3


def test_cli_stages_canonical_candidates(tmp_path):
    proposals = tmp_path / "proposals.json"
    proposals.write_text(json.dumps([person("One", "client")]), encoding="utf-8")
    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "--json",
                                     "policy", "review-push", str(proposals), "--night", "2026-12-07"])
    assert result.exit_code == 0, (result.output, result.exception)
    assert json.loads(result.stdout)["data"]["pending"] == 1
    card, = task_questions.pending(tmp_path)
    assert "One" in card["title"]
