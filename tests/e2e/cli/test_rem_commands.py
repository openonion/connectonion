"""Read-only CLI acceptance, written before co rem command group."""

import importlib
import json
import re
import shlex
import subprocess
import sys
import urllib.parse
from pathlib import Path

import httpx
import pytest
import yaml
from rich.text import Text
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.config import default_config, prepare
from connectonion.rem.files import Notebook

pytestmark = pytest.mark.usefixtures("rem_clock")

runner = CliRunner()


def invoke(root, *args):
    return runner.invoke(app, ["rem", "--root", str(root), *args])


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("number,reason,second", [
    (2, "No such file or directory", None),
    (13, "Permission denied", None),
    (18, "Invalid cross-device link", "destination.jsonl"),
])
def test_rem_os_errors_name_files_and_reason(tmp_path, monkeypatch, as_json, number, reason, second):
    path = tmp_path / "sessions" / "vanished rollout.jsonl"
    destination = str(tmp_path / second) if second else None

    def fail(root, **kwargs):
        raise OSError(number, reason, str(path), None, destination)

    monkeypatch.setattr("connectonion.rem.service.status", fail)
    result = invoke(tmp_path, *(["--json"] if as_json else []), "status")
    assert result.exit_code == 1, result.output
    message = json.loads(result.stdout)["data"] if as_json else Text.from_ansi(result.output).plain
    assert str(path) in message
    assert reason in message
    if destination:
        assert destination in message
    assert "config" in (json.loads(result.stdout)["next"] if as_json else result.output)


@pytest.mark.parametrize("args", [(), ("status",), ("config",), ("subscriptions",),
                                 ("search", "--in", "people"), ("logs",), ("search", "Alice")])
def test_inspection_before_start_does_not_create_files(tmp_path, args):
    root = tmp_path / "rem"
    result = invoke(root, *args)
    assert result.exit_code == 0, result.output
    assert "Next:" in result.output
    assert not root.exists()


def test_file_listing_show_and_literal_search(tmp_path):
    prepare(tmp_path)
    Notebook(tmp_path).write("people/alice.md", "# Alice\nWorks on Project Aurora.")
    listing = invoke(tmp_path, "search", "--in", "people")
    assert listing.exit_code == 0
    assert "people/alice.md" in listing.output
    assert "show people/alice.md" in listing.output
    shown = invoke(tmp_path, "show", "people/alice.md")
    assert shown.exit_code == 0
    assert "Works on Project Aurora" in shown.output
    matches = invoke(tmp_path, "search", "aurora", "--type", "people")
    assert matches.exit_code == 0
    assert "people/alice.md" in matches.output


