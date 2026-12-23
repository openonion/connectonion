"""
Purpose: GitHub repository activity as an inbox — `co github listen` polls the repositories the owner named, through the `gh` CLI's own login, and writes each issue, pull request, comment and review to ~/.co/inbox/github
LLM-Note:
  Dependencies: imports from [hashlib, json, re, shutil, subprocess, time, datetime, inbox/__init__.py (ListenerStopped), inbox/store.py] | imported by [inbox/__init__.py via provider(), cli/commands/github_commands.py] | tested by [tests/unit/test_inbox_github.py]
  Data flow: run(inbox) → every interval: read_config() → for each watched repo: GET issues, issue comments and review comments updated since the cursor, pull requests by updated time (stopping at the cursor) and the reviews of those, plus every open pull request's reviews each SWEEP (10 minutes) → to_message() → inbox.deliver() → save that repo's checkpoint
  State/Effects: reads and writes config.json (watch list), baseline.json (when each repo was first watched) and checkpoint.json (how far each repo was read) in the inbox directory | every request is `gh api --method GET`: it never writes to GitHub, and it never reads or copies gh's token
  Integration: Experimental, tested against fakes only | `read_only = True` tells `co github consume` and the Host never to send a reply | message ids are host:repo:kind:resource-id:content-digest, so the overlap between scans and a replayed backfill deliver nothing twice | `event` carries repo, number, kind, action, url, state and labels for routing
  Errors: a missing gh or an empty watch list is named by missing() with the next command | rate limits wait for Retry-After or the reset time | a refused login (401) or a repository gh cannot see (404) ends the listener with ListenerStopped, because only a person can fix either | any other failure is logged and the round is retried with backoff, without advancing the checkpoint
"""

import hashlib
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from . import ListenerStopped
from .store import Inbox, Message, default_home, iso_utc

DEFAULT_INTERVAL = 60
MIN_INTERVAL = 60
MAX_BACKOFF = 900
PAGE = 100
# Scans overlap by this much, for clock skew between this machine and GitHub.
# Ids are content digests, so what the overlap reads again is dropped.
OVERLAP = timedelta(seconds=60)
# Every this often, the reviews of every open pull request are read too, so a
# review that did not move its pull request's updated_at is still found.
SWEEP = timedelta(minutes=10)
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
HOST = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
REPORT = "https://github.com/openonion/connectonion/issues"
EXPERIMENTAL = ("Experimental: co github is not yet tested against a real account; "
                f"report problems at {REPORT}")


def _home() -> Path:
    return default_home("github")


