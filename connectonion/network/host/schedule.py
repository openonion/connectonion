"""
Purpose: An agent's own recurring work — read the schedule, decide what is due, run it, remember that it ran
LLM-Note:
  Dependencies: imports from [asyncio, dataclasses, datetime, json, os, pathlib, re, sys, uuid, yaml, zoneinfo, host.http_router] | imported by [network/host/server.py via create_schedule_lifespan()] | tested by [tests/unit/test_schedule.py]
  Data flow: load_entries(.co/schedule.yaml) → tick() every 60s → _claim_due() marks each due entry `running` in .co/schedule-state.json → each runs as its own task (input_handler() or a command, in a thread) → record_run() the outcome
  State/Effects: reads .co/schedule.yaml (authored, deployed) | reads and writes .co/schedule-state.json (the server's own, never deployed over) | holds an OS lock while writing state | runs agent turns through the same path as POST /input, so every run lands in .co/session_results.jsonl
  Integration: exposes load_entries(), is_due(), load_state(), record_run(), last_run(), create_schedule_lifespan() | the lifespan pair composes with the relay's in host()
  Performance: one tick a minute, a dict comparison per entry | the run itself is a full agent turn, off the event loop in a thread
  Errors: a malformed schedule yields the entries that parse and never raises | unreadable state reads as empty | a failed run is recorded as failed and the tick continues

The clock lives in this process rather than in systemd, because `co` runs on
macOS, Windows and Linux and the OS scheduler does not — three implementations
of which two rot. The agent is already a long-lived process everywhere, so this
is one implementation. The argument in full is #521.
"""

import asyncio
import json
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import yaml

SCHEDULE_FILE = "schedule.yaml"
STATE_FILE = "schedule-state.json"
# Who a scheduled run's stored session belongs to. Not a requester: the run is
# the operator's own entry in schedule.yaml and nothing in it stops to ask. An
# owner all the same, so a caller who learns the session id cannot claim it (#3562).
SCHEDULE_OWNER = "host:schedule"

# The relay already wakes once a minute to heartbeat, so a minute is what the
# process costs anyway. It is also the resolution this is for: "every 15
# minutes", "weekday mornings". Nothing here wants a second hand.
TICK_SECONDS = 60
# How long an `exec:` command may run before its whole process group is killed,
# unless the entry sets its own `timeout`.
EXEC_TIMEOUT_SECONDS = 600

_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}
_DURATION = re.compile(r"^(\d+)([smhd])$")
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}



@dataclass
class Entry:
    """One line of the schedule: what to run, and how often or when.

    `run` is a prompt, executed through the same path as POST /input. `exec` is
    a command, executed directly. Exactly one of them.

    The second exists because the first cannot be trusted for deterministic
    work: a task whose whole job was running one script logged "successfully
    executed the script and updated…" on several consecutive runs while the
    output file's mtime never moved (#709). The log line is the model's own
    account and nothing compared it against the filesystem. An exec entry is
    recorded by its exit code, which nothing has an opinion about.
    """
    name: str
    run: Optional[str] = None
    exec: Optional[str] = None
    interval: Optional[timedelta] = None
    at: Optional[str] = None
    tz: Optional[str] = None
    timeout: Optional[timedelta] = None


def _parse_duration(text) -> Optional[timedelta]:
    m = _DURATION.match(str(text).strip())
    if not m:
        return None
    return timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})