def test_show_project_folder_name_and_cross_kind_ambiguity(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_project("projects/harbour-a13bd.md", "Harbour Console", ["/fictional/work/harbour"])
    shown = invoke(tmp_path, "show", "HARBOUR")
    assert shown.exit_code == 0, shown.output
    assert "# Harbour Console" in shown.output
    notebook.write("orgs/harbour.md", "# Harbour\nFictional organisation details.")
    ambiguous = invoke(tmp_path, "show", "harbour")
    assert ambiguous.exit_code == 1
    assert "projects/harbour-a13bd.md" in ambiguous.output and "orgs/harbour.md" in ambiguous.output
    assert "organisation details" not in ambiguous.output


def test_addresses_held_for_review_are_listed_only_when_asked_for(tmp_path):
    """#1844: a nameless address the owner never wrote to stays off the list until promoted."""
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    notebook.stub_person("people/alice.md", "Alice")
    notebook.stub_person("people/x7.md", "x7@shop.example", ["x7@shop.example"])
    write_json(state_path(tmp_path, "map.json"), {"people": [{"record": "people/alice.md"},
                                                             {"record": "people/x7.md", "needs_review": True}]})
    listing = invoke(tmp_path, "--json", "search", "--in", "people")
    assert json.loads(listing.output)["data"] == ["people/alice.md"]
    assert json.loads(invoke(tmp_path, "--json", "search").output)["data"]["people"] == 1
    held = invoke(tmp_path, "--json", "search", "--in", "people", "--review")
    assert json.loads(held.output)["data"] == ["people/x7.md"]
    assert invoke(tmp_path, "search", "--in", "projects", "--review").exit_code != 0


def test_list_people_puts_the_most_mailed_first_not_the_first_file_name(tmp_path):
    """#1670: sorted by file name, an agent's 0x… mailbox came before colleagues."""
    from connectonion.rem.files import state_path, write_json

    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    for record in ("people/0x3c3ae74550.md", "people/alice.md", "people/zoe.md"):
        notebook.write(record, "# " + record)
    write_json(state_path(tmp_path, "map.json"), {"people": [
        {"record": "people/0x3c3ae74550.md", "mails": 2},
        {"record": "people/zoe.md", "mails": 180},
        {"record": "people/alice.md", "mails": 40}]})

    listing = invoke(tmp_path, "--json", "search", "--in", "people")

    assert json.loads(listing.stdout)["data"] == ["people/zoe.md", "people/alice.md", "people/0x3c3ae74550.md"]


def test_json_next_command_preserves_custom_root(tmp_path):
    root = tmp_path / "co rem with spaces"
    result = runner.invoke(app, ["rem", "--root", str(root), "--json", "status"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["next"].startswith("co rem --root ")
    assert str(root) in payload["next"]
    assert "Not started" in payload["data"]["state"]


def test_missing_record_is_nonzero_and_names_a_real_recovery_command(tmp_path):
    result = invoke(tmp_path, "show", "people/missing.md")
    assert result.exit_code == 1
    assert "Record not found" in result.output
    assert "search --in people" in result.output


def test_usage_error_names_help(tmp_path):
    result = invoke(tmp_path, "no-such-command")
    assert result.exit_code == 2
    # Rich can insert style boundaries inside an option in a colored terminal.
    assert "--help" in Text.from_ansi(result.output).plain


def test_read_commands_do_not_invoke_a_provider(tmp_path, monkeypatch):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("spawned a provider"))
    for args in [("status",), ("search", "--in", "notes"), ("logs",), ("config",)]:
        result = invoke(tmp_path, *args)
        assert result.exit_code == 0, result.output


def test_config_set_is_explicit_and_does_not_prepare_content(tmp_path):
    root = tmp_path / "rem"
    result = invoke(root, "config", "set", "schedule.timezone", "Australia/Sydney",
                    "model", "gpt-5.6-luna", "--no-check")
    assert result.exit_code == 0, result.output
    assert (root / "config.yaml").is_file()
    assert not (root / "people").exists()
    assert "gpt-5.6-luna" in invoke(root, "config").output


def test_config_set_model_checks_it_on_a_fixture_page_and_records_its_tier(tmp_path, monkeypatch):
    """#1847: the tier comes from what the model did, not from its name."""
    def plain_model(workspace, prompt, config, stage):   # can reply, cannot drive tools
        page = re.search(r"^# Ada Fixture$.*?^Investigation:[^\n]*$", prompt, re.M | re.S).group(0)
        source = re.search(r"gmail:[0-9a-f]{12}", prompt).group(0)
        return {"outcome": "natural", "usage": None, "result": page.replace(
            "## Who they are\n- Unknown — not investigated yet",
            "## Who they are\n- Head of research at Lovelace Instruments. [1]").replace(
            "- (none yet)", f"- [1] {source}").replace("- Unknown — not investigated yet", "- Unknown")}

    monkeypatch.setattr("connectonion.rem.runner.run_task", plain_model)
    root = tmp_path / "rem"
    result = invoke(root, "config", "set", "model", "gpt-7-nova")
    assert result.exit_code == 0, result.output
    assert "Tier: summary" in result.stdout
    recorded = json.loads((root / ".state/tier.json").read_text())
    assert (recorded["tier"], recorded["model"]) == ("summary", "gpt-7-nova")
    assert not (root / "people").exists()
    shown = invoke(root, "config").output
    assert "In force: summary" in shown and shown.rstrip().endswith(f"Next: co rem --root {root} status")
    invoke(root, "config", "set", "model", "gpt-7-pico", "--no-check")
    shown = invoke(root, "config").output
    assert "last checked for codex gpt-7-nova" in shown
    # The check is named in the tier's note; Next no longer reads as "set the model" (#1974).
    assert f"co rem --root {root} config set model gpt-7-pico (one or two model calls)" in shown
    assert shown.rstrip().endswith(f"Next: co rem --root {root} status")


@pytest.mark.parametrize("schedule", [None, {}, {"times": ["17:00"], "timezone": "Not/AZone"}])
def test_malformed_config_has_a_diagnostic_without_rewriting(tmp_path, schedule):
    config = default_config()
    config["schedule"] = schedule
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    original = path.read_bytes()
    for args in [("status",), ("config", "set", "schedule.times", "18:00")]:
        result = invoke(tmp_path, *args)
        assert result.exit_code == 1
        assert "Next:" in result.output
        assert "config" in result.output.lower() or "timezone" in result.output.lower()
        assert path.read_bytes() == original


@pytest.mark.parametrize("json_mode", [False, True])
def test_real_process_piped_output_keeps_next_command(tmp_path, json_mode):
    root = tmp_path / "not initialized"
    command = [sys.executable, "-m", "connectonion.cli.main", "rem", "--root", str(root)]
    if json_mode:
        command.append("--json")
    result = subprocess.run(command + ["status"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    next_command = json.loads(result.stdout)["next"] if json_mode else result.stdout.split("Next: ")[1].strip()
    assert "co rem --root " in next_command
    assert str(root) in next_command
    assert next_command.endswith(" init")  # nothing built yet: the step status names
    assert not root.exists()


def test_open_renders_a_local_page_without_touching_the_notebook(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    prepare(tmp_path)
    Notebook(tmp_path).write("people/alice.md", "# Alice\n")
    result = invoke(tmp_path, "open", "--no-launch")
    assert result.exit_code == 0, result.output
    assert opened == []
    assert ".html" in result.output and "Next:" in result.output
    assert Notebook(tmp_path).list() == ["people/alice.md"]
    launched = invoke(tmp_path, "open")
    assert launched.exit_code == 0, launched.output
    assert len(opened) == 1 and opened[0].startswith("file://")


OWNER = "0x" + "a" * 64


def _owner_notebook(tmp_path, monkeypatch, *, host):
    """The default ~/.co/rem under a tmp home, an identity, and a Host that is
    offline (None), answers directly ("direct"), or is reachable only through the
    relay ("relay": behind NAT, on another machine). The relay's HTTP answer is
    faked at the transport and direct resolution at resolve_endpoint, so the real
    presence check runs on the record shape production sends."""
    from datetime import datetime, timezone
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    root = tmp_path / ".co/rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice\nWorks on Project Aurora.")
    monkeypatch.setattr("connectonion.address.load", lambda directory: {"address": OWNER})
    asked = []
    # By module object: connectonion.network re-exports a `connect` function
    # that shadows the module in a dotted-string lookup.
    connect = importlib.import_module("connectonion.network.connect")

    def relay_api(request):
        asked.append(request.url.path.rsplit("/", 1)[-1])
        held = host == "relay"
        return httpx.Response(200, json={
            "endpoints": ["http://10.0.0.5:8000", "ws://10.0.0.5:8000/ws"],
            "relay": "wss://oo.openonion.ai" if held else None,
            "last_seen": datetime.now(timezone.utc).replace(tzinfo=None).isoformat() if held else None,
            "profile": None})
    real_client = httpx.AsyncClient
    monkeypatch.setattr(connect.httpx, "AsyncClient",
                        lambda **kw: real_client(**kw, transport=httpx.MockTransport(relay_api)))

    async def resolve(address, relay_url, timeout=3.0):
        return "ws://127.0.0.1:8000/ws" if host == "direct" else None
    monkeypatch.setattr(connect, "resolve_endpoint", resolve)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    return root, asked, opened


def _plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_default_open_falls_back_to_a_snapshot_that_exists_and_renders_the_pages(tmp_path, monkeypatch):
    """A bare `co rem open` serves the live reader from this computer's co ai
    (owner, 2026-10-15). When co ai cannot start, the snapshot opens instead and
    says why -- the page asked for is still shown, so this is not a failure."""
    _, asked, opened = _owner_notebook(tmp_path, monkeypatch, host=None)
    monkeypatch.setattr("connectonion.rem.live_host.ensure_local", lambda address, **k: (None, "co ai exited during startup"))
    result = runner.invoke(app, ["rem", "open", "--no-launch"])
    assert result.exit_code == 0, result.output
    output = _plain(result.output)
    assert "co ai exited during startup" in output
    link = re.search(r"^Link: (file://\S+)$", output, re.M).group(1)
    snapshot = Path(urllib.parse.unquote(urllib.parse.urlparse(link).path))
    assert snapshot.is_file() and "Works on Project Aurora" in snapshot.read_text(encoding="utf-8")
    assert opened == [] and asked == []
    # A changed notebook opens the saved page at once, marked while it is rebuilt behind it.
    from connectonion.rem import reader
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: True)
    Notebook(tmp_path / ".co/rem").write("people/bob.md", "# Bob\nJoined yesterday.")
    assert runner.invoke(app, ["rem", "open", "--no-launch"]).exit_code == 0
    assert "Joined yesterday" not in snapshot.read_text(encoding="utf-8")
    assert 'id="rem-updating"' in snapshot.read_text(encoding="utf-8")
    reader.refresh(tmp_path / ".co/rem", ("file",))          # what the detached build runs
    assert runner.invoke(app, ["rem", "open", "--no-launch"]).exit_code == 0
    assert "Joined yesterday" in snapshot.read_text(encoding="utf-8")
    assert "rem-updating" not in snapshot.read_text(encoding="utf-8")


def test_default_open_never_prints_a_chat_openonion_route(tmp_path, monkeypatch):
    """The default is the reader served on this computer, never O Chat's route,
    even with the Host online and O Chat serving it (--live asks for that)."""
    _, _, opened = _owner_notebook(tmp_path, monkeypatch, host="direct")
    monkeypatch.setattr("connectonion.rem.live_host.ensure_local",
                        lambda address, **k: ("http://127.0.0.1:8123/rem?token=t", None))
    result = runner.invoke(app, ["rem", "--json", "open"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    assert "chat.openonion.ai" not in data["link"] and data["link"].startswith("http://127.0.0.1:")
    assert opened == [data["link"]]


def test_live_with_failed_host_startup_labels_the_snapshot_and_names_co_ai(tmp_path, monkeypatch):
    _, asked, opened = _owner_notebook(tmp_path, monkeypatch, host=None)
    monkeypatch.setattr("connectonion.rem.live_host.ensure_online", lambda address, **k: "co ai is not online; see startup log")
    result = runner.invoke(app, ["rem", "open", "--live"])
    assert result.exit_code == 1, result.output
    output = _plain(result.output)
    assert asked == [OWNER]
    assert "not online" in output and "co ai" in output
    assert len(opened) == 1 and opened[0].startswith("file://")
    assert "chat.openonion.ai" not in opened[0]


def test_live_with_the_host_online_opens_the_live_url(tmp_path, monkeypatch):
    _, asked, opened = _owner_notebook(tmp_path, monkeypatch, host="direct")
    result = runner.invoke(app, ["rem", "open", "--live", "--no-launch"])
    assert result.exit_code == 0, result.output
    assert asked == [OWNER] and opened == []
    assert f"https://chat.openonion.ai/{OWNER}/rem" in _plain(result.output)


def test_live_with_the_host_reachable_only_through_the_relay_opens_the_live_url(tmp_path, monkeypatch):
    """A Host behind NAT or on another machine has no endpoint this machine can
    reach, but O Chat reaches it through the relay, so it is online."""
    _, asked, opened = _owner_notebook(tmp_path, monkeypatch, host="relay")
    result = runner.invoke(app, ["rem", "open", "--live", "--no-launch"])
    assert result.exit_code == 0, result.output
    assert asked == [OWNER] and opened == []
    assert f"https://chat.openonion.ai/{OWNER}/rem" in _plain(result.output)


def test_live_on_a_custom_root_says_why_and_opens_the_snapshot(tmp_path, monkeypatch):
    """The live view reads the default notebook through the co ai identity (#1637);
    a custom --root is not assumed to belong to it."""
    _, asked, _ = _owner_notebook(tmp_path, monkeypatch, host="direct")
    root = tmp_path / "other"
    prepare(root)
    result = invoke(root, "open", "--live", "--no-launch")
    assert result.exit_code == 0, result.output
    assert asked == [] and "file://" in _plain(result.output)


def test_open_before_start_creates_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: True)
    root = tmp_path / "rem"
    result = invoke(root, "open")
    assert result.exit_code == 0, result.output
    assert not root.exists()


class _CliScheduler:
    installations, uninstalled = [], []

    def install(self, root, config):
        self.installations.append(root)
        return {"scheduler": "fake", "label": "fake", "plist": "/dev/null"}

    def uninstall(self, root):
        self.uninstalled.append(root)
        return True

    def installed(self, root):
        return root in self.installations and root not in self.uninstalled

    def describe(self, root):
        return {"installed": True}


@pytest.fixture
def lifecycle(tmp_path, monkeypatch):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr("connectonion.rem.service.codex_sessions_root", lambda: sessions)
    monkeypatch.setattr("connectonion.rem.schedule.default_scheduler", lambda *args, **kwargs: _CliScheduler())
    calls = []

    def fake_codex(notebook, items, config):
        calls.append(items)
        return {"usage": None, "changed": []}
    monkeypatch.setattr("connectonion.rem.runner.run_stage", fake_codex)
    return tmp_path / "rem", sessions, calls


def test_sync_before_start_is_refused_and_names_start(lifecycle):
    root, sessions, calls = lifecycle
    result = invoke(root, "sync")
    assert result.exit_code == 1
    assert "start" in result.output and calls == []


def test_noninteractive_start_cannot_consent_silently(lifecycle, monkeypatch):
    root, sessions, calls = lifecycle
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    result = invoke(root, "start")
    assert result.exit_code == 1
    assert "--yes" in result.output
    summary = result.output.split("A noninteractive run")[0]
    assert "codex sessions: 0 found, will be read" in summary
    assert "gmail: waiting for co auth google" in summary
    assert "whatsapp: not subscribed" in summary
    assert len(summary.splitlines()) <= 25
    assert "Input chars per batch" not in summary
    assert "/inbox/whatsapp" not in summary and str(sessions) not in summary
    assert not (root / ".state" / "consent.json").exists()


def test_terminal_start_prints_summary_and_undo_then_proceeds(lifecycle, monkeypatch):
    root, sessions, calls = lifecycle
    # Typer may provide its own streams instead of Click's; use the runner's
    # actual stdin type so the command takes the interactive path in either.
    with runner.isolation():
        monkeypatch.setattr(type(sys.stdin), "isatty", lambda self: True)
        result = runner.invoke(app, ["rem", "--root", str(root), "start"], input="n\n")
    assert result.exit_code == 0, result.output
    output = Text.from_ansi(result.output).plain
    assert "Read these sources with this model and schedule?" not in output
    assert f"Details: co rem --root {root} config" in output
    assert f"co rem --root {root} stop" in output
    assert "Undo REM setup:" in output
    assert (root / ".state" / "consent.json").exists()


def test_terminal_start_prints_only_consent_changes_on_restart(lifecycle, monkeypatch):
    root, _, _ = lifecycle
    assert invoke(root, 'start', '--yes').exit_code == 0
    from connectonion.rem.config import set_config
    set_config(root, ['schedule.times', '03:00'])
    with runner.isolation():
        monkeypatch.setattr(type(sys.stdin), 'isatty', lambda self: True)
        result = runner.invoke(app, ['rem', '--root', str(root), 'start'])
    assert result.exit_code == 0, result.output
    assert 'Consent changes:' in result.output
    assert 'schedule.times:' in result.output and '03:00' in result.output
    assert 'Sources:' not in result.output and 'Permissions:' not in result.output
    assert 'Read these sources' not in result.output


def test_start_yes_then_stop(lifecycle):
    root, sessions, calls = lifecycle
    result = invoke(root, "start", "--yes")
    assert result.exit_code == 0, result.output
    assert (root / ".state" / "consent.json").is_file()
    assert _CliScheduler.installations and "status" in result.output.split("Next:")[1]
    stopped = invoke(root, "stop")
    assert stopped.exit_code == 0, stopped.output
    assert _CliScheduler.uninstalled and "start" in stopped.output.split("Next:")[1]


def test_consent_details_stay_available_in_config_and_json(lifecycle):
    root, sessions, calls = lifecycle
    human = invoke(root, "config")
    structured = invoke(root, "--json", "config")
    assert human.exit_code == structured.exit_code == 0
    assert "Input chars per batch:" in human.output
    assert "Depth slot minutes:" in human.output
    config = json.loads(structured.stdout)["data"]["config"]
    assert config["limits"]["input_chars_per_batch"] == 200000
    assert config["limits"]["depth_slot_minutes"] == 60


def test_init_offers_start_and_yes_installs_without_a_duplicate_sync(lifecycle, monkeypatch):
    root, sessions, calls = lifecycle
    monkeypatch.setattr("connectonion.rem.service.run_sync", lambda *a, **kw: pytest.fail("init repeated sync"))
    monkeypatch.setattr("connectonion.rem.runner.ready", lambda config: ("runner unavailable", "install runner"))
    deferred = invoke(root, "--json", "init", "--no-investigate")
    assert deferred.exit_code == 0, deferred.output
    assert json.loads(deferred.stdout)["data"]["background"]["started"] is False
    assert not (root / ".state" / "consent.json").exists()
    approved = invoke(root, "--json", "init", "--no-investigate", "--yes")
    assert approved.exit_code == 0, approved.output
    assert json.loads(approved.stdout)["data"]["background"]["started"] is True
    assert (root / ".state" / "consent.json").is_file()
    assert _CliScheduler.installations[-1] == root.resolve() and calls == []
    assert json.loads(approved.stdout)['next'].endswith(' status')


def test_init_estimate_and_no_start_leave_the_scheduler_alone(lifecycle):
    root, sessions, calls = lifecycle
    _CliScheduler.installations.clear()
    for args in (("--estimate-only", "--yes"), ("--no-investigate", "--no-start", "--yes")):
        result = invoke(root, "--json", "init", *args)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["data"]["background"]["started"] is False
    # --yes approves the sources the map scans (#2443: nothing is scanned before
    # consent); neither run installs the schedule.
    assert _CliScheduler.installations == []


def test_subscribe_and_unsubscribe_round_trip(lifecycle):
    root, sessions, calls = lifecycle
    result = invoke(root, "subscribe", "codex", "--project", str(sessions.parent), "--since", "30d")
    assert result.exit_code == 0, result.output
    listing = invoke(root, "--json", "subscriptions")
    data = json.loads(listing.stdout)["data"]
    custom = [name for name in data if name.startswith("codex-")]
    assert custom and data[custom[0]]["project"] == str(sessions.parent.resolve())
    off = invoke(root, "unsubscribe", "codex")
    assert off.exit_code == 0
    assert json.loads(invoke(root, "--json", "subscriptions").stdout)["data"]["codex"]["enabled"] is False


def test_scheduled_sync_is_quiet_when_no_slot_is_due(lifecycle, monkeypatch):
    from datetime import datetime, timezone
    root, sessions, calls = lifecycle
    # Half past the hour: no saved time is within the early-fire window, whatever the zone.
    monkeypatch.setattr("connectonion.rem.service.now", lambda: datetime(2026, 11, 4, 10, 30, tzinfo=timezone.utc))
    assert invoke(root, "start", "--yes").exit_code == 0
    result = invoke(root, "--json", "sync", "--scheduled")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["due"] is False


def test_sync_all_is_the_backfill(lifecycle):
    root, sessions, calls = lifecycle
    assert invoke(root, "start", "--yes").exit_code == 0
    result = invoke(root, "--json", "sync", "--all")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["outcome"] == "caught_up"


def _spend_the_day(root):
    """A run record that used the whole day's cap, as a busy real day leaves."""
    import uuid
    from datetime import timedelta
    from connectonion.rem.config import read_config
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.service import now
    record_id = "run_" + uuid.uuid4().hex
    cap = read_config(root)["limits"]["runner_calls_per_day"]   # the cap itself moved (#2032)
    write_json(state_path(root, f"runs/{record_id}.json"),
               {"id": record_id, "started_at": (now() - timedelta(minutes=1)).isoformat(),
                "runner_attempts": cap, "outcome": "completed", "items": 1})


def test_a_sync_refused_by_the_cap_is_in_logs_and_says_when_it_resets(lifecycle, rem_sydney_slot):
    """#1957: "Next: co rem logs" pointed at a listing with nothing in it."""
    from tests.unit.test_rem_source import rollout
    root, sessions, calls = lifecycle
    assert invoke(root, "start", "--yes").exit_code == 0
    _spend_the_day(root)
    rollout(sessions / "rollout-a.jsonl", [("user", "one more thing")], timestamp=rem_sydney_slot.isoformat())
    refused = invoke(root, "sync")
    assert refused.exit_code == 1 and calls == []
    assert "resets" in refused.output and "limits.runner_calls_per_day" in refused.output
    assert refused.output.rstrip().endswith(" config")   # Next names where the cap is set
    logs = json.loads(invoke(root, "--json", "logs").stdout)["data"]
    assert logs[0]["outcome"] == "refused"
    dry = json.loads(invoke(root, "--json", "sync", "--dry-run").stdout)["data"]
    assert dry["daily_cap"]["remaining"] == 0 and dry["daily_cap"]["resets_at"]


def _recording_runner(monkeypatch, calls, stop_after=None):
    """The maintainer as sync calls it, one call per batch; no model."""
    def run_stage(notebook, items, config, **options):
        if stop_after is not None and len(calls) >= stop_after:
            raise KeyboardInterrupt
        calls.append(items)
        return {"usage": None, "changed": []}
    monkeypatch.setattr("connectonion.rem.runner.run_stage", run_stage)


def test_sync_all_reports_each_batch_and_stops_at_the_cap(lifecycle, monkeypatch, rem_sydney_slot):
    from connectonion.rem.config import set_config
    from tests.unit.test_rem_source import rollout
    root, sessions, calls = lifecycle
    _recording_runner(monkeypatch, calls)
    assert invoke(root, "start", "--yes").exit_code == 0
    set_config(root, ["limits.items_per_batch", "2", "limits.extract_items_per_batch", "2",
                      "limits.runner_calls_per_day", "2"])
    rollout(sessions / "rollout-a.jsonl", [("user", f"fact {n}") for n in range(7)],
            timestamp=rem_sydney_slot.isoformat())
    result = invoke(root, "sync", "--all")
    assert len(calls) == 2 and result.exit_code == 1
    assert "Batch 1:" in result.stderr and "Batch 2:" in result.stderr
    assert "2 batches" in result.output and "resets" in result.output


def test_ctrl_c_during_sync_all_says_what_finished(lifecycle, monkeypatch, rem_sydney_slot):
    from connectonion.rem.config import set_config
    from tests.unit.test_rem_source import rollout
    root, sessions, calls = lifecycle
    assert invoke(root, "start", "--yes").exit_code == 0
    set_config(root, ["limits.items_per_batch", "2", "limits.extract_items_per_batch", "2"])
    rollout(sessions / "rollout-a.jsonl", [("user", f"fact {n}") for n in range(7)],
            timestamp=rem_sydney_slot.isoformat())
    _recording_runner(monkeypatch, calls, stop_after=1)
    result = invoke(root, "sync", "--all")
    assert result.exit_code == 130
    assert "1 batch finished" in result.stderr


def test_usage_command_shows_where_tokens_went(tmp_path):
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    runs = state_path(tmp_path, "runs")
    runs.mkdir(parents=True, exist_ok=True)
    write_json(runs / "run_a.json", {"id": "run_a", "started_at": "2026-09-08T01:00:00+00:00", "outcome": "completed",
                                     "model": "gpt-5.6-luna", "items": 10, "chars_in": 5000, "seconds": 20.0,
                                     "usage": {"input_tokens": 1000, "output_tokens": 100},
                                     "usage_by_stage": {"maintain": {"input_tokens": 1000, "output_tokens": 100}},
                                     "items_by_source": {"outlook": 10}})
    result = invoke(tmp_path, "usage")
    assert result.exit_code == 0, result.output
    assert "outlook" in result.output and "maintain" in result.output and "gpt-5.6-luna" in result.output
    assert "Next:" in result.output
    empty = invoke(tmp_path / "nothing", "usage")
    assert empty.exit_code == 0 and "0" in empty.output


@pytest.mark.parametrize("stage", ["abstract"])
def test_skill_entry_points_delegate_and_return_a_next_command(tmp_path, monkeypatch, stage):
    """Abstract writes from the decisions captured on session pages (#2997, #3053),
    so with none waiting it starts no model; one waiting line makes it delegate."""
    calls = []

    def run(notebook, items, config, **kw):
        calls.append((notebook.root, [item["record"] for item in items], kw["stage"]))
        notebook.write("decisions/keep-receipts.md",
                       "# Keep receipts\n\n“Keep receipts.” [1]\n\n## Sources\n- [1] codex:fixture:7\n")
        return {"changed": ["decisions/keep-receipts.md"], "usage": None, "report": "done"}

    monkeypatch.setattr("connectonion.rem.runner.run_stage", run)
    idle = invoke(tmp_path, "--json", "catchup", "--only", stage)
    assert idle.exit_code == 0 and json.loads(idle.output)["data"]["rounds"] == [] and calls == []
    prepare(tmp_path)
    Notebook(tmp_path).write("sessions/backlog.md", "# Backlog\n\n## Decisions\n- “Keep receipts.” [1]\n\n"
                                                    "## Sources\n- [1] codex:fixture:7\n")
    result = invoke(tmp_path, "--json", "catchup", "--only", stage)
    assert result.exit_code == 0, result.output
    output = json.loads(result.output)
    assert output["ok"] and output["next"].startswith("co rem")
    assert output["data"]["written"] == 1
    assert calls == [(tmp_path, ["sessions/backlog.md"], stage)]


def test_people_roster_returns_identity_and_existing_path(tmp_path):
    prepare(tmp_path)
    Notebook(tmp_path).stub_person("people/corin.md", "Corin Marsh", ["odi"], email="corin@example.org")
    result = invoke(tmp_path, "--json", "search", "--in", "people", "--aliases")
    assert result.exit_code == 0, result.output
    output = json.loads(result.stdout)
    assert "corin@example.org" in str(output["data"])
    assert "people/corin.md" in str(output["data"]) and "odi" in str(output["data"])
    assert output["next"].endswith("show people/corin.md")


def test_init_builds_all_maps_without_model_or_investigation(tmp_path, monkeypatch):
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.runner.run_stage', lambda *a, **kw: pytest.fail('init must not start a model'))
    empty = tmp_path / 'empty-skills'
    empty.mkdir()
    result = invoke(tmp_path, '--json', 'init', '--skills-dir', str(empty))
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)['data']
    assert data['phase'] == 'mapped' and data['investigation'] == 'not started'
    for record in ('logs/people-map.md', 'logs/projects-map.md', 'logs/orgs-map.md', 'skills/catalog/index.md'):
        assert (tmp_path / record).is_file()
    assert (tmp_path / '.state/source-inventory.md').is_file()
    assert (tmp_path / '.state/source-inventory.jsonl').is_file()
    plain = invoke(tmp_path, 'init', '--skills-dir', str(empty))
    assert plain.exit_code == 0, plain.output
    # One finished line per stage (#1943), not every step.
    assert '✓ mapped installed skills: 0' in plain.output
    assert '✓ mapped projects: 0' in plain.output


def test_init_archives_connected_mail_body_for_later_investigation(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    # The archive is under test, not the runner: no model turn whatever is installed.
    monkeypatch.setattr('connectonion.rem.runner.ready', lambda config: ('Claude Code is not installed', 'npm install -g @anthropic-ai/claude-code'))
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: kind == 'gmail')
    when = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

    class Mail:
        def my_addresses(self): return {'me@example.org'}
        def list_between(self, start, end, limit):
            # The owner answers, so alice corresponds and has a page (#2057).
            return ([{'id': 'm1', 'date': when, 'from': 'alice@example.org',
                      'to': ['me@example.org'], 'subject': 'Decision'},
                     {'id': 'm2', 'date': when, 'from': 'me@example.org',
                      'to': ['alice@example.org'], 'subject': 'Re: Decision'}]
                    if start <= when < end else [])
        def get_email_body(self, message_id): return '--- Email Body ---\nThe decision'

    monkeypatch.setattr('connectonion.rem.service.mail_client', lambda kind: Mail())
    skills = tmp_path / 'empty-skills'
    skills.mkdir()
    result = invoke(tmp_path, '--json', 'init', '--days', '1', '--skills-dir', str(skills))
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)['data']
    assert data['mail_archive']['phase'] == 'complete'
    assert data['mail_archive']['saved'] == 2
    from connectonion.rem.mail_store import count
    assert count(tmp_path) == {'gmail': 2}
    person = next(row['record'] for row in data['people'] if row.get('address') == 'alice@example.org')
    assert 'The decision' not in (tmp_path / person).read_text()

    skipped = tmp_path / 'skipped'
    result = invoke(skipped, '--json', 'init', '--days', '1', '--skills-dir', str(skills), '--no-mail-archive')
    assert result.exit_code == 0, result.output
    assert not (skipped / '.state/mail/archive.json').exists()

    previous = (tmp_path / '.state/mail/archive.json').read_bytes()
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    disconnected = invoke(tmp_path, '--json', 'init', '--days', '1', '--skills-dir', str(skills))
    assert disconnected.exit_code == 0, disconnected.output
    assert json.loads(disconnected.stdout)['data']['mail_archive']['phase'] == 'previous_preserved'
    assert (tmp_path / '.state/mail/archive.json').read_bytes() == previous


def test_init_reports_failed_body_without_claiming_complete_archive(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    # The archive is under test, not the runner: no model turn whatever is installed.
    monkeypatch.setattr('connectonion.rem.runner.ready', lambda config: ('Claude Code is not installed', 'npm install -g @anthropic-ai/claude-code'))
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: kind == 'gmail')
    when = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

    class Mail:
        def my_addresses(self): return {'me@example.org'}
        def list_between(self, start, end, limit):
            return ([{'id': 'm1', 'date': when, 'from': 'alice@example.org',
                      'to': ['me@example.org'], 'subject': 'Decision'}]
                    if start <= when < end else [])
        def get_email_body(self, message_id): raise TimeoutError('temporary')

    monkeypatch.setattr('connectonion.rem.service.mail_client', lambda kind: Mail())
    skills = tmp_path / 'empty-skills'
    skills.mkdir()
    result = invoke(tmp_path, '--json', 'init', '--days', '1', '--skills-dir', str(skills))
    # A missing body is a cache miss, not a mapping error: a real first run
    # (2026-10-01) lost every page to 1 of 1,880 bodies timing out.
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)['data']
    assert data['mail_archive']['phase'] == 'partial'
    assert data['mail_archive']['failed'] == 1
    assert (tmp_path / '.state/mail/archive.json').exists()
    assert not any(row['source'] == 'mail-archive' for row in data['errors'])
    assert any('could not be saved' in tip for tip in data['tips'])


def test_init_human_output_summarizes_map_instead_of_dumping_contacts():
    from connectonion.cli.commands.rem_output import render

    report = {'phase': 'mapped', 'days': 5, 'people': [{'address': f'user{i}@example.org'}
              for i in range(500)], 'orgs': [{}] * 10, 'projects': [{}] * 3,
              'skills': {'skills': [{'name': f'Skill {i % 2}'} for i in range(400)],
                         'created': ['one', 'two']},
              'created': ['three'], 'investigation': 'not started'}
    text = render(report, 'init')
    # 1.9.0a9: status's layout, counts right-aligned at one column.
    assert text.splitlines()[0] == 'co rem init · mapped · 5 days'
    assert 'People           500' in text and 'Projects           3' in text
    assert 'Skills             2 names · 400 installed copies' in text and 'New pages          3' in text
    assert 'user0@example.org' not in text
    assert len(text.splitlines()) < 20


def test_init_asks_whether_a_write_only_address_is_the_owner_s_own(tmp_path, monkeypatch):
    """The question is useless without the command that answers it, and the command
    is useless if it forgets the root the user chose (#1635)."""
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.map._mail_rows', lambda *a, **kw: ([
        {'name': 'openonion ai', 'address': 'ellis.a@example.com', 'mails': 106, 'sent': 106,
         'received': 0, 'one_way': True, 'first': '2026-06-25', 'last': '2026-09-23', 'boxes': ['gmail']}], set()))
    empty = tmp_path / 'empty-skills'
    empty.mkdir()
    root = tmp_path / 'co rem with spaces'
    result = invoke(root, '--json', 'init', '--skills-dir', str(empty))
    assert result.exit_code == 0, result.output
    asked = json.loads(result.output)['data']['confirm_own_addresses']
    assert len(asked) == 1
    assert '106 sent, none received' in asked[0]
    assert f"--root '{root}' init --mine ellis.a@example.com" in asked[0]

    plain = invoke(root, 'init', '--skills-dir', str(empty))
    assert plain.exit_code == 0, plain.output
    assert '✓ mapped installed skills' in plain.output
    assert '✓ mapped projects' in plain.output
    assert 'ellis.a@example.com' in Text.from_ansi(plain.output).plain


