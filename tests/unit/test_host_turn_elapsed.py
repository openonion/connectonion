"""Wall clock correction during a Host turn must not change elapsed work."""

import time
from types import SimpleNamespace

import pytest

from connectonion.network.host.session import SessionStorage, turn


@pytest.mark.parametrize("fails", [False, True])
def test_turn_duration_survives_clock_correction(tmp_path, monkeypatch, fails):
    storage = SessionStorage(tmp_path / "turns.jsonl")
    now = time.time()
    clock = SimpleNamespace(wall=now, ticks=10.0)
    monkeypatch.setattr(turn, "time", SimpleNamespace(
        time=lambda: clock.wall, monotonic=lambda: clock.ticks,
    ))

    class Agent:
        def input(self, prompt, *, session, **kwargs):
            clock.wall -= 60
            clock.ticks += 0.25
            if fails:
                raise RuntimeError("turn failed")
            self.current_session = session
            return "ok"

    def run():
        return turn.input_handler(Agent, storage, "hi", 600, session={"session_id": "s1"})

    if fails:
        with pytest.raises(RuntimeError, match="turn failed"):
            run()
    else:
        result = run()
        assert result["duration_ms"] == 250
        assert result["session"]["updated"] == clock.wall
    assert storage.get("s1").duration_ms == 250
