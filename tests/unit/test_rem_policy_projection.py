"""A migrated question follows its exact policy receipt without rewriting task history."""
import pytest

from connectonion.network.trust import flow, record
from connectonion.rem import task_db, task_records as tasks
from connectonion.rem.config import prepare


def _ask(root, title):
    return record.append(root, flow="tell", what=[{"title": title}], to=["people/test.md"],
                         via="mail", outcome="ask", decided_by="rule", rule="ask first")["id"]


@pytest.mark.parametrize("sqlite", [False, True])
@pytest.mark.parametrize("allow", [False, True])
def test_answer_survives_reopen_without_changing_the_task(tmp_path, sqlite, allow):
    prepare(tmp_path)
    key = _ask(tmp_path, "Agenda")
    other = _ask(tmp_path, "Minutes")
    tasks.migrate(tmp_path, write=True)
    if sqlite:
        task_db.migrate(tmp_path, write=True)
    task = tasks.listing(tmp_path, source_prefix=f"flow:{key}")[0]
    assert task["asking"]["from"] == f"flow:{key}"
    flow.answer(tmp_path, key, allow)
    ledger = record.rows(tmp_path)
    for _ in range(2):
        assert tasks.read(tmp_path, task["id"]) == {**task, "asking": None, "status": "done"}
        pending = [row["asking"]["from"] for row in tasks.listing(tmp_path) if row["asking"]]
        assert pending == [f"flow:{other}"]
    assert record.rows(tmp_path) == ledger


def test_later_questions_and_conflicting_receipts_remain_visible(tmp_path):
    prepare(tmp_path)
    key = _ask(tmp_path, "Agenda")
    tasks.migrate(tmp_path, write=True)
    task = tasks.listing(tmp_path)[0]
    flow.answer(tmp_path, key, False)
    record.append(tmp_path, flow="answer", ref=key, outcome="allow")
    assert tasks.read(tmp_path, task["id"])["asking"] == task["asking"]
    later = tasks.ask(tmp_path, task["id"], "rem", "Which day?", from_="review:q2")
    assert tasks.read(tmp_path, task["id"])["asking"]["id"] == later


def test_a_decision_uncovers_an_older_question_and_leaves_a_new_one_alone(tmp_path):
    prepare(tmp_path)
    key = _ask(tmp_path, "Agenda")
    tasks.migrate(tmp_path, write=True)
    task = tasks.listing(tmp_path)[0]
    earlier = tasks.ask(tmp_path, task["id"], "rem", "Which day?", from_="review:q2",
                        at="2020-01-01T00:00:00Z")
    assert tasks.read(tmp_path, task["id"])["asking"]["from"] == f"flow:{key}"
    flow.answer(tmp_path, key, True)
    assert tasks.read(tmp_path, task["id"])["asking"]["id"] == earlier
    later = tasks.ask(tmp_path, task["id"], "rem", "Who else?", from_="review:q3",
                      at="2099-01-01T00:00:00Z")
    assert tasks.read(tmp_path, task["id"])["asking"]["id"] == later