def test_init_says_how_many_addresses_are_held_for_review_and_where_to_see_them(tmp_path, monkeypatch):
    # A never-written sender gets no page now (#2057); the page still held is a
    # nameless address the owner writes to and never hears from.
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.map._mail_rows', lambda *a, **kw: ([
        {'name': '', 'address': 'x7@shop.example', 'mails': 5, 'sent': 0, 'received': 5, 'one_way': True},
        {'name': '', 'address': 'desk@quiet.example', 'mails': 3, 'sent': 3, 'received': 0, 'one_way': True}],
        set()))
    empty = tmp_path / 'empty-skills'
    empty.mkdir()
    root = tmp_path / 'rem'
    result = invoke(root, 'init', '--skills-dir', str(empty), '--no-investigate')
    assert result.exit_code == 0, result.output
    assert "Held for review, not investigated or listed (no name, never replied): 1." in result.output
    assert f"--root {root} search --in people --review" in result.output


@pytest.mark.parametrize("state,expected", [
    ("absent", "gmail: not connected; not searched. Connect it with co auth google"),
    ("broken", "gmail: authorized but could not be opened (TimeoutError); not searched. Check access with co auth status"),
    ("unsubscribed", "gmail: unsubscribed by the user; not searched. Restore it with co rem subscribe gmail"),
])
def test_init_says_which_of_the_four_source_states_a_mailbox_is_in(tmp_path, monkeypatch, state, expected):
    """Never connected, would not open, and switched off each send the user somewhere
    different, and 'not configured or disabled' sent them to the wrong place (#1616)."""
    connected = state != "absent"
    monkeypatch.setattr('connectonion.rem.service.subscriptions',
                        lambda root: {"gmail": {"id": "gmail", "kind": "gmail",
                                                "unsubscribed": state == "unsubscribed"}})
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: connected and kind == "gmail")

    def client(kind, **kw):
        raise TimeoutError("provider detail")
    monkeypatch.setattr('connectonion.rem.service.mail_client', client)
    empty = tmp_path / 'empty-skills'
    empty.mkdir()
    result = invoke(tmp_path, '--json', 'init', '--skills-dir', str(empty))
    payload = json.loads(result.output)
    coverage = payload['data']['coverage']
    assert expected in coverage
    assert 'provider detail' not in str(payload)          # the provider's own words stay out
    assert not any('not configured or disabled' in line for line in coverage)


