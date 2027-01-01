"""Foreground maintenance core. Background lifecycle is a separate milestone."""

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error
from httpx import RequestError

from ..provider_credentials import ProviderCredentialError

from .config import describe_levels, prepare, read_config, validate
from .schedule import publish_after_round
from .files import WRITE_WAIT_SECONDS, Notebook, RemError, maintenance_lock, read_json, state_path, write_json
from .mail import AUTOMATED_SENDER, _address, collect_mail
from .mail_archive import archive_state, resume_stalled
from .chat import CHAT_KINDS, chat_home, collect_chat
from .source import KINDS, collect, pending_metadata, timestamp

MAIL_KINDS = ("gmail", "outlook")
# The card's answer for one notebook version (#3523). Derived, so writing it is not a change.
STATUS_SNAPSHOT = "status-card.json"


def mail_client(kind: str, *, attachments: bool = False):
    """The live client for a mail kind; tests replace this with a fake.

    `attachments=True` lets the client save files outside its own sandbox
    root: co rem downloads a subject's contracts and decks into the
    notebook's .state, which is operator territory, not an agent's.
    """
    if kind == "outlook":
        from ..useful_tools.outlook import Outlook
        return Outlook(allow_external_attachments=attachments)
    from ..useful_tools.gmail import Gmail
    return Gmail(allow_external_attachments=attachments)


def mail_available(kind: str) -> bool:
    """Whether existing co authentication can read this mailbox; never starts a login."""
    if kind == "outlook":
        scopes = os.getenv("MICROSOFT_SCOPES", "")
        return any(scope.startswith("Mail.") for scope in scopes.replace(",", " ").split())
    try:
        from ..useful_tools.google_scopes import granted_scopes
        return bool(granted_scopes() & {"gmail.readonly", "gmail.modify", "https://mail.google.com/"})
    except Exception:  # noqa: BLE001 - absent or unreadable credentials mean "not available", not a crash
        return False


def now() -> datetime:
    return datetime.now(timezone.utc)


def codex_sessions_root() -> Path:
    return Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser().resolve() / "sessions"


def claude_projects_root() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))).expanduser().resolve() / "projects"


# How far back a first start reads, and the most a custom scope may ask for.
# Two months is enough history for the notebook to have a shape on day one;
# coding sessions older than half a year describe work that has moved on, while
# mail keeps its value for years (people, commitments, what was agreed).
DEFAULT_LOOKBACK_DAYS = 60
MAX_LOOKBACK_DAYS = {"codex": 180, "claude-code": 180, "gmail": 730, "outlook": 730, "whatsapp": 730, "wechat": 730}
# Every kind a subscription can be consented for and read.
READABLE = (*KINDS, *MAIL_KINDS, *CHAT_KINDS)


def is_default_owner_root(root: Path) -> bool:
    """True only for the owner's default ~/.co/rem notebook; custom/temp roots never inherit HOME defaults (#3375)."""
    return Path(root).expanduser().resolve() == (Path.home() / ".co" / "rem").resolve()


def subscriptions(root: Path) -> dict:
    saved = read_json(state_path(root, "subscriptions.json"), {})
    if not isinstance(saved, dict):
        raise RemError("Invalid subscriptions file; preserve it for diagnosis")
    since = (now() - timedelta(days=DEFAULT_LOOKBACK_DAYS)).isoformat()
    _home_wechat_ready = (Path.home() / ".co" / "wechat" / "keys.json").is_file()
    _wechat_ready = _home_wechat_ready and is_default_owner_root(root)
    defaults = {
        "codex": {"id": "codex", "kind": "codex", "root": str(codex_sessions_root()),
                  "project": None, "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["codex"],
                  "enabled": True, "consented": False, "adapter": "available"},
        "claude-code": {"id": "claude-code", "kind": "claude-code", "root": str(claude_projects_root()),
                        "project": None, "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["claude-code"],
                        "enabled": True, "consented": False, "adapter": "available"},
        "gmail": {"id": "gmail", "kind": "gmail", "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["gmail"],
                  "exclude_automated": True, "enabled": False, "consented": False,
                  "adapter": "available" if mail_available("gmail") else "waiting for co auth google"},
        "outlook": {"id": "outlook", "kind": "outlook", "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["outlook"],
                    "exclude_automated": True, "enabled": False, "consented": False,
                    "adapter": "available" if mail_available("outlook") else "waiting for co auth microsoft"},
        # Off until the user names a chat: a linked device sees every group the
        # number is in, and nothing is read from a chat nobody chose.
        "whatsapp": {"id": "whatsapp", "kind": "whatsapp", "root": str(chat_home("whatsapp")), "chats": [],
                     "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["whatsapp"],
                     "enabled": False, "consented": False,
                     "adapter": "available" if (chat_home("whatsapp") / "received.jsonl").is_file()
                     else "waiting for co whatsapp listen"},
        # Off until chosen. Unlike WhatsApp it needs no listener: REM reads WeChat for Mac's own
        # databases each time, and "*" reads every one-to-one chat (people), never a group unless named.
        # On by default once WeChat's keys are captured (co wechat key capture) for the owner's default notebook
        # (~/.co/rem) only (#3375); non-default roots never inherit HOME-wide sources automatically.
        "wechat": {"id": "wechat", "kind": "wechat", "root": str(chat_home("wechat")), "chats": ["*"],
                   "since": since, "max_lookback_days": MAX_LOOKBACK_DAYS["wechat"],
                   "enabled": _wechat_ready, "consented": _wechat_ready,
                   "adapter": "available" if _home_wechat_ready else "waiting for co wechat"},
    }
    wechat_defaults = defaults["wechat"]
    defaults.update(saved)
    # Capturing WeChat's keys IS the local, reversible consent (#3279): keys present means the source is
    # enabled and consented on the default owner notebook or a notebook that already explicitly stored a
    # wechat subscription (#3281, #3375). An explicit `co rem sources remove wechat` stays off.
    wechat = defaults["wechat"] = {**wechat_defaults, **defaults["wechat"]}
    if (_home_wechat_ready and (is_default_owner_root(root) or "wechat" in saved)
            and wechat.get("chats") == ["*"] and not wechat.get("unsubscribed")):
        wechat["enabled"] = True
        wechat["consented"] = True
    return defaults


def subscribe_read_mail(root: Path, kinds) -> list[str]:
    """Mailboxes init has just read are the ones the daily round should read.

    They were left switched off, so `start`'s summary listed the very mailboxes
    the map was built from as "unsubscribed" and the daily round never read
    mail at all (#1943). This is a choice, not consent: `consented` stays as it
    was, and nothing is read in the background until `start` is approved. A
    mailbox the user unsubscribed stays unsubscribed.
    """
    changed = []
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        sources = subscriptions(root)
        for kind in kinds:
            source = sources.get(kind)
            if not source or source.get("unsubscribed") or source.get("enabled"):
                continue
            source["enabled"] = True
            changed.append(kind)
        if changed:
            write_json(state_path(root, "subscriptions.json"), sources)
    return changed


def approve_sources(root: Path, *, mail=()) -> None:
    """Record approved sources and the source/schedule summary; never called by inspection."""
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        prepare(root)
        validate(read_config(root))
        sources = subscriptions(root)
        for source in sources.values():
            if mail and source.get("kind") in MAIL_KINDS and source["kind"] not in mail:
                continue
            if source.get("kind") in READABLE and source.get("enabled"):
                source["consented"] = True
        write_json(state_path(root, "subscriptions.json"), sources)
        write_json(state_path(root, "consent.json"), {**read_json(state_path(root, "consent.json"), {}),
                                                      "authorized_at": now().isoformat(),
                                                      "summary_value": consent_summary(root, mail=mail),
                                                      "summary": summary_fingerprint(root, mail=mail)})


def summary_fingerprint(root: Path, *, mail=()) -> str:
    """What the user agreed to, as one value: every line the consent summary shows.

    Consent used to be a bare timestamp, so after `stop`, switching the runner
    from Codex to Claude Code, `start` reinstalled the job without showing the
    summary and ignored the `n` typed at it. Recording what was shown lets
    `start` ask again whenever the sources, runner, model, permissions or
    schedule are no longer what the user said yes to.
    """
    shown = json.dumps(consent_summary(root, mail=mail), sort_keys=True, default=str)
    return hashlib.sha256(shown.encode()).hexdigest()


def toggle_source(root: Path, name: str, enabled: bool, *, project: str = "", about: str = "",
                  since: str = "7d", chats=()) -> str:
    """Store a choice, not permission to read bodies or run the model.

    A scope -- one directory, or one subject -- is a subscription of its own with its
    own cursor, so it neither consumes the main source's material nor re-reads its own
    on every pass. Subject scopes exist because directory scopes cannot do this work on
    a real machine: 701 of 830 Codex sessions over six months, and 24 of 26 Claude Code
    ones, ran in the same workspace directory.
    """
    with maintenance_lock(root):
        sources = subscriptions(root)
        if project or about:
            if name not in KINDS:
                raise RemError(f"A scope narrows a coding source ({', '.join(KINDS)}), not {name}")
            days = window_days(since, name)
            if project:
                project = str(Path(project).expanduser().resolve())
                scope = "dir-" + hashlib.sha256(project.encode()).hexdigest()[:12]
            else:
                about = " ".join(about.split()).lower()
                scope = "about-" + re.sub(r"[^a-z0-9]+", "-", about).strip("-")[:40]
                if not scope.strip("about-"):
                    raise RemError("A subject scope needs a word to match, such as --about browser")
            base, name = name, f"{name}-{scope}"
            if name not in sources:
                sources[name] = {**sources[base], "id": name, "project": project or None,
                                 "about": about or None, "consented": False,
                                 "since": (now() - timedelta(days=days)).isoformat()}
        if name not in sources:
            raise RemError(f"No source called {name!r}; the sources are gmail, outlook, codex, claude-code, whatsapp and wechat, and `co rem sources` lists the ones saved here")
        if chats:
            if sources[name].get("kind") not in CHAT_KINDS:
                raise RemError(f"--chat names a chat in {', '.join(CHAT_KINDS)}, not in {name}")
            current = set(sources[name].get("chats") or [])
            chosen = current | set(chats) if enabled else current - set(chats)
            if chosen - current:
                # A new chat is material the user has not agreed to have read.
                # The next `start` shows the summary again before anything is.
                sources[name]["consented"] = False
            sources[name]["chats"] = sorted(chosen)
            enabled = bool(chosen)
        elif enabled and sources[name].get("kind") in CHAT_KINDS and not sources[name].get("chats"):
            raise RemError(f"Name the chats to read: --chat <id>, from `co {sources[name].get('kind')} chats`")
        sources[name]["enabled"] = enabled
        # "Never subscribed" and "the user said stop" both read as enabled=False;
        # only the second forbids an explicit investigation from reading it.
        sources[name]["unsubscribed"] = not enabled
        write_json(state_path(root, "subscriptions.json"), sources)
    return name


WINDOW = re.compile(r"(\d+)\s*([dwmy])", re.IGNORECASE)
WINDOW_DAYS = {"d": 1, "w": 7, "m": 30, "y": 365}


def window_days(value: str, kind: str) -> int:
    """`3d`, `2w`, `6m`, `1y` as a number of days, within the cap for this kind."""
    match = WINDOW.fullmatch((value or "").strip())
    if not match:
        raise RemError("A window looks like 7d, 3w, 6m or 1y")
    days = int(match.group(1)) * WINDOW_DAYS[match.group(2).lower()]
    cap = MAX_LOOKBACK_DAYS.get(kind, DEFAULT_LOOKBACK_DAYS)
    if days > cap:
        raise RemError(f"How far back this source may be read is capped at {cap} days; ask for less")
    if days < 1:
        raise RemError("A window has to be at least one day")
    return days


def set_window(root: Path, name: str, value: str, *, narrow: bool = False, force: bool = False) -> dict:
    """How far back a source is read, as coverage rather than replacement.

    "At least three days of Claude Code" is what a person asks for, and it is not the
    same as "only three days": the window is widened when it has to be and a wider one
    is left alone. Narrowing is the destructive direction -- material between the old
    edge and the new one is dropped unread, and no cursor brings it back -- so it takes
    `--only` to mean it and `--force` to accept the loss.
    """
    with maintenance_lock(root):
        sources = subscriptions(root)
        if name not in sources:
            raise RemError(f"No source called {name!r}; the sources are gmail, outlook, codex, claude-code, whatsapp and wechat, and `co rem sources` lists the ones saved here")
        days = window_days(value, sources[name].get("kind", name))
        since = now() - timedelta(days=days)
        current = sources[name].get("since")
        covered = current and timestamp(current) <= since
        if covered and not narrow:
            return {"subscription": name, "since": current, "days": days, "changed": False,
                    "note": f"already reads back to {current[:10]}, further than {days} days"}
        if covered and narrow and not force:
            raise RemError(f"Narrowing from {current[:10]} to {days} days drops what lies between, unread "
                            f"and unrecoverable. Repeat with --force to accept that")
        sources[name] = {**sources[name], "since": since.isoformat()}
        write_json(state_path(root, "subscriptions.json"), sources)
    return {"subscription": name, "since": sources[name]["since"], "days": days, "changed": True}


def run_logs(root: Path, run_id: str = "") -> list[dict]:
    if not run_id:
        from .tags import once
        cached = once(root.resolve(), "_run_logs", lambda: _read_run_logs(root, ""))
        return [dict(item) for item in cached]
    return _read_run_logs(root, run_id)


def _read_run_logs(root: Path, run_id: str) -> list[dict]:
    if run_id:
        if not re.fullmatch(r"run_[0-9a-f]{32}", run_id):
            raise RemError("Unknown run ID; use an ID from the logs listing")
        path = state_path(root, f"runs/{run_id}.json")
        if not path.is_file():
            raise RemError("Run not found; inspect logs for a current run ID")
        paths = [path]
    else:
        directory = state_path(root, "runs")
        paths = [state_path(root, f"runs/{p.name}") for p in directory.glob("run_*.json")]
    records = [read_json(path, {}) for path in paths]
    if any(not isinstance(record, dict) or "started_at" not in record for record in records):
        raise RemError("Invalid run log; preserve it for diagnosis")
    return [_safe_failure_record(record) for record in
            sorted(records, key=lambda record: record["started_at"], reverse=True)]


def running_marker() -> dict:
    """Which process a "running" record belongs to, so a later run can tell it died."""
    return {"pid": os.getpid(), "host": socket.gethostname()}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # another user's process: alive, not ours to judge
        return True
    return True


