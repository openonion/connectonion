"""reader.night_runs: the whole last pass for Today's curve, bounded (#3391)."""
from datetime import datetime, timedelta, timezone
import json

from connectonion.rem import reader
from connectonion.rem.files import state_path, write_json


def _logs(n, *, minutes=1, changed=0):
    now = datetime(2026, 11, 23, 6, 30, tzinfo=timezone.utc)
    return [{"started_at": (now - timedelta(minutes=i * minutes)).isoformat(), "finished_at": now.isoformat(),
             "phase": "tag", "items": 1, "outcome": "completed", "changed": [f"people/p{k}.md" for k in range(changed)],
             "error": "secret runner output", "pages": [{"x": 1}]} for i in range(n)]


def test_every_run_of_the_pass_is_kept_not_only_the_latest_21():
    rows = reader.night_runs(_logs(60, minutes=5))
    assert len(rows) == 60
    assert set(rows[0]) == {"started_at", "finished_at", "phase", "items", "outcome", "changed"}  # no transcripts


def test_runs_before_the_pass_are_left_out():
    logs = _logs(3, minutes=60) + [{**_logs(1)[0], "started_at": "2026-11-22T10:00:00+00:00"}]
    assert len(reader.night_runs(logs)) == 3


def test_a_runaway_night_cannot_bloat_the_page():
    rows = reader.night_runs(_logs(reader.NIGHT_RUNS_MAX + 100, changed=reader.NIGHT_CHANGED_MAX + 10))
    assert len(rows) == reader.NIGHT_RUNS_MAX
    assert len(rows[0]["changed"]) == reader.NIGHT_CHANGED_MAX


def test_no_runs_no_rows():
    assert reader.night_runs([]) == []


def test_published_usage_uses_own_tokens_instead_of_account_change():
    run = _logs(1)[0]
    before = {"used_percent": 17, "resets_at": 1800000000, "window_minutes": 10080, "plan": "pro"}
    run.update(harness="codex", effort="medium", speed="standard",
               usage={"input_tokens": 300000, "cached_input_tokens": 150000, "output_tokens": 16000},
               quota={"before": before, "after": {**before, "used_percent": 29}})
    model = reader.night_runs([run])[0]["model_usage"]
    assert model["tokens"] == run["usage"]
    assert model["estimate"]["percent"] == 0.1  # 166k fresh tokens, regardless of the 12-point account delta
    run["quota"]["after"]["resets_at"] += 7 * 86400
    assert reader.night_runs([run])[0]["model_usage"]["estimate"] is None
    run["harness"] = "claude-code"
    assert reader.night_runs([run])[0]["model_usage"] == {"harness": "claude-code", "tokens": run["usage"], "estimate": None}


def test_a_saved_cli_turn_counts_once_across_midnight(tmp_path):
    logs = [{**run, "task_id": str(index), "harness": "codex", "runner_attempts": 1,
             "started_at": f"2026-11-{day}T{time}:00+00:00"}
            for index, (run, day, time) in enumerate(zip(_logs(2), (23, 22), ("00:10", "23:50")))]
    path = state_path(tmp_path, "turns/20261122T233000.000000Z.json")
    write_json(path, {"started_at": "2026-11-22T23:30:00+00:00", "finished_at": "2026-11-23T00:25:00+00:00"})
    tokens = {"input_tokens": 300000, "cached_input_tokens": 125000, "output_tokens": 12000}
    event = {"type": "turn.completed", "usage": tokens}
    path.with_suffix(".jsonl").write_text('not a usage event\n' + json.dumps(event, separators=(",", ":")) + '\n')
    rows = reader.night_runs(logs, root=tmp_path)
    assert rows[0]["model_usage"]["tokens"] == tokens
    assert "model_usage" not in rows[1]
    assert "usage" not in logs[0]
    # If a task already reports its own usage, do not add the enclosing whole turn again.
    logs[1]["usage"] = tokens
    rows = reader.night_runs(logs, root=tmp_path)
    assert rows[0]["model_usage"]["tokens"] == {}
    assert rows[1]["model_usage"]["tokens"] == tokens


def test_measured_zero_tokens_is_distinct_from_missing_usage():
    run = {**_logs(1)[0], "usage": {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}}
    assert reader.night_runs([run])[0]["model_usage"]["tokens"] == run["usage"]
