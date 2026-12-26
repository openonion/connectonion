"""A new `at` entry waits for its next time (#4193), and an exec entry can set its own time limit (#4194).

Moving a crontab into schedule.yaml at midday started every job whose time had
already passed, all on the same tick. For a job that posts or submits something
that is a second copy in public.
"""

import json
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from connectonion.network.host import schedule as sched

MIDDAY = datetime(2026, 12, 23, 12, 31, tzinfo=timezone.utc)
TODAY_0859 = MIDDAY.replace(hour=8, minute=59)


@pytest.fixture
def host(tmp_path):
    """A project whose entry `late` appends to ran.txt; host.tick(now) is one tick of its scheduler."""
    class Host:
        co = tmp_path / ".co"
        ran_file = tmp_path / "ran.txt"

        def write(self, *lines):
            self.co.mkdir(exist_ok=True)
            entry = ["- name: late", "  tz: UTC", *lines, "  exec: echo x >> ran.txt"]
            (self.co / "schedule.yaml").write_text("\n".join(entry), encoding="utf-8")

        async def tick(self, now):
            start, _ = sched.create_schedule_lifespan(self.co, None, None, 60)
            await start.tick_once(now)

        @property
        def runs(self):
            return self.ran_file.read_text().count("x") if self.ran_file.exists() else 0

        @property
        def state(self):
            return json.loads((self.co / "schedule-state.json").read_text(encoding="utf-8"))["late"]

        def next(self, now):
            [entry] = sched.load_entries(self.co)
            return sched.next_run(entry, sched.load_state(self.co), now)

    return Host()


@pytest.mark.asyncio
async def test_a_time_that_already_passed_today_waits_for_tomorrow(host):
    host.write('  at: "08:59"')
    assert host.next(MIDDAY) == TODAY_0859 + timedelta(days=1), "co schedule list must agree before the first tick"
    for minutes in range(3):
        await host.tick(MIDDAY + timedelta(minutes=minutes))
    assert host.runs == 0
    assert host.next(MIDDAY) == TODAY_0859 + timedelta(days=1)

    await host.tick(TODAY_0859 + timedelta(days=1, seconds=20))
    assert host.runs == 1


@pytest.mark.asyncio
async def test_a_time_still_ahead_runs_today(host):
    host.write('  at: "12:40"')
    await host.tick(MIDDAY)
    assert host.runs == 0
    await host.tick(MIDDAY + timedelta(minutes=9, seconds=5))
    assert host.runs == 1


@pytest.mark.asyncio
async def test_an_entry_added_seconds_before_its_time_still_runs(host):
    """The file is read once a minute, so the first sight of it can come just after its time."""
    host.write('  at: "12:30"')
    await host.tick(MIDDAY - timedelta(seconds=30))
    assert host.runs == 1


@pytest.mark.asyncio
async def test_a_first_run_missed_while_the_agent_was_down_still_catches_up(host):
    host.write('  at: "08:59"')
    await host.tick(MIDDAY)
    await host.tick(MIDDAY + timedelta(days=3))
    await host.tick(MIDDAY + timedelta(days=3, minutes=1))
    assert host.runs == 1


@pytest.mark.asyncio
async def test_an_interval_entry_still_starts_right_away(host):
    host.write("  every: 1h")
    await host.tick(MIDDAY)
    assert host.runs == 1


@pytest.mark.asyncio
async def test_run_now_works_on_an_entry_waiting_for_its_first_time(host):
    host.write('  at: "08:59"')
    await host.tick(MIDDAY)
    sched.set_flag(host.co, "late", "run_requested", True)
    await host.tick(MIDDAY + timedelta(minutes=1))
    assert host.runs == 1 and host.state["status"] == "done"


def entries_and_problems(tmp_path, text):
    (tmp_path / "schedule.yaml").write_text(text, encoding="utf-8")
    return sched.load_entries(tmp_path, report=True)


def test_timeout_is_read_as_a_duration(tmp_path):
    entries, problems = entries_and_problems(tmp_path, "- every: 1d\n  exec: ./round.sh\n  timeout: 2h\n")
    assert entries[0].timeout == timedelta(hours=2) and not problems


@pytest.mark.parametrize("line,said", [
    ("exec: ./a.sh\n  timeout: soon", "'soon' is not a duration like 30m or 2h"),
    ("exec: ./a.sh\n  timeout: 0m", "'0m' is not a duration"),
    ("exec: ./a.sh\n  timeout: 90", "90 is not a duration"),
    ("run: write the report\n  timeout: 2h", "timeout only applies to exec"),
])
def test_a_timeout_that_cannot_hold_is_named_by_check(tmp_path, line, said):
    entries, problems = entries_and_problems(tmp_path, f"- every: 1d\n  {line}\n")
    assert not entries and said in problems[0]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell")
@pytest.mark.asyncio
async def test_an_entry_can_run_longer_than_the_default_and_is_stopped_at_its_own_limit(host, monkeypatch):
    monkeypatch.setattr(sched, "EXEC_TIMEOUT_SECONDS", 0.2)
    host.write("  every: 1d", "  timeout: 1s")
    schedule_file = host.co / "schedule.yaml"
    slow = schedule_file.read_text().replace("echo x", "sleep 0.6; echo x")
    schedule_file.write_text(slow, encoding="utf-8")
    await host.tick(MIDDAY)
    assert host.runs == 1 and host.state["status"] == "done"

    schedule_file.write_text(slow.replace("sleep 0.6", "sleep 5"), encoding="utf-8")
    began = time.monotonic()
    await host.tick(MIDDAY + timedelta(days=1))
    assert time.monotonic() - began < 4
    assert host.runs == 1 and host.state["reason"] == "timed out after 1s; the command was killed"
