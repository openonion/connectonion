"""Unit tests for GitHub as a read-only inbox (`co github`, #2147, #2153).

LLM-Note: Tests for connectonion.inbox.github and connectonion.cli.commands.github_commands

What it tests:
- A scan turns issues, pull requests, both kinds of comment and reviews into messages that keep
  their routing data (repo, number, kind, action, url) and the original Markdown
- Replays, restarts and the overlap between scans deliver nothing twice; a failed delivery or a
  failed page never advances the checkpoint; a first scan that dies keeps its start
- The first scan skips older history; --since backfills once per timestamp
- Reviews are read only for pull requests that moved, and a merged PR is told from a closed one
- Every request is a `gh api --method GET`: co never reads or copies gh's token; rate limits wait
- A refused login stops the listener (exit 3 shape); a network failure is retried
- The CLI group has no send, reply, edit, delete or react, says it is experimental, and the
  three reads run gh with an argument list and a validated repository

Components under test:
- Module: connectonion/inbox/github.py
- connectonion/cli/commands/github_commands.py, cli/main.py registration

No network: gh is a fake subprocess, or pages() is replaced by a script.
"""

import json
import subprocess

import pytest
from typer.testing import CliRunner

from connectonion.inbox import PROVIDERS, ListenerStopped
from connectonion.inbox.github import GitHub, configure, read_config, to_message
from connectonion.inbox.store import Inbox

START = "2026-12-01T10:00:00Z"
LATER = "2026-12-01T10:05:00Z"
OLD = "2020-01-01T00:00:00Z"


def issue(number=1, **changes):
    row = dict(id=number, number=number, title="Fix login", body="Original **markdown**",
               user={"login": "alice"}, created_at=LATER, updated_at=LATER,
               html_url=f"https://github.com/acme/app/issues/{number}", state="open", labels=[])
    row.update(changes)
    return row


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    configure("acme/app")
    box = Inbox("github")
    bot = GitHub()
    calls = []
    data = {"issues": [issue()], "issues/comments": [], "pulls/comments": [], "pulls": []}

    def pages(path, *, stop=None, **query):
        calls.append((path, query))
        rows = data.get(path.removeprefix("repos/acme/app/"), [])
        if query.get("state") == "open":
            rows = [row for row in rows if row.get("state") == "open"]
        out = []
        for row in rows:
            if stop and stop(row):
                break
            out.append(row)
        return out

    monkeypatch.setattr(bot, "pages", pages)
    return bot, box, data, calls


def test_issue_pr_comments_and_review_keep_routing_data(setup):
    bot, box, data, _ = setup
    data["issues"].append(issue(2, pull_request={}))
    data["issues/comments"] = [dict(id=7, body="Please investigate", user={"login": "bob"},
        created_at=LATER, updated_at=LATER, issue_url="https://api.github.com/repos/acme/app/issues/1",
        html_url="https://github.com/acme/app/issues/1#issuecomment-7")]
    data["pulls/comments"] = [dict(data["issues/comments"][0], id=8,
        pull_request_url="https://api.github.com/repos/acme/app/pulls/2")]
    data["pulls"] = [issue(2, merged_at=None)]
    data["pulls/2/reviews"] = [dict(id=9, body="Looks good", user={"login": "bob"},
        submitted_at=LATER, state="APPROVED", html_url="https://github.com/acme/app/pull/2#review-9")]
    assert bot.scan(box, since=START, now="2026-12-01T10:06:00Z") == 5
    rows = box.history()
    assert {r["event"]["kind"] for r in rows} == {"issue", "pull_request", "issue_comment", "review_comment", "review"}
    first = next(r for r in rows if r["event"]["kind"] == "issue")
    assert first["text"] == "Fix login\n\nOriginal **markdown**"
    assert first["chat"] == "acme/app#1" and first["sender"] == "alice"
    assert all(r["event"]["repo"] == "acme/app" and r["event"]["url"] and r["event"]["host"] == "github.com"
               for r in rows)
    assert all(r["id"].startswith("github.com:acme/app:") for r in rows)