def test_rem_overview_explains_lifecycle_without_initializing(tmp_path):
    root = tmp_path / 'new co rem'
    result = invoke(root)
    assert result.exit_code == 0, result.output
    for text in ('Build the notebook from', 'investigate', 'sync', '--json', '--help'):
        assert text in result.output
    assert result.output.rstrip().endswith(' init')
    assert not root.exists()


@pytest.mark.parametrize('command,message', [
    ('search', 'No pages found'), ('unfinished', 'No unfinished pages'),
    ('logs', 'No runs recorded'), ('review', 'No review candidates'),
    ('people', 'No people mapped'), ('reflections', 'No reflections recorded'),
])
def test_empty_human_results_are_explained(tmp_path, command, message):
    result = invoke(tmp_path, command)
    assert result.exit_code == 0, result.output
    assert message in result.output
    assert '\n[]\n' not in result.output
    assert 'Next:' in result.output


def _notebook_with_a_run(root, monkeypatch):
    """Two people (one written), three skills, gmail read by the round, one investigation today."""
    from connectonion.rem.files import state_path, write_json
    from connectonion.rem.service import now
    prepare(root)
    notebook = Notebook(root)
    notebook.stub_person('people/alice.md', 'Alice', ['alice@example.org'])
    notebook.stub_person('people/bob.md', 'Bob', ['bob@example.org'])
    notebook.note_investigation('people/alice.md', 'gmail')
    for name in ('deploy', 'blog', 'triage'):
        notebook.stub_skill(f'skills/catalog/{name}.md', name, f'/skills/{name}/SKILL.md')
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: kind == 'gmail')
    write_json(state_path(root, 'subscriptions.json'), {'gmail': {'id': 'gmail', 'kind': 'gmail', 'enabled': True,
                                                                  'consented': True, 'adapter': 'available'}})
    write_json(state_path(root, 'runs/run_' + 'a' * 32 + '.json'), {
        'id': 'run_' + 'a' * 32, 'started_at': now().isoformat(), 'phase': 'investigate',
        'record': 'people/alice.md', 'outcome': 'completed', 'changed': ['people/alice.md'],
        'runner_attempts': 0, 'usage': {'input_tokens': 91234, 'output_tokens': 812}, 'items': 3})


