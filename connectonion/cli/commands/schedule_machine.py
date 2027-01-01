"""
Purpose: `co schedule machine` — everything set to run by itself on this computer, in one read-only list (#3580)
LLM-Note:
  Dependencies: imports from [json, os, plistlib, re, shlex, subprocess, sys, tomllib, network/host/schedule.py, rem/schedule.py, rem/auto_upgrade.py, rem/live_host.py (labels), command_tips.py] | imported by [cli/main.py] | tested by [tests/unit/test_schedule_machine.py]
  Data flow: launchd plists + `launchctl list` (macOS), `systemctl show` (Linux), `crontab -l`, ~/.codex/automations, and .co/schedule.yaml in each folder one of co's own services works in → rows → --grep → printed in two groups: started by co, and not managed by co
  State/Effects: reads only | the stop command of each row is printed, never run
  Integration: a row's `what` is the script or module, never the whole command line, because people put tokens there; --grep still searches the whole line and says only which rows matched
  Errors: a file that cannot be read becomes a line under "could not read", so a missing row is never silent
"""

import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from ...network.host import schedule
from ...rem.auto_upgrade import UPGRADE_LABEL
from ...rem.live_host import REM_HOST_LABEL
from ...rem.schedule import LABEL as REM_LABEL
from ...rem.schedule import OLD_LABEL
from .command_tips import print_tip

console = Console(soft_wrap=True)

# ai.openonion.* alone proves nothing: people name their own jobs that way too.
CO_LABELS = re.compile(r"(ai\.connectonion\.host\.|connectonion-host-|"
                       + "|".join(re.escape(label) + r"(?=[.-]|$)"
                                  for label in (REM_LABEL, OLD_LABEL, UPGRADE_LABEL, REM_HOST_LABEL)) + ")")
RUNNERS = re.compile(r"(python[\d.]*|ba?sh|zsh|node|env|caffeinate|osascript)$")
DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
NOT_LOOKED_AT = ("Not looked at: jobs of the system or other users, Windows Task Scheduler, cloud scheduled tasks, "
                 "other coding agents' own schedulers, and other computers.")


def handle_machine(grep: str = "", as_json: bool = False) -> None:
    unread: list = []
    rows = []
    for read in (_services, _crontab):
        try:
            rows.extend(read(unread))
        except FileNotFoundError as error:
            unread.append(f"{error.filename or error} (command not found)")
        except subprocess.TimeoutExpired as error:
            unread.append(f"{error.cmd[0]} (timed out)")
    rows.extend(_codex(unread))
    folders = sorted({row["where"] for row in rows if row["co"] and row["where"]})
    rows += [entry for folder in folders for entry in _entries(Path(folder), unread)]
    shown = [row for row in rows if grep.casefold() in row.pop("search").casefold()]
    shown.sort(key=lambda row: (not row["co"], row["state"] == "off", row["name"].casefold()))
    if as_json:
        print(json.dumps({"jobs": shown, "could_not_read": unread, "looked_at": len(rows)}, indent=2, ensure_ascii=False))
        return
    for co, title in ((True, "Started by co"), (False, "Not managed by co")):
        group = [row for row in shown if row["co"] == co]
        if group:
            console.print(f"[bold]{title}[/bold] ({len(group)})")
        for row in group:
            _print_row(row)
    if not shown:
        console.print(f"Nothing here matches {escape(repr(grep))}. Looked at {len(rows)} jobs." if grep
                      else "No jobs found in the schedules we could read." if unread else "Nothing is set to run by itself.")
    for line in unread:
        console.print(f"[yellow]could not read:[/yellow] {escape(line)}")
    console.print(f"[dim]{NOT_LOOKED_AT}[/dim]")
    print_tip("Next: co schedule machine --grep <word>" if not grep else "Next: co schedule machine")


def _print_row(row: dict) -> None:
    console.print(f"  [bold]{escape(row['name'])}[/bold]  {escape(row['when'])}  · {row['state']}")
    if row["state"] == "off":
        return
    # A log's own time is not the job's: some jobs write elsewhere, so say which one this is.
    said = "log last written" if row["kind"] == "launchd" else "last ran"
    last = f"{said} {row['last'][:16].replace('T', ' ')}" if row["last"] else "no record of its last run"
    console.print(f"    {last}  [dim]{escape(row['what'])}[/dim]", highlight=False)
    console.print(f"    stop: {escape(row['stop'])}", highlight=False)