def test_restart_and_overlap_do_not_duplicate(setup):
    bot, box, data, _ = setup
    data["issues"].append(issue(2))
    bot.scan(box, since=START, now=LATER)
    bot.scan(box, now=LATER)
    assert len(box.history()) == 2
    restored = GitHub()
    restored.pages = bot.pages
    restored.scan(box, now="2026-12-01T10:06:00Z")
    assert len(box.history()) == 2


def test_an_edit_is_a_new_observation_without_a_guessed_sender(setup):
    bot, box, data, _ = setup
    bot.scan(box, since=START, now=LATER)
    data["issues"] = [issue(title="Fix login on Safari", created_at=START, updated_at="2026-12-01T10:07:00Z")]
    bot.scan(box, now="2026-12-01T10:08:00Z")
    rows = box.history()
    assert len(rows) == 2
    assert rows[1]["event"]["action"] == "updated" and rows[1]["sender"] == ""


def test_failed_delivery_never_advances_checkpoint(setup, monkeypatch):
    bot, box, _, _ = setup
    monkeypatch.setattr(box, "deliver", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        bot.scan(box, since=START, now=LATER)
    assert not (box.root / "checkpoint.json").exists()


def test_a_failed_page_never_advances_checkpoint(setup, monkeypatch):
    bot, box, _, _ = setup

    def failing(path, **_):
        if path.endswith("/issues/comments"):
            raise RuntimeError("GitHub GET failed")
        return [issue()] if path.endswith("/issues") else []
    monkeypatch.setattr(bot, "pages", failing)
    with pytest.raises(RuntimeError):
        bot.scan(box, since=START, now=LATER)
    assert not (box.root / "checkpoint.json").exists()


def test_default_baseline_skips_old_content_but_not_new_activity(setup):
    bot, box, data, _ = setup
    data["issues"] = [issue(created_at=OLD, updated_at=OLD), issue(2)]
    bot.scan(box, now=START)
    assert [r["event"]["number"] for r in box.history()] == [2]


def test_initial_crash_keeps_start_time_for_undelivered_activity(setup, monkeypatch):
    bot, box, _, _ = setup
    original = box.deliver
    monkeypatch.setattr(box, "deliver", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        bot.scan(box, now=START)
    monkeypatch.setattr(box, "deliver", original)
    restored = GitHub()
    restored.pages = bot.pages
    restored.scan(box, now="2026-12-03T00:00:00Z")
    assert box.history()[0]["event"]["number"] == 1


def test_backfill_replays_once_per_timestamp(setup):
    bot, box, data, calls = setup
    data["issues"] = [issue(created_at="2026-11-20T00:00:00Z", updated_at="2026-11-20T00:00:00Z")]
    bot.scan(box, now=START)
    assert box.history() == []
    configure("acme/app", since="2026-11-01T00:00:00Z")
    bot.config = read_config()
    bot.scan(box, now=LATER)
    assert len(box.history()) == 1
    calls.clear()
    bot.scan(box, now="2026-12-01T10:10:00Z")
    since = [q.get("since") for p, q in calls if p.endswith("/issues")]
    assert since and since[0] > "2026-12-01T10:00:00Z", "the same --since does not rewind again"


def test_reviews_are_read_only_for_pull_requests_that_moved(setup):
    bot, box, data, calls = setup
    data["issues"] = []
    bot.scan(box, since=START, now=START)          # the first scan sweeps; this one sweeps nothing
    calls.clear()
    data["pulls"] = [dict(issue(2), updated_at=LATER, state="closed", merged_at=None),
                     dict(issue(3), updated_at=OLD, state="closed")]
    data["pulls/2/reviews"] = [dict(id=9, body="Late review", user={"login": "bob"},
        submitted_at=LATER, state="COMMENTED", html_url="https://github.com/acme/app/pull/2#review-9")]
    bot.scan(box, now=LATER)
    assert [r["event"]["kind"] for r in box.history()] == ["review"]
    assert not any(path.endswith("/pulls/3/reviews") for path, _ in calls)


def test_a_review_that_moved_no_timestamp_is_found_by_the_open_pr_sweep(setup):
    # #2147: a new review is discovered even when the update timestamps do
    # not change. Open pull requests are swept every ten minutes.
    bot, box, data, calls = setup
    data["issues"] = []
    data["pulls"] = [dict(issue(4), updated_at=OLD, state="open")]
    bot.scan(box, since=START, now=START)
    data["pulls/4/reviews"] = [dict(id=11, body="Quiet review", user={"login": "bob"},
        submitted_at="2026-12-01T10:02:00Z", state="APPROVED",
        html_url="https://github.com/acme/app/pull/4#review-11")]
    bot.scan(box, now="2026-12-01T10:03:00Z")      # within ten minutes: not swept yet
    assert box.history() == []
    bot.scan(box, now="2026-12-01T10:11:00Z")      # swept, back to the last sweep
    assert [(r["event"]["kind"], r["event"]["number"]) for r in box.history()] == [("review", 4)]
    calls.clear()
    bot.scan(box, now="2026-12-01T10:12:00Z")
    assert not any(q.get("state") == "open" for _, q in calls), "one sweep per ten minutes"


def test_merged_pr_is_distinguished_from_closed_pr(setup):
    bot, box, data, _ = setup
    data["issues"] = [issue(2, pull_request={}, state="closed"), issue(3, pull_request={}, state="closed")]
    data["pulls"] = [issue(2, merged_at=LATER), issue(3, merged_at=None)]
    bot.scan(box, since=START, now=LATER)
    actions = {r["event"]["number"]: r["event"]["action"] for r in box.history()}
    assert actions == {2: "merged", 3: "closed"}


def test_event_survives_queue_claim_without_raw_flag(setup):
    bot, box, _, _ = setup
    bot.scan(box, since=START, now=LATER)
    taken = box.receive(0)
    assert taken.event["number"] == 1 and taken.raw is None
    assert "raw" not in box.received.read_text()


def test_watch_is_explicit_and_invalid_names_never_become_arguments(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    configure("Acme/App", interval=90)
    configure("acme/other")
    assert read_config()["repos"] == ["acme/app", "acme/other"]
    assert read_config()["interval"] == 90
    for name in ["--help", "a/b/c", "https://github.com/a/b", "a/../b", "-x/y", ""]:
        with pytest.raises(ValueError):
            configure(name)
    with pytest.raises(ValueError, match="at least 60"):
        configure("acme/app", interval=10)
    with pytest.raises(ValueError, match="timezone"):
        configure("acme/app", since="2026-12-01T00:00:00")
    with pytest.raises(ValueError, match="one GitHub host"):
        configure("acme/app", host="github.example.com")
    configure("acme/app", remove=True)
    assert read_config()["repos"] == ["acme/other"]


def fake_gh(responses, calls):
    def run(argv, **kwargs):
        calls.append(argv)
        out = responses.pop(0)
        return out if isinstance(out, subprocess.CompletedProcess) else \
            subprocess.CompletedProcess(argv, 0, "HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n"
                                        + json.dumps(out), "")
    return run


def test_paginated_gh_api_reuses_its_login_without_reading_a_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    calls = []
    bot = GitHub(run=fake_gh([[{"id": i} for i in range(100)], [{"id": 101}]], calls))
    assert len(bot.pages("repos/acme/app/issues", state="all")) == 101
    assert len(calls) == 2 and "page=2" in calls[1]
    assert calls[0][:2] == ["gh", "api"] and calls[0][calls[0].index("--method") + 1] == "GET"
    assert not any("token" in arg or arg == "auth" for arg in calls[0])


def test_pages_stop_at_the_first_row_that_is_too_old(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    calls = []
    rows = [{"updated_at": LATER}] * 99 + [{"updated_at": OLD}]
    bot = GitHub(run=fake_gh([rows, [{"updated_at": LATER}]], calls))
    assert len(bot.pages("repos/acme/app/pulls", stop=lambda row: row["updated_at"] < START)) == 99
    assert len(calls) == 1


def test_rate_limit_waits_for_retry_after_then_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    waits = []
    limited = subprocess.CompletedProcess([], 1, "HTTP/2.0 429 Too Many Requests\nRetry-After: 2\n\n{}", "rate limited")
    bot = GitHub(run=fake_gh([limited, {"login": "alice"}], []), clock=lambda: 1000.0, sleep=waits.append)
    assert bot.api("user") == {"login": "alice"}
    assert waits == [2.0]


def test_a_refused_login_stops_and_never_echoes_the_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    monkeypatch.setenv("GH_TOKEN", "secret-for-test-only")
    refused = subprocess.CompletedProcess([], 1, "HTTP/2.0 401 Unauthorized\n\n{}", "gh: Bad credentials (HTTP 401)")
    with pytest.raises(ListenerStopped, match="gh auth login") as failure:
        GitHub(run=fake_gh([refused], [])).api("user")
    assert "secret-for-test-only" not in str(failure.value)


def test_a_repository_gh_cannot_see_stops_the_listener(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    missing = subprocess.CompletedProcess([], 1, "HTTP/2.0 404 Not Found\n\n{}", "gh: Not Found (HTTP 404)")
    with pytest.raises(ListenerStopped, match="acme/app"):
        GitHub(run=fake_gh([missing], [])).api("repos/acme/app/issues")


def test_run_retries_a_failed_scan_and_reports_connected(setup, monkeypatch):
    bot, box, _, _ = setup
    monkeypatch.setattr("connectonion.inbox.github.shutil.which", lambda name: "/usr/bin/gh")
    bot.account = "alice"
    attempts, waits = [], []
    real = bot.scan

    def flaky(inbox, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("error connecting to api.github.com")
        return real(inbox, since=START, now=LATER)
    monkeypatch.setattr(bot, "scan", flaky)
    bot._sleep = waits.append
    bot.run(box, rounds=2)
    assert len(attempts) == 2 and waits == [60.0]
    assert box.connection_state()["state"] == "connected"
    assert "scan failed" in box.logfile.read_text()


def test_run_stops_with_the_next_command_when_nothing_is_watched(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    monkeypatch.setattr("connectonion.inbox.github.shutil.which", lambda name: "/usr/bin/gh")
    with pytest.raises(ListenerStopped, match="co github watch"):
        GitHub().run(Inbox("github"), rounds=1)


def test_to_message_digest_ignores_the_time_it_was_seen():
    assert to_message("acme/app", 1, "issue", "created", issue()).id == \
        to_message("acme/app", 1, "issue", "created", issue()).id
    assert to_message("acme/app", 1, "issue", "created", issue()).id != \
        to_message("acme/app", 1, "issue", "created", issue(body="changed")).id


def test_the_provider_is_registered_and_read_only():
    assert "github" in PROVIDERS
    assert GitHub.read_only is True
    assert not any(hasattr(GitHub, verb) for verb in ("send", "edit", "revoke", "react"))


# ---- CLI ------------------------------------------------------------------

def commands():
    import typer.main

    from connectonion.cli.main import app
    return typer.main.get_command(app).commands["github"].commands


def test_the_group_offers_reads_and_queue_verbs_and_nothing_that_writes():
    verbs = set(commands())
    assert {"watch", "unwatch", "watches", "issues", "pulls", "issue",
            "listen", "receive", "done", "check", "ls", "chats", "log", "consume"} <= verbs
    assert not verbs & {"send", "reply", "edit", "delete", "react"}


def test_the_help_says_it_is_experimental_and_where_to_report():
    from connectonion.cli.main import app
    result = CliRunner().invoke(app, ["github", "--help"], env={"COLUMNS": "400"})
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "Experimental:" in text
    assert "Not yet tested against a real account; report problems at https://github.com/openonion/connectonion/issues" in text
    assert "never writes" in text


@pytest.mark.parametrize("argv,expected", [
    (["issues", "acme/app"], ["issue", "list", "--repo", "acme/app", "--state", "open", "--limit", "20", "--json"]),
    (["pulls", "acme/app", "--state", "merged", "-n", "5"],
     ["pr", "list", "--repo", "acme/app", "--state", "merged", "--limit", "5", "--json"]),
    (["issue", "acme/app", "2147"], ["issue", "view", "2147", "--repo", "acme/app", "--json"]),
])
def test_reads_run_gh_with_an_argument_list(argv, expected, monkeypatch):
    from connectonion.cli.main import app
    from connectonion.cli.commands import github_commands
    seen = []
    monkeypatch.setattr(github_commands.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr(github_commands.subprocess, "run",
                        lambda args, **kw: seen.append((args, kw)) or subprocess.CompletedProcess(args, 0))
    result = CliRunner().invoke(app, ["github", *argv])
    assert result.exit_code == 0, result.output
    args, kwargs = seen[0]
    assert args[0] == "/usr/bin/gh" and args[1:len(expected) + 1] == expected
    assert "shell" not in kwargs


def test_reads_refuse_a_bad_repository_before_running_gh(monkeypatch):
    from connectonion.cli.main import app
    from connectonion.cli.commands import github_commands
    monkeypatch.setattr(github_commands.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr(github_commands.subprocess, "run", lambda *a, **k: pytest.fail("gh ran"))
    assert CliRunner().invoke(app, ["github", "issues", "--", "--repo=x/y"]).exit_code == 2
    assert CliRunner().invoke(app, ["github", "pulls", "acme/app", "--state", "draft"]).exit_code == 2


def test_reads_keep_gh_exit_code_and_name_gh_when_missing(monkeypatch):
    from connectonion.cli.main import app
    from connectonion.cli.commands import github_commands
    monkeypatch.setattr(github_commands.shutil, "which", lambda name: None)
    result = CliRunner().invoke(app, ["github", "issues", "acme/app"])
    assert result.exit_code == 3 and "GitHub CLI (gh) is not installed" in result.output
    monkeypatch.setattr(github_commands.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr(github_commands.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 4))
    assert CliRunner().invoke(app, ["github", "issue", "acme/app", "1"]).exit_code == 4


def test_watch_unwatch_and_watches_through_the_cli(tmp_path, monkeypatch):
    from connectonion.cli.main import app
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    runner = CliRunner()
    result = runner.invoke(app, ["github", "watch", "acme/app", "--interval", "120"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["repos"] == ["acme/app"]
    assert json.loads(runner.invoke(app, ["github", "watches"]).stdout)["interval"] == 120
    assert runner.invoke(app, ["github", "watch", "not-a-repo"]).exit_code == 2
    assert json.loads(runner.invoke(app, ["github", "unwatch", "acme/app"]).stdout)["repos"] == []


def test_consume_keeps_the_output_local_and_finishes_the_record(setup, monkeypatch, capsys):
    import sys

    from connectonion.cli.commands import listen_commands
    bot, box, _, _ = setup
    bot.scan(box, since=START, now=LATER)
    monkeypatch.setattr(Inbox, "ensure_listener", lambda self, **_: 1)
    monkeypatch.setattr(listen_commands, "provider", lambda name: bot)
    monkeypatch.setattr(bot, "missing", lambda: [])
    capsys.readouterr()
    listen_commands.handle_consume(
        "github", [sys.executable, "-c", "import json,sys; print(json.load(sys.stdin)['event']['number'])"],
        once=True)
    assert capsys.readouterr().out.strip() == "1"
    assert not box.unread()
    assert not box.sent.exists() or not box.sent.read_text().strip()