def seen_outcome(record: dict) -> str:
    """A run's outcome as it is now, without writing: "running" whose process on
    this machine is gone reads "interrupted" at once (#2008). A Ctrl-C'd run
    showed "running" in status until the next command that writes runs."""
    outcome = record.get("outcome", "unknown")
    if (outcome == "running" and record.get("pid") and record.get("host") == socket.gethostname()
            and not _alive(int(record["pid"]))):
        return "interrupted"
    return outcome


def _boot_time() -> datetime | None:
    """The last boot in UTC, when the platform makes it available cheaply; None leaves live PIDs trusted."""
    if sys.platform == "darwin" and shutil.which("sysctl"):
        result = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        match = re.search(r"\bsec = (\d+)", result.stdout) if result.returncode == 0 else None
    elif sys.platform.startswith("linux") and Path("/proc/stat").is_file():
        match = re.search(r"^btime (\d+)$", Path("/proc/stat").read_text(encoding="utf-8"), re.M)
    else:
        return None
    return datetime.fromtimestamp(int(match[1]), timezone.utc) if match else None


def _run_alive(record: dict, boot: datetime | None) -> bool:
    """A reused PID after a reboot cannot own an older run."""
    return _alive(int(record["pid"])) and (boot is None or datetime.fromisoformat(record["started_at"]) >= boot)


def _run_expired(record: dict, timeout: int) -> bool:
    """Age fallback for records without a process on this machine."""
    last = datetime.fromisoformat(record.get("stage_updated_at") or record["started_at"])
    limit = timedelta(seconds=timeout * (max(int(record.get("runner_attempts") or 0), 1) + 1) + 3600)
    return now() - last >= limit


def abandon_stale_runs(root: Path) -> list[str]:
    """Mark "running" records whose run can no longer finish as abandoned, with why (#1974).

    A run killed outright (SIGKILL, a sleep that never woke the process, a
    closed laptop lid mid-turn) never closes its record, and the owner's
    notebook showed two runs "running" for days. On this machine a record
    names its process, so a dead one or a run started before boot is certain.
    Only records without a same-host PID expire after the runner timeout
    times their attempts, plus an hour for gathering. Called by commands
    that write runs; status and logs stay read-only.
    """
    timeout = read_config(root)["limits"]["timeout_seconds"]
    host, moment, closed = socket.gethostname(), now(), []
    boot = _boot_time()
    for path in state_path(root, "runs").glob("run_*.json"):
        record = read_json(path, {})
        if not isinstance(record, dict) or record.get("outcome") != "running":
            continue
        if record.get("pid") and record.get("host") == host:
            if _run_alive(record, boot):
                continue
            reason = f"its process ({record['pid']}) is no longer running; it was killed or the machine restarted"
        else:
            last = datetime.fromisoformat(record.get("stage_updated_at") or record["started_at"])
            if not _run_expired(record, timeout):
                continue
            reason = (f"no progress for {int((moment - last).total_seconds() // 3600)} h, past its runner "
                      f"timeout ({timeout} s a call); it was killed or the machine slept through it")
        record.update(outcome="abandoned", reason=reason, finished_at=record.get("finished_at") or moment.isoformat())
        write_json(path, record)
        closed.append(record.get("id", path.stem))
    return closed


def worker_state(root: Path) -> dict:
    saved = read_json(state_path(root, "worker.json"), {})
    return saved if isinstance(saved, dict) else {}


def _scheduled_slot(root: Path):
    worker = worker_state(root)
    if not worker.get("enabled"):
        return None
    slot = latest_slot(read_config(root), now() + EARLY_FIRE)
    served = worker.get("last_scheduled_slot")
    return slot if slot and (not served or datetime.fromisoformat(served) < slot) else None


def scheduled_skip(root: Path, *, start_command="co rem start") -> dict:
    """Explain a skipped tick without reading any source."""
    worker = worker_state(root)
    if not worker.get("enabled"):
        reason = f"background upkeep is off; run {start_command} to enable it"
    else:
        config = read_config(root)
        zone = ZoneInfo(config["schedule"]["timezone"]) if config["schedule"]["timezone"] else timezone.utc
        served = worker.get("last_scheduled_slot")
        upcoming = next_slot(config, zone, served)
        reason = (f"the {datetime.fromisoformat(served).astimezone(zone):%H:%M} slot was already served"
                  if served else "no scheduled slot is due")
        reason += f"; next slot {upcoming}" if upcoming else "; no next slot is configured"
    return {"due": False, "ran": False, "reason": reason}


def _active_scheduled_run(root: Path):
    host = socket.gethostname()
    boot = _boot_time()
    records = [worker_state(root).get("scheduled_run") or {}, *run_logs(root)]
    return next((record for record in records
                 if record.get("outcome") == "running"
                 and (record.get("phase", "sync") == "sync" or record.get("phase", "").startswith("daily-")
                      or record.get("phase") == "same-person")
                 and record.get("host") == host and record.get("pid") and _run_alive(record, boot)), None)


@publish_after_round
def run_scheduled(root: Path, operation) -> dict | None:
    """Claim the whole scheduled round, including the gaps between its model turns."""
    if _scheduled_slot(root) is None:
        return None
    with maintenance_lock(root):
        abandon_stale_runs(root)
        slot = _scheduled_slot(root)
        if slot is None:
            return None
        active = _active_scheduled_run(root)
        if active:
            return {"outcome": "busy", "reason": f"a scheduled sync started at {active['started_at']} is still running"}
        claim = {"phase": "daily-sync", "outcome": "running", "started_at": now().isoformat(), **running_marker()}
        write_json(state_path(root, "worker.json"), {**worker_state(root), "scheduled_run": claim})
    result = None
    try:
        result = operation()
    except RemError as error:
        if CAP_LIMIT not in str(error):
            raise
        result = {"outcome": "budget_exhausted", "reason": "the day's runner calls are spent"}
    finally:
        with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
            _finish_scheduled(root, slot, result)
    return result


def _finish_scheduled(root, slot, result):
    worker = worker_state(root)
    worker.pop("scheduled_run", None)
    if result is None:
        write_json(state_path(root, "worker.json"), worker)
        return
    maintenance = result.get("maintenance") or result
    partial = result["outcome"] == "partial"
    reason = (maintenance.get("error") or "the last scheduled investigation failed") if partial else (
        result.get("reason") or result.get("error") or "")
    write_json(state_path(root, "worker.json"), {
        **worker, "last_scheduled_slot": slot.isoformat(),
        "last_scheduled_outcome": "failed" if partial else result["outcome"],
        "last_scheduled_reason": reason, "last_scheduled_warning": maintenance.get("warning") or "",
        "last_scheduled_failure": next((row for row in maintenance.get("source_failures", [])
                                         if row.get("error") == reason), {})})


def _wall_slot(day: datetime, value: str) -> datetime:
    """Once per local day: first repeated hour; a missing hour moves by the DST gap."""
    hour, minute = map(int, value.split(":"))
    slot = day.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    return slot.astimezone(timezone.utc).astimezone(day.tzinfo)


# Codex fires a slot a few minutes either side of it: on 2026-11-04 the 03:00
# slot ran at 02:59, found the 19:00 slot of the night before already served and
# did nothing. A tick this close before a slot serves that slot.
EARLY_FIRE = timedelta(minutes=10)


def latest_slot(config: dict, moment: datetime) -> datetime | None:
    """The most recent saved time at or before `moment`, in the saved zone.

    Comparing the last served slot against this -- rather than asking "is it
    17:00 right now" -- is what makes a missed slot catch up, and catch up once:
    a night asleep is one batch, not three. Same rule as host/schedule.py.
    """
    schedule = config.get("schedule", {})
    times, zone_name = schedule.get("times", []), schedule.get("timezone", "")
    if not times or not zone_name:
        return None
    local = moment.astimezone(ZoneInfo(zone_name))
    candidates = []
    for day in (local - timedelta(days=1), local):
        for value in times:
            slot = _wall_slot(day, value)
            if slot.astimezone(timezone.utc) <= moment.astimezone(timezone.utc):
                candidates.append(slot)
    return max(candidates, key=lambda slot: slot.astimezone(timezone.utc))


def next_slot(config: dict, zone, served: str | None = None) -> str | None:
    """The next unserved wall-clock slot; an open early-fire window stays eligible."""
    times = config.get("schedule", {}).get("times", [])
    if not times or zone is timezone.utc and not config.get("schedule", {}).get("timezone"):
        return None
    current = now().astimezone(zone)
    last = datetime.fromisoformat(served).astimezone(timezone.utc) if served else None
    candidates = []
    for day in (0, 1):
        for value in times:
            slot = _wall_slot(current + timedelta(days=day), value)
            instant = slot.astimezone(timezone.utc)
            if instant >= current.astimezone(timezone.utc) and (last is None or instant > last):
                candidates.append(slot)
    return min(candidates, key=lambda slot: slot.astimezone(timezone.utc)).isoformat(timespec="minutes") if candidates else None


def _state_line(root: Path, config: dict, zone) -> tuple[str, str | None]:
    if not state_path(root, "consent.json").is_file():
        return "Not started — run `co rem start` to authorize sources and begin", None
    worker = _status_worker(worker_state(root))
    if worker.get("waiting_for") and not worker.get("enabled"):
        return worker["waiting_for"], None
    native = {}
    if worker.get("scheduler") == "codex-native" or (sys.platform == "darwin" and worker.get("scheduler") != "codex-exec"):
        from .codex_schedule import CodexNative
        scheduler = CodexNative()
        if worker.get("scheduler") == "codex-native" or scheduler.installed(root):
            native = scheduler.describe(root)
    if native and (worker.get("scheduler") == "codex-native" or native.get("observed_active")
                   or native.get("desired_status") == "ACTIVE" or native.get("storage") == "account"):
        attention = "Background needs attention — "
        if native.get("reason", "").startswith(("Codex missed the ", "Codex is open but did not run the ")):
            attention += native["reason"] + "; "
        if worker.get("scheduler") != "codex-native":
            return (attention + "a native REM task exists without a confirmed worker registration; "
                    "check Codex Scheduled and run `co rem start` to reconcile it"), None
        if not worker.get("enabled") and native.get("observed_active"):
            return (attention + "Codex still reports the REM task as active; "
                    "run `co rem stop` and confirm its pause in Scheduled"), None
        if not worker.get("enabled") and native.get("desired_status") == "ACTIVE":
            return (attention + "native activation is still pending; "
                    "check Codex Scheduled, or run `co rem stop` to cancel the request"), None
        if not worker.get("enabled") and native.get("storage") == "account":
            return "Background needs attention — " + native["reason"], None
        if not worker.get("enabled"):
            return "Stopped — background maintenance is off; `co rem sync` works by hand, `co rem start` resumes", None
        if not native["installed"]:
            return "Background needs attention — native REM definition is missing; run `co rem start`", None
        if native.get("reason"):
            return "Background needs attention — " + native["reason"], None
        if not native["app_running"]:
            wake = "wake job loaded" if native.get("wake_loaded") else "wake job not loaded"
            return f"Background needs attention — open Codex desktop to run its native schedule; {wake}", None
        if not native["loaded"] or not native["active"] or native.get("next_run_at") is None:
            return ("Background needs attention — waiting for Codex to register the native REM task; "
                    "open Scheduled in Codex and run `co rem status` again"), None
        last = native.get("last_run_at")
        next_run = datetime.fromtimestamp(native["next_run_at"] / 1000, timezone.utc)
        if worker.get("last_scheduled_warning") or worker.get("last_scheduled_outcome") in ("failed", "interrupted"):
            reason = worker.get("last_scheduled_warning") or worker.get("last_scheduled_reason") or "the last REM pass failed"
            return "Background needs attention — " + reason + "; run `co rem logs`", next_run.astimezone(zone).isoformat(timespec="minutes")
        evidence = "last triggered " + datetime.fromtimestamp(last / 1000, zone).isoformat(timespec="minutes") if last else "first execution not yet verified"
        wake = ("wake job loaded" if native.get("wake_loaded") else "wake job not loaded; run co rem start")
        return (f"Scheduled in Codex; {evidence}; {wake}; keep the computer awake",
                next_run.astimezone(zone).isoformat(timespec="minutes"))
    if worker.get("enabled") and worker.get("scheduler") == "systemd":
        from .schedule import Systemd
        timer = Systemd()
        if not timer.installed(root):
            return ("Not scheduled here — systemd unit files are missing; "
                    "`co rem start` schedules this notebook"), None
        if not timer.describe(root)["active"]:
            return "Background needs attention — systemd timer is not active; run `co rem start`", None
    if worker.get("enabled") and worker.get("scheduler") == "launchd":
        # worker.json travels with a copied notebook; the job it describes runs
        # the original's --root. A copy said "Running in background" and doctor
        # said "ok schedule" for a schedule that never ran it (#1964).
        from .schedule import Launchd
        launcher = Launchd()
        if not launcher.installed(root):
            return ("Not scheduled here — the saved schedule belongs to another notebook or was removed; "
                    "`co rem start` schedules this one"), None
        if sys.platform == "darwin":
            launched = launcher.describe(root)
            if not launched["loaded"]:
                return "Background needs attention — launchd job is not loaded; run `co rem start`", None
            if launched.get("last_exit_code") not in (None, "0", "(never exited)"):
                return ("Background needs attention — last launchd exit code "
                        f"{launched['last_exit_code']}; run `co rem doctor`"), None
            # Loaded, every five minutes, and never started: a real Mac went four days
            # like this while status blamed "the last scheduled investigation" (1.9.2b3).
            installed = worker.get("installed_at")
            if launched.get("runs") == 0 and installed and now() - datetime.fromisoformat(installed) > timedelta(minutes=15):
                return ("Background needs attention — macOS has not started it once since "
                        f"{installed[:10]}. Check System Settings → General → Login Items → Allow in the "
                        "Background, then run `co rem start`; `co rem sync` works by hand meanwhile"), None
    if worker.get("enabled"):
        slot = next_slot(config, zone, worker.get("last_scheduled_slot"))
        if worker.get("last_scheduled_warning") or worker.get("last_scheduled_outcome") == "failed":
            reason = (worker.get("last_scheduled_reason") if worker.get("last_scheduled_outcome") == "failed"
                      else worker.get("last_scheduled_warning"))
            return ("Background needs attention — " + (reason or "the last scheduled pass failed")
                    + "; run `co rem logs`"), slot
        if worker.get("scheduler") == "systemd":
            return f"Scheduled with systemd; next slot {slot or 'unknown'}", slot
        return f"Running in background ({worker.get('scheduler', 'scheduler')}); next slot {slot or 'unknown'}", slot
    return "Stopped — background maintenance is off; `co rem sync` works by hand, `co rem start` resumes", None


