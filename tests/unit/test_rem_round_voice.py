"""`co rem catchup` says what each task is and what came of it, and is never silent for long (#3893)."""
import threading
import time

import pytest

from connectonion.rem import round_voice

TASK = {"record": "people/mara.md", "stage": "investigate"}


@pytest.mark.parametrize("task, result, line", [
    (TASK, {"outcome": "accepted", "changed": ["people/mara.md"]}, "Updated people/mara.md (investigate)"),
    (TASK, {"outcome": "accepted", "changed": ["people/mara.md", "orgs/kiln.md"]}, "Updated people/mara.md and 1 more page (investigate)"),
    (TASK, {"outcome": "accepted", "changed": []}, "Nothing new for people/mara.md (investigate)"),
    (TASK, {"outcome": "refused", "reason": "a quote\n is not in its source"},
     "Refused people/mara.md (investigate), trying again: a quote is not in its source"),
    (TASK, {"outcome": "task", "stage": "claim-audit"}, "Drafted people/mara.md (investigate); its claims are checked next"),
    (TASK, {"outcome": "done", "reason": "the weekly budget is spent"}, "Stopped after people/mara.md (investigate): the weekly budget is spent"),
    (TASK, {"outcome": "parked", "reason": "parked: refused 3 times"}, "Failed people/mara.md (investigate), set aside: refused 3 times"),
    ({"record": "", "stage": "abstract"}, {"outcome": "accepted", "changed": ["decisions/a.md", "decisions/b.md", "decisions/c.md"]},
     "Updated decisions/a.md and 2 more pages (abstract)"),
    ({"record": None, "stage": "translate"}, {"outcome": "accepted"}, "Nothing new for translate (translate)"),
])
def test_a_task_ends_with_its_page_its_stage_and_what_came_of_it(task, result, line):
    assert round_voice.ended(task, result) == line


def test_a_long_reason_is_cut_at_a_word():
    line = round_voice.ended(TASK, {"outcome": "parked", "reason": "word " * 80})
    assert len(line) < 230 and line.endswith("word…")


def _heard():
    """Lines as they come, and a wait for the next one, so no test guesses how long a thread takes."""
    lines, arrived = [], threading.Semaphore(0)

    def say(text):
        lines.append(text)
        arrived.release()
    return lines, say, lambda: arrived.acquire(timeout=10)


def test_a_long_task_is_named_in_the_silence_and_forgotten_when_it_ends():
    lines, say, wait = _heard()
    with round_voice.voice(say, silence=0.05) as speak:
        speak(round_voice.started(TASK))
        speak("people/noor.md: Deepening (round 1)…")
        assert [wait(), wait(), wait()] == [True] * 3
        assert lines[2] == "Still working after 1 min: people/mara.md: investigate; people/noor.md: Deepening (round 1)"
        speak(round_voice.ended(TASK, {"outcome": "accepted", "changed": ["people/mara.md"]}))
        while "Still working" not in lines[-1] or "mara" in lines[-1]:
            assert wait()
        assert lines[-1] == "Still working after 1 min: people/noor.md: Deepening (round 1)"
    count = len(lines)
    time.sleep(0.15)
    assert len(lines) == count  # nothing is said once the run is over


def test_a_run_that_keeps_talking_gets_no_extra_line():
    lines, say, _ = _heard()
    with round_voice.voice(say, silence=30) as speak:
        speak("translate…")
        speak("Updated people/mara.md (translate)")
    assert lines == ["translate…", "Updated people/mara.md (translate)"]


def test_no_voice_asked_for_starts_nothing():
    before = threading.active_count()
    with round_voice.voice(None) as speak:
        assert speak is None and threading.active_count() == before


def test_the_silence_is_at_most_ten_minutes():
    assert round_voice.SILENCE_SECONDS <= 600
