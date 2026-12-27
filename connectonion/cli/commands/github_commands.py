"""
Purpose: `co github` beyond the shared inbox verbs — the watch list the listener polls, and three quick reads (issues, pulls, issue) through the gh CLI
LLM-Note:
  Dependencies: imports from [json, shutil, subprocess, sys, inbox/github.py (configure, read_config, valid_repo), inbox/store.py (default_home), cli/commands/command_tips.py] | imported by [cli/main.py, lazily per command] | tested by [tests/unit/test_inbox_github.py]
  Data flow: watch/unwatch → configure() → config.json, printed as JSON | watches → config.json + checkpoint.json as JSON | issues/pulls/issue → gh issue list / gh pr list / gh issue view with --json, run as an argument list (no shell), its stdout passed through unchanged
  State/Effects: watch and unwatch write ~/.co/inbox/github/config.json only | the reads write nothing and never write to GitHub | gh owns the login; co never reads its token
  Integration: Experimental, tested against fakes only | the repository is validated as OWNER/REPO before it becomes a gh argument
  Errors: an invalid repository or option exits 2 | gh missing exits 3 with where to get it | gh's own failure keeps gh's exit code and its message on stderr
"""

import json
import shutil
import subprocess
import sys

from rich.console import Console

from ...inbox.github import configure, read_config, valid_repo
from ...inbox.store import default_home
from .command_tips import print_tip

errors = Console(stderr=True, markup=False, soft_wrap=True, highlight=False)

LIST_FIELDS = "number,title,url,state,author,labels,updatedAt"
ISSUE_FIELDS = "number,title,body,url,state,author,labels,comments,createdAt,updatedAt"


def _usage(exc: Exception) -> None:
    errors.print(str(exc), style="red")
    sys.exit(2)


def handle_watch(repo: str, *, remove: bool = False, host=None, interval=None, since=None) -> None:
    try:
        config = configure(repo, remove=remove, host=host, interval=interval, since=since)
    except ValueError as exc:
        _usage(exc)
    print(json.dumps(config, indent=2))


def handle_watches() -> None:
    config = read_config()
    try:
        checkpoint = json.loads((default_home("github") / "checkpoint.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        checkpoint = {}
    config["checkpoints"] = checkpoint.get("repos", {}) if isinstance(checkpoint, dict) else {}
    print(json.dumps(config, indent=2))


def _gh(args: list) -> None:
    """Run gh with an argument list, never a shell; its JSON goes to stdout untouched."""
    gh = shutil.which("gh")
    if not gh:
        errors.print("GitHub CLI (gh) is not installed: see https://cli.github.com, then gh auth login.",
                     style="red")
        sys.exit(3)
    try:
        result = subprocess.run([gh, *args], timeout=60)
    except subprocess.TimeoutExpired:
        errors.print("gh did not answer within 60s.", style="red")
        print_tip("Next: gh auth status")
        sys.exit(1)
    if result.returncode:
        print_tip("Next: gh auth status")
        sys.exit(result.returncode)


def _repo(repo: str) -> str:
    try:
        return valid_repo(repo)
    except ValueError as exc:
        _usage(exc)


def handle_issues(repo: str, *, limit: int = 20, state: str = "open") -> None:
    _gh(["issue", "list", "--repo", _repo(repo), "--state", state, "--limit", str(limit), "--json", LIST_FIELDS])


def handle_pulls(repo: str, *, limit: int = 20, state: str = "open") -> None:
    _gh(["pr", "list", "--repo", _repo(repo), "--state", state, "--limit", str(limit), "--json", LIST_FIELDS])


def handle_issue(repo: str, number: int) -> None:
    _gh(["issue", "view", str(number), "--repo", _repo(repo), "--json", ISSUE_FIELDS])