def test_status_is_a_dashboard_of_the_notebook_not_a_dump_of_fields(tmp_path, monkeypatch):
    """#1996: one header line, the notebook with skills, today, mailboxes with fixes, the last run.

    1.9.0a9 laid it out: today first, every value at one column, counts in a
    meter and right-aligned, a fix on the line under what it fixes."""
    _notebook_with_a_run(tmp_path, monkeypatch)
    lines = invoke(tmp_path, 'status').output.splitlines()
    assert lines[0] == 'co rem status · not started'
    assert lines[1] == '  run co rem start to authorize sources and begin'
    # A manual run records no runner attempts, and its tokens count all the same (#2008).
    today = lines.index('Today            1 page changed · 3 items read · 1 run')
    assert lines[today + 1] == '                 91k tokens in · 812 out'
    assert today < lines.index(next(line for line in lines if line.startswith('Notebook')))
    # Page stubs alone do not establish qualifying correspondents in the archive.
    assert '  People         ○○○○○○○○○○  0 of 0     —' in lines
    assert '  People coverage pages for correspondents meeting the page rule in the archive' in lines
    assert '  Skills         ○○○○○○○○○○  0 of 3    0%' in lines
    write = lines.index('  To write next  1 people page not written')
    assert lines[write + 1].startswith('                 → co rem --root ')
    assert '  ✓ Gmail        read by the daily round' in lines
    outlook = lines.index('  ✗ Outlook      not connected')
    assert lines[outlook + 1] == '                 → co auth microsoft'
    last = lines.index('Last run         investigate people/alice.md · completed')
    assert lines[last + 1].endswith(' · 1 page changed · 91k tokens in')
    assert lines[-1] == f'Next: co rem --root {tmp_path} investigate people'  # the first thing to write (#2008)
    # A stage sentence that would pass 80 columns breaks after a `;` (the Abstract line with its page counts).
    abstract = lines.index('Abstract: 0 captured decisions waiting; last ran never;')
    assert lines[abstract + 1] == '  0 decisions · 0 knowledge · 0 principles'
    assert [line for line in lines if len(line) > 80 and not line.lstrip().startswith(('→', 'Next:', 'Notebook'))] == []
    for internal in ('Known attempts', 'Schedule times', 'Worker', 'Runner attempts today', 'Usage by stage'):
        assert internal not in '\n'.join(lines), internal


@pytest.mark.parametrize('schedule_runner', ['codex-exec', 'codex-app'])
def test_status_verbose_adds_the_internal_fields_and_json_keeps_its_keys(tmp_path, monkeypatch, schedule_runner):
    _notebook_with_a_run(tmp_path, monkeypatch)
    configured = invoke(tmp_path, 'config', 'set', 'schedule.runner', schedule_runner)
    assert configured.exit_code == 0, configured.output
    verbose = invoke(tmp_path, 'status', '--verbose').output
    assert 'Details' in verbose and 'Known runs: 1' in verbose and 'Schedule times:' in verbose
    assert 'Record: people/alice.md' in verbose
    data = json.loads(invoke(tmp_path, '--json', 'status').output)
    assert set(data) == {'ok', 'data', 'next'} and data['next'].endswith(' investigate people')
    assert set(data['data']) == {'state', 'root', 'configured', 'date', 'timezone', 'schedule_times', 'next_run',
                                 'worker', 'batches_today', 'runner_attempts_today', 'usage_today',
                                 'usage_coverage', 'last_run', 'mailboxes', 'codex_week',
                                 'investigation_this_week', 'quota', 'investigation_quota',
                                 'schedule_runner', 'people_coverage', 'last_turn', 'models', 'tasks', 'tonight',
                                 'round', 'nights', 'paused',
                                 # The five stage rows (#3053), calendar freshness (#3057), the saved day plan (#3058).
                                 'stages', 'calendar', 'day_plan',
                                 # What to look at first, and how much waits on the owner (#4165).
                                 'attention', 'waiting_for_owner'}
    assert [row['name'] for row in data['data']['stages']] == ['Collect', 'Investigate', 'Deepen', 'Abstract', 'Translate', 'Tag']
    assert data['data']['calendar'] == {'last_read': None, 'events': 0, 'text': 'Calendars: never read'}
    assert set(data['data']['day_plan']) == {'saved_at', 'text'}
    assert data['data']['schedule_runner'] == schedule_runner
    assert data['data']['paused'] is None  # always present: null until the Codex floor stops a round (#2938)
    assert data['data']['people_coverage'] == {'total': 0, 'covered': 0, 'missing': 0}
    assert data['data']['last_turn'] is None


@pytest.mark.parametrize('ordinary_pending', [False, True])
def test_status_keeps_private_projects_mapped_without_suggesting_automatic_writes(tmp_path, monkeypatch,
                                                                             ordinary_pending):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_project('projects/journal.md', 'Journal', ['/Users/me/journal'])
    book.stub_project('projects/atlas.md', 'Atlas', ['/Users/me/atlas'])
    if not ordinary_pending:
        book.note_investigation('projects/atlas.md', 'codex')
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    result = invoke(tmp_path, 'status')
    assert result.exit_code == 0, result.output
    assert 'Private projects 1 unwritten; write only when you name the page' in result.output
    assert '2 projects pages not written' not in result.output
    if ordinary_pending:
        assert 'To write next  1 projects page not written' in result.output
        assert result.output.rstrip().endswith(' investigate projects')
    else:
        assert '1 of 2' in result.output
        assert 'To write next' not in result.output
        assert result.output.rstrip().endswith(' start')
    payload = json.loads(invoke(tmp_path, '--json', 'status').output)
    assert payload['next'].endswith(' investigate projects' if ordinary_pending else ' start')


def test_unfinished_tip_names_an_existing_page_and_preserves_root(tmp_path):
    import shlex
    root = tmp_path / 'co rem with spaces'
    prepare(root)
    Notebook(root).stub_project('projects/atlas.md', 'Atlas', ['/tmp/atlas'])
    result = invoke(root, 'unfinished')
    assert result.exit_code == 0, result.output
    command = shlex.split(result.output.split('Next: ')[1].strip())
    assert command == ['co', 'rem', '--root', str(root), 'investigate', 'projects/atlas.md']


def test_default_lists_are_titles_and_paths_json_remains_machine_readable(tmp_path):
    prepare(tmp_path)
    Notebook(tmp_path).write('notes/sample.md', '# Sample')
    human = invoke(tmp_path, 'search', '--in', 'notes')
    assert human.output.splitlines()[0] == 'Sample  notes/sample.md'   # a title to read, the path beside it
    machine = invoke(tmp_path, '--json', 'search', '--in', 'notes')
    assert json.loads(machine.stdout)['data'] == ['notes/sample.md']


@pytest.mark.parametrize('kind,rows,tail', [
    ('projects', [{'name': 'Atlas', 'path': '/tmp/atlas project'}], ['investigate', 'project', 'Atlas', '--path', '/tmp/atlas project']),
    ('people', [{'name': 'Mira', 'address': 'mira@example.org', 'mails': 4}],
     ['investigate', 'person', 'Mira', '--email', 'mira@example.org', '--handle', 'mira@example.org']),
    ('orgs', [{'domain': 'example.org'}], ['investigate', 'org', 'example.org', '--domain', 'example.org']),
])
def test_scan_tips_use_observed_values(tmp_path, monkeypatch, kind, rows, tail):
    import shlex
    from types import SimpleNamespace
    monkeypatch.setattr('connectonion.rem.service.mail_client', lambda *a, **kw: SimpleNamespace(my_addresses=lambda: []))
    monkeypatch.setattr('connectonion.rem.scan.scan_people', lambda *a, **kw: rows if kind == 'people' else [])
    monkeypatch.setattr('connectonion.rem.scan.scan_orgs', lambda *a, **kw: rows)
    monkeypatch.setattr('connectonion.rem.scan.scan_projects', lambda *a, **kw: rows)
    result = invoke(tmp_path, 'map', kind, '--scan')
    assert result.exit_code == 0, result.output
    assert shlex.split(result.output.split('Next: ')[1].strip())[4:] == tail


def test_human_formatter_preserves_partial_errors_and_terminal_safety():
    from connectonion.cli.commands.rem_output import render
    result = render({'outcome': 'partial', 'errors': [{'source': 'gmail', 'error': 'Access denied'}],
                     'usage': {'input_tokens': None}, 'report': '\x1b[31m untrusted'}, 'daily', failed=True)
    assert 'needs attention' in result and 'Access denied' in result
    assert 'Input tokens: Unknown' in result
    assert '\x1b' not in result


def test_investigate_without_arguments_discovers_real_pages_without_a_model(tmp_path, monkeypatch):
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/corin-123.md', 'Corin', ['corin@example.org'])
    monkeypatch.setattr('connectonion.rem.investigate.investigate', lambda *a, **kw: pytest.fail('model called'))
    result = invoke(tmp_path, 'investigate')
    assert result.exit_code == 0, result.output
    assert 'people/corin-123.md' in result.output          # listed under People, most useful first
    assert result.output.rstrip().endswith('investigate people')