def load_entries(co_dir, report=False):
    """The schedule as authored, minus anything that cannot mean something.

    One bad line must not take the others with it, and must not stop the agent
    booting: this file is hand-written and deployed, so a typo reaches
    production. But dropping it *silently* leaves absence as the only signal,
    and absence is what a correct schedule looks like most of the time — so the
    reasons are collected and the caller can say them out loud (#531).

    Pass ``report=True`` for ``(entries, problems)``.
    """
    path = Path(co_dir) / SCHEDULE_FILE
    problems = []

    def done(entries):
        return (entries, problems) if report else entries

    if not path.is_file():
        return done([])

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        problems.append(f"{SCHEDULE_FILE} does not parse: {exc}")
        return done([])
    if not isinstance(raw, list):
        problems.append(f"{SCHEDULE_FILE} should be a list of entries")
        return done([])

    entries, seen = [], set()
    for i, item in enumerate(raw, 1):
        where = f"entry {i}"
        if not isinstance(item, dict):
            problems.append(f"{where}: not a mapping")
            continue
        run = item.get("run")
        command = item.get("exec")
        has_run = isinstance(run, str) and run.strip()
        has_exec = isinstance(command, str) and command.strip()
        if has_run and has_exec:
            # Two answers to "what does this entry do" is a question, not a
            # default, and picking one silently is how the wrong half runs.
            problems.append(f"{where}: has both run and exec — pick one")
            continue
        if not has_run and not has_exec:
            problems.append(f"{where}: no run or exec")
            continue

        interval = at = None
        if item.get("every") is not None:
            interval = _parse_duration(item["every"])
            if interval is None:
                problems.append(f"{where}: {item['every']!r} is not a duration like 15m or 2h")
                continue
            if interval <= timedelta(0):
                # `every: 0m` is always due, so it ran a full agent turn on every
                # tick, forever, and looked like a working schedule while doing it.
                problems.append(f"{where}: every {item['every']!r} must be greater than zero")
                continue
        elif item.get("at"):
            at = str(item["at"]).strip()
        else:
            problems.append(f"{where}: needs every or at")
            continue

        timeout = None
        if item.get("timeout") is not None:
            if not has_exec:
                # A prompt is a turn in this process, which nothing can kill
                # half way. Accepting the limit would promise one.
                problems.append(f"{where}: timeout only applies to exec")
                continue
            timeout = _parse_duration(item["timeout"])
            if not timeout:
                problems.append(f"{where}: timeout {item['timeout']!r} is not a duration like 30m or 2h")
                continue

        # `or run` alone names an unnamed exec entry "None", since run is
        # None for those.
        name = str(item.get("name") or run or command).strip()
        entry = Entry(name=name,
                      run=run.strip() if has_run else None,
                      exec=command.strip() if has_exec else None,
                      interval=interval, at=at,
                      tz=str(item["tz"]).strip() if item.get("tz") else None,
                      timeout=timeout)

        if at is not None and _parse_at(entry) is None:
            problems.append(f"{where}: {at!r} is not a time like '09:00' or 'Mon 09:00'")
            continue
        if entry.tz and _zone_or_none(entry.tz) is None:
            # Kept, because refusing to run is worse than running in UTC — but
            # eight hours off is not a thing to discover from a missed report.
            problems.append(f"{where}: unknown timezone {entry.tz!r}, using UTC")
        if name in seen:
            # State is keyed by name: two entries sharing one overwrite each
            # other's last_run and each ends up running half as often as written.
            problems.append(f"{where}: duplicate name {name!r}")
            continue
        seen.add(name)
        entries.append(entry)

    return done(entries)