def _row(name, *, co=False, kind, when, state, last=None, what="", where="", stop="", search="") -> dict:
    return {"name": name, "co": co, "kind": kind, "when": when, "state": state, "last": last, "what": what,
            "where": where, "stop": stop, "search": f"{name} {what} {where} {search}"}


def _output(*command: str) -> str:
    """What a command printed, or nothing: `crontab -l` exits 1 when there is no crontab."""
    return subprocess.run(command, capture_output=True, text=True, timeout=30).stdout


def _written(*paths) -> str | None:
    """When any of a job's log files was last written, in local time."""
    times = [Path(p).stat().st_mtime for p in paths if p and p != "/dev/null" and Path(p).is_file()]
    return datetime.fromtimestamp(max(times)).isoformat(timespec="seconds") if times else None


def _what(words: list) -> str:
    """The script or module a command line runs, without its other words."""
    if "-m" in words[:-1]:
        return words[words.index("-m") + 1]
    scripts = [w for w in words if w.startswith("/") and Path(w).is_file() and not RUNNERS.search(w)]
    return scripts[0] if scripts else words[0] if words else ""


# -- launchd and systemd -------------------------------------------------------

def _services(unread: list) -> list:
    return _launchd(unread) if sys.platform == "darwin" else _systemd() if sys.platform == "linux" else []


def _launchd(unread: list) -> list:
    domain = f"gui/{os.getuid()}"
    loaded = {parts[2]: parts for line in _output("launchctl", "list").splitlines()
              if len(parts := line.split("\t")) == 3}
    disabled = set(re.findall(r'"([^"]+)" => (?:disabled|true)', _output("launchctl", "print-disabled", domain)))
    rows = []
    for path in sorted((Path.home() / "Library/LaunchAgents").glob("*.plist")):
        try:
            job = plistlib.loads(path.read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException) as error:
            unread.append(f"{path} ({type(error).__name__})")
            continue
        label = job.get("Label")
        if not label:                    # an empty file an uninstaller left; launchd ignores it too
            continue
        words = [str(w) for w in job.get("ProgramArguments") or [job.get("Program", "")]]
        target = shlex.quote(f"{domain}/{label}")
        rows.append(_row(label, co=bool(CO_LABELS.match(label)), kind="launchd", when=_launchd_when(job),
                         state=_launchd_state(job, loaded.get(label), label in disabled),
                         last=_written(job.get("StandardOutPath"), job.get("StandardErrorPath")), what=_what(words),
                         where=job.get("WorkingDirectory", ""), search=" ".join(words),
                         # disable first: without it the job is back at the next login.
                         stop=f"launchctl disable {target} && launchctl bootout {target}"))
    return rows


def _launchd_state(job: dict, loaded: list | None, disabled: bool) -> str:
    if loaded is None:
        return "off" if disabled or job.get("Disabled") else "not loaded until the next login"
    pid, status, _ = loaded
    if pid != "-":
        return "running"
    failed = "" if status == "0" else f", last exit {status}"
    return ("not running" if job.get("KeepAlive") else "waiting") + failed


def _launchd_when(job: dict) -> str:
    if job.get("KeepAlive"):
        return "always on"
    if job.get("StartInterval"):
        return f"every {_span(job['StartInterval'])}"
    times = job.get("StartCalendarInterval")
    if times:
        said = [_calendar(t) for t in (times if isinstance(times, list) else [times])]
        return ", ".join(said) if len(said) <= 4 else f"{len(said)} set times, {said[0]} to {said[-1]}"
    return "at login" if job.get("RunAtLoad") else "when something starts it"


def _span(seconds: int) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds % size == 0:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def _calendar(at: dict) -> str:
    """One launchd calendar time. A part left out means every one of them."""
    minute = f"{at['Minute']:02d}" if "Minute" in at else "every minute"
    clock = f"{at['Hour']:02d}:{minute}" if "Hour" in at else f"every hour at :{minute}"
    day = f"{at.get('Day', 'every day')}" if "Day" in at or "Month" in at else ""
    month = f"{datetime(2000, at['Month'], 1):%b} every year" if "Month" in at else "each month" if day else ""
    return " ".join(part for part in (DAYS[at["Weekday"]] if "Weekday" in at else "", day, month, clock) if part)