def mailbox_state(kind: str, source: dict, *, root: Path | None = None) -> tuple[str, str]:
    """(what is true of this mailbox for the daily round, the command that changes it or '').

    Notebooks made before init subscribed its mailboxes (#1946) had Gmail
    connected but switched off, and doctor said "connected" while the round
    read no mail at all (#1974). Connected, subscribed and approved are three
    facts, each with its own fix.
    """
    provider = "google" if kind == "gmail" else "microsoft"
    if not mail_available(kind):
        return "not connected", f"co auth {provider}"
    if source.get("unsubscribed"):
        return "removed by you; investigate and the daily round leave it alone", ""
    if not source.get("enabled"):
        return "connected, but not read by the daily round (not subscribed)", f"co rem sources add {kind}"
    if not source.get("consented"):
        return "subscribed, waiting for your approval", "co rem start"
    if root is not None:
        failed, note = _mailbox_read_failure(root, kind)
        if failed:
            return failed, "co rem logs"
        if note:
            return note, ""
    return "read by the daily round", ""


def _mailbox_read_failure(root: Path, kind: str) -> tuple[str, str]:
    """(failure reason, informational note), separate from checkpoints failures must preserve."""
    last = read_json(state_path(root, "source_reads.json"), {}).get(kind)
    logs = run_logs(root)
    if last is None:
        # Older notebooks have only run records, including the starvation failures.
        for run in logs:
            failures = run.get("source_failures") or []
            failure = next((row for row in failures if row["source"] == kind), None)
            if failure or run.get("failed_source") == kind:
                details = failure or run
                last = {"at": run["started_at"], "error": details.get("error", "source could not be read"),
                        **{key: details[key] for key in ("code", "next_command") if key in details}}
                break
            if kind in run.get("items_by_source", {}):
                break
    zone = notebook_zone(read_config(root))
    if last and last.get("error"):
        day = timestamp(last["at"]).astimezone(zone).date()
        reason = _safe_read_error(kind, last["error"], code=last.get("code", ""),
                                  next_command=last.get("next_command", "")).removeprefix(f"{kind.title()} read failed")
        good = f"; last good read {age(now() - timestamp(last['ok_at']))} ago" if last.get("ok_at") else ""
        return f"last read failed {day}{reason}{good}", ""
    missing = (f"{last['dropped_missing']} queued messages dropped as missing"
               if last and last.get("dropped_missing") else "")
    unsaved = _progress_not_saved(logs, kind)
    if unsaved:
        day = timestamp(unsaved["started_at"]).astimezone(zone).date()
        return (f"read {day}, but its progress was not saved ({unsaved['progress_not_saved']}); "
                "the same mail is read again next round"), ""
    scanned = read_json(state_path(root, "progress.json"), {}).get(kind, {}).get("scanned_until")
    if scanned and now() - timestamp(scanned) > timedelta(days=2):
        if any(run.get("phase", "sync") == "sync" and timestamp(run["started_at"]) > timestamp(scanned)
               for run in logs):
            day = timestamp(scanned).astimezone(zone).date()
            return f"not read since {day}; scan is more than 2 days behind" + (f"; {missing}" if missing else ""), ""
    if missing:
        day = timestamp(last["at"]).astimezone(zone).date()
        return "", f"last read {day}: {missing}"
    if last and now() - timestamp(last["at"]) > timedelta(days=1):
        return f"last read {age(now() - timestamp(last['at']))} ago", ""
    return "", ""


def _progress_not_saved(logs: list[dict], kind: str) -> dict:
    """The mailbox's last batch, when its round abandoned it and left the scan point where it was."""
    batches = (run["batch"] for run in logs if isinstance(run.get("batch"), dict))
    last = next((batch for batch in batches if kind in batch.get("items_by_source", {})), {})
    return last if last.get("progress_not_saved") else {}


def _nights(root: Path) -> list[dict]:
    from .night_stats import recent
    return recent(root)