def _zone_or_none(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return None


def _zone(entry: Entry):
    if not entry.tz:
        return timezone.utc
    # An unknown zone name is a typo in a deployed file. UTC is wrong by hours;
    # refusing to run is wrong by everything. load_entries reports it.
    return _zone_or_none(entry.tz) or timezone.utc


def _parse_at(entry):
    """(weekday|None, hour, minute), or None when the string is not a time.

    Returns None rather than raising: the caller decides whether that means
    "drop this entry" (load) or "never fire" (evaluate).
    """
    parts = str(entry.at or "").split()
    if not parts or len(parts) > 2:
        return None
    day = None
    if len(parts) == 2:
        day = _WEEKDAYS.get(parts[0][:3].lower())
        if day is None:
            return None
    try:
        hour, minute = (int(x) for x in parts[-1].split(":"))
    except ValueError:
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return day, hour, minute


def _last_occurrence(entry, now):
    """The most recent moment this entry was supposed to fire, at or before now.

    Comparing against *that* rather than against "is it that weekday right now"
    is what makes a missed run catch up. An agent down through Monday used to
    skip its weekly summary for a whole week, silently, while interval entries
    caught up — the two forms of one feature disagreeing about the property
    #521 exists to preserve.
    """
    parsed = _parse_at(entry)
    if parsed is None:
        return None
    day, hour, minute = parsed

    local = now.astimezone(_zone(entry))
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day is None:
        # Daily: today's time if it has passed, else yesterday's.
        if candidate > local:
            candidate -= timedelta(days=1)
        return candidate

    # Weekly: walk back to the most recent matching weekday at that time.
    behind = (local.weekday() - day) % 7
    candidate -= timedelta(days=behind)
    if candidate > local:
        candidate -= timedelta(days=7)
    return candidate


def _clock_due(entry, last_run, now):
    """Due when the most recent scheduled moment has not been served yet.

    Fires once for any number of missed occurrences: a month of downtime is one
    catch-up summary, not four.
    """
    occurrence = _last_occurrence(entry, now)
    if occurrence is None:
        return False

    if last_run is None:
        # A new entry has nothing to catch up: last Monday happened before it
        # existed. It fires when its own next occurrence arrives, which means
        # today, if today is the day and the time has passed.
        local = now.astimezone(_zone(entry))
        return occurrence.date() == local.date()

    return last_run.astimezone(_zone(entry)) < occurrence


def is_due(entry: Entry, last_run: Optional[datetime], now: datetime) -> bool:
    """Whether this entry should run now.

    A run missed while the process was down fires on the next tick — this is
    what `Persistent=true` gives a systemd timer, and it is the one thing
    in-process scheduling would otherwise lose. It fires *once*, not once per
    interval that elapsed: three days of downtime is one catch-up run, not
    seventy-two.
    """
    if entry.interval is not None:
        return last_run is None or (now - last_run) >= entry.interval
    if entry.at:
        return _clock_due(entry, last_run, now)
    return False


TICK_LOCK_FILE = "schedule.tick.lock"


def _tick_lock(co_dir: Path):
    """Take the tick for this minute, or return None because someone else has it.

    `create_app`'s docstring tells people to run `uvicorn myagent:app
    --workers 4`, so the lifespan — and this scheduler — runs once per forked
    process. The overlap guard above it is a module-level set, which is per
    process, and `last_run` is not written until the turn returns. So every
    worker saw the same due entry and started its own copy: four workers, four
    runs of a pipeline that was written expecting one.

    Elected per tick rather than for the life of the process. A worker that
    dies holding this costs one tick — the OS drops the flock — where a leader
    chosen at startup would leave the schedule stopped until someone noticed.

    Refusal is the answer here, not a retry: _lock() below waits and then
    proceeds anyway, which is right for a short write to the state file and
    exactly wrong for this, where proceeding is the duplicate run.
    """
    handle = open(co_dir / TICK_LOCK_FILE, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt
            # seek(0) so lock and unlock name the same byte. "a+" leaves the
            # position at the end, and this only works by accident while the
            # file stays empty. _lock() below already does this.
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None


def _release_tick_lock(handle) -> None:
    if handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def _lock(path: Path, attempts: int = 50, pause: float = 0.02):
    """Exclusive, released by the OS on death, and worth waiting a moment for.

    Retries rather than giving up at the first refusal. The lock used to be
    single-shot LOCK_NB, and every caller treated a refusal as permission to
    proceed — so under contention nobody held it and every writer did a
    read-modify-write on the same file. Measured: twelve threads, 240 writes,
    one whole entry silently missing from the result.

    Still bounded. A second of retries is generous for a write of a few hundred
    bytes, and blocking forever on a lock held by a process that died in a way
    the OS did not notice is worse than proceeding.

    Same shape as cli/browser_agent/transport.py — POSIX flock, Windows
    msvcrt. A scheduler that imports fcntl at module level is a scheduler that
    does not import on Windows.
    """
    import time as _time
    for attempt in range(attempts):
        handle = open(path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            handle.close()
            if attempt < attempts - 1:
                _time.sleep(pause)
    return None


def load_state(co_dir: Path) -> dict:
    """What has run, and how it went. Unreadable reads as empty.

    Losing this costs one duplicated run. Refusing to boot over it costs the
    agent, so a truncated write or a hand edit is not allowed to be fatal.
    """
    path = Path(co_dir) / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_state(co_dir: Path, change) -> None:
    """Read, `change(state)` in place, and write the whole state file under its lock.

    Every writer goes through here — a run's outcome, and `co schedule pause`
    or `run` from another process — so none of them can drop another's entry.
    """
    co_dir = Path(co_dir)
    co_dir.mkdir(parents=True, exist_ok=True)
    path = co_dir / STATE_FILE

    handle = _lock(co_dir / f"{STATE_FILE}.lock")
    if handle is None:
        # Proceeding unlocked is the deliberate choice — blocking forever on a
        # lock held by a process the OS never noticed dying is worse. But this
        # write is a read-modify-write of the whole file, so it can drop another
        # writer's entry, and a lost last_run makes the scheduler run something
        # a second time. Say it, so that duplicate run is findable in the log
        # instead of being inferred weeks later.
        print("[schedule] writing without the state lock — another "
              "process is holding it; an entry may be lost")
    try:
        state = load_state(co_dir)
        change(state)
        # A name of its own. One shared `.tmp` meant concurrent writers wrote
        # over each other's file and then raced to rename it: the first
        # os.replace consumed it and the second raised FileNotFoundError, out
        # of the scheduler's own tick.
        tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)  # readers see the old file or the new one
        finally:
            # A crash between write and replace would otherwise leave one temp
            # file per incident, in the directory the agent reads on every boot.
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    finally:
        if handle:
            handle.close()


def record_run(co_dir: Path, name: str, *, when: datetime, status: str,
               session_id: Optional[str], reason: Optional[str] = None) -> None:
    """Remember one run, pointing at the session it produced.

    Only a pointer: .co/session_results.jsonl already holds the prompt, the
    transcript, the result and the duration. Copying any of that here would be
    a second source of truth that drifts.

    `status="running"` is written when a run is claimed, before it starts. It is
    what stops a second copy, in this process or another worker, and what the
    Home page shows as "running" instead of a stale last completion (#537, #539).

    `paused` is the user's setting, not the run's outcome, so it survives every
    write. So does a pending `run_requested`, except on the claim
    (`status="running"`), which is the run it asked for. A request that lands
    while the entry is already running belongs to the next run, and erasing it
    on completion meant `co schedule run` promised a run that never came (#1756).

    `reason` is the exception from a run that raised, and is the exception to
    that rule — a run that dies before producing a session leaves no session to
    point at, so this file is the only place its cause can live. Without it Home
    says `failed` and finding out that the account was out of credits costs an
    ssh session (#541).
    """
    def change(state):
        previous = state.get(name) or {}
        paused = previous.get("paused")
        requested = previous.get("run_requested") and status != "running"
        # Rebuilt rather than updated, so a later success drops the reason a
        # previous failure left behind. A stale cause on a healthy entry is a
        # worse lie than no cause at all.
        state[name] = {
            "last_run": when.astimezone(timezone.utc).isoformat(),
            "status": status,
            "session_id": session_id,
        }
        if paused:
            state[name]["paused"] = True
        if requested:
            state[name]["run_requested"] = True
        if reason:
            state[name]["reason"] = reason

    update_state(co_dir, change)


def set_flag(co_dir: Path, name: str, flag: str, on: bool) -> None:
    """Set or clear `paused` or `run_requested` for one entry, keeping its history."""
    def change(state):
        entry = dict(state.get(name) or {})
        if on:
            entry[flag] = True
        else:
            entry.pop(flag, None)
        if entry:
            state[name] = entry
        else:
            state.pop(name, None)

    update_state(co_dir, change)


def cadence(entry: Entry) -> str:
    """How the entry was written: `every 15m`, or its `at` time."""
    if entry.interval is None:
        return str(entry.at or "")
    return f"every {_duration(entry.interval)}"


def _duration(length: timedelta) -> str:
    total = int(length.total_seconds())
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if total % size == 0 and total >= size:
            return f"{total // size}{unit}"
    return f"{total}s"


def next_run(entry: Entry, state: dict, now: datetime) -> Optional[datetime]:
    """When this entry will next fire, or None while it is paused.

    A time at or before `now` means "on the next tick". Computed from the same
    is_due the scheduler uses, so the answer cannot disagree with the clock.
    """
    st = state.get(entry.name) or {}
    if st.get("run_requested"):
        return now
    if st.get("paused"):
        return None
    if is_due(entry, served_until(entry, state, now), now):
        return now
    if entry.interval is not None:
        return last_run(state, entry.name) + entry.interval
    upcoming = [_last_occurrence(entry, now + timedelta(days=days)) for days in range(1, 9)]
    return min(moment for moment in upcoming if moment and moment > now)


def served_until(entry: Entry, state: dict, now: datetime) -> Optional[datetime]:
    """The moment before which this entry owes nothing: its last run, or when it was first seen.

    An `at` entry added at 12:31 for 08:59 used to run on the next tick, so
    moving a crontab into schedule.yaml at midday started every job whose time
    had passed, all at once (#4193). An entry not seen before counts from one
    tick ago, so one added seconds before its time still runs.

    An `every` entry that never ran has no such moment. It starts right away.
    """
    ran = last_run(state, entry.name)
    if ran or entry.interval is not None:
        return ran
    return _moment(state, entry.name, "first_seen") or now - timedelta(seconds=TICK_SECONDS)


def last_run(state: dict, name: str) -> Optional[datetime]:
    return _moment(state, name, "last_run")


def _moment(state: dict, name: str, field: str) -> Optional[datetime]:
    raw = (state.get(name) or {}).get(field)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def create_schedule_lifespan(co_dir: Path, create_agent, storage, result_ttl: int,
                             console=None, extra_tick=None):
    """Start and stop the tick alongside the ASGI app.

    Returns (on_startup, on_shutdown), the same pair shape the relay uses, so
    host() can compose them.
    """
    task: dict = {}
    ticks: set = set()

    def _say(message: str) -> None:
        if console:
            console.print(f"[dim][schedule][/dim] {message}")

    def _run_command(entry: Entry) -> tuple:
        """Run the entry's command and report its exit code.

        Nothing is asked whether it succeeded — that is the whole point of the
        exec form. A task whose job was running one script reported success on
        several consecutive runs while the file it writes never changed (#709),
        because the only account of what happened was the model's own.

        stderr is kept on failure: a non-zero exit with nothing to read is a
        mystery at 3am, and the schedule state is where someone will look.
        """
        import signal
        import subprocess

        # Its own process group, so a timeout can stop everything it started.
        # subprocess.run(timeout=) kills only the `sh` that shell=True spawns;
        # the script under it kept running while the state said `failed`, and
        # the next tick started a second copy beside it (#1756).
        limit = entry.timeout or timedelta(seconds=EXEC_TIMEOUT_SECONDS)
        proc = subprocess.Popen(entry.exec, shell=True, cwd=co_dir.parent,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace", start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=limit.total_seconds())
        except subprocess.TimeoutExpired:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:  # Windows has no process groups to kill; the shell is what it can reach
                proc.kill()
            proc.wait()
            return "failed", f"timed out after {_duration(limit)}; the command was killed"
        if proc.returncode == 0:
            return "done", None
        detail = (stderr or stdout or "").strip()
        return "failed", f"exit {proc.returncode}: {detail[-400:]}" if detail else \
            f"exit {proc.returncode}"

    def _run_entry(entry: Entry, session_id: str) -> tuple:
        """One turn, through the same path as POST /input.

        Reusing input_handler is what puts a scheduled run in
        .co/session_results.jsonl beside the interactive ones — same record,
        same fields, visible to anything that reads them. A separate execution
        path here would mean background work is the one kind nobody can inspect.
        """
        from .http_router import input_handler

        out = input_handler(create_agent, storage, entry.run, result_ttl,
                            session={"session_id": session_id}, owner=SCHEDULE_OWNER)
        return out.get("status", "done"), None

    async def tick_once(now: Optional[datetime] = None) -> None:
        """Claim what is due under the cluster lock, then run each on its own.

        The lock is held for the claim, not the run. It used to be held for
        the run, with entries awaited one after another, so a ten-minute entry
        delayed every other entry by ten minutes, and a turn that hung stopped
        the whole schedule and the compaction below it until a restart (#1681).
        """
        now = now or datetime.now(timezone.utc)
        entries = load_entries(co_dir)
        if not entries and extra_tick is None:
            return

        holder = _tick_lock(co_dir)
        if holder is None:
            # Another worker is running this tick. Not worth a line of output:
            # under --workers 4 it is the normal case three times over, every
            # minute, and it would bury what the running worker says.
            return
        runs = []
        try:
            claimed = _claim_due(entries, now)
            # Started before anything else can raise. Each is already marked
            # `running`, and a mark whose run never starts is skipped as busy on
            # every later tick until a restart — which is what one failing
            # Control Center turn or compaction used to do (#1756).
            runs = [asyncio.create_task(_run(entry, now, session_id))
                    for entry, session_id in claimed]
            if extra_tick is not None:
                await extra_tick(now)
            _compact_sessions()
        finally:
            _release_tick_lock(holder)
            # Awaited even when the housekeeping raised; _run records its own
            # failures, so this never replaces that exception with another.
            await asyncio.gather(*runs)

    def _remember_new(entries, state: dict, now: datetime) -> dict:
        """Write down when each `at` entry was first seen, once. Returns the state to decide from."""
        new = {entry.name: served_until(entry, state, now).isoformat() for entry in entries
               if entry.at and not last_run(state, entry.name) and not _moment(state, entry.name, "first_seen")}
        if not new:
            return state

        def change(saved):
            for name, seen in new.items():
                saved[name] = {**(saved.get(name) or {}), "first_seen": seen}

        update_state(co_dir, change)
        return load_state(co_dir)

    def _claim_due(entries, now: datetime) -> list:
        """Mark each due entry `running` in the state file before it starts.

        The mark, not a set in this process, is what keeps one copy per entry:
        it is visible to every worker, and it is what the Home page reads. An
        entry that outlives its interval is skipped out loud, because the
        schedule claims fifteen minutes and the truth is twenty-five (#537).
        """
        state = _remember_new(entries, load_state(co_dir), now)
        claimed = []
        for entry in entries:
            st = state.get(entry.name) or {}
            wanted = st.get("run_requested") or (
                not st.get("paused") and is_due(entry, served_until(entry, state, now), now))
            if not wanted:
                continue
            if st.get("status") == "running":
                _say(f"[yellow]{entry.name} still running, skipping this tick[/yellow]")
                continue
            _say(f"running {entry.name}")
            session_id = None if entry.exec else str(uuid.uuid4())
            record_run(co_dir, entry.name, when=now, status="running", session_id=session_id)
            claimed.append((entry, session_id))
        return claimed

    async def _run(entry: Entry, now: datetime, session_id: Optional[str]) -> None:
        # A turn takes as long as it takes — four minutes is normal for real
        # work. In a thread, so the heartbeat keeps going and the agent stays
        # reachable while it runs.
        try:
            if entry.exec:
                status, reason = await asyncio.to_thread(_run_command, entry)
            else:
                status, reason = await asyncio.to_thread(_run_entry, entry, session_id)
        except Exception as exc:
            # One entry failing is not the scheduler failing.
            _say(f"[red]{entry.name} failed: {exc}[/red]")
            status, reason = "failed", str(exc)
        record_run(co_dir, entry.name, when=now, status=status,
                   session_id=session_id, reason=reason)

    def _compact_sessions() -> None:
        """Housekeeping on the tick, because startup may never come again.

        compact() was called from host() and create_app() and nowhere else, so
        an agent left running never compacted -- which is the ordinary case for
        what this release is for. Its own docstring measures the cost: 17 MB
        for 222 sessions, about 7 MB a day and 2.5 GB a year on a
        fifteen-minute schedule, with a Control Center that reparses the lot each
        time it is opened (#625).

        Here rather than on a timer of its own: this tick already runs every
        minute and is already elected to one process per cluster (#687), so
        adding a second scheduler to do housekeeping would be adding back the
        thing that fixed.

        Compaction skips rather than waits if a turn is mid-write, so a busy
        agent simply compacts on a later tick.
        """
        if storage is None:
            return
        storage.compact()

    def _tick_done(tick) -> None:
        ticks.discard(tick)
        if not tick.cancelled() and tick.exception() is not None:
            _say(f"[red]tick failed: {tick.exception()}[/red]")

    async def loop() -> None:
        # Each tick is its own task, so a long run never holds the clock.
        while True:
            tick = asyncio.create_task(tick_once())
            ticks.add(tick)
            tick.add_done_callback(_tick_done)
            await asyncio.sleep(TICK_SECONDS)

    async def on_startup() -> None:
        entries, problems = load_entries(co_dir, report=True)
        # Said once, at startup, where the operator is already looking. A
        # dropped entry is otherwise indistinguishable from one that is simply
        # not due yet — and that is what a working schedule looks like too.
        for problem in problems:
            _say(f"[yellow]{problem}[/yellow]")
        # A `running` mark this process did not write belongs to a process that
        # is gone. Left alone the entry would be skipped as busy forever.
        state = load_state(co_dir)
        for name, st in state.items():
            if isinstance(st, dict) and st.get("status") == "running":
                record_run(co_dir, name, when=last_run(state, name) or datetime.now(timezone.utc),
                           status="failed", session_id=st.get("session_id"),
                           reason="the agent stopped during this run")
        if entries:
            _say(f"{len(entries)} scheduled")
        # Started even with nothing scheduled: entries are re-read every tick,
        # and an agent asked to "do this every morning" writes schedule.yaml
        # while it runs. Skipping the clock here meant that entry never ran
        # until a restart, and nothing said so (#1682).
        task["handle"] = asyncio.create_task(loop())

    async def on_shutdown() -> None:
        handle = task.get("handle")
        if not handle:
            return
        for tick in list(ticks):
            tick.cancel()
        handle.cancel()
        try:
            await handle
        except asyncio.CancelledError:
            pass

    on_startup.tick_once = tick_once      # the seam tests drive
    return on_startup, on_shutdown
