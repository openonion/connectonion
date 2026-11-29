"""#2828, the owner's decision C: code may distil or merge memory lines, but a
line it writes is marked `model`, names the worker lines it came from, and is
kept apart from them; worker lines are never edited."""
from pathlib import Path

import pytest

from connectonion.rem import memory_lanes, native
from connectonion.rem.config import read_config, set_config
from connectonion.rem.files import state_path
from tests.unit.test_rem_next_submit import _candidate, _feedback, _submit, trial  # noqa: F401

WORKER = ["avery-lin · read reflection · role found · next: confirm pilot date",
          "tools · lark-cli works as user"]


def _memory(root, lines):
    path = state_path(root, "memory.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_a_distilled_line_carries_the_model_marker_and_its_sources(trial):
    _memory(trial, WORKER)
    line = memory_lanes.distil(trial, "people/avery-lin.md", "covered: role\nnext: confirm the pilot date", WORKER[:1])
    assert line == f"model · from {memory_lanes.line_id(WORKER[0])} · avery-lin · next (from its report): confirm the pilot date"
    [row] = memory_lanes.generated(trial)
    assert row["sources"] == [memory_lanes.line_id(WORKER[0])]
    assert memory_lanes.counts(trial) == {"verbatim": 2, "model": 1}


def test_merging_two_worker_lines_leaves_both_originals_intact(trial):
    said = [WORKER[1], "Tools · lark-cli works as user.", "other line"]
    memory = _memory(trial, said)
    before = memory.read_bytes()
    [line] = memory_lanes.merge(trial)
    assert memory.read_bytes() == before
    assert line.startswith(f"model · from {memory_lanes.line_id(said[0])},{memory_lanes.line_id(said[1])} · said 2 times: ")
    assert memory_lanes.merge(trial) == []  # the same merge is not written twice
    assert set(memory_lanes.verbatim(trial).values()) == set(said)


@pytest.mark.parametrize("sources", [[], None, ["m-0000000000"]])
def test_a_generated_line_without_worker_ids_is_refused(trial, sources):
    _memory(trial, WORKER)
    with pytest.raises(memory_lanes.Refused):
        memory_lanes.add_generated(trial, "a conclusion nobody wrote", sources)
    assert not state_path(trial, memory_lanes.MODEL_FILE).exists()
    # Written by hand, such a line is dropped when read.
    state_path(trial, memory_lanes.MODEL_FILE).write_text("model · from  · orphan\nmodel · from m-0000000000 · orphan\n")
    assert memory_lanes.generated(trial) == []


def test_a_task_is_shown_the_two_lanes_apart(trial):
    record, source = _feedback(trial)
    _memory(trial, WORKER)
    memory_lanes.add_generated(trial, "avery-lin · pilot date still open", [memory_lanes.line_id(WORKER[0])])
    task = native.next_task(trial, in_round=True)
    text = task["instructions"]
    worker = text.index("Worker memory lines, as workers wrote them (2 of 2 shown)")
    model = text.index("Model memory lines, written by code")
    assert worker < text.index(WORKER[0]) < model < text.index("model · from ")
    assert "(1 of 1 shown)" in text and "never evidence on its own" in text


def test_accepting_a_turn_merges_and_distils_but_not_when_generation_is_off(trial):
    record, source = _feedback(trial)
    memory = _memory(trial, [WORKER[1]])
    task = native.next_task(trial, in_round=True)
    _candidate(trial, task, record, source)
    Path(task["material"], native.MEMORY_NOTE).write_text(WORKER[1] + "\n" + WORKER[0] + "\n")
    assert _submit(trial, task)["outcome"] == "accepted"
    rows = memory_lanes.generated(trial)
    assert any(row["text"].startswith("said 2 times: ") for row in rows)
    assert memory.read_text().splitlines() == [WORKER[1], WORKER[1], WORKER[0]]

    set_config(trial, ["memory.generate", "false"])
    assert read_config(trial)["memory"] == {"generate": False}
    state_path(trial, memory_lanes.MODEL_FILE).unlink()
    before = memory.read_text()
    assert memory_lanes.after_accept(trial, record, "next: anything", [WORKER[1]]) == []
    assert memory_lanes.add_generated(trial, "still refused or skipped", [memory_lanes.line_id(WORKER[1])]) is None
    assert not state_path(trial, memory_lanes.MODEL_FILE).exists()
    assert memory.read_text() == before  # the worker lane is untouched