def test_investigate_empty_notebook_guides_init(tmp_path):
    root = tmp_path / 'absent'
    result = invoke(root, 'investigate')
    assert result.exit_code == 0, result.output
    assert 'No pages available to investigate' in result.output
    assert result.output.rstrip().endswith(' init')
    assert not root.exists()


@pytest.mark.parametrize('selector', ['Corin', 'corin@example.org', 'people/corin-123.md'])
def test_investigate_resolves_observed_name_email_or_path(tmp_path, monkeypatch, selector):
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/corin-123.md', 'Corin', ['corin@example.org'], email='corin@example.org')
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    calls = []
    def run(root, record, *args, **kwargs):
        calls.append(record)
        return {'record': record, 'changed': []}
    monkeypatch.setattr('connectonion.rem.investigate.investigate', run)
    # Kind first, then name (#3140); a page path names its own kind.
    kind = [] if selector.endswith('.md') else ['person']
    result = invoke(tmp_path, 'investigate', *kind, selector)
    assert result.exit_code == 0, result.output
    assert calls == ['people/corin-123.md']
    assert result.output.rstrip().endswith('show people/corin-123.md')


def test_retry_refused_is_forwarded_only_for_one_page(tmp_path, monkeypatch):
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/corin-123.md', 'Corin', ['corin@example.org'])
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    calls = []

    def run(root, record, *args, **kwargs):
        calls.append(kwargs['retry_refused'])
        return {'record': record, 'changed': []}

    monkeypatch.setattr('connectonion.rem.investigate.investigate', run)
    result = invoke(tmp_path, 'investigate', 'people/corin-123.md', '--retry-refused')
    assert result.exit_code == 0, result.output
    assert calls == [True]
    invalid = invoke(tmp_path, 'investigate', 'people', '--retry-refused')
    assert invalid.exit_code == 1 and 'needs one page' in invalid.output
    assert calls == [True]


def test_nothing_new_is_a_finished_run_not_an_error(tmp_path, monkeypatch):
    """#2034: it printed "Error:", exited 1 and named the same command as Next."""
    from connectonion.rem.investigate import NothingNew
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/corin-123.md', 'Corin', ['corin@example.org'], email='corin@example.org')
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})

    def quiet(*a, **kw):
        raise NothingNew("Nothing new since 2026-10-01 for Corin (gmail: 0 matched). No model was called; "
                         "people/corin-123.md is unchanged and keeps its status line.")
    monkeypatch.setattr('connectonion.rem.investigate.investigate', quiet)

    result = invoke(tmp_path, 'investigate', 'people/corin-123.md')

    assert result.exit_code == 0, result.output
    assert 'Error' not in result.output and 'Nothing new since 2026-10-01' in result.output
    assert result.output.rstrip().endswith('show people/corin-123.md')


def test_ambiguous_investigation_shows_choices_without_starting(tmp_path, monkeypatch):
    prepare(tmp_path)
    for suffix in ('one', 'two'):
        Notebook(tmp_path).stub_person(f'people/corin-{suffix}.md', 'Corin', [])
    monkeypatch.setattr('connectonion.rem.investigate.investigate', lambda *a, **kw: pytest.fail('model called'))
    result = invoke(tmp_path, 'investigate', 'person', 'Corin')
    assert result.exit_code == 1, result.output
    assert "2 people are named 'Corin'" in result.output  # every candidate's full name and path (#3140)
    assert 'people/corin-one.md' in result.output and 'people/corin-two.md' in result.output
    assert result.output.rstrip().endswith(' investigate')


def test_investigate_help_does_not_run_even_with_page_argument(tmp_path, monkeypatch):
    monkeypatch.setattr('connectonion.rem.investigate.investigate', lambda *a, **kw: pytest.fail('model called'))
    result = invoke(tmp_path, 'investigate', '--help', 'people/corin.md')
    assert result.exit_code == 0
    assert result.stdout.startswith('co rem investigate —')


def test_json_investigate_discovery_and_missing_selection(tmp_path):
    discovered = json.loads(invoke(tmp_path, '--json', 'investigate').stdout)
    assert discovered['ok'] and 'No pages available' in discovered['data']
    assert discovered['next'].endswith(' init')
    # Kind first, then name (#3140): a bare word that is no kind says so and names the kinds.
    result = invoke(tmp_path, '--json', 'investigate', 'missing')
    failed = json.loads(result.stdout)
    assert result.exit_code == 1 and not failed['ok']
    assert failed['data'].startswith("'missing' is not a kind. Name the kind, then the page:")
    assert failed['next'].endswith(' investigate')
    result = invoke(tmp_path, '--json', 'investigate', 'person', 'missing')
    failed = json.loads(result.stdout)
    assert result.exit_code == 1 and not failed['ok']
    assert failed['data'].startswith("No person is named 'missing'. Find it with: co rem search 'missing'. If it has no page yet")
    assert failed['next'].endswith(' investigate')


def test_a_wrapper_can_put_its_own_name_on_every_next_step(tmp_path, monkeypatch):
    """A thin `remi` command that forwards to `co rem` is only a product if the tips
    agree with it: a user who typed `remi status` and is told `co rem --root /long/path
    init` has been handed the wiring. The wrapper names itself in the environment and
    every Next line follows; the root is omitted when it is the default one."""
    monkeypatch.setenv("CO_REM_PROGRAM", "remi")
    result = runner.invoke(app, ["rem", "--root", str(tmp_path), "status"])
    assert result.exit_code == 0, result.output
    assert result.output.strip().endswith(f"Next: remi --root {tmp_path} init")
    from pathlib import Path
    default_root = Path.home() / ".co" / "rem"   # the harness already isolates HOME per test
    result = runner.invoke(app, ["rem", "--root", str(default_root), "status"])
    assert result.output.strip().endswith("Next: remi init")  # the default root is not spelled out


def test_subscribing_a_whatsapp_chat_points_at_start(tmp_path):
    """Naming a chat is not permission to read it; the next command is the one
    that shows the user what will be read and asks."""
    result = invoke(tmp_path, '--json', 'sources', 'add', 'whatsapp', '--chat', '120363411567190840@g.us')
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload['data']['chats'] == ['120363411567190840@g.us']
    assert payload['next'].endswith(' start')
    refused = invoke(tmp_path / 'fresh', 'sources', 'add', 'whatsapp')   # no chat named yet
    assert refused.exit_code == 1 and 'co whatsapp chats' in refused.output


def test_a_project_is_read_from_its_folders_not_from_mail_that_names_it(tmp_path, monkeypatch):
    """Matching mail on a project's name scanned 3,500 mails for one project on a
    real mailbox and timed out. The help page says a project is read from its
    sessions; mail about it comes in only through --handle."""
    prepare(tmp_path)
    Notebook(tmp_path).stub_project("projects/aurora.md", "Aurora", ["/work/aurora"])
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: True)
    monkeypatch.setattr('connectonion.rem.service.mail_client', lambda kind, **kw: object())
    calls = []
    def run(root, record, title, handles, **kwargs):
        calls.append((handles, sorted(kwargs['clients'])))
        return {'record': record, 'changed': []}
    monkeypatch.setattr('connectonion.rem.investigate.investigate', run)
    assert invoke(tmp_path, 'investigate', 'projects/aurora.md').exit_code == 0
    assert calls[-1] == (['/work/aurora', 'Aurora'], [])
    assert invoke(tmp_path, 'investigate', 'projects/aurora.md', '--handle', 'aurora@client.example').exit_code == 0
    assert calls[-1][1] == ['gmail', 'outlook'] and 'aurora@client.example' in calls[-1][0]


def test_an_investigation_is_a_run_in_the_logs_with_its_cost(tmp_path, monkeypatch):
    """A notebook with a dozen investigated pages said "No runs recorded": the
    co rem's most expensive calls were missing from the one command that shows cost."""
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/corin.md', 'Corin', ['corin@example.org'], email='corin@example.org')
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.investigate.investigate', lambda root, record, *a, **k: {
        'record': record, 'changed': [record], 'usage': {'input_tokens': 1200, 'output_tokens': 300},
        'usage_by_stage': {'investigate': {'input_tokens': 1200, 'output_tokens': 300}}, 'chars_gathered': 4800})
    assert invoke(tmp_path, 'investigate', 'people/corin.md').exit_code == 0
    runs = json.loads(invoke(tmp_path, '--json', 'logs').stdout)['data']
    assert runs[0]['phase'] == 'investigate' and runs[0]['record'] == 'people/corin.md'
    assert runs[0]['outcome'] == 'completed' and runs[0]['runner_attempts'] == 0   # not the background cap
    usage = json.loads(invoke(tmp_path, '--json', 'logs', '--usage').stdout)['data']
    assert usage['total']['input_tokens'] == 1200 and usage['by_stage']['investigate']['output_tokens'] == 300


def test_investigation_source_failure_is_structured_and_keeps_run(tmp_path, monkeypatch):
    from connectonion.rem.files import state_path, write_json

    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/ada.md', 'Ada', ['ada@example.org'], email='ada@example.org')
    write_json(state_path(tmp_path, 'map.json'), {
        'owner': {'record': 'people/ada.md', 'addresses': ['ada@example.org']}})
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.investigate.gather',
                        lambda *a, **kw: (_ for _ in ()).throw(ConnectionError('private provider detail')))
    result = invoke(tmp_path, '--json', 'investigate', 'me', '--days', '5')
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload['ok'] is False
    assert 'ConnectionError' in payload['data'] and 'private provider detail' not in result.stdout
    assert payload['next'].endswith('investigate me --days 5')
    run = json.loads(next((tmp_path / '.state/runs').glob('*.json')).read_text())
    assert run['outcome'] == 'failed' and run['stage'] == 'gathering sources'


def test_interrupted_investigation_keeps_completed_chunk_usage(tmp_path):
    from connectonion.cli.commands.rem_commands import _logged

    prepare(tmp_path)

    def interrupt(update):
        update('extracting long evidence', 2, 5, {'input_tokens': 1200})
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _logged(tmp_path, 'people/owner.md', 'investigate me', interrupt)
    run = json.loads(next((tmp_path / '.state/runs').glob('*.json')).read_text())
    assert run['outcome'] == 'interrupted'
    assert run['stage_processed'] == 2 and run['stage_total'] == 5
    assert run['usage'] == {'input_tokens': 1200}