def _systemd() -> list:
    """The user's own units, and the agents `co deploy --to` put in /etc/systemd/system."""
    fields = "Id,ActiveState,UnitFileState,FragmentPath,WorkingDirectory,ExecStart,TimersCalendar,LastTriggerUSec," \
             "ActiveEnterTimestamp,Result"
    rows, timed = [], set()
    for scope, home in ((["--user"], str(Path.home())), ([], "/etc/systemd/system")):
        said = _output("systemctl", *scope, "show", "*.timer", "*.service", "--all", f"--property={fields}")
        units = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line) for block in said.split("\n\n")]
        for unit in sorted(units, key=lambda u: not u.get("Id", "").endswith(".timer")):
            name, folder = unit.get("Id", ""), unit.get("WorkingDirectory", "").lstrip("!-")
            stem = name.rsplit(".", 1)[0]
            if not unit.get("FragmentPath", "").startswith(home) or stem in timed:
                continue                 # the distribution's own unit, or a service its timer already stands for
            timer = name.endswith(".timer")
            if timer:
                timed.add(stem)
            on = unit.get("ActiveState") == "active"
            calendar = re.findall(r"OnCalendar=([^;}]+?) *;", unit.get("TimersCalendar", ""))
            words = re.search(r"argv\[\]=(.*?) ;", unit.get("ExecStart", ""))
            words = words[1].split() if words else []
            rows.append(_row(name, co=bool(CO_LABELS.match(name)) or (not scope and (Path(folder) / ".co").is_dir()),
                             kind="systemd", when=", ".join(calendar) or ("on a timer" if timer else "always on"),
                             state=("waiting" if timer else "running") if on else
                             "off" if unit.get("UnitFileState") == "disabled" else f"not running, {unit.get('Result', '')}",
                             last=(unit.get("LastTriggerUSec") if timer else unit.get("ActiveEnterTimestamp")) or None,
                             what=_what(words), where=folder, search=" ".join(words),
                             stop=" ".join([*([] if scope else ["sudo"]), "systemctl", *scope, "disable", "--now",
                                            shlex.quote(name)])))
    return rows


# -- crontab, Codex, and co's own schedule.yaml ------------------------------------

def _crontab(_unread: list) -> list:
    if sys.platform == "win32":
        return []
    rows = []
    for line in _output("crontab", "-l").splitlines():
        match = re.match(r"\s*(@\w+|[^\s#=]+(?:\s+\S+){4})\s+(.+)", line)
        if match and not re.match(r"\s*(#|\w+\s*=)", line):
            what = _what([w for w in match[2].split() if "=" not in w])
            rows.append(_row(Path(what).name, kind="crontab", when=f"cron {match[1]}", state="waiting", what=what,
                             search=match[2], stop="crontab -e   (then delete its line)"))
    return rows


def _codex(unread: list) -> list:
    rows = []
    for path in sorted((Path.home() / ".codex/automations").glob("*/automation.toml")):
        try:
            job = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            unread.append(f"{path} ({type(error).__name__})")
            continue
        rows.append(_row(job.get("name") or path.parent.name, kind="codex", when=" ".join(job.get("rrule", "").split("RRULE:")[-1].split()),
                         state="waiting" if job.get("status") == "ACTIVE" else "off", what="Codex automation",
                         search=job.get("prompt", ""), stop="pause it under Automations in the Codex app"))
    return rows


def _entries(folder: Path, unread: list) -> list:
    """The .co/schedule.yaml of an agent co keeps running there."""
    if not (folder / ".co" / schedule.SCHEDULE_FILE).is_file():
        return []
    entries, problems = schedule.load_entries(folder / ".co", report=True)
    unread += [f"{folder}/.co/{schedule.SCHEDULE_FILE}: {problem}" for problem in problems]
    state, now, rows = schedule.load_state(folder / ".co"), datetime.now(timezone.utc), []
    for entry in entries:
        upcoming = schedule.next_run(entry, state, now)
        ran = schedule.last_run(state, entry.name)
        rows.append(_row(entry.name, co=True, kind="schedule.yaml", when=schedule.cadence(entry),
                         state="off" if upcoming is None else "next " + upcoming.astimezone().strftime("%a %d %b %H:%M"),
                         last=ran.astimezone().replace(tzinfo=None).isoformat(timespec="seconds") if ran else None,
                         what=f"{folder}/.co/{schedule.SCHEDULE_FILE}", where=str(folder),
                         search=entry.run or entry.exec or "",
                         stop=f"cd {shlex.quote(str(folder))} && co schedule pause {shlex.quote(entry.name)}"))
    return rows