def age(span: timedelta) -> str:
    """34 hours, 2 days: hours under two days, days after."""
    hours = int(span.total_seconds() // 3600)
    if hours < 48:
        return f"{hours} hour" + ("" if hours == 1 else "s")
    return f"{hours // 24} days"


# A slot's follow-up turns run for three hours (codex_exec.TURN_SECONDS); a round no
# later slot has moved is stuck, not working.
ROUND_WINDOW = timedelta(hours=3)


def round_state(root: Path, config: dict) -> dict | None:
    """The open native round: working, or stuck past its slot window with the reason; None when none is open."""
    cursor = read_json(state_path(root, "round.json"), {})
    if not cursor or cursor.get("done") or not (cursor.get("slot") or cursor.get("pending")):
        return None
    # Held by the floor or the cap: the round reads mail but its pages wait, and the reason says until when.
    # A spent investigation budget is not a hold on the round: its other stages run (stages.status says it).
    held = read_json(state_path(root, "round-held.json"), {})
    if held and not cursor.get("pending"):
        return {"state": "stuck", "since": held["since"], "reason": held["reason"]}
    # Progress is the round's own slots and the newest model run since: a round that runs
    # all day across slots is working while its tasks keep landing.
    newest = next(iter(run_logs(root)), {}).get("started_at")
    touched = max(filter(None, (cursor.get("slot"), cursor.get("mail_slot"), cursor.get("portion_slot"),
                                cursor.get("started_at"), newest)), key=lambda value: timestamp(value))
    latest = latest_slot(config, now())
    turn = read_json(state_path(root, "last-turn.json"), {})
    if (latest is None or turn.get("result") == "running" or timestamp(touched) + ROUND_WINDOW > now()
            or latest <= timestamp(touched)):
        return {"state": "working", "since": cursor.get("started_at")}
    reason = turn.get("reason") or (f"last turn {turn['result']}" if turn.get("result") else "no turn has run since")
    if cursor.get("pending"):
        task = read_json(state_path(root, f"tasks/{cursor['pending']}/task.json"), {})
        refusal = (task.get("last_result") or {}).get("reason")
        reason = f"task {cursor['pending']} refused: {refusal}" if refusal else reason
    return {"state": "stuck", "since": touched, "reason": " ".join(str(reason).split())[:240]}


def _accepted(turn: dict) -> int:
    """How many submissions a turn had accepted: its receipt's count, or (older receipts) its log's."""
    if 'accepted' in turn:
        return int(turn['accepted'] or 0)
    log = Path(turn.get('log') or '')
    if not turn.get('log') or not log.is_file():
        return 0
    return sum(1 for line in log.read_text(encoding='utf-8', errors='replace').splitlines()
               if '"rem.submitted"' in line and '"accepted"' in line)


def schedule_failure(root: Path) -> dict | None:
    """Surface failed turns from their receipts, without inventing scheduler state."""
    receipts = [read_json(path, {}) for path in state_path(root, 'turns').glob('*.json')]
    last = read_json(state_path(root, 'last-turn.json'), {})
    if last:
        receipts = [turn for turn in receipts if turn.get('started_at') != last.get('started_at')]
        receipts.append(last)
    receipts.sort(key=lambda turn: turn.get('started_at', ''))
    if not receipts or receipts[-1].get('result') in ('running', 'skipped'):
        return None
    last = receipts[-1]
    blocked = last.get('blocked') is True
    failures = []
    for turn in reversed(receipts):
        if turn.get('result') == 'skipped':
            continue
        # A turn that hit the 3-hour cap after accepting work is a normal turn: the next fire continues
        # the round. Only a turn that errored, or ran out of time with nothing accepted, is a failure.
        if turn.get('result') not in ('failed', 'timed-out') or (turn.get('result') == 'timed-out' and _accepted(turn)):
            break
        failures.append(turn)
    if not blocked and not failures:
        return None
    evidence = ' '.join((last.get('reason') or f"{last.get('result')} (exit {last.get('exit_code')})").split())[:240]
    from .turn_failure import FAILURES, failure_code
    diagnostic = failure_code(root, last)
    if diagnostic:
        evidence = FAILURES[diagnostic][0]
    # A named cause is not a page REM is stuck on: no release clears a lost sign-in or a dropped network.
    same_error = 0 if diagnostic else _same_error_streak(failures)
    return {'code': 'blocked' if blocked else 'repeated_failure', 'evidence': evidence,
            **({'failure_code': diagnostic} if diagnostic else {}),
            # `empty`: how many of them exited 0 with no task served and nothing submitted.
            **({'failures': len(failures), 'since': failures[-1].get('started_at', ''),
                'empty': sum(bool(turn.get('produced_nothing')) for turn in failures),
                'code_error': _code_error_streak(failures),
                'same_error': same_error,
                **({'stuck': _stuck_on(root, failures[0].get('reason') or '', failures)} if same_error else {})}
               if failures else {})}


STUCK_KINDS = {'skills/catalog/': 'skill', 'people/': 'person', 'orgs/': 'org', 'projects/': 'project'}


def _stuck_on(root: Path, reason: str, failures: list[dict] = ()) -> dict:
    """What the repeated error stopped on, and whether REM really set it aside (#3402).

    `skipped` is read from the refusals ledger (parked) or the round's skipped list, never assumed:
    Today says 已经跳过 only when one of them shows it.
    `handled`: the installed build already sets this failure aside (#3413). Since #3403 a page whose
    preparation raises REM's own error is parked and the round goes on, and a skill whose file is gone is
    never listed. That holds only for turns an older build ran: a turn on this very version that still
    failed the same way proves it is not handled. Receipts before #3413 carry no version (older builds)."""
    match = re.search(r"\b((?:skills/catalog|people|orgs|projects)/[\w.-]+\.md)\b", reason)
    record = match[1] if match else ''
    kind = next((kind for prefix, kind in STUCK_KINDS.items() if record.startswith(prefix)), 'page')
    from .refusals import refused_pages
    parked = bool(record) and str(refused_pages(root).get(record, {}).get('parked', '')).startswith('preparation refused')
    skipped = bool(record) and any(row.get('record') == record
                                   for row in read_json(state_path(root, 'round.json'), {}).get('skipped', []))
    from .._version import __version__
    on_this_build = any(turn.get('version') == __version__ for turn in failures)
    return {'kind': kind, 'skipped': parked or skipped,
            'not_installed': kind == 'skill' and ('no installed source file' in reason or 'no longer installed' in reason),
            'handled': bool(record) and not on_this_build}


# Not stuck: these turns end on the weather, and the next fire does continue.
WEATHER = re.compile(r"^(Turn exceeded \d+ hours|The turn produced nothing|MAINTENANCE_BUSY|co rem is busy)")


def _same_error_streak(failures: list[dict]) -> int:
    """How many of the newest failures stopped on one and the same error (counts aside), 3 or more; else 0.

    2026-11-23 (#3402): five turns on one skill page's prepare error under "REM 会自动重试，不需要你做什么"."""
    plain = lambda turn: re.sub(r"\d+", "#", turn.get('reason') or '')  # noqa: E731
    if not failures or not failures[0].get('reason') or WEATHER.match(failures[0]['reason']):
        return 0
    streak = next((index for index, turn in enumerate(failures) if plain(turn) != plain(failures[0])), len(failures))
    return streak if streak >= 3 else 0


# A bug in REM's own code, not the weather: retrying the same turn meets the same line again (rc35–rc36: six turns
# died on one AttributeError while Today said "REM retries by itself; nothing is needed from you"). Older receipts
# carry only the message, so the messages Python itself writes for these classes are recognised too.
CODE_ERRORS = {'AttributeError', 'TypeError', 'NameError', 'KeyError', 'IndexError', 'UnboundLocalError',
               'AssertionError', 'ImportError', 'ModuleNotFoundError', 'SyntaxError', 'RecursionError'}
CODE_ERROR_WORDS = re.compile(r"object has no attribute|is not subscriptable|object is not iterable|is not callable"
                              r"|unexpected keyword argument|required positional argument|unsupported operand"
                              r"|index out of range|can only concatenate|referenced before assignment|is not defined")


def _code_error(turn: dict) -> bool:
    return turn.get('error_class') in CODE_ERRORS or bool(CODE_ERROR_WORDS.search(turn.get('reason') or ''))


def _code_error_streak(failures: list[dict]) -> int:
    """How many of the newest failures died on one and the same code error (newest first)."""
    if not failures or not _code_error(failures[0]):
        return 0
    same = failures[0].get('reason')
    return next((index for index, turn in enumerate(failures) if turn.get('reason') != same or not _code_error(turn)), len(failures))


def _unmatched_marks(root: Path) -> int:
    from .threads import unmatched_marks
    return unmatched_marks(root)


def status(root: Path, *, include_quota: bool = False, include_coverage: bool = True,
           cached: bool = False) -> dict:
    """The notebook's status; its whole-notebook scans (census, tags) run once in it (tags.held).

    `cached`: the card's call. A whole-notebook status is five scans over ~2,000 pages plus
    14,790 retained mail observations, and the owner reads it repeatedly between two writes.
    The payload saved for the notebook version on disk is served instead, and every write
    moves that version (files.atomic_write touches `.state/reader-changed`), so what the card
    shows is the notebook as it is. The night and the reader keep the exact call: they decide
    work from it (#3523).
    """
    from .tags import held
    key = _status_key(root, include_quota=include_quota, include_coverage=include_coverage) if cached else None
    if cached:
        saved = read_json(state_path(root, STATUS_SNAPSHOT), None)
        if isinstance(saved, dict) and saved.get("key") == key and isinstance(saved.get("value"), dict):
            return saved["value"]
    with held(root):
        value = _status(root, include_quota=include_quota, include_coverage=include_coverage)
    # Only a started notebook keeps the card's answer: saving it creates `.state/`, and
    # looking at a place with no notebook must not start one (the look rule; #3550 broke it).
    if cached and (root / "config.yaml").is_file():
        try:
            write_json(state_path(root, STATUS_SNAPSHOT), {"key": key, "value": value})
        except (RemError, OSError, ValueError, TypeError):
            pass  # a card that cannot save its answer still answered
    return value


def _status_key(root: Path, *, include_quota: bool, include_coverage: bool) -> list:
    """What the saved payload was computed from: a handful of stats, never a listing.

    `.state/reader-changed` moves on every write in the notebook (files.atomic_write);
    config.yaml, the store database and its WAL cover the rest. The code version is in
    the key so a new release never serves a card an older one wrote.
    """
    from .live_host import version_on_disk
    state = root / ".state"
    key = [str(root.resolve()), str(include_quota), str(include_coverage), version_on_disk()]
    for path in (state / "reader-changed", root / "config.yaml", state / "rem.db", state / "rem.db-wal"):
        try:
            info = path.stat()
        except OSError:
            key.append(None)
            continue
        key.append([None if path.name == "rem.db-wal" and not info.st_size else [info.st_mtime_ns, info.st_size]])
    return key


def _status(root: Path, *, include_quota: bool = False, include_coverage: bool = True) -> dict:
    """Inspect saved state; quota readings come from run logs, never a provider process."""
    from .census import people_coverage
    from .translate import coverage as translation_coverage
    from .night import summary as night_summary
    from .quota import paused
    config = read_config(root)
    saved_zone = config.get("schedule", {}).get("timezone", "")
    zone = notebook_zone(config)
    state, slot = _state_line(root, config, zone)
    logs = run_logs(root)
    today, recent = runs_today(logs, zone)
    attempted = [record for record in recent if record.get("runner_attempts", 0)]
    # Every run that called a model: an `investigate` records no runner
    # attempts, and its tokens were missing from the day's total (#2008).
    from .quota import INVESTIGATION_PHASES
    model_runs = [record for record in recent if record.get("runner_attempts", 0)
                  or record.get("phase") in INVESTIGATION_PHASES or record.get("usage")]
    usage = {}
    coverage = {}
    for key in ("input_tokens", "output_tokens", "cached_input_tokens"):
        values = [(record.get("usage") or {}).get(key) for record in model_runs]
        known = [value for value in values if type(value) is int and value >= 0]
        # One run without usage no longer turns the day into "unknown": the
        # known runs are summed and the rest counted (runs_without_usage).
        usage[key] = sum(known) if known else None
        coverage[key] = {"known_runs": len(known), "model_runs": len(model_runs)}
    usage["runs_without_usage"] = sum(type((record.get("usage") or {}).get("input_tokens")) is not int
                                      for record in model_runs)
    from .stages import calendar_status, status as stage_status
    from .day_plan import status as day_plan_status
    # Counted once: the Budget line and the Investigate line's hold say the same number.
    budget = _quota_status(config, logs) if include_quota else None
    stages = stage_status(root, config, logs, budget=budget)
    backlog = next((row["waiting"] for row in stages if row["name"] == "Collect"), 0)
    return {"state": state, "tonight": night_summary(root),
            "stages": stages, **({"mail_backlog": backlog} if backlog >= 100 else {}),
            "calendar": calendar_status(root, config),
            "day_plan": day_plan_status(root, str(today)),
            "tasks": {"auto": config["tasks"]["auto"]},
            "root": str(root), "configured": (root / "config.yaml").exists(),
            "models": describe_levels(config),
            "date": str(today), "timezone": saved_zone or "Unknown (UTC reporting fallback only)",
            "schedule_times": config.get("schedule", {}).get("times", []), "next_run": slot,
            "schedule_runner": worker_state(root).get("runner") or (
                "codex-app" if worker_state(root).get("scheduler") == "codex-native"
                else "sync" if worker_state(root).get("scheduler") else config['schedule']['runner']),
            "last_turn": read_json(state_path(root, "last-turn.json"), None),
            **({"wechat_reviews": reviews} if (reviews := wechat_reviews(recent)) else {}),
            "round": round_state(root, config),
            "paused": paused(root),
            "nights": _nights(root),
            **({"schedule_failure": failure} if (failure := schedule_failure(root)) else {}),
            # Closed items whose line the page no longer has in any form (#3174): counted, never dropped.
            **({"closed_unmatched": unmatched} if (unmatched := _unmatched_marks(root)) else {}),
            "worker": _status_worker(worker_state(root)),
            # A run the cap refused is recorded so logs can show it (#1957); it read nothing.
            "batches_today": sum(record.get("outcome") != "refused" for record in recent),
            "runner_attempts_today": sum(record.get("runner_attempts", 0) for record in attempted),
            "usage_today": usage, "usage_coverage": coverage,
            "last_run": _status_run(logs[0]) if logs else None,
            "mailboxes": _mailbox_lines(root),
            **({"stale_sources": stale} if (stale := stale_sources(root, logs)) else {}),
            **({"people_coverage": people_coverage(root),
                "translation_coverage": translation_coverage(root, next_run=slot)} if include_coverage else {}),
            # An unfinished init archive (#2035): investigations ask the servers until it is done.
            **({"mail_archive": archive} if (archive := archive_state(root, now=now())) else {}),
            **(budget or {})}


def _status_worker(worker: dict) -> dict:
    """Older scheduled failures copied the collection error into worker state."""
    reason = worker.get("last_scheduled_reason", "")
    failure = worker.get("last_scheduled_failure") or {}
    if failure:
        failure = _safe_source_failure(failure)
        worker = {**worker, "last_scheduled_failure": failure}
    for name in READABLE:
        if reason.startswith(f"{name.title()} read failed"):
            return {**worker, "last_scheduled_reason": _safe_read_error(name, reason,
                    code=failure.get("code", ""), next_command=failure.get("next_command", ""))}
    return worker


def _status_run(run: dict) -> dict:
    """Old collection errors may contain secrets; status never echoes them."""
    return {**_safe_failure_record(run), "outcome": seen_outcome(run)}


def _safe_failure_record(run: dict) -> dict:
    """Log readers share status's boundary, including offline reader snapshots."""
    record = dict(run)
    if run.get("failed_source"):
        failure = next((row for row in run.get("source_failures", []) if row["source"] == run["failed_source"]), run)
        record["error"] = _safe_read_error(run["failed_source"], run.get("error", ""),
                                           code=failure.get("code", ""), next_command=failure.get("next_command", ""))
    if run.get("source_failures"):
        record["source_failures"] = [_safe_source_failure(row) for row in run["source_failures"]]
    return record


def _safe_source_failure(failure: dict) -> dict:
    """Rebuild the whole saved diagnostic, including its structured fields."""
    name, code = failure["source"], failure.get("code", "")
    if code in CREDENTIAL_FAILURES:
        return _credential_failure(name, code, next_command=failure.get("next_command", ""))
    return {"source": name, "error": _safe_read_error(name, failure.get("error", ""))}


def notebook_zone(config: dict):
    """The notebook's own timezone (schedule.timezone), UTC until one is saved."""
    saved_zone = config.get("schedule", {}).get("timezone", "")
    return ZoneInfo(saved_zone) if saved_zone else timezone.utc


def notebook_today(root: Path) -> date:
    """Calendar dates on pages and in daily decisions use the notebook's zone."""
    return now().astimezone(notebook_zone(read_config(root))).date()


def wechat_reviews(logs):
    """Latest review per task in these newest-first logs, including repairs after a refusal."""
    latest = {}
    for row in logs:
        if row.get("wechat_review") and row["outcome"] in ("completed", "parked", "refused"):
            latest.setdefault(row.get("task_id") or row["id"], row)
    if not latest:
        return {}
    checks = [row["wechat_review"] for row in latest.values()]
    return {"reviewed": len(checks),
            "passed": sum(check["verdict"] == "pass" for check in checks),
            "retention": sum(check["verdict"] == "retention" for check in checks),
            "missing_guidance": sum(check.get("guidance") is False for check in checks),
            "insufficient": sum(check["verdict"] == "insufficient" for check in checks),
            "unavailable": sum(check["unavailable"] for check in checks),
            "unsupported": sum(check["unsupported"] for check in checks),
            "parked": sum(row["outcome"] == "parked" for row in latest.values())}


def runs_today(logs: list[dict], zone) -> tuple:
    """(today in the notebook's zone, the runs that started today): the day status and the daily cap count in."""
    today = now().astimezone(zone).date()
    return today, [record for record in logs
                   if datetime.fromisoformat(record["started_at"]).astimezone(zone).date() == today]


def _mailbox_lines(root: Path) -> dict:
    from .mail_history import left_in_words
    from .item_results import TRIES, counts
    sources = subscriptions(root)
    lines = {}
    for kind in MAIL_KINDS:
        state, fix = mailbox_state(kind, sources.get(kind, {}), root=root)
        lines[kind] = f"{state}: {fix}" if fix else state
        if left := left_in_words(root, kind):
            lines[kind] += f". Old mail still unread: {left}; each night reads on, co rem catchup does it now"
        found = counts(root, kind)
        if found.get("waiting"):
            lines[kind] += f". {found['waiting']} read without a result, read again in the next round"
        if found.get("no_result"):
            lines[kind] += f". {found['no_result']} read {TRIES} times without a result"
    return lines



# How long a connected mailbox or chat may bring nothing new before Today says so. The round reads them every
# night, so two quiet days is not cadence but a stall: 2026-11-29 (#3524) Gmail and WeChat brought nothing for
# six days while Today said nothing, and the owner found it himself.
STALE_SOURCE_DAYS = 2


def _session_import_issue(name, sub, progress, errors):
    from .source import session_paths
    row = {"source": name, "kind": sub["kind"], "fix": "session_import", "days": 0}
    error = errors.get(name)
    if error:
        return {**row, "error": error}
    if not sub.get("root"):
        return None
    directory = Path(sub["root"])
    if directory.is_symlink() or not directory.is_dir():
        return None
    moment = now()
    cutoff = moment - timedelta(days=STALE_SOURCE_DAYS)
    last = progress.get("advanced_at", {}).get(name) or sub.get("consented_at")
    if last and timestamp(last) > cutoff:
        return None
    files = progress.get("files", {})
    # Format-5 notebooks predating advanced_at still have each imported file's mtime.
    if not progress.get("advanced_at", {}).get(name) and any(
            path.startswith(str(directory) + os.sep) and entry.get("mtime_ns", 0) > cutoff.timestamp() * 1e9
            for path, entry in files.items()):
        return None
    start = moment - timedelta(days=progress.get("settings", {}).get("days", 180))
    for path in session_paths(directory, sub["kind"]):
        if path.is_symlink() or not path.is_file():
            continue
        stat = path.stat()
        old = files.get(str(path), {})
        if start.timestamp() <= stat.st_mtime <= cutoff.timestamp() and (
                old.get("size"), old.get("mtime_ns")) != (stat.st_size, stat.st_mtime_ns):
            return {**row, "last": last, "days": (moment - datetime.fromtimestamp(stat.st_mtime, timezone.utc)).days}
    return None


def stale_sources(root: Path, logs: list[dict] | None = None) -> list[dict]:
    """Session imports, mail headers and chat batches each have their own evidence."""
    headers = read_json(state_path(root, "mail/headers.json"), {})
    logs = run_logs(root) if logs is None else logs
    held = read_json(state_path(root, "round-held.json"), {}).get("reason", "")
    rows = []
    session_progress = None
    for name, source in subscriptions(root).items():
        if source.get("kind") not in READABLE or source.get("unsubscribed") or not source.get("enabled") or not source.get("consented"):
            continue
        if source["kind"] in KINDS:
            if session_progress is None:
                session_progress = read_json(state_path(root, "sessions.json"), {})
                import_errors = read_json(state_path(root, "session-import-errors.json"), {})
            if issue := _session_import_issue(name, source, session_progress, import_errors):
                rows.append(issue)
            continue
        last, failure = None, None
        for run in logs:  # newest first
            counts = {**(run.get("items_by_source") or {}), **((run.get("batch") or {}).get("items_by_source") or {})}
            if counts.get(name):
                last = run["started_at"]
                break
            if failure is None:
                failure = next((row for row in run.get("source_failures") or [] if row.get("source") == name), None)
        if source["kind"] in MAIL_KINDS:
            last = headers.get(name, {}).get("through") or last
        since = last or source.get("consented_at") or source.get("since")
        if not since:
            continue
        quiet = now() - timestamp(since)
        if quiet < timedelta(days=STALE_SOURCE_DAYS):
            continue
        error = str(failure.get("error", ""))[:200] if failure else ""
        rows.append({"source": name, "kind": source["kind"], "last": last, "days": quiet.days,
                     **({"error": error} if error else {}), **({"held": held} if held else {}),
                     **_owner_fix(source["kind"], error)})
    return rows


# A read failure only the owner can clear, by what the error says, and the fixed fix Today's button starts
# (rem.coverage.FIX_COMMANDS, through the existing /rem/source-fix route): never a command from the page.
_SIGN_IN = ("401", "403", "invalid_grant", "unauthorized", "unauthenticated", "expired", "credential", "co auth",
            "reconnect", "not connected", "consent")


def _owner_fix(kind: str, error: str) -> dict:
    from .coverage import FIX_COMMANDS
    words = error.casefold()
    fix = (f"{kind}_auth" if kind in MAIL_KINDS and any(sign in words for sign in _SIGN_IN)
           else "key_capture" if kind == "wechat" and "key" in words else "")
    return {"fix": fix, "command": FIX_COMMANDS[fix]} if fix else {}

CAP_LIMIT = "Daily runner-attempt limit reached"


def daily_cap(root: Path) -> dict:
    """The day's runner attempts: used, left, and when the count starts again.

    The day is the notebook's own (schedule.timezone), the same day `status`
    counts in, so the reset named here is the one the cap will actually honour.
    """
    config, today = read_config(root), notebook_today(root)
    zone = notebook_zone(config)
    midnight = datetime.fromisoformat(today.isoformat()).replace(tzinfo=zone) + timedelta(days=1)
    from .catchup import limit_runs
    runs = limit_runs(root, run_logs(root), zone)
    translation_attempts = sum(row.get("runner_attempts", 0) for row in runs if row.get("phase") in ("daily-translation", "translate"))
    limit = config["limits"]["runner_calls_per_day"]
    used = sum(row.get("runner_attempts", 0) for row in runs) - translation_attempts
    resets = midnight.isoformat(timespec="minutes")
    return {"used": used, "limit": limit, "remaining": max(0, limit - used), "resets_at": resets,
            "note": (f"{max(0, limit - used)} of {limit} runner attempts left today; the count resets "
                     f"{resets}. limits.runner_calls_per_day sets it")}


def _quota_status(config: dict, logs: list[dict]) -> dict:
    from . import quota
    meter = next((reading for run in logs for key in ("after", "before")
                  if "used_percent" in (reading := (run.get("quota") or {}).get(key) or {})
                  and reading.get("resets_at", 0) > now().timestamp()),
                 {"unknown": "No saved quota reading for the current window"})
    if config.get("runner") != "codex":
        meter = {"unknown": f"the {config.get('runner')} runner has no quota meter"}
    spent = quota.points_spent(logs, meter)
    limits = config["limits"]
    if "unknown" in meter:
        # Short: status lines stay within 80 columns, and the page's one Next names the root.
        week = "unknown; pages still run, within the daily call cap"
    else:
        zone = ZoneInfo(config["schedule"]["timezone"]) if config["schedule"]["timezone"] else timezone.utc
        resets = datetime.fromtimestamp(meter["resets_at"], zone).strftime("%a %d %b %H:%M")
        # A reading need not name its plan (an older recorder, a test meter); status must still print.
        on_plan = f" on {meter['plan']}" if meter.get("plan") else ""
        week = f"{meter['used_percent']}% used{on_plan} (last recorded); resets {resets}"
    # Sentences first for people; the same numbers stay structured for --json.
    return {"codex_week": week,
            "investigation_this_week": (f"{spent} of {limits['investigation_quota_points']} points; "
                                        f"nothing starts once the week is at {limits['quota_floor_percent']}%"),
            "quota": meter, "investigation_quota": {
        "spent_points": spent, "budget_points": limits["investigation_quota_points"],
        "floor_percent": limits["quota_floor_percent"]}}


# Whose account the model is called through, per runner. The line said "your
# own Codex login" whatever the runner was, so a user approving Claude Code
# was told their mail would go somewhere it would not.
MODEL_ROUTE = {
    "codex": "through your own Codex login (no API key, no OpenOnion server)",
    "claude-code": "through your own Claude Code login (no API key, no OpenOnion server)",
    "antigravity": "through your own Antigravity login, your Google account (no API key, no OpenOnion server)",
    "coai": "through ConnectOnion's own agent loop: a co/ model goes through OpenOnion's "
            "server on your OpenOnion account, any other model through your own provider key",
}


def offered_mailboxes(root: Path, *, mail=()) -> list[str]:
    """Connected mailboxes the round does not read and the owner never removed: `start` offers them (#1974)."""
    sources = subscriptions(root)
    return [kind for kind in MAIL_KINDS if mail_available(kind)
            and (not mail or kind in mail)
            and not sources.get(kind, {}).get("enabled") and not sources.get(kind, {}).get("unsubscribed")]


def consent_summary(root: Path, *, mail=()) -> dict:
    """Source access and schedule; init's --mail scopes new mailbox approval.

    Without --mail, keep the summary identical so existing fingerprints match.
    """
    from .runner import CONFINEMENT
    config = read_config(root)
    sources = {}
    offered = offered_mailboxes(root, mail=mail)
    for name, source in subscriptions(root).items():
        if source.get("adapter") == "deferred":
            state = "not implemented yet"
        elif (mail and source.get("kind") in MAIL_KINDS and source["kind"] not in mail
              and mail_available(source["kind"])):
            state = "connected; not selected (--mail)"
            if source.get("enabled") and source.get("consented"):
                state += "; existing daily subscription kept"
        elif name in offered:
            state = ("connected; read from now on if you approve (automated senders skipped). "
                     f"Keep it out with co rem sources remove {name}")
        elif source.get("kind") in MAIL_KINDS and source.get("adapter", "available") != "available":
            state = source["adapter"]          # not connected: say how, not "unsubscribed" (#2752)
        elif not source.get("enabled"):
            state = "unsubscribed"
        elif source.get("kind") in KINDS:
            state = "will be read" if Path(source["root"]).is_dir() else "directory missing"
        elif source.get("kind") in MAIL_KINDS:
            state = "will be read (automated senders skipped)" if source.get("adapter") == "available" else source["adapter"]
        elif source.get("kind") in CHAT_KINDS:
            chats = source.get("chats") or []
            state = (f"will read {len(chats)} chat(s), both sides, the agent's own replies left out"
                     if source.get("adapter") == "available" else source["adapter"])
        else:
            state = "waiting"
        sources[name] = {"state": state, "root": source.get("root"), "project": source.get("project"),
                         "since": source.get("since")}
        if source.get("kind") in CHAT_KINDS:
            sources[name]["chats"] = source.get("chats") or []
    return {"root": str(root), "sources": sources, "runner": config["runner"], "model": config["model"],
            "model_receives": "the new session messages plus the notebook pages it reads, "
                              + MODEL_ROUTE[config["runner"]],
            "model_permissions": CONFINEMENT[config["runner"]],
            "schedule": config["schedule"], "limits": config["limits"],
            # RunAtLoad is off (schedule.py): a login runs nothing; a slot missed
            # while asleep runs once at the next five-minute tick.
            "background": background_summary(config)}


def background_summary(config: dict) -> str:
    """The schedule the owner approves, shared by text and JSON consent.

    The macOS text is part of summary_fingerprint: changing it would ask every
    Mac notebook to approve again at its next start, so it stays word for word.
    """
    if sys.platform == "darwin":
        return ("Codex Scheduled for Codex notebooks on a Mac with the desktop app; "
                "otherwise launchd on macOS. Keep the computer awake; a small launchd job "
                "opens Codex in the background at each time. co rem stop disables the timer")
    if sys.platform == "linux" and shutil.which("systemctl"):
        return ("systemd user timer; loginctl enable-linger keeps it running while logged out. "
                "Stop: co rem stop")
    return "manual sync or cron; no supported background scheduler. Stop: co rem stop"


def grant_init_sources(root: Path, *, lock_held: bool = False, mail_only: bool = False) -> None:
    """Init grants local sessions and current/future authenticated mail; removal wins.

    `mail_only` is the later-mailbox refresh: a mailbox that authenticated after
    init is covered by that grant, but a coding source the owner subscribed
    afterwards is not, so it must not be consented here (#2858).
    """
    from contextlib import nullcontext
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        sources = subscriptions(root)
        for kind in offered_mailboxes(root):
            sources[kind]["enabled"] = True
        granted = MAIL_KINDS if mail_only else (*KINDS, *MAIL_KINDS)
        for source in sources.values():
            if source.get("kind") in granted and source.get("enabled"):
                source["consented"] = True
                if source.get("kind") in MAIL_KINDS and mail_available(source["kind"]):
                    source["adapter"] = "available"
        write_json(state_path(root, "subscriptions.json"), sources)
        previous = read_json(state_path(root, "consent.json"), {})
        write_json(state_path(root, "consent.json"), {
            **previous, "authorized_at": previous.get("authorized_at") or now().isoformat(),
            "granted_by": "init", "summary_value": consent_summary(root), "summary": summary_fingerprint(root)})


def refresh_init_mailboxes(root: Path, *, lock_held: bool = False) -> set[str]:
    """Admit newly connected mail before a scheduled read, without asking again.

    Returns the source names it admitted, so the caller can tell this mailbox's
    own arrival from a change the owner never approved.
    """
    agreed = read_json(state_path(root, "consent.json"), {})
    if agreed.get("granted_by") != "init":
        return set()
    sources = subscriptions(root)
    admitted = {name for name, source in sources.items()
                if source.get("kind") in MAIL_KINDS and mail_available(source["kind"])
                and not source.get("unsubscribed")
                and (not source.get("enabled") or not source.get("consented")
                     or source.get("adapter") != "available")}
    if not admitted:
        return set()
    grant_init_sources(root, lock_held=lock_held, mail_only=True)
    return admitted


def _consent_without_new_mail(summary: dict, previous: dict, admitted: set[str]) -> dict:
    """`summary` with the mailboxes init already covers put back to what was approved.

    A mailbox that authenticated after init is covered by init's grant of future
    mail (#1946), so its own arrival is not a change. Everything else in the
    summary still is: `grant_init_sources` used to replace the whole fingerprint
    before this check ran, which approved an unrelated source, runner, model or
    schedule change along with the mailbox (#2858).
    """
    sources = dict(summary.get("sources") or {})
    approved = previous.get("sources") or {}
    for name in admitted:
        if name in approved:
            sources[name] = approved[name]
        else:
            sources.pop(name, None)
    return {**summary, "sources": sources}


def _consent_changes(previous: dict, current: dict, prefix='') -> list[str]:
    changes = []
    for key in sorted(previous.keys() | current.keys()):
        before, after = previous.get(key), current.get(key)
        field = prefix + key
        if isinstance(before, dict) and isinstance(after, dict):
            changes.extend(_consent_changes(before, after, field + '.'))
        elif before != after:
            changes.append(f'{field}: {json.dumps(before, ensure_ascii=False)} → {json.dumps(after, ensure_ascii=False)}')
    return changes


def ensure_consent(root: Path, *, confirm, mail=(), report_unchanged=False) -> bool:
    """Approve init/start sources; --mail limits new approvals, never revokes prior consent."""
    first = not state_path(root, "consent.json").is_file()
    agreed = read_json(state_path(root, "consent.json"), {}) if not first else {}
    # Admitting a mailbox that authenticated after init must not also approve a
    # source, runner, model or schedule the owner never saw (#2858), so read the
    # approved summary before the refresh rewrites it.
    admitted = refresh_init_mailboxes(root)
    # A source subscribed after the first start -- a mailbox, a WhatsApp chat --
    # has not been agreed to. Asking only the first time meant it could never be
    # read; asking again whenever one is waiting means it is read only once shown.
    waiting = [name for name, source in subscriptions(root).items()
               if source.get("enabled") and not source.get("consented") and source.get("kind") in READABLE
               and (not mail or source["kind"] not in MAIL_KINDS or source["kind"] in mail)]
    # A connected mailbox init did not subscribe (notebooks before #1946) is
    # offered, never switched on unasked: it is read only if this is approved.
    offered = offered_mailboxes(root, mail=mail)
    waiting += offered
    # The same holds for everything else the summary shows. A consent recorded
    # before the summary was, has no fingerprint and is asked for once more.
    agreed_summary = agreed.get("summary_value") if isinstance(agreed, dict) else None
    summary = consent_summary(root, mail=mail)
    changed = not first and (
        agreed_summary is None
        or agreed_summary != _consent_without_new_mail(summary, agreed_summary, admitted))
    if first or waiting or changed:
        if agreed_summary is not None:
            summary = {**summary, 'changes': _consent_changes(agreed_summary, summary)}
        if not confirm(summary):
            return False
        subscribe_read_mail(root, offered)
        approve_sources(root, mail=mail)
    elif report_unchanged:
        return confirm(summary)
    return True


def start(root: Path, *, confirm, scheduler, runner=None, run_first_batch: bool = True,
          history_progress=None, mail=(), report_unchanged=False) -> dict:
    """Prepare what is missing, confirm access once, install the clock, run the first batch.

    `confirm` receives the summary and returns True to proceed. Declining leaves
    every source body unread and installs nothing. A repeated start re-applies
    the schedule but does not ask again and does not repeat the initial batch.
    """
    root = root.resolve()
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        prepare(root)
        validate(read_config(root))
    first = not state_path(root, "consent.json").is_file()
    if not ensure_consent(root, confirm=confirm, mail=mail, report_unchanged=report_unchanged):
        return {"started": False, "consented": False, "first_batch": None}
    # The first batch runs before the clock is installed: loading a launchd job
    # fires its run-at-load batch immediately, and two batches would race for the
    # notebook lock, with the one the user is watching likely to lose.
    first_batch = run_sync(root, runner=runner) if first and run_first_batch else None
    from .codex_history import archive_history
    history = archive_history(root, progress=history_progress) if read_config(root)["runner"] == "codex" else {}
    # A rejected migration must keep the existing worker state and its clock.
    installed = scheduler.install(root, read_config(root))
    # Nothing is owed at install: the slot that has already passed today belongs
    # to before the clock existed. The next saved time is the first one served.
    previous = worker_state(root)
    served = latest_slot(read_config(root), now())
    previous.pop("waiting_for", None)
    write_json(state_path(root, "worker.json"), {**previous, "enabled": True, **installed,
                                                 "installed_at": now().isoformat(), "stopped_at": None,
                                                 "last_scheduled_slot": previous.get("last_scheduled_slot")
                                                                        or (served.isoformat() if served else None)})
    return {"started": True, "consented": True, "first_batch": first_batch, **installed,
            "codex_history": history}


def stop(root: Path, *, scheduler) -> dict:
    """Turn the clock off and remember that; content, consent and manual sync stay.

    No notebook lock here: the batch the job itself started may be holding it.
    The native timer must acknowledge its pause before the worker is marked
    disabled. An existing native model turn can still finish.
    """
    root = root.resolve()
    scheduler.uninstall(root)
    if sys.platform == "darwin":
        from .codex_schedule import CodexNative
        from .schedule import Launchd
        for other in (CodexNative(), Launchd()):
            if not isinstance(scheduler, type(other)) and other.installed(root):
                other.uninstall(root)
    state = {**worker_state(root), "enabled": False, "stopped_at": now().isoformat()}
    write_json(state_path(root, "worker.json"), state)
    return state


def _selected_sources(root: Path, selector: str) -> dict:
    sources = subscriptions(root)
    if selector:
        if selector not in sources or not sources[selector].get("enabled"):
            raise RemError("Requested subscription is missing or disabled")
        sources = {selector: sources[selector]}
        if sources[selector].get("adapter") == "deferred":
            raise RemError("This source adapter is deferred to a later milestone")
    return {name: source for name, source in sources.items()
            if source.get("enabled") and source.get("kind") in READABLE}


PAGES_PER_BATCH = 5


def _hold_for_refused(root: Path, result: dict, items: list[dict]) -> None:
    from .refusals import forget_refusal, material_sources, remember_refusal
    from .leads import held_wechat_material
    book = Notebook(root)
    for row in result.get("refusals", []):
        material = held_wechat_material(book, row["record"], items)
        remember_refusal(root, row["record"], material_sources(material), "; ".join(row["errors"]),
                         stage="maintain", material=material)
    for page in result.get("changed", []):
        forget_refusal(root, page, material_sources(held_wechat_material(book, page, items)))


def _rotated(selected: dict, last: str) -> dict:
    """The sources in order, starting after the one the last batch read.

    A batch reads one source, the first with anything new, and Codex always
    had 40 items: in 26 syncs claude-code, gmail and outlook were never read
    and had no cursor, while Codex worked through a two-month backlog
    (2026-10-10..15)."""
    names = list(selected)
    start = names.index(last) + 1 if last in names else 0
    return {name: selected[name] for name in names[start:] + names[:start]}


def _maintain_pages(root: Path, items: list[dict], config: dict, kind: str, leads: list[str],
                    say=None, *, runner=None, on_page=None, on_start=None, unanswered=None) -> dict:
    """Update each page the material concerns in its own turn, and keep going when one fails.

    One turn over the whole notebook edited eight pages at once, spent twenty
    minutes deciding and rewriting, and timed out with nothing saved -- twice,
    on the same real batch. A page per turn is small enough to finish, and a
    refusal costs that page, not the batch.

    `unanswered(changed, answers, material)` lists the mails and messages no page has used so
    far; the last page's turn is asked about them (item_results.py).

    Caller holds the maintenance lock.
    """
    from .daily import outcome_line
    from .leads import remember_no_change
    from .page_review import shrinkage
    from .runner import RunFailed, WorkspaceUnavailable, run_stage
    execute = runner or run_stage
    notebook = Notebook(root)
    usage, changed, refusals, reviews, sizes, growth, quotes, answers = {}, [], [], [], [], {}, {}, []
    say = say or (lambda text: None)
    for record in leads:
        material = [item for item in items if item.get("role") != "page" and
                    (not item.get("feedback_revision") or record in item.get("feedback_pending_targets", []))]
        before = notebook.read(record)
        if kind == "wechat":
            from .leads import wechat_page_material
            material = wechat_page_material(record, before, material)
        page_items = [{"role": "page", "record": record, "source": "investigation:page", "one_page": True,
                       "timestamp": now().isoformat(),
                       "text": f"The page as it stands, at {record}. Add what the material says about its "
                               f"subject; keep what is right. Cite only source ids that are on this page or in "
                               f"the material; never make one up:\n\n{before}"}, *material]
        if unanswered and (record == leads[-1] or kind == "wechat"):
            page_items[0]["unanswered"] = unanswered(changed, answers, material)
        try:
            if on_start:
                on_start(record)
            # Trusted custom callbacks keep their material-first convention;
            # each call still names one explicit target page.
            supplied = page_items if execute is run_stage else [*material, page_items[0]]
            options = {"stage": "maintain", "maintenance_lock_held": True} if execute is run_stage else {}
            result = execute(notebook, supplied, config, kind=kind, **options)
        except WorkspaceUnavailable:
            raise
        except RunFailed as error:
            result = {"usage": error.usage, "refused": str(error), "instructions_chars": error.instructions_chars}
        shrunk = shrinkage(before, notebook.read(record)) if record in result.get("changed", []) else ""
        if shrunk:
            notebook.write(record, before)
            result = {**{key: result.get(key) for key in ("usage", "instructions_chars")},
                      "refused": f"Candidate rejected: {shrunk}"}
        # A refused turn cost the same instructions and left the page at its size (#2016).
        sizes += [result["instructions_chars"]] if result.get("instructions_chars") else []
        if result.get("refused"):
            growth[record] = [len(before), len(before)]
            refusals.append({"record": record, "errors": [result["refused"][:400]]})
        else:
            changed += result.get("changed", [])
            reviews += result.get("review_candidates", [])
            answers += result.get("item_answers", [])
            if result.get("page_chars"):
                growth[record] = result["page_chars"]
            for key, rows in (result.get("quotes") or {}).items():
                quotes.setdefault(key, []).extend({**row, "record": record} for row in rows)
            remember_no_change(root, record, record not in changed)
        if on_page:
            on_page(record, result)
        # Each page's outcome as it finishes; it was only in the dump at the end (#2044).
        say(outcome_line({"page": record, "outcome": "refused", "why": result["refused"]} if result.get("refused")
                         else {"page": record, "outcome": "accepted" if record in changed else "nothing_new"}))
        for key, value in (result.get("usage") or {}).items():
            usage[key] = usage.get(key, 0) + value
    return {"usage": usage or None, "changed": sorted(set(changed)), "refused": len(refusals),
            "refusals": refusals, "report": f"{len(leads)} pages worked one at a time",
            "review_candidates": reviews[:2], "item_answers": answers,
            # The largest one-page turn: the 15k ceiling is per turn (#1959).
            "instructions_chars": max(sizes) if sizes else None,
            "page_chars": growth, **({"quotes": quotes} if quotes else {})}


def run_sync(root: Path, *, source: str = "", with_person: str = "", dry_run: bool = False,
             scheduled: bool = False, all_pending: bool = False, runner=None, extractor=None,
             on_batch=None, say=None) -> dict | None:
    """One bounded batch; caller must have recorded explicit source consent.

    `scheduled` is what the background tick passes: run only if a saved time has
    come due since the last scheduled batch, otherwise return None at once, with
    no lock taken and nothing read. Stopped notebooks tick to nothing.

    `all_pending` is the backfill: batch after batch, oldest material first,
    until nothing is pending or the day's runner attempts are spent. It once
    ignored the cap as "user-initiated", and on a real notebook ran 60 attempts
    against a cap of 30 in 37 silent minutes (#1957): typed by hand is not the
    same as watched. A failed batch stops it too. `on_batch(n, record)` is
    called as each batch finishes, so the caller can show progress and, on
    Ctrl-C, say what finished.
    """
    root = root.resolve()
    # Inspection must win over every execution mode, including recursive backfill.
    if dry_run:
        progress = read_json(state_path(root, "progress.json"), {})
        return {"dry_run": True, "sources": {
            name: (pending_metadata(sub, progress.get(name, {})) if sub.get("kind") in KINDS
                   else {"chats": sub.get("chats") or [], "body_reads": False,
                         "source_available": sub.get("adapter") == "available",
                         **({"collected_messages": sum(s.startswith("wechat:") for s in progress.get("rem_seen_source_ids", [])),
                             "chats_with_progress": len(progress.get(name, {}))}
                            if sub.get("kind") == "wechat" else {})}
                   if sub.get("kind") in CHAT_KINDS else {"candidate_files": None, "message_count": None, "body_reads": False,
                         "source_available": mail_available(sub["kind"]),
                         # With no saved cursor this is where the window starts, not how far reading got:
                         # shown as "Cursor" it read as "mail stopped in August" (#3864).
                         **({"cursor": progress[name]["cursor"]} if progress.get(name, {}).get("cursor")
                            else {"window_start": sub.get("since")})})
            for name, sub in _selected_sources(root, source).items()},
            # `status` said 30/30 while the dry run said nothing of it (#1957).
            "daily_cap": daily_cap(root)}
    if scheduled:
        return run_scheduled(root, lambda: run_sync(
            root, source=source, with_person=with_person, all_pending=all_pending,
            runner=runner, extractor=extractor, on_batch=on_batch, say=say))
    if all_pending:
        records, spent = [], ""
        while True:
            try:
                record = run_sync(root, source=source, with_person=with_person, runner=runner,
                                  extractor=extractor)
            except RemError as error:
                if CAP_LIMIT not in str(error):
                    raise
                spent = str(error)
                break
            if record["outcome"] == "no_change":
                break
            records.append(record)
            if on_batch:
                on_batch(len(records), record)
            if record["outcome"] != "completed" or not record["items"]:
                break
        outcome = ("budget_exhausted" if spent else "caught_up" if not records
                   or records[-1]["outcome"] == "completed" else records[-1]["outcome"])
        failures = {row["source"]: row for record in records for row in record.get("source_failures", [])}
        if failures and outcome == "caught_up":
            outcome = "completed"
        return {"outcome": outcome, **({"reason": spent} if spent else {}),
                **({"source_failures": list(failures.values()),
                    "warning": "Source read failed: " + ", ".join(failures)} if failures else {}),
                "batches": len(records), "items": sum(r["items"] for r in records),
                "changed": sorted({path for r in records for path in r.get("changed", [])}),
                "usage": {key: sum((r.get("usage") or {}).get(key, 0) for r in records)
                          for key in ("input_tokens", "output_tokens", "cached_input_tokens")},
                "runs": [r["id"] for r in records]}
    if not state_path(root, "consent.json").is_file():
        raise RemError("Source access is not authorized yet; run `co rem start` to review and confirm it")
    from .sessions import import_sessions
    # Inside the sync's own lock: waiting for it here made a second sync sit for
    # the write wait and then run, instead of saying at once that co rem is busy.
    with maintenance_lock(root), _terminate_as_interrupt():
        from .native import refuse_pending
        refuse_pending(root)
        refresh_init_mailboxes(root, lock_held=True)
        sessions = import_sessions(root, consented_only=True, lock_held=True)
        config = validate(read_config(root))
        abandon_stale_runs(root)
        # An upgraded notebook is tidied by its first sync, before anything reads it (#1999).
        from .tidy import tidy
        tidied = tidy(root, lock_held=True)
        selected = _selected_sources(root, source)
        progress = read_json(state_path(root, "progress.json"), {})
        if not isinstance(progress, dict):
            raise RemError("Invalid source progress; preserve it for diagnosis")
        record = _sync_locked(root, selected, progress, config, runner, extractor,
                              with_person=with_person, include_local=not source, say=say)
        record = {**record, "sessions": sessions}
        archive = (_resume_archive(root, say) if isinstance(record, dict)
                   and record.get("outcome") != "failed" else None)
        record = {**record, "mail_archive": archive} if archive else record
        if isinstance(record, dict):
            # The index the table and thread views read (#2067): after everything this
            # sync wrote, still under the lock, and reported rather than fatal.
            from .store import refresh_safely
            record = {**record, "store": refresh_safely(root)}
            from .people_basics import refresh as refresh_basics
            record["basics_changed"] = refresh_basics(root)
        return {**record, "tidied": tidied} if tidied and isinstance(record, dict) else record


def _resume_archive(root: Path, say=None) -> dict | None:
    """A stalled init mail archive continues in the sync, for a bounded time (#2035).

    Only `init` ever resumed it, so on the 1.9.0a6 acceptance notebook every
    investigation for a day asked the mail servers instead. Only enabled,
    approved mailboxes are read; one that will not open is reported, not guessed.
    """
    state = archive_state(root, now=now())
    if not state or not state["stalled"]:
        return None
    sources, clients = subscriptions(root), {}
    for kind in MAIL_KINDS:
        source = sources.get(kind, {})
        if (source.get("enabled") and source.get("consented")
                and not source.get("unsubscribed") and mail_available(kind)):
            try:
                clients[kind] = mail_client(kind)
            except Exception:  # resume_stalled names the mailbox it could not open
                clients[kind] = None
    return resume_stalled(root, clients, now=lambda: now(), say=say)


@contextmanager
def _terminate_as_interrupt():
    """`launchctl bootout` (and `co rem stop`) end a running batch with SIGTERM.

    Left to the default action the process dies mid-write and the run record
    stays "running" forever. Raising KeyboardInterrupt instead routes SIGTERM
    through the same path as Ctrl-C: the record is closed as interrupted, the
    checkpoint is not advanced. Only the main thread may own signal handlers.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.getsignal(signal.SIGTERM)

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)



def _http_reason(status: int, text: str = "") -> str:
    """Only recognized diagnostic phrases may come from a provider response."""
    from http.client import responses
    reasons = ("Backend Error", "Internal Server Error", "Internal server error", "Invalid Credentials",
               "Rate Limit Exceeded", "User Rate Limit Exceeded", "Quota exceeded",
               "Insufficient Permission", "Forbidden", "Not Found", "Bad Request", "Service Unavailable")
    return next((reason for reason in (*reasons, responses.get(status, "HTTP request failed"))
                 if text == reason or text.startswith(reason + " ")),
                responses.get(status, "HTTP request failed"))


# Provider messages are never diagnostic data: even a typed credential error
# can contain response bodies or tokens. Only these codes and fixed commands
# cross the collection boundary. Unknown codes fall back to the class name.
CREDENTIAL_FAILURES = {
    "reauth_required": ("{provider} authorization expired or was revoked.", "auth"),
    "broker_auth_failed": ("OpenOnion authentication failed while refreshing provider access.", "co auth"),
    "record_changed": ("The selected credential record changed during this operation.", "co status"),
    "invalid_response": ("Authorization service returned invalid credentials; saved record kept.", "co status"),
    "permission_denied": ("{provider} permission denied for this operation.", "auth"),
    "provider_unavailable": ("Authorization service could not refresh credentials.", "co status"),
    "network_error": ("Cannot reach the authorization service; saved credentials kept.", "co status"),
    "not_configured": ("{provider} account not connected.", "auth"),
    "incomplete_record": ("Local {provider} credential record is incomplete.", "auth"),
}


def _saved_recovery(command: str, fallback: str) -> str:
    """A saved structured command may select a file; it cannot add operations."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return fallback
    if (len(parts) >= 4 and parts[:2] == ["co", "--env-file"] and Path(parts[2]).is_absolute()
            and not any(char in parts[2] for char in "\r\n\0") and ["co", *parts[3:]] == shlex.split(fallback)):
        return shlex.join(parts)
    return fallback


def _credential_failure(name: str, code: str, *, scoped: bool = False, next_command: str = "") -> dict:
    """Build recovery from an allowlisted code, never from exception text."""
    message, command = CREDENTIAL_FAILURES[code]
    provider = "Google" if name == "gmail" else "Microsoft"
    if command == "auth":
        command = f"co auth {provider.lower()}"
    if scoped:
        from ..environment import selected_command
        command = selected_command(command)
    elif next_command:
        command = _saved_recovery(next_command, command)
    return {"source": name, "code": code, "next_command": command,
            "error": f"{name.title()} read failed: [{code}] {message.format(provider=provider)} Next: {command}"}


def _safe_read_error(name: str, error: str, *, code: str = "", next_command: str = "") -> str:
    """Rebuild credential sentences; redact arbitrary pre-upgrade text."""
    prefix = f"{name.title()} read failed"
    if code in CREDENTIAL_FAILURES:
        return _credential_failure(name, code, next_command=next_command)["error"]
    credential = re.match(re.escape(prefix) + r": \[([a-z_]+)\]", error)
    if credential:
        code = credential[1]
        return (_credential_failure(name, code)["error"] if code in CREDENTIAL_FAILURES
                else f"{prefix}: ProviderCredentialError")
    match = re.match(re.escape(prefix) + r": ([A-Za-z_][A-Za-z0-9_]{0,79})(?: (\d{3})\b)?(?= |$)", error)
    if not match:
        return prefix
    detail = match[1]
    if match[2]:
        detail += f" {match[2]} {_http_reason(int(match[2]), error[match.end():].lstrip())}"
    return f"{prefix}: {detail}"


def _collection_failure(name: str, error: Exception) -> dict:
    """Only structured recovery, an HTTP status or the exception class may reach the notebook."""
    from .mail import error_status
    status = error_status(error)
    # `provider_unavailable` with a status is the mail server's own answer (Graph 429, 500),
    # not the sign-in service failing: `co status` has nothing to say about it (#2876).
    if isinstance(error, ProviderCredentialError) and error.code in CREDENTIAL_FAILURES:
        if error.code != "provider_unavailable" or error.status is None:
            return _credential_failure(name, error.code, scoped=True)
    detail = f"HTTP {status} {_http_reason(status)}" if status is not None else type(error).__name__
    return {"source": name, "error": f"{name.title()} read failed: {detail}"}


def _record_source_read(root: Path, name: str, error: str = "", *, dropped_missing: int = 0, failure: dict | None = None) -> None:
    reads = read_json(state_path(root, "source_reads.json"), {})
    failure = failure or {}
    safe = _safe_read_error(name, error, code=failure.get("code", ""), next_command=failure.get("next_command", "")) if error else ""
    credential = re.match(re.escape(f"{name.title()} read failed: ") + r"\[([a-z_]+)\]", safe)
    fields = _credential_failure(name, credential[1], next_command=failure.get("next_command", "")) if credential else {}
    previous = reads.get(name) or {}
    # The last read that worked, kept through failures so status can say how old it is.
    good = now().isoformat() if not safe else previous.get("ok_at") or (previous.get("at") if previous and not previous.get("error") else None)
    reads[name] = {"at": now().isoformat(), "error": safe, "dropped_missing": dropped_missing,
                   **({"ok_at": good} if good else {}),
                   **{key: fields[key] for key in ("code", "next_command") if key in fields}}
    write_json(state_path(root, "source_reads.json"), reads)


def prepare_sync(root, selected, progress, config, runner=None, *, with_person="", include_local=True):
    """Collect and route one batch once, stopping before its first model call."""
    from .extract import NOTHING, extraction_instructions, extraction_item, run_extract
    from .runner import maintenance_instructions, run_stage

    started = now()
    items, updated, seen, counts, unrecognised = [], dict(progress), set(), {}, {}
    source_skips, source_failures, sources_read, dropped_missing = [], [], [], {}
    kind = ""   # the one source this batch is drawn from; see the loop below
    again, homes = [], {}  # mails and messages read again, and the page each belongs on (item_results.py)
    from . import item_results
    limits = config["limits"]
    # A batch is gathered against the extraction budget: large, because the
    # extraction pass reads it once. A batch that fits items_per_batch
    # is small enough for the maintainer to read directly and skips extraction.
    # The widest source Skill, so the budget holds whichever source this batch is.
    widest_maintain = max(len(maintenance_instructions(k)) for k in ("", *READABLE))
    maintain_room = limits["input_chars_per_batch"] - widest_maintain - 1000
    if maintain_room <= 0:
        raise RemError("Configured input limit is too small for the maintenance Skill")
    # The largest source Skill, so the budget holds whichever source this batch turns out to be.
    widest = max(len(extraction_instructions(k)) for k in ("", *READABLE))
    remaining = max(limits["extract_chars_per_batch"] - widest - 1000, maintain_room * 2 // 3)
    max_items = limits["extract_items_per_batch"]
    from . import feedback
    from .capture import pending as captured_pending
    processed = progress.get("rem_local_material", [])
    feedback_items, feedback_deferred = feedback.plan(root, progress) if include_local and not with_person else ([], [])
    # Planning can recover an accepted native promotion interrupted before its
    # callback. Carry that persisted receipt into this batch's checkpoint too.
    updated, processed = dict(progress), progress.get("rem_local_material", [])
    local = feedback_items or captured_pending(root, list(set(processed) | set(progress.get("rem_seen_source_ids", []))), max_items, remaining)
    local = [item for item in local if item.get("feedback_revision") or item["source"] not in processed]
    selected_feedback = []
    if not with_person and include_local:
        extraction_room = remaining
        if feedback_items:
            remaining = maintain_room
        page_room = 0
        for item in local:
            size = len(json.dumps(item, ensure_ascii=False))
            target_room = max((len(Notebook(root).read(page)) + 1000
                               for page in item.get("feedback_pending_targets", [])), default=0)
            if len(items) >= max_items or size + max(page_room, target_room) > remaining:
                if item.get("feedback_revision"):
                    feedback_deferred.extend({"source": item["source"], "record": page,
                                              "reason": "Feedback exceeds this batch's input budget"}
                                             for page in item["feedback_pending_targets"])
                    continue
                break
            items.append(item)
            page_room = max(page_room, target_room)
            if item.get("feedback_revision"):
                selected_feedback.append(item)
            seen.add(item["source"])
            remaining -= size
        if feedback_items and not selected_feedback:
            # Oversized feedback remains pending; captures still get their turn.
            remaining = extraction_room
            local = captured_pending(root, list(set(processed) | set(progress.get("rem_seen_source_ids", []))),
                                     max_items, remaining)
            for item in local:
                size = len(json.dumps(item, ensure_ascii=False))
                if len(items) >= max_items or size > remaining:
                    break
                items.append(item)
                seen.add(item["source"])
                remaining -= size
        if items:
            counts["local_material"] = len(items)
            updated["rem_local_material"] = sorted(set(processed) | seen)
    for name, subscription in _rotated(selected, progress.get("rem_last_source", "")).items():
        if items:
            break
        if len(items) >= max_items or remaining <= 0:
            break
        again, homes = [], {}
        try:
            if subscription.get("kind") in item_results.KINDS and not with_person:
                again, homes = item_results.waiting(root, subscription["kind"], max_items // 2, remaining // 2)
            room = remaining - sum(len(json.dumps(item, ensure_ascii=False)) for item in again)
            slots_left = max_items - len(items) - len(again)
            if subscription.get("kind") in MAIL_KINDS:
                try:
                    client = mail_client(subscription["kind"])
                except ProviderCredentialError:
                    raise  # Preserve structured recovery for the collection boundary.
                except ValueError as error:
                    provider = "google" if subscription["kind"] == "gmail" else "microsoft"
                    raise RemError(f"Mailbox configuration could not be loaded; run `co auth {provider}`") from error
                batch = collect_mail(subscription, progress.get(name, {}), slots_left,
                                     room, client, only=with_person)
                # Every header the scan listed, kept for investigations to match locally (#3693).
                from .mail_archive import record_headers
                if batch.listed_window:
                    record_headers(root, subscription["kind"], batch.listed, *batch.listed_window)
                if subscription.get("exclude_automated", True):
                    item_results.passed_over(root, subscription["kind"], [
                        mail for mail in batch.listed if AUTOMATED_SENDER.search(_address(mail.get("from", "")))])
            elif with_person:
                continue  # a person is a mail concept; a coding session has no correspondent
            elif subscription.get("kind") in CHAT_KINDS:
                # One direct chat can need one page turn. Leave later chats
                # unread when they could not get a turn before the checkpoint.
                slots = None
                if subscription["kind"] == "wechat":
                    slots = min(PAGES_PER_BATCH, max(1, daily_cap(root)["remaining"] - 1))
                batch = collect_chat(subscription, progress.get(name, {}), slots_left, room,
                                     max_chats=slots)
            else:
                batch = collect(subscription, progress.get(name, {}), max_items - len(items), remaining)
        except (RemError, OSError, UnicodeError, ProviderCredentialError, RequestError,
                HttpError, GoogleAuthError, HttpLib2Error) as error:
            failure = _collection_failure(name, error)
            source_failures.append(failure)
            _record_source_read(root, name, failure["error"], failure=failure)
            updated["rem_last_source"] = name
            # Rotation survives even if a later model turn fails; source cursors stay put.
            write_json(state_path(root, "progress.json"), {**progress, "rem_last_source": name})
            continue
        sources_read.append(name)
        if batch.dropped_missing:
            dropped_missing[name] = batch.dropped_missing
        _record_source_read(root, name, dropped_missing=batch.dropped_missing)
        source_skips.extend({"source": name, "file": path, "reason": "processed prefix changed"}
                            for path in batch.changed_files)
        if getattr(batch, "unreadable", False):
            unrecognised[name] = batch.unrecognised
        for item in [*again, *batch.items]:
            if item["source"] not in seen:
                items.append(item)
                seen.add(item["source"])
                counts[name] = counts.get(name, 0) + 1
                remaining -= len(json.dumps(item, ensure_ascii=False))
        updated[name] = batch.progress
        # One source per batch. Extraction is read through that source's own
        # Skill -- where its words hide, how its store is laid out, what it has
        # taught us -- and a batch mixing mail with coding sessions would have
        # to be read through both, or through neither. The next batch takes the
        # next source; nothing is skipped, only separated.
        if items:
            kind = subscription.get("kind", name)
            updated["rem_last_source"] = name
            break
    again_ids = {item["source"] for item in again}
    if seen:
        updated["rem_seen_source_ids"] = sorted(set(progress.get("rem_seen_source_ids", [])) | seen)
    if selected_feedback:
        feedback.synchronize(updated, selected_feedback)
    from .runner import worker_effort
    record = {"id": "run_" + uuid.uuid4().hex, "started_at": started.isoformat(),
              "harness": config["runner"], "model": config["model"], "speed": config["speed"],
              "effort": worker_effort(config), "phase": "sync", "sources": list(selected), "items": len(items),
              "runner_attempts": 0, "outcome": "no_change", "usage": None, "changed": [], "refused": 0,
              "extracted": not selected_feedback and len(items) > limits["items_per_batch"],
              # Where the tokens went, kept raw so the cost of a stage, a source or a
              # model can be computed later from the records rather than remembered.
              # Reading only what the user typed fails closed when a client changes its
              # transcript format, and closed is silent. A pass that passed over a pile
              # of user-slot messages it did not recognise says so, by source.
              "unrecognised": unrecognised,
              "source_skips": source_skips, "dropped_missing": dropped_missing,
              **({"failed_source": source_failures[0]["source"], "error": source_failures[0]["error"],
                  "source_failures": source_failures} if source_failures else {}),
              "warning": "; ".join([*(["Source read failed (" + ", ".join(row["source"] for row in source_failures)
                                       + "); source progress preserved; inspect co rem logs"] if source_failures else []),
                                    *(f"{name}: {count} queued messages dropped as missing"
                                      for name, count in dropped_missing.items()),
                                    *(f"{name}: {count} messages in an unfamiliar format were not read"
                                      for name, count in unrecognised.items()),
                                    *([f"{len(source_skips)} changed session file(s) skipped; checkpoints kept; "
                                       "other sessions continue; inspect co rem logs"] if source_skips else [])]),
              "material_remaining": {name: sum(len(rows) for rows in updated[name].get("pending", {}).values())
                                     for name in sources_read if selected[name].get("kind") in MAIL_KINDS},
              "usage_by_stage": {}, "items_by_source": counts,
              "chars_in": sum(len(json.dumps(item, ensure_ascii=False)) for item in items), "seconds": None,
              **({"feedback_deferred": feedback_deferred} if feedback_deferred else {})}
    path = state_path(root, f"runs/{record['id']}.json")
    if not items:
        if source_failures:
            record.update(outcome="completed" if sources_read else "failed", stage="gathering sources",
                          finished_at=now().isoformat(), seconds=round((now() - started).total_seconds(), 2),
                          progress_advanced=any(updated.get(name) != progress.get(name) for name in sources_read))
        if feedback_deferred:
            record.update(outcome="deferred", report="Local feedback remains pending; no eligible page turn")
        write_json(state_path(root, "progress.json"), updated)
        # Nothing new was read and no model ran, so there is no run to list
        # (#1846). Messages passed over in an unfamiliar format are still said.
        if record["warning"] or feedback_deferred:
            write_json(path, record)
        return {"done": True, "record": record}
    from .extract import finished_digest, forget_digest, remember_digest
    digested = finished_digest(root, items, kind) if record["extracted"] else None
    extract_calls = 1 if record["extracted"] and digested is None else 0
    # One call per page the material concerns (#1656): the script finds them,
    # the model updates one at a time. A fake runner in tests keeps the single
    # whole-notebook call. A page that has already read what points at it gets
    # no call at all (#1846).
    leads, current, passed = [], [], []
    if selected_feedback:
        leads = list(dict.fromkeys(page for item in selected_feedback
                                  for page in item["feedback_pending_targets"]))
    elif runner is None or runner is run_stage:
        from .leads import cooling, nothing_new, page_leads, project_writer_pages
        # What was read before without a result goes to its own page first, rested or not.
        homes = {source: page for source, page in {
            **item_results.own_pages(Notebook(root), [item for item in items if item["source"] in again_ids]),
            **homes}.items() if Notebook(root).exists(page)}
        owed = list(dict.fromkeys(homes.values()))
        found = owed + [page for page in page_leads(Notebook(root), items) if page not in owed]
        # The project writer reads coding sessions. Nobody else would put a mail or a chat on that page (#2835).
        writer = [] if kind in item_results.KINDS else project_writer_pages(Notebook(root), found)
        resting = cooling(root, found)
        if kind == "wechat" and resting:
            from .leads import wechat_pages
            direct = wechat_pages(Notebook(root), items)
            resting = [page for page in resting if page not in direct]
        resting = [page for page in resting if page not in owed]
        passed = writer + resting
        current = [lead for lead in found if lead not in passed + owed and nothing_new(Notebook(root), lead, items)]
        leads = [lead for lead in found if lead not in current + passed][:PAGES_PER_BATCH]
        record.update(**({"for_project_writer": writer} if writer else {}), **({"cooling": resting} if resting else {}))
    if current:
        record["up_to_date"] = current
    arrived = items if kind in item_results.KINDS and not selected_feedback else []
    if (current or passed) and not leads:
        if arrived:
            record["item_results"] = item_results.settle(root, kind, arrived, pages=current + passed)
        record.update(outcome="completed", report="Every page this material concerns has already read it, "
                                                  "is written by the project writer, or changed nothing a day ago")
        write_json(state_path(root, "progress.json"), updated)
        forget_digest(root)
        write_json(path, record)
        return {"done": True, "record": record}
    room = daily_cap(root)["remaining"] - extract_calls
    if room < 1:
        cap = daily_cap(root)
        reason = (f"{CAP_LIMIT} ({cap['used']} of {cap['limit']} used today; this batch needs "
                  f"{extract_calls + 1}); source progress was not advanced. The count resets "
                  f"{cap['resets_at']}; to allow more, raise limits.runner_calls_per_day with `co rem config`")
        # Recorded, so the logs the refusal points at show it (#1957). No
        # attempts are charged: nothing was read into a model.
        record.update(outcome="refused", reason=reason, finished_at=now().isoformat())
        write_json(path, record)
        raise RemError(reason)
    if selected_feedback:
        deferred_targets = leads[min(room, PAGES_PER_BATCH):]
        leads = leads[:PAGES_PER_BATCH]
        if deferred_targets:
            record.setdefault("feedback_deferred", []).extend(
                {"record": page, "reason": "Page or daily runner budget reached"} for page in deferred_targets)
    leads = leads[:room]
    attempts = extract_calls + (len(leads) or 1)
    return {"done": False, "items": items, "updated": updated, "record": record, "kind": kind,
            "leads": leads, "current": current, "passed": passed, "digested": digested,
            "selected_feedback": selected_feedback, "attempts": attempts, "room": room, "local": local,
            "arrived": arrived}


def _sync_locked(root, selected, progress, config, runner, extractor=None, *,
                 with_person="", include_local=True, say=None):
    from .extract import NOTHING, extraction_item, kept_nothing, run_extract, forget_digest, remember_digest
    from . import item_results
    from .runner import run_stage
    from .leads import project_writer_pages
    from . import feedback
    task = prepare_sync(root, selected, progress, config, runner, with_person=with_person, include_local=include_local)
    if task["done"]:
        return task["record"]
    items, updated, record, kind = (task[key] for key in ("items", "updated", "record", "kind"))
    leads, current, passed, digested = (task[key] for key in ("leads", "current", "passed", "digested"))
    selected_feedback, attempts, room = (task[key] for key in ("selected_feedback", "attempts", "room"))
    local, arrived, notes = task["local"], task["arrived"], digested or ""
    started = datetime.fromisoformat(record["started_at"])
    path = state_path(root, f"runs/{record['id']}.json")
    runner = runner or run_stage
    # A runner may carry a preflight (the CLI adapter checks that co is installed). It raises before an attempt is reserved: a configuration error is
    # not a failed batch and must not spend one of the day's attempts.
    getattr(runner, "preflight", lambda: None)()
    from . import quota
    # What this run cost in points of the owner's Codex week (#1843), measured.
    record.update(outcome="running", runner_attempts=attempts, harness=config["runner"], quota={"before": quota.read(config)},
                  **running_marker())
    write_json(path, record)  # Reserve the attempts before starting a COAI process.
    usage = {}
    stage = "extract" if record["extracted"] and digested is None else "maintain"
    # What the notebook held before the run: a failure after pages were written
    # still has to advance the cursor, or the same material is paid for daily.
    notebook = Notebook(root)
    before = {page: notebook.read(page) for page in notebook.list()}
    feedback_progress = 0

    def feedback_result(page, result):
        nonlocal feedback_progress
        feedback.finish(root, updated, selected_feedback, page, result)
        if not result.get("refused"):
            feedback_progress += 1

    def feedback_start(page):
        from .refusals import mark_retried, refused_for
        held = refused_for(root, page)
        relevant = [item for item in selected_feedback if page in item["feedback_pending_targets"]]
        if relevant and all(feedback.same_revision(held, item) for item in relevant):
            mark_retried(root, page)
    evidence = None

    def settle(result, pages):
        if arrived:
            record["item_results"] = item_results.settle(
                root, kind, arrived, notes=notes, said=result.get("item_answers", []), pages=[*leads, *current, *pages])
    try:
        if digested is not None:
            record["extract_reused"] = True
            items = [] if kept_nothing(digested) else [extraction_item(digested, items)]
        elif record["extracted"]:
            digested_items = items
            digest = (extractor(items, config, kind) if extractor else
                      run_extract(items, config, kind, root=root, **({"account": True} if arrived else {})))
            usage = dict(digest.get("usage") or {})
            record["usage_by_stage"]["extract"] = digest.get("usage")
            if digest.get("instructions_chars"):
                record.setdefault("instructions_chars", {})["extract"] = digest["instructions_chars"]
            notes = digest["notes"].strip()
            # Keep the digest to trace omissions back to the extraction pass.
            extracts = state_path(root, "extracts")
            extracts.mkdir(parents=True, exist_ok=True, mode=0o700)
            (extracts / f"{record['id']}.md").write_text(notes, encoding="utf-8")
            record["extract_notes"] = f".state/extracts/{record['id']}.md"
            remember_digest(root, digested_items, kind, f"extracts/{record['id']}.md")
            items = [] if kept_nothing(notes) else [extraction_item(notes, items)]
        if items and leads and record.get("extract_notes"):
            # The notes name projects the raw material could not point at (#1985).
            # Pages found that way join the batch while the day has attempts left;
            # names no page answers to are recorded, never dropped silently.
            from .leads import note_leads
            named, unrouted = note_leads(Notebook(root), items[0].get("text", ""))
            spare = max(0, room - len(leads))
            extra = [page for page in named if page not in leads + current + passed
                     and (arrived or not project_writer_pages(Notebook(root), [page]))][:spare]
            if extra:
                leads += extra
                record["runner_attempts"] = record["runner_attempts"] + len(extra)
                record["routed_by_name"] = extra
                write_json(path, record)
            if unrouted:
                record["unrouted_projects"] = unrouted
        if items:
            stage = "maintain"
            if kind == "wechat" and record["extracted"]:
                from tempfile import TemporaryDirectory
                from .chat import wechat_evidence
                evidence = TemporaryDirectory(dir=root / ".state")
                items.append(wechat_evidence(Path(evidence.name), task["items"]))
            if leads:
                options = {"runner": runner, "on_page": feedback_result,
                           "on_start": feedback_start} if selected_feedback else {
                               "unanswered": lambda changed, said, material: item_results.open_sources(
                                   root, arrived, notes, said, [*leads, *current, *changed], material)} if arrived else {}
                result = _maintain_pages(root, items, config, kind, leads, say=say, **options)
            else:
                options = {"maintenance_lock_held": True} if runner is run_stage else {}
                if arrived and runner is run_stage:
                    left = item_results.open_sources(root, arrived, notes, [], current, items)
                    items = [{**items[0], "unanswered": left}, *items[1:]]
                result = runner(Notebook(root), items, config, kind=kind, **options)
            record["usage_by_stage"]["maintain"] = result.get("usage")
            if result.get("instructions_chars"):
                record.setdefault("instructions_chars", {})["maintain"] = result["instructions_chars"]
            if result.get("page_chars"):
                record["page_chars"] = result["page_chars"]
            if result.get("quotes"):
                record["quotes"] = result["quotes"]
            for key, value in (result.get("usage") or {}).items():
                usage[key] = usage.get(key, 0) + value
        else:
            result = {"changed": [], "report": NOTHING}
        from .reviews import ingest
        ingest(root, result.get("review_candidates", []))
        record.update(outcome="completed", usage=usage or None, changed=result.get("changed", []),
                      refused=result.get("refused", 0), refusals=result.get("refusals", []),
                      report=result.get("report", "") + (
                          f"; notes about {', '.join(record['unrouted_projects'])} matched no project page "
                          "(kept in the extract notes)" if record.get("unrouted_projects") else ""))
        # A refused page no longer holds back the batch, but its material is held
        # for it, from every source: the cursor moves on, and browser, handoff and
        # startup never saw theirs again (2026-10-11, 10-14). The daily round
        # retries the page from the ledger.
        if selected_feedback:
            feedback.synchronize(updated, selected_feedback)
            if not feedback_progress:
                record.update(outcome="deferred", report="Local feedback remains pending; no target accepted")
        else:
            _hold_for_refused(root, result, task["items"] if evidence else items)
        # The user's own correction to that page is not marked done either: it waits for the next pass.
        refused_pages = {row["record"] for row in result.get("refusals", [])}
        waiting = {item["source"] for item in local if item.get("record") in refused_pages}
        for key in ("rem_local_material", "rem_seen_source_ids"):
            if key in updated and waiting:
                updated[key] = sorted(set(updated[key]) - waiting)
        settle(result, record["changed"])
        write_json(state_path(root, "progress.json"), updated)
        forget_digest(root)
    except BaseException as error:
        failed_usage = getattr(error, "usage", None)
        record["usage_by_stage"][stage] = failed_usage
        for key, value in (failed_usage or {}).items():
            usage[key] = usage.get(key, 0) + value
        record.update(outcome="interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed",
                      usage=usage or None, changed=getattr(error, "changed", []),
                      error=str(error) if isinstance(error, RemError) else "Runner failed; source progress preserved")
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise  # stopped mid-write: what is on disk may be half a batch, so it runs again
        # Pages on disk mean the maintainer finished with this material and the
        # failure came after (the runner promotes a batch's pages together, under
        # the lock). Holding the cursor back reran the batch on every schedule and
        # paid for it again.
        after = {page: notebook.read(page) for page in notebook.list()}
        written = sorted(page for page in before.keys() | after.keys() if before.get(page) != after.get(page))
        record.update(changed=written or record["changed"], progress_advanced=bool(written))
        if written:
            if not isinstance(error, RemError):
                record["error"] = "Runner failed after writing its pages; source progress advanced"
            settle({}, written)
            write_json(state_path(root, "progress.json"), updated)
            forget_digest(root)
    finally:
        if evidence:
            evidence.cleanup()
        record["finished_at"] = now().isoformat()
        if record["outcome"] == "completed" and record.get("changed"):
            from .claim_changes import material_changes
            after = {page: notebook.read(page) for page in record["changed"] if notebook.exists(page)}
            from .page_runs import added_counts
            record["added_lines"] = added_counts(notebook, before, after)
            record["claim_changes"] = material_changes(before, after, record["changed"])
        record["quota"]["after"] = quota.read(config)
        record["seconds"] = round((datetime.fromisoformat(record["finished_at"])
                                   - datetime.fromisoformat(record["started_at"])).total_seconds(), 1)
        write_json(path, record)
    return record


def usage_report(root: Path, days: int | None = None) -> dict:
    """Where the tokens went, computed from the raw run records.

    Totals, then by stage (extract / maintain), by model, and by source -- a
    run's tokens are attributed to its sources in proportion to the items each
    contributed, which is the honest split when one batch mixes sources. The
    derived rates (tokens per item, per 1k input characters) are what say which
    part is expensive and whether a change made it cheaper.
    """
    root = root.resolve()
    since = now() - timedelta(days=days) if days else None
    runs = [r for r in run_logs(root) if r.get("usage")
            and (since is None or datetime.fromisoformat(r["started_at"]) >= since)]
    keys = ("input_tokens", "output_tokens", "cached_input_tokens")

    def add(target, usage, factor=1.0):
        for key in keys:
            if isinstance((usage or {}).get(key), (int, float)):
                target[key] = round(target.get(key, 0) + usage[key] * factor)

    total, by_stage, by_model, by_source = {}, {}, {}, {}
    chars_by_model, sized_by_model, items_by_source = {}, {}, {}
    for run in runs:
        add(total, run["usage"])
        # Every run's tokens land under a stage, so the stages add up to the
        # total: 2.35M investigation and project tokens had none (#2043). What
        # a run did not split by stage goes under the stage its kind implies.
        split = {}
        for stage, usage in (run.get("usage_by_stage") or {}).items():
            add(by_stage.setdefault(stage, {}), usage)
            add(split, usage)
        rest = {key: run["usage"][key] - split.get(key, 0) for key in keys
                if isinstance(run["usage"].get(key), (int, float)) and run["usage"][key] > split.get(key, 0)}
        if rest:
            add(by_stage.setdefault(PHASE_STAGES.get(run.get("phase"), "maintain"), {}), rest)
        # Records from before the model was stored are said to be that, not "?" (#1974).
        model = run.get("model") or "unrecorded"
        add(by_model.setdefault(model, {}), run["usage"])
        if run.get("chars_in") and run.get("items_by_source"):
            # Only sync batches, which put their recorded characters in the
            # prompt, count towards the rate: tokens from runs with no size, or
            # from an investigation whose material the model searched in files,
            # over the size of the others read 28,556.9 per 1k characters (#2043).
            chars_by_model[model] = chars_by_model.get(model, 0) + run["chars_in"]
            add(sized_by_model.setdefault(model, {}), run["usage"])
        shares = run.get("items_by_source") or {}
        total_items = sum(shares.values()) or 1
        for source, count in shares.items():
            add(by_source.setdefault(source, {}), run["usage"], count / total_items)
            items_by_source[source] = items_by_source.get(source, 0) + count
    for source, table in by_source.items():
        table["items"] = items_by_source[source]
        table["input_tokens_per_item"] = round(table.get("input_tokens", 0) / max(items_by_source[source], 1), 1)
    for model, table in by_model.items():
        table["chars_in"] = chars_by_model.get(model, 0)
        if chars_by_model.get(model):
            table["input_tokens_per_1k_chars"] = round(
                sized_by_model[model].get("input_tokens", 0) / (chars_by_model[model] / 1000), 1)
    # The fixed part of every turn: the composed Skill text, re-sent on each
    # tool round. #1851 set a 15k-character ceiling for a one-page turn; this
    # is where a regression shows up (older runs did not record it).
    sizes = {}
    for run in runs:
        recorded = run.get("instructions_chars") or {}
        # Skill investigations recorded the runner's bare number (1.9.2b1); it is that run's phase.
        per_stage = recorded if isinstance(recorded, dict) else {run.get("phase") or "investigate": recorded}
        for stage, chars in per_stage.items():
            if isinstance(chars, int):
                sizes.setdefault(stage, []).append(chars)
    for stage, values in sizes.items():
        table = by_stage.setdefault(stage, {})
        table["instructions_chars_mean"] = round(sum(values) / len(values))
        table["instructions_chars_max"] = max(values)
        table["over_instructions_target"] = max(values) > INSTRUCTIONS_TARGET_CHARS
    # What the tokens bought (#1846): a page turn that changes nothing costs the same.
    changed = sum(len(run.get("changed") or []) for run in runs)
    per_100k = round(changed * 100_000 / total["input_tokens"], 2) if total.get("input_tokens") else None
    return {"runs": len(runs), "days": days, "total": total, "pages_changed": changed,
            "pages_changed_per_100k_input_tokens": per_100k, "by_stage": by_stage,
            "by_model": by_model, "by_source": by_source}


INSTRUCTIONS_TARGET_CHARS = 15_000

# The stage a run's unsplit tokens belong to, by the kind of run (#2043). A sync
# batch has no phase and splits extract / maintain itself; a daily update that
# predates its own split is mostly people, so investigate.
PHASE_STAGES = {"investigate": "investigate", "investigate me": "investigate",
                "daily-investigation": "investigate", "daily-update": "investigate",
                "projects write": "projects", "translate": "translate", "same-person": "same-person"}