def test_a_run_record_says_how_long_each_stage_took(tmp_path, monkeypatch):
    """#2016: a one-day investigation took 8 minutes and the record could not say
    whether gathering, the model or validation spent them."""
    from datetime import datetime, timedelta, timezone
    from connectonion.cli.commands.rem_commands import _logged

    prepare(tmp_path)
    clock = {'t': datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr('connectonion.rem.service.now', lambda: clock['t'])

    def run(update):
        update('gathering sources')
        clock['t'] += timedelta(seconds=30)
        update('gathering codex sessions: 40 scanned')
        clock['t'] += timedelta(seconds=5)
        update('gathering codex sessions: 1,200 scanned')     # #2030: one stage, not two
        clock['t'] += timedelta(seconds=5)
        update('gathering gmail mail', 3, 10)
        clock['t'] += timedelta(seconds=5)
        update('gathering gmail mail', 10, 10)       # same stage: counts, not a new one
        clock['t'] += timedelta(seconds=5)
        update('writing investigation')
        clock['t'] += timedelta(seconds=290)
        return {'changed': []}

    _logged(tmp_path, 'people/owner.md', 'investigate me', run)
    record = json.loads(next((tmp_path / '.state/runs').glob('*.json')).read_text())
    assert record['stage_seconds'] == {'gathering sources': 30.0, 'gathering codex sessions': 10.0,
                                       'gathering gmail mail': 10.0, 'writing investigation': 290.0}


def test_category_run_reports_partial_failure_nonzero(tmp_path, monkeypatch):
    prepare(tmp_path)
    Notebook(tmp_path).stub_person('people/ada.md', 'Ada', ['ada@example.org'], email='ada@example.org')
    monkeypatch.setattr('connectonion.rem.queue.order', lambda root, category, today=None: [
        {'path': 'people/ada.md', 'recent': False, 'weight': 1, 'unknown': 1,
         'last_investigated': None}])
    from connectonion.rem.runner import RunFailed
    monkeypatch.setattr('connectonion.rem.investigate.investigate',
                        lambda *a, **kw: (_ for _ in ()).throw(RunFailed('model rejected')))
    result = invoke(tmp_path, '--json', 'investigate', 'people', '--days', '5', '--limit', '1')
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload['ok'] is False
    assert payload['data']['pages'][0]['outcome'] == 'refused'


def test_an_error_that_names_a_command_makes_it_the_next_line(tmp_path):
    """`sync` before `start` said "run co rem start" and printed Next: co rem logs."""
    prepare(tmp_path)
    result = invoke(tmp_path, 'sync')
    assert result.exit_code == 1 and 'co rem start' in result.output
    assert result.output.rstrip().endswith(f'--root {tmp_path} start')


def test_list_without_a_category_is_refused_before_anything_runs(tmp_path):
    result = invoke(tmp_path, 'investigate', '--list')
    assert result.exit_code == 1 and 'investigate people --list' in result.output


def test_start_help_names_the_confinement_and_the_undo():
    import re
    result = runner.invoke(app, ["rem", "start", "--help"])
    text = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert "--sandbox workspace-write" in text and "--permission-mode acceptEdits" in text
    assert "co rem stop" in text


def test_start_help_explains_linux_systemd_and_linger():
    result = runner.invoke(app, ["rem", "start", "--help"])
    assert result.exit_code == 0
    assert "systemd user timer" in result.output and "loginctl enable-linger" in result.output
    assert "On Linux and Windows the schedule is not yet installed" not in result.output


def test_a_second_start_says_why_it_ran_no_batch(lifecycle):
    """After stop, `start` explains that scheduled upkeep will run the next batch."""
    root, sessions, calls = lifecycle
    assert invoke(root, "start", "--yes").exit_code == 0
    assert invoke(root, "stop").exit_code == 0
    again = invoke(root, "start", "--yes")
    assert again.exit_code == 0, again.output
    assert "First batch: Unknown" not in again.output
    assert "Queued for the next scheduled run." in again.output.split("First batch:")[1].splitlines()[0]
    assert json.loads(invoke(root, "--json", "start", "--yes").stdout)["data"]["first_batch"] is None


def test_init_with_only_a_name_makes_your_page_and_says_what_investigate_me_needs(tmp_path, monkeypatch):
    """`init --name` with no mailbox made no owner page, so `investigate me`
    said "Run init first" to someone who had; and `list people` right after
    init said "Run init to build the map". Each now says what is true."""
    monkeypatch.setattr('connectonion.rem.service.subscriptions', lambda root: {})
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    monkeypatch.setattr('connectonion.rem.runner.run_stage', lambda *a, **kw: pytest.fail('no model without material'))
    empty = tmp_path / 'empty-skills'
    empty.mkdir()
    bare = tmp_path / 'bare'
    assert invoke(bare, 'init', '--skills-dir', str(empty)).exit_code == 0
    listing = invoke(bare, 'search', '--in', 'people')
    assert 'Run init to build the map' not in listing.output
    assert 'co auth google' in listing.output and 'mailbox' in listing.output

    result = invoke(tmp_path, '--json', 'init', '--skills-dir', str(empty), '--name', 'Test User')
    assert result.exit_code == 0, result.output
    record = json.loads(result.output)['data']['owner']['record']
    assert (tmp_path / record).read_text().startswith('# Test User\n')
    me = invoke(tmp_path, 'investigate', 'me')
    assert me.exit_code == 1
    assert 'Run init first' not in me.output
    assert record in me.output and 'co auth google' in me.output


def test_sources_on_a_fresh_notebook_lists_whatsapp(tmp_path):
    result = invoke(tmp_path / 'fresh', 'sources')
    assert result.exit_code == 0, result.output
    assert 'whatsapp' in result.output.lower()


@pytest.mark.parametrize('make', ['symlink', 'oversize', 'not_utf8', 'hidden'])
def test_investigate_a_bad_file_gives_the_reason_show_gives(tmp_path, make):
    """`show` named why a file is not a page; `investigate` on the same path
    said only "No page matches", which sent people looking for a typo."""
    prepare(tmp_path)
    people = tmp_path / 'people'
    people.mkdir(exist_ok=True)
    name = {'hidden': '._page.md'}.get(make, f'{make}.md')
    target = people / name
    if make == 'symlink':
        outside = tmp_path / 'outside.md'
        outside.write_text('# Outside\n')
        target.symlink_to(outside)
    elif make == 'oversize':
        target.write_text('# Big\n' + 'x' * (2 * 1024 * 1024))
    elif make == 'not_utf8':
        target.write_bytes(b'\xff\xfe\xfdnot utf8\n')
    else:
        target.write_bytes(b'\x00\x05\x16\x07')
    record = f'people/{name}'
    shown = invoke(tmp_path, 'show', record)
    investigated = invoke(tmp_path, 'investigate', record)
    assert shown.exit_code == investigated.exit_code == 1
    assert 'No page matches' not in investigated.output
    reason = [line for line in shown.output.splitlines() if line.startswith('Error:')][0]
    assert reason in investigated.output


@pytest.mark.parametrize("environment", ["uv/tools/connectonion", "plain venv"])
def test_doctor_says_whether_spreadsheet_support_is_installed(tmp_path, monkeypatch, environment):
    import importlib.util
    from connectonion._version import __version__

    prefix = tmp_path / environment
    executable = prefix / "bin" / "python"
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sys, "executable", str(executable))
    installer = (["uv", "tool", "install", "--force"] if environment.startswith("uv/")
                 else [str(executable), "-m", "pip", "install"])
    command = shlex.join([*installer, f"connectonion[rem]=={__version__}"])
    if environment.startswith("uv/"):
        prefix.mkdir(parents=True)
        (prefix / "uv-receipt.toml").write_text(
            '[tool]\nrequirements = [\n'
            '  { name = "connectonion", specifier = "==1.9.3rc47" },\n'
            '  { name = "onionwright" },\n'
            ']\npython = "3.14"\n'
        )
        command += " --with onionwright --python 3.14"
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, 'find_spec',
                        lambda name, *a: None if name == 'openpyxl' else real(name, *a))
    result = invoke(tmp_path, 'doctor')
    lines = result.output.splitlines()
    at = next(n for n, line in enumerate(lines) if 'spreadsheet' in line)
    # 1.9.0a9: ✗ and the check on its line, the fix on the line under it.
    assert lines[at].startswith('  ✗ spreadsheet support')
    assert lines[at + 1].strip() == f"→ {command}"
    data = json.loads(invoke(tmp_path, '--json', 'doctor').stdout)['data']
    sheets = next(check for check in data if check['check'].startswith('spreadsheet support'))
    assert sheets['fix'] == command


def test_a_batch_with_nothing_to_warn_about_prints_no_empty_warning_line():
    from connectonion.cli.commands.rem_output import render
    quiet = render({"outcome": "completed", "warning": ""}, "sync")
    assert "Warning" not in quiet
    loud = render({"outcome": "completed", "warning": "codex: 3 messages in an unfamiliar format were not read"}, "sync")
    assert "Warning: codex: 3 messages" in loud


# ---------------------------------------------------------- #1974: misleading lines


def test_config_does_not_suggest_setting_the_model_that_is_already_set(tmp_path):
    prepare(tmp_path)
    result = invoke(tmp_path, "config")
    assert result.exit_code == 0, result.output
    assert result.output.strip().splitlines()[-1].endswith("status")
    assert "same model" in result.output


def test_doctor_says_a_connected_mailbox_the_round_does_not_read(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: kind == 'gmail')
    result = invoke(tmp_path, 'doctor')
    lines = result.output.splitlines()
    at = next(n for n, line in enumerate(lines) if 'mailbox gmail' in line)
    assert lines[at].startswith('  ✗') and 'not read by the daily round' in lines[at]
    assert lines[at + 1].lstrip().startswith('→ co rem') and lines[at + 1].endswith('sources add gmail')
    assert lines[0].startswith('co rem doctor · ') and 'need a fix' in lines[0]