def read_config() -> dict:
    """The watch list: host, repos, interval, and any backfill asked for per repo."""
    config = {"host": "github.com", "repos": [], "interval": DEFAULT_INTERVAL, "backfill": {}}
    try:
        saved = json.loads((_home() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, dict):
        config.update({key: saved[key] for key in config if key in saved})
    return config


def _load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _save(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staged = path.with_suffix(".partial")
    staged.write_text(json.dumps(value, indent=1), encoding="utf-8")
    staged.replace(path)


def valid_repo(repo: str) -> str:
    """OWNER/REPO, lower-cased, or ValueError. Checked before it becomes a gh
    argument, so `--help` or `a/../b` never reaches gh as a repository."""
    if not REPO.fullmatch(repo or "") or ".." in repo or repo.startswith(("-", ".")):
        raise ValueError(f"{repo!r} is not OWNER/REPO, for example openonion/connectonion")
    return repo.lower()


def _utc(value: str, what: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{what} {value!r} is not an ISO time, for example 2026-12-01T00:00:00Z") from None
    if parsed.tzinfo is None:
        raise ValueError(f"{what} {value!r} needs a timezone, for example 2026-12-01T00:00:00Z")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def configure(repo: str, *, remove: bool = False, host: Optional[str] = None,
              interval: Optional[int] = None, since: Optional[str] = None) -> dict:
    """Add (or with remove, drop) one repository. Writes config.json; reads nothing from GitHub."""
    repo = valid_repo(repo)
    config = read_config()
    if host is not None:
        if not HOST.fullmatch(host):
            raise ValueError(f"{host!r} is not a hostname, for example github.com")
        if host != config["host"] and [r for r in config["repos"] if r != repo]:
            raise ValueError("One inbox reads one GitHub host. Unwatch its repositories first. "
                             "Next: co github watches")
        config["host"] = host
    if interval is not None:
        if interval < MIN_INTERVAL:
            raise ValueError(f"--interval must be at least {MIN_INTERVAL} seconds")
        config["interval"] = interval
    config["repos"] = [r for r in config["repos"] if r != repo]
    if remove:
        config["backfill"].pop(repo, None)
    else:
        config["repos"].append(repo)
        if since:
            # Per repository, and replayed once: the same --since again does
            # not rewind a cursor that already passed it.
            config["backfill"][repo] = _utc(since, "--since")
    _save(_home() / "config.json", config)
    return config


def _parse_include(stdout: str):
    """gh api --include prints the status line and headers, a blank line, then the body."""
    parts = re.split(r"\r?\n\r?\n", stdout, maxsplit=1)
    head, body = (parts + [""])[:2] if len(parts) == 2 else ("", stdout)
    status_line = head.splitlines()[0] if head else ""
    match = re.match(r"HTTP/\S+\s+(\d{3})", status_line)
    headers = {key.lower(): value.strip()
               for key, value in re.findall(r"^([\w-]+):[ \t]*(.*?)\r?$", head, re.MULTILINE)}
    return (int(match.group(1)) if match else None), headers, body


class GitHub:
    """The repositories in config.json, read as the account `gh auth login` signed in."""

    name = "github"
    # No send, reply, edit, delete or react: consume and the Host keep a
    # handler's output local instead of posting it to GitHub.
    read_only = True

    def __init__(self, run=subprocess.run, clock=time.time, sleep=time.sleep):
        self._run = run
        self._clock = clock
        self._sleep = sleep
        self.config = read_config()
        self.account = ""
        self.pause_until = 0.0

    # ---- setup -------------------------------------------------------------

    def missing(self) -> list:
        if not shutil.which("gh"):
            return ["GitHub CLI (gh) is not installed: see https://cli.github.com, then gh auth login. "
                    "Next: co github check"]
        if not self.config["repos"]:
            return ["No repositories watched. Next: co github watch OWNER/REPO"]
        return []

    def check(self) -> list:
        problems = self.missing()
        if problems:
            return problems
        try:
            self.account = self.api("user").get("login", "")
            for repo in self.config["repos"]:
                self.api(f"repos/{repo}")
        except (RuntimeError, ListenerStopped) as exc:
            return [str(exc)]
        return []

    def acting_as(self) -> str:
        who = self.account or "gh's signed-in account"
        count = len(self.config["repos"])
        return (f"{who} on {self.config['host']}, read-only, "
                f"{count} repositor{'y' if count == 1 else 'ies'} every {self.config['interval']}s")

    def advice(self) -> list:
        return [EXPERIMENTAL]

    # ---- transport ----------------------------------------------------------

    def api(self, path: str, **query):
        """One GET through gh. gh finds its own credentials; co never sees the token."""
        argv = ["gh", "api", "--hostname", self.config["host"], "--method", "GET", "--include", path]
        for key, value in query.items():
            argv += ["-f", f"{key}={value}"]
        while True:
            wait = self.pause_until - self._clock()
            if wait > 0:
                self._sleep(wait)
            try:
                result = self._run(argv, capture_output=True, text=True, timeout=90,
                                   encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"gh api {path} timed out after 90s. Next: co github log") from None
            status, headers, body = _parse_include(result.stdout or "")
            delay = 0.0
            try:
                delay = float(headers.get("retry-after", 0) or 0)
                if headers.get("x-ratelimit-remaining") == "0" and status in (403, 429):
                    delay = max(delay, float(headers.get("x-ratelimit-reset", 0)) - self._clock() + 1)
            except ValueError:
                pass
            if result.returncode and delay > 0:
                # Honoured, not hammered: the next call waits too.
                self.pause_until = self._clock() + min(delay, 3600)
                continue
            if result.returncode:
                said = (result.stderr or "").strip().splitlines()
                said = said[-1] if said else f"exit {result.returncode}"
                if status == 401 or "auth login" in said:
                    raise ListenerStopped(f"gh is not signed in to {self.config['host']}, or its login was "
                                          f"refused ({said}). Run gh auth login. Next: co github check")
                listing = re.fullmatch(r"repos/([^/]+/[^/]+)(/(issues|pulls)(/comments)?)?", path)
                if status == 404 and listing:
                    # The repository itself, or one of its lists: a 404 there
                    # means this account cannot see it, which no retry fixes.
                    raise ListenerStopped(f"gh cannot see {listing.group(1)} ({said}): check the name and "
                                          "that this account can read it. Next: co github watches")
                raise RuntimeError(f"GitHub GET {path}: {said}. Next: co github log")
            try:
                return json.loads(body) if body.strip() else {}
            except ValueError:
                raise RuntimeError(f"GitHub GET {path} returned something that is not JSON. "
                                   "Next: co github log") from None

    def pages(self, path: str, *, stop=None, **query) -> list:
        """Every page of a list endpoint, or up to the first row `stop` says is too old."""
        rows, page = [], 1
        while True:
            batch = self.api(path, **query, per_page=PAGE, page=page)
            if not isinstance(batch, list):
                raise RuntimeError(f"GitHub GET {path} did not return a list. Next: co github log")
            for row in batch:
                if stop and stop(row):
                    return rows
                rows.append(row)
            if len(batch) < PAGE:
                return rows
            page += 1

    # ---- inbound -----------------------------------------------------------

    def run(self, inbox: Inbox, *, raw: bool = False, rounds: Optional[int] = None) -> None:
        """Scan every interval until stopped. Blocks. `rounds` is for tests."""
        problems = self.missing()
        if problems:
            self._stop(inbox, problems[0])
        inbox.log(f"listening to {', '.join(self.config['repos'])} on {self.config['host']}")
        delay, done = float(MIN_INTERVAL), 0
        while rounds is None or done < rounds:
            done += 1
            # watch and unwatch take effect at the next scan, without a restart.
            self.config = read_config()
            if not self.config["repos"]:
                self._stop(inbox, "No repositories watched. Next: co github watch OWNER/REPO")
            try:
                if not self.account:
                    self.account = self.api("user").get("login", "")
                self.scan(inbox, raw=raw)
            except ListenerStopped as exc:
                self._stop(inbox, str(exc))
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                inbox.record_connection("disconnected", account=self.acting_as(),
                                        reason=str(exc).splitlines()[0])
                inbox.log(f"scan failed: {exc}; retrying in {delay:.0f}s")
                self._sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF)
                continue
            delay = float(MIN_INTERVAL)
            inbox.record_connection("connected", account=self.acting_as())
            if rounds is None or done < rounds:
                self._sleep(self.config["interval"])

    def scan(self, inbox: Inbox, *, raw: bool = False, since: Optional[str] = None,
             now: Optional[str] = None) -> int:
        """Read every watched repo once; deliver, then advance its checkpoint. Returns how many were new."""
        host = self.config["host"]
        checkpoint_path = inbox.root / "checkpoint.json"
        saved = _load(checkpoint_path)
        if saved.get("host", host) != host:
            saved = {}
        saved["host"] = host
        repos = saved.setdefault("repos", {})
        baseline_path = inbox.root / "baseline.json"
        baselines = _load(baseline_path)
        started = now or iso_utc()
        new = 0
        for repo in self.config["repos"]:
            previous = repos.get(repo) or {}
            backfill = self.config.get("backfill", {}).get(repo)
            replay = bool(backfill) and previous.get("backfill") != backfill
            key = f"{host}/{repo}"
            # Recorded before anything is read: a first scan that dies keeps
            # its start, so what happened meanwhile is still collected.
            if key not in baselines:
                baselines[key] = since or backfill or started
                _save(baseline_path, baselines)
            resuming = bool(previous.get("since")) and not replay and not since
            first = since or (backfill if replay else None) or previous.get("since") or baselines[key]
            cursor = _shift(first, -OVERLAP)
            floor = cursor if resuming else first
            swept = previous.get("swept") if resuming else None
            sweep = not swept or _shift(swept, SWEEP) <= started
            # A sweep reads back to the last one, so a review that moved no
            # timestamp in between is not lost to the cursor.
            sweep_floor = (_shift(swept, -OVERLAP) if swept else floor) if sweep else None
            messages = self._messages(repo, cursor, floor, sweep_floor)
            for message in sorted(messages, key=lambda m: (m.at, m.id)):
                message.id = f"{host}:{message.id}"
                message.event["host"] = host
                if inbox.deliver(message, raw=raw):
                    new += 1
            # Only now, after every page was read and delivered.
            repos[repo] = {"since": started, "backfill": backfill, "swept": started if sweep else swept}
            _save(checkpoint_path, saved)
            inbox.log(f"{repo}: read through {started}; {len(messages)} observed")
        return new

    def _messages(self, repo: str, cursor: str, floor: str, sweep_floor: Optional[str] = None) -> list:
        prefix = f"repos/{repo}"
        messages = []
        pulls = {row["number"]: row for row in self.pages(
            f"{prefix}/pulls", state="all", sort="updated", direction="desc",
            stop=lambda row: (row.get("updated_at") or "") < cursor)}
        for row in self.pages(f"{prefix}/issues", state="all", sort="updated", direction="asc", since=cursor):
            if (row.get("updated_at") or "") < floor:
                continue
            kind = "pull_request" if "pull_request" in row else "issue"
            action = "created" if (row.get("created_at") or "") >= floor else "updated"
            if row.get("state") == "closed":
                action = "closed"
                if kind == "pull_request":
                    pull = pulls.get(row["number"]) or self.api(f"{prefix}/pulls/{row['number']}")
                    row = dict(row, merged_at=pull.get("merged_at"))
                    if row["merged_at"]:
                        action = "merged"
            messages.append(to_message(repo, row["number"], kind, action, row))
        for endpoint, kind, parent in (("issues/comments", "issue_comment", "issue_url"),
                                       ("pulls/comments", "review_comment", "pull_request_url")):
            for row in self.pages(f"{prefix}/{endpoint}", sort="updated", direction="asc", since=cursor):
                if (row.get("updated_at") or "") < floor or not row.get(parent):
                    continue
                number = int(str(row[parent]).rsplit("/", 1)[1])
                action = "created" if (row.get("created_at") or "") >= floor else "updated"
                messages.append(to_message(repo, number, kind, action, row))
        # Reviews: every scan, of the pull requests that moved since the cursor
        # (a submitted review normally moves its pull request's updated_at);
        # every SWEEP, of every open pull request as well, in case one did not.
        # Reading every PR's reviews each minute would spend a large
        # repository's hourly rate limit within minutes.
        floors = {number: floor for number in pulls}
        if sweep_floor is not None:
            for row in self.pages(f"{prefix}/pulls", state="open"):
                floors[row["number"]] = min(floors.get(row["number"], sweep_floor), sweep_floor)
        for number, since_when in floors.items():
            for row in self.pages(f"{prefix}/pulls/{number}/reviews"):
                if (row.get("submitted_at") or "") >= since_when:
                    messages.append(to_message(repo, number, "review", "submitted", row))
        return messages

    @staticmethod
    def _stop(inbox: Inbox, reason: str) -> None:
        inbox.record_connection("stopped", reason=reason.splitlines()[0] if reason else "")
        inbox.log(f"stopped: {reason}")
        raise ListenerStopped(reason)


def _shift(at: str, by: timedelta) -> str:
    stamp = datetime.fromisoformat(at.replace("Z", "+00:00")) + by
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_message(repo: str, number: int, kind: str, action: str, row: dict) -> Message:
    """One observation as a Message. The id is the resource and a digest of
    its content, not the time it was seen, so reading it again is a duplicate."""
    version = {key: row.get(key) for key in
               ("title", "body", "state", "labels", "updated_at", "submitted_at", "merged_at")}
    digest = hashlib.sha256(json.dumps(version, sort_keys=True, default=str).encode()).hexdigest()[:20]
    event = {"repo": repo, "number": number, "kind": kind, "action": action,
             "resource_id": row.get("id"), "url": row.get("html_url"), "state": row.get("state"),
             "labels": [label.get("name") if isinstance(label, dict) else str(label)
                        for label in row.get("labels") or []]}
    # An update says nothing about who edited it: no sender rather than the wrong one.
    login = (row.get("user") or {}).get("login", "") if action in ("created", "submitted") else ""
    text = "\n\n".join(part for part in (row.get("title"), row.get("body")) if part)
    return Message(id=f"{repo}:{kind}:{row.get('id')}:{digest}", chat=f"{repo}#{number}",
                   sender=login, text=text, at=row.get("updated_at") or row.get("submitted_at") or iso_utc(),
                   raw=row, event=event)