def test_doctor_and_status_name_a_stalled_init_archive_and_the_command_that_resumes_it(tmp_path, monkeypatch):
    """#2035: archive.json sat at `phase: running` for a day; neither status nor doctor said so."""
    from datetime import timedelta
    from connectonion.rem.files import read_json, state_path, write_json
    from connectonion.rem.mail_archive import archive_init
    from tests.unit.test_rem_mail_archive import T0, Bodies, Clock, _inventory
    prepare(tmp_path)
    archive_init(tmp_path, _inventory(tmp_path), {"gmail": Bodies()}, seconds=25, clock=Clock(), now=lambda: T0)
    manifest = read_json(state_path(tmp_path, "mail/archive.json"), {})
    write_json(state_path(tmp_path, "mail/archive.json"), {**manifest, "phase": "running"})
    monkeypatch.setattr('connectonion.rem.service.now', lambda: T0 + timedelta(hours=20))
    doctor = invoke(tmp_path, 'doctor')
    lines = doctor.output.splitlines()
    at = next(n for n, line in enumerate(lines) if 'init mail archive' in line)
    assert lines[at].startswith('  ✗') and '2 of 6 bodies saved' in lines[at] and lines[at + 1].endswith(' sync')
    status = invoke(tmp_path, 'status')
    assert '  ↻ Archive      2 of 6 mail bodies saved · stalled since ' in status.output
    assert 'background updates resume it from saved bodies when enabled' in status.output


def test_the_overview_help_lists_projects_among_the_commands_run_by_hand(tmp_path):
    result = invoke(tmp_path, "--help")
    by_hand = result.output[result.output.index("By hand"):result.output.index("Options:")]
    assert "  projects " in by_hand


def test_status_ends_on_the_step_its_first_line_names(tmp_path, monkeypatch):
    """A notebook never started read "run co rem start" and then "Next: co rem logs"."""
    from connectonion.cli.commands.rem_status import status_next
    assert status_next({"configured": False, "state": "Not started"}) == ["init"]
    assert status_next({"configured": True, "state": "Not started — run `co rem start`"}) == ["start"]
    assert status_next({"configured": True, "state": "Stopped — background maintenance is off"}) == ["start"]
    assert status_next({"configured": True, "state": "Running in background (launchd); next slot 07:00"}) == ["logs"]
    assert status_next({"configured": True, "state": "Scheduled with systemd; next slot 07:00"}) == ["logs"]


# ------------------------------------------- the 1.9.0a7 acceptance run (#2044)

SYNC_RESULT = {
    "outcome": "completed",
    "maintenance": {"id": "run_m", "outcome": "completed", "items": 42, "changed": ["projects/one-4b1ae91031.md"],
                    "usage": {"input_tokens": 300_000, "output_tokens": 2_000},
                    "report": "Updated the page. Still open: ", "seconds": 61.0,
                    "refusals": [{"record": "people/onion-bf710a2371.md",
                                  "errors": ["Candidate rejected: over 20,000 characters"]}],
                    "mail_archive": {"phase": "paused", "target": 3152, "saved": 400, "reused": 2293}},
    "investigation": {"pages": [{"page": "people/ada.md", "outcome": "accepted"},
                                {"page": "people/bob.md", "outcome": "refused", "why": "too long"},
                                {"page": "people/cy.md", "outcome": "nothing_new", "why": "x"}], "left": 12},
    "run": {"id": "run_d", "phase": "daily-update", "usage": {"input_tokens": 700_000, "output_tokens": 8_000}},
}


def test_sync_ends_on_a_short_summary_not_the_run_record(lifecycle, monkeypatch):
    """#2044: sync ended in a ~200-line dump with capitalised paths and cut-off reports."""
    root, _, _ = lifecycle
    monkeypatch.setattr("connectonion.rem.daily.run_daily", lambda root, **kw: SYNC_RESULT)
    # The round kept its run, so the summary may name it (a round that kept none names no record).
    from connectonion.rem.files import state_path, write_json
    write_json(state_path(root, "runs/run_d.json"), SYNC_RESULT["run"])
    result = invoke(root, "sync")
    assert result.exit_code == 0, result.output
    out = result.stdout
    assert "\x1b[" not in out                                   # plain off a terminal
    # 1.9.0a9: status's layout -- a label in the margin, every value at one column.
    lines = out.splitlines()
    assert lines[0] == "co rem sync · completed"
    assert "New material     42 items · 1 page changed" in lines
    assert "  ✗ Refused      people/onion-bf710a2371.md: Candidate rejected: over 20,000 characters" in lines
    assert "Mail archive     2,693 of 3,152 mail bodies saved · paused ↻" in lines
    assert "Pages            1 updated · 1 refused · 1 nothing new · 12 left" in lines
    assert "Tokens           1.0M in · 10k out" in lines
    assert any(line.startswith("Full record      co rem") and line.endswith("logs run_d") for line in lines)
    assert "Projects/" not in out and "Report:" not in out and "Seconds:" not in out
    assert out.rstrip().splitlines()[-1].startswith("Next:")
    assert len(out.strip().splitlines()) <= 12


def test_a_partial_sync_draws_the_same_summary_and_exits_1(lifecycle, monkeypatch):
    root, _, _ = lifecycle
    monkeypatch.setattr("connectonion.rem.daily.run_daily",
                        lambda root, **kw: {**SYNC_RESULT, "outcome": "partial", "investigation": None})
    result = invoke(root, "sync")
    assert result.exit_code == 1
    assert "co rem sync — needs attention" in result.stdout and "Projects/" not in result.stdout


def test_an_investigation_off_a_terminal_says_each_stage_once():
    """#2044: about 25 "gathering codex sessions: N scanned" lines with nothing new."""
    import io

    from connectonion.cli.commands.rem_output import Turn
    turn = Turn("Investigating people/a.md…", stream=io.StringIO())
    seen = []
    import typer
    original = typer.echo
    typer.echo = lambda text, err=False: seen.append(text)
    try:
        for count in (40, 80, 120):
            turn.stage(f"gathering codex sessions: {count} scanned")
        turn.stage("gathering outlook mail (10/30)")
        turn.stage("gathering outlook mail (20/30)")
        turn.stage("writing investigation")
    finally:
        typer.echo = original
    assert seen == ["Investigation: gathering codex sessions: 40 scanned",
                    "Investigation: gathering outlook mail (10/30)", "Investigation: writing investigation"]


@pytest.mark.parametrize('args', [(), ('--help',)])
def test_first_run_guide_includes_init_nightly_upkeep(tmp_path, args):
    result = invoke(tmp_path / 'notebook', *args)
    assert result.exit_code == 0, result.output
    text = ' '.join(result.output.split())
    assert 'co init asks no questions' in text
    assert 'grants local Codex / Claude Code sessions and all connected Google/Microsoft mailboxes' in text
    assert 'installs upkeep and builds in the foreground' in text
    assert 'Undo: co rem stop; co rem sources remove SOURCE; co auth logout' in text
    assert 'Use co rem init to rebuild; a terminal prints its summary, undo block and estimate, then proceeds' in text
    assert '--yes' in text and '--no-start' in text
    assert 'It starts no background work' not in text
    assert 'do not treat it as an initialization step' not in text
    assert not (tmp_path / 'notebook').exists()


@pytest.mark.parametrize("source", [[], ["--source", "codex"]])
def test_not_due_sync_explains_served_slot_without_claiming_reads(lifecycle, monkeypatch, source):
    from datetime import datetime, timezone
    from connectonion.rem.config import set_config
    root, _, calls = lifecycle
    set_config(root, ["schedule.timezone", "UTC", "schedule.times", "03:00,19:00"])
    monkeypatch.setattr("connectonion.rem.service.now", lambda: datetime(2026, 11, 4, 20, 0, tzinfo=timezone.utc))
    assert invoke(root, "start", "--yes").exit_code == 0
    calls.clear()
    result = invoke(root, "sync", "--scheduled", *source)
    assert result.exit_code == 0, result.output
    assert "Reading new material" not in result.output
    assert "Not due:" in result.stdout and "19:00" in result.stdout and "03:00" in result.stdout
    assert "Due: No" not in result.stdout
    assert not calls
    data = json.loads(invoke(root, "--json", "sync", "--scheduled", *source).stdout)["data"]
    assert data["due"] is False and "03:00" in data["reason"]


@pytest.mark.parametrize("source", [[], ["--source", "codex"]])
@pytest.mark.parametrize("json_output", [False, True])
def test_stopped_scheduled_sync_restart_keeps_custom_root(tmp_path, source, json_output):
    root = tmp_path / "custom notebook"
    prepare(root)
    result = invoke(root, *(["--json"] if json_output else []), "sync", "--scheduled", *source)
    assert result.exit_code == 0, result.output
    reason = json.loads(result.stdout)["data"]["reason"] if json_output else result.stdout
    command = shlex.join(["co", "rem", "--root", str(root), "start"])
    assert f"background upkeep is off; run {command} to enable it" in reason


def test_sync_totals_session_summary_and_other_stage_usage(lifecycle, monkeypatch):
    root, _, _ = lifecycle
    value = {"outcome": "completed", "maintenance": {
        "outcome": "completed", "items": 40, "changed": [], "usage": None,
        "sessions_summary": {"usage": {"input_tokens": 1200, "output_tokens": 20}},
        "translations": {"usage": {"input_tokens": 400, "output_tokens": 10}}},
        "run": {"usage": {"input_tokens": 200, "output_tokens": 30}},
        "same_person": [{"usage": {"input_tokens": 100, "output_tokens": 5}}],
        "depth": {"rounds": [{"usage": {"input_tokens": 100, "output_tokens": 5}}]}}
    monkeypatch.setattr("connectonion.rem.daily.run_daily", lambda root, **kw: value)
    result = invoke(root, "sync")
    assert result.exit_code == 0, result.output
    assert "Tokens           2k in · 70 out" in result.stdout


@pytest.mark.parametrize("left", [0, 3])
def test_sync_reports_known_mail_queue_without_claiming_other_sources_empty(lifecycle, monkeypatch, left):
    root, _, _ = lifecycle
    value = {"outcome": "completed", "items": 40, "changed": [], "material_remaining": {"gmail": left}}
    monkeypatch.setattr("connectonion.rem.daily.run_daily", lambda root, **kw: value)
    result = invoke(root, "sync")
    assert result.exit_code == 0, result.output
    assert f"{left} left in gmail for next time" in result.stdout
