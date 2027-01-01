"""Pytest configuration and shared fixtures for ConnectOnion tests.

LLM-Note: Global pytest configuration and shared test fixtures

Module level: FORCE_COLOR & co. are stripped so output matches CI.

Session hooks (tests/real_home_guard.py): the run fails when a pytest process
wrote the real ~/.co, naming the test; changes by other processes are reported,
not failed.

The co ai Host a test's own home recorded is stopped after the test, and one
still running under this run's temp directory when the session ends fails the
run and is stopped (tests/host_leak_guard.py).

Policy fixtures (autouse, apply to every test):
- _isolate_selected_environment: no provider selection leaks between tests, and no value of the real ~/.co/keys.env reaches one
- _never_touch_the_real_home: HOME, ~/.co and home-derived module constants are a fresh tmp dir per test
- _never_touch_the_real_applications: the WTF Browser app `co` keeps current is looked for in a folder that does not exist
- _no_real_tmux: a REM hand-off never opens a session on this machine's tmux server; a test that wants tmux fakes it
- _restore_excepthook: sys.excepthook installed by a test does not outlive it
- _no_network: any test in the default run that opens a non-loopback socket fails
- _host_ports_do_not_depend_on_this_machine: host()'s port-in-use check says free
- _no_leaked_threads: a test that leaves a thread running fails in teardown
- _retire_legacy_browser_workers: legacy browser worker threads are retired after each test
- _forget_seen_signatures: CONNECT replay memory is cleared between tests
- _no_stray_project_above_the_test: a stray .co/ above cwd is a failure, not a wrong answer
- _nothing_written_into_the_repos_own_project: a write under the repo's own .co/ fails the test

Shared fixtures:
- temp_dir, mock_llm, sample_tools, test_agent, test_files, relay_url
- own_project: run the test from an empty tmp dir so the .co/ it writes is its own
- default_backend_url: for tests about backend URL resolution itself

Markers are auto-applied by folder in pytest_collection_modifyitems; see
tests/TEST_ORGANIZATION.md.
"""

import os
import socket
import sys
import tempfile
import shutil
import threading
from pathlib import Path

import pytest

# Strip the colour-forcing variables a developer's shell may carry, *before*
# connectonion is imported: its module-level Rich consoles read FORCE_COLOR
# once, at construction. Dozens of tests assert on the plain text a command
# prints; CI has none of these set, so Rich sees a pipe and emits no escape
# codes there. A shell with FORCE_COLOR=3 (Claude Code sets it) made 43 of
# those tests fail locally while CI stayed green — the worst kind of
# disagreement, because the local run looks like the broken one. Subprocesses
# inherit os.environ, so this covers `co` invoked as a child too.
for _name in ("FORCE_COLOR", "CLICOLOR_FORCE", "CLICOLOR", "COLORTERM", "NO_COLOR", "PY_COLORS"):
    os.environ.pop(_name, None)

# Nor does a test know that Codex or Claude Code is running it: an llm_do with no
# model named would start that tool, on the developer's own plan.
for _name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED"):
    os.environ.pop(_name, None)


# The real-home guard goes in before connectonion is imported, so its audit hook
# sees writes made at import too. See tests/real_home_guard.py.
from tests.real_home_guard import IMPORT_CO as _REAL_CO  # noqa: E402  (the home module constants froze)
from tests.real_home_guard import (  # noqa: E402,F401  (pytest finds hooks by name here)
    pytest_runtest_logfinish, pytest_runtest_logstart, pytest_sessionfinish,
    pytest_sessionstart, pytest_terminal_summary,
)

from tests.host_leak_guard import HostLeakGuard  # noqa: E402

from connectonion import Agent
from connectonion.core.llm import LLMResponse
from connectonion.core.usage import TokenUsage
from tests.utils.mock_helpers import MockLLM


@pytest.fixture
def rem_clock(monkeypatch):
    """Keep REM's schedules, lookback and daily cap on one explicit clock.

    rollout() uses September 7 material; a real clock aged it out of the
    60-day subscription after 2026-11-06 05:00 UTC (16:00 in Sydney).
    Tests of particular slots/zones can override these defaults.
    """
    from datetime import datetime, timezone
    from connectonion.rem import daily, service

    moment = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(service, "now", lambda: moment)
    monkeypatch.setattr(daily, "now", lambda: service.now())
    monkeypatch.setattr("connectonion.rem.config.local_timezone", lambda: "UTC")
    return moment


@pytest.fixture(params=["02:55", "16:35", "16:51", "17:05"])
def rem_sydney_slot(request, monkeypatch, rem_clock):
    """Exercise manual work before, inside and after a slot's early window."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from connectonion.rem import service

    moment = datetime.fromisoformat(f"2026-11-06T{request.param}").replace(tzinfo=ZoneInfo("Australia/Sydney"))
    monkeypatch.setattr(service, "now", lambda: moment)
    monkeypatch.setattr("connectonion.rem.config.local_timezone", lambda: "Australia/Sydney")
    return moment


@pytest.fixture(autouse=True)
def _no_real_tmux(monkeypatch):
    """A REM hand-off (#3138) starts its worker in tmux when tmux is installed; tests never use the real server."""
    monkeypatch.setattr("connectonion.rem.tasks._tmux", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_background_host(monkeypatch):
    """Global `co init` starts the always-on Host (#3170); tests never install a real launchd or systemd unit.

    A test about that step replaces `prepare_host` itself, or calls the service
    classes with a fake runner, as tests/unit/test_host_service.py does.
    """
    from connectonion.cli import mac_bootstrap
    from connectonion.cli.host_service import HostServiceError, HostServiceUnavailable

    def refuse():
        raise HostServiceUnavailable("A background Host needs macOS or Linux with systemd. "
                               "Next: co host --serve, to run it in this terminal")
    monkeypatch.setattr(mac_bootstrap, "prepare_host", refuse)


@pytest.fixture(autouse=True)
def _isolate_selected_environment(request, monkeypatch):
    """Auth/refresh and CLI selection cannot leak process state to another test."""
    if request.node.get_closest_marker("real_api"):
        yield
        return
    from unittest.mock import patch
    from connectonion import environment
    from_files = environment._loaded
    monkeypatch.setattr(environment, "_loaded", {})
    monkeypatch.setattr(environment, "_sources", {})
    monkeypatch.setattr(environment, "_selected", None)
    with patch.dict(os.environ):
        # `import connectonion` read the operator's ~/.co/keys.env (#2890). No test
        # sees those values; each gets the key CI sets, so both runs are the same.
        for key, value in from_files.items():
            if os.environ.get(key) == value:
                del os.environ[key]
        os.environ.setdefault("OPENONION_API_KEY", "test-key")
        for provider in environment.PROVIDER_PREFIXES:
            for key in environment.provider_keys(provider):
                os.environ.pop(key, None)
        yield


@pytest.fixture(autouse=True)
def _never_touch_the_real_home(request, monkeypatch, tmp_path_factory):
    """No test may read or write the operator's real ~/.co.

    `CliRunner.isolated_filesystem()` isolates the working directory and
    nothing else, so a test that ran `co auth microsoft` against mocked HTTP
    still wrote its fake tokens into the real ~/.co/keys.env — overwriting a
    live Outlook session with `access_token='eyJ0eXAi.test'`. The failure
    surfaced days later as "Microsoft session expired", which is the last thing
    anyone would trace back to a test run.

    Isolating HOME is the only guard that holds: the paths are resolved deep
    inside the commands, from Path.home() and from AGENT_CONFIG_PATH, and a
    per-test patch has to be remembered by every future test.

    `real_api` is the one exception, because provider CLIs keep their
    credentials under $HOME as well: `codex` reads an OAuth session from
    ~/.codex/auth.json, and with HOME repointed it finds none and the turn
    dies at the provider with `401 Missing bearer`. Reaching the operator's
    real account is the entire purpose of those tests, they are opt-in behind
    a marker, and they are deselected from the default run — so they keep the
    real HOME while every other test is isolated.
    """
    # The REM reader saves pages outside HOME, in the temporary directory: every
    # test, real_api too, gets its own folder (tests/real_home_guard.py fails a
    # run that writes the owner's real one). Inherited by the detached rebuild.
    monkeypatch.setenv("CONNECTONION_REM_CACHE", str(tmp_path_factory.mktemp("rem-cache") / "cache"))
    if request.node.get_closest_marker("real_api"):
        return

    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))       # Windows
    # Clear inherited routing; the isolated HOME is the default. Tests that
    # exercise a custom global directory select it explicitly.
    monkeypatch.delenv("AGENT_CONFIG_PATH", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    # The two lines above reach code that asks for the home when it runs. A
    # module constant asked once, at import -- before this fixture existed --
    # and still holds the real home; see the guard at the top of this file.
    # Rebase each such constant onto this test's home. A test that patches one
    # itself still wins: its setattr runs after this one.
    for module, name, value in _constants_under_the_real_home():
        monkeypatch.setattr(module, name, home / value.relative_to(_REAL_CO.parent))


def pytest_configure(config):
    config.pluginmanager.register(HostLeakGuard(), "connectonion-host-leak-guard")


@pytest.fixture(autouse=True)
def _never_touch_the_real_applications(monkeypatch, tmp_path_factory):
    """No test may read or replace the operator's /Applications/WTF Browser.app.

    The SDK reads the bundle for offline status. Isolate the driver's install
    destination as well, even when a test uses the default Onionwright home.
    """
    from connectonion.useful_tools.browser_tools import engine
    target = tmp_path_factory.getbasetemp() / "no-Applications-in-tests"
    monkeypatch.setattr(engine, "APPLICATIONS", target)
    import importlib.util
    if importlib.util.find_spec("onionwright"):
        from onionwright import paid
        monkeypatch.setattr(paid, "SYSTEM_APPLICATIONS", target, raising=False)


_frozen_home_constants = (-1, [])


def _constants_under_the_real_home():
    """[(module, name, path)] for every connectonion module-level Path under the real home.

    Found by scanning rather than listed, so a constant added next month is
    covered without anyone remembering it. Rescanned only when a module has
    been imported since the last scan. A module first imported *during* a test
    freezes that test's tmp home instead, which is not the operator's home.
    """
    global _frozen_home_constants
    count, found = _frozen_home_constants
    if count == len(sys.modules):
        return found
    # Everything under the home except the checkout itself: CI checks the
    # repository out under the runner's home, and rebasing the package's own
    # paths (reader.html, useful_skills) broke 282 tests; a constant holding the
    # home itself (fanout.HOME) must still be rebased.
    real_home, checkout = _REAL_CO.parent, Path(__file__).resolve().parents[1]
    found = []
    for module_name, module in list(sys.modules.items()):
        if not module_name.startswith("connectonion") or module is None:
            continue
        for name, value in list(vars(module).items()):
            if (isinstance(value, Path) and value.is_absolute() and value.is_relative_to(real_home)
                    and not value.is_relative_to(checkout)):
                found.append((module, name, value))
    _frozen_home_constants = (len(sys.modules), found)
    return found




@pytest.fixture(autouse=True)
def _restore_excepthook():
    """`auto_debug_exception()` installs a global sys.excepthook and nothing
    removes it. Left in place, every later uncaught exception in the run would
    try to build a debug Agent and call an LLM."""
    saved = sys.excepthook
    yield
    sys.excepthook = saved


_OFFLINE_EXEMPT_MARKERS = ("real_api", "network", "deploy", "provider_cli", "e2e_online", "public_cross_repo")
_LOOPBACK_HOSTS = {"", "localhost", "127.0.0.1", "::1", "0.0.0.0", "::"}


def _is_loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) else address
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if not isinstance(host, str):
        return True
    return host in _LOOPBACK_HOSTS or host.startswith("127.") or host.endswith(".localhost")


@pytest.fixture(autouse=True)
def _host_ports_do_not_depend_on_this_machine(monkeypatch):
    """host() refuses a port something already listens on, before its banner.

    Dozens of tests drive host() with uvicorn.run mocked on the default port
    8000; whether they pass must not depend on what else this machine is
    running. Tests about that check itself restore the real one.
    """
    from connectonion.network.host import server
    monkeypatch.setattr(server, "_port_in_use", lambda port: False)


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """A test in the default run must not reach the network.

    Tests that need it say so with a marker (network, real_api, deploy, ...)
    and are deselected by default. Everything else is supposed to be offline,
    but nothing enforced that: a unit test that mocked the console and forgot
    the LLM built a real Agent and called the API with the key "test-key", and
    CI sat on it for the full 300s timeout (2026-09-08, main).

    Two things happen on a violation. The connect raises ConnectionRefusedError
    right away, which is what the code under test would see on a machine with
    no network, so nothing hangs. And the test fails in teardown naming the
    host, even if the code under test swallowed the error — a silent fallback
    is exactly the kind of thing this exists to surface.
    """
    if any(request.node.get_closest_marker(m) for m in _OFFLINE_EXEMPT_MARKERS):
        yield
        return

    # The night asks GitHub, through the `gh` binary, whether a project's repository is public (#3542). A child
    # process is outside the socket guard below, so the question itself is refused here; a test about it
    # passes its own checker.
    def _no_gh(repo):
        raise ConnectionRefusedError("tests do not ask GitHub; pass check= to suggest_public_projects")
    monkeypatch.setattr("connectonion.rem.policy_own.repo_visibility", _no_gh)

    # Point every backend client at a port nothing listens on. 57 tests were
    # reaching production through the default URL on every run — `co init`,
    # `co doctor`, host startup — and passing only because the fallback for a
    # backend that answers 401 to "test-key" happens to look like the fallback
    # for no backend at all. A test that wants a backend answer mocks it.
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", "http://127.0.0.1:9")

    attempts = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _refuse(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
            attempts.append(address)
            raise ConnectionRefusedError(
                f"tests/conftest.py refused a network connection to {address!r}: "
                "this test is not marked network/real_api, so it must not leave the machine"
            )

    def connect(sock, address):
        _refuse(sock, address)
        return real_connect(sock, address)

    def connect_ex(sock, address):
        _refuse(sock, address)
        return real_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield
    if attempts:
        hosts = sorted({f"{a[0]}:{a[1]}" if isinstance(a, tuple) and len(a) > 1 else str(a) for a in attempts})
        pytest.fail(
            f"this test tried to reach the network ({', '.join(hosts)}). "
            "Mock the client, or mark the test `network`/`real_api` if leaving the machine is the point."
        )


# Threads that outlive a test by design and cannot be ended from one:
# - pool workers that executors keep around between tasks (idle, owned by the
#   pool, no API to retire one)
# - the process-wide event loop that runs async tools (started once, lazily,
#   by connectonion.core.tool_executor; shared by every later async tool call)
_LONG_LIVED_THREAD_PREFIXES = ("ThreadPoolExecutor-", "asyncio_", "connectonion-async-tools")


@pytest.fixture(autouse=True)
def _no_leaked_threads(request):
    """A test that leaves a thread running fails, in teardown, by name.

    Measured before this existed: four modules left 39 `registry-cleanup`
    threads behind, one per create_app(). Nothing failed. Later in the same
    run a test patched time.sleep to a no-op, the 39 spun flat out, and the
    main thread starved until the 300s timeout — seven red runs on main in
    two weeks, none of them from the test that was blamed (#1246).

    A thread that has not finished by the end of the test gets a short grace
    (workers that are wrapping up), then the test fails naming it. The fix is
    always in the test or the code it exercises: stop what you start.
    """
    before = {t.ident for t in threading.enumerate()}
    yield
    fresh = [t for t in threading.enumerate() if t.ident not in before]
    for t in fresh:
        if t.is_alive():
            t.join(timeout=0.5)
    leaked = [t for t in fresh if t.is_alive() and not t.name.startswith(_LONG_LIVED_THREAD_PREFIXES)]
    if leaked:
        names = ", ".join(f"{t.name} (daemon={t.daemon})" for t in leaked)
        pytest.fail(
            f"this test left {len(leaked)} thread(s) running: {names}. "
            "Stop or join them before the test ends."
        )


@pytest.fixture(autouse=True)
def _retire_legacy_browser_workers(monkeypatch):
    """Every LegacyBrowserAutomation built during a test has its worker retired after it.

    The legacy class starts a worker thread in __init__ and only `close()`
    retires it. Tests build it with fake pages and never close, and whether
    the worker exited before the thread guard looked depended on when the
    cyclic GC happened to free the instance — a guard that fails on GC timing
    is a flaky guard. Tracking the instances makes it deterministic.
    """
    from connectonion.useful_tools.browser_tools.browser import LegacyBrowserAutomation

    made = []
    original_init = LegacyBrowserAutomation.__init__

    def tracking_init(self, *args, **kwargs):
        made.append(self)
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(LegacyBrowserAutomation, "__init__", tracking_init)
    yield
    for browser in made:
        browser._retire_worker()


@pytest.fixture
def local_zone(monkeypatch):
    """Call with an IANA name to put this computer's clock in that zone for one test."""
    import time
    if not hasattr(time, "tzset"):
        pytest.skip("this system cannot change its zone inside a process")

    def move(name):
        monkeypatch.setenv("TZ", name)
        time.tzset()
    yield move
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def default_backend_url(monkeypatch):
    """Undo the dead-port redirect for a test that is *about* URL resolution.

    Returns the production origin so the test can assert against it without
    spelling it out. Every request is still mocked or refused by _no_network;
    only the string changes.
    """
    from connectonion.backend import DEFAULT_BACKEND_URL
    monkeypatch.delenv("CONNECTONION_BACKEND_URL", raising=False)
    return DEFAULT_BACKEND_URL


@pytest.fixture
def temp_dir():
    """Create a temporary directory for tests."""
    temp_dir = tempfile.mkdtemp()
    yield temp_dir
    shutil.rmtree(temp_dir)



@pytest.fixture
def mock_llm():
    """Create a mock LLM instance."""
    return MockLLM(responses=[
        LLMResponse(
            content="Mock response",
            tool_calls=[],
            raw_response=None,
            usage=TokenUsage(),
        )
    ])


# Tool functions for testing

def calculator(expression: str) -> str:
    """Perform mathematical calculations."""
    try:
        result = eval(expression)
        return f"Result: {result}"
    except Exception as e:
        return f"Error: {str(e)}"

def current_time() -> str:
    """Get the current time."""
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def read_file(file_path: str) -> str:
    """Read content from a file."""
    try:
        with open(file_path, 'r') as f:
            return f.read()
    except FileNotFoundError:
        return f"Error: File not found: {file_path}"
    except Exception as e:
        return f"Error: {str(e)}"

@pytest.fixture
def sample_tools():
    """Standard set of test tools."""
    return [calculator, current_time, read_file]


@pytest.fixture
def test_agent(temp_dir, mock_llm, sample_tools):
    """Create a test agent with logging to temp directory."""
    # Use temp directory for logging instead of default .co/logs/
    log_file = Path(temp_dir) / "test_agent.log"
    agent = Agent(name="test_agent", llm=mock_llm, tools=sample_tools, log=log_file)
    return agent



@pytest.fixture
def test_files(temp_dir):
    """Create test files for ReadFile tool testing."""
    files = {}
    
    # Normal text file
    normal_file = Path(temp_dir) / "normal.txt"
    normal_file.write_text("Hello, ConnectOnion!")
    files["normal"] = str(normal_file)
    
    # Empty file
    empty_file = Path(temp_dir) / "empty.txt"
    empty_file.write_text("")
    files["empty"] = str(empty_file)
    
    # Large file
    large_file = Path(temp_dir) / "large.txt"
    large_content = "Line {}\n" * 10000
    large_file.write_text(large_content.format(*range(10000)))
    files["large"] = str(large_file)
    
    # Unicode file
    unicode_file = Path(temp_dir) / "unicode.txt"
    unicode_file.write_text("Hello 🌍 世界 🚀", encoding="utf-8")
    files["unicode"] = str(unicode_file)
    
    return files



@pytest.fixture
def relay_url():
    """
    Default relay URL for network tests.

    Uses the production relay server by default; override with RELAY_URL.
    """
    return os.getenv("RELAY_URL", "wss://oo.openonion.ai")



def _needs_environment_api_key(item):
    return ("real_api" in item.keywords
            and "provider_cli" not in item.keywords
            and "local_api" not in item.keywords)


def pytest_collection_modifyitems(config, items):
    """Auto-mark tests by folder and skip real_api if keys are missing."""

    # Auto-mark tests based on folder path
    for item in items:
        path = Path(str(item.fspath))
        parts = set(path.parts)
        if "unit" in parts:
            item.add_marker(pytest.mark.unit)
        if "cli" in parts:
            item.add_marker(pytest.mark.cli)
        if "e2e" in parts:
            item.add_marker(pytest.mark.e2e)
        if "real_api" in parts:
            item.add_marker(pytest.mark.real_api)

    # Check for API keys
    has_openai = bool(os.getenv("OPENAI_API_KEY"))
    has_anthropic = bool(os.getenv("ANTHROPIC_API_KEY"))
    has_google = bool(os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"))
    has_openonion = bool(os.getenv("OPENONION_API_KEY"))

    has_any_key = has_openai or has_anthropic or has_google or has_openonion

    if not has_any_key:
        skip_marker = pytest.mark.skip(
            reason="API keys not found. Copy tests/.env.example to tests/.env and add your keys."
        )
        for item in items:
            if _needs_environment_api_key(item):
                item.add_marker(skip_marker)


@pytest.fixture(autouse=True)
def _forget_seen_signatures():
    """One CONNECT signature opens one connection (#649), and the record of
    which ones have been used is process-global -- it has to be, because the
    replay being refused happens across connections.

    That makes it state one test hands to the next. Several test files send a
    hardcoded `"signature": "0xsig"`, so without this the second test to use
    one is refused for a reason that has nothing to do with what it checks.
    """
    from connectonion.network.host.auth import _seen_signatures

    _seen_signatures.clear()
    yield
    _seen_signatures.clear()


@pytest.fixture(autouse=True)
def _no_stray_project_above_the_test(tmp_path_factory):
    """A `.co/` in a shared parent silently becomes every test's project.

    `_never_touch_the_real_home` above isolates HOME, so `~/.co` is safe. This
    is the other half: `project_root()` walks up from the *working directory*,
    and a stray `.co/` anywhere above it wins.

    Measured (#694): real-host verification runs left a `/private/tmp/.co/`
    behind, and afterwards a unit test with nothing to do with any of it failed

        assert logger.log_file_path == Path(".co/logs/test-agent.log").resolve()
        E  assert PosixPath('/private/tmp/.co/logs/test-agent.log') == …

    standalone, not only in some order -- so `-p no:randomly` does not hide it.
    It is invisible on CI, where the machine is clean, which is the worst
    property: a local run disagrees with CI for a reason nobody can reproduce.

    This does not repoint anything. Tests that chdir into their own project
    depend on the walk-up finding it, and pinning the answer would break them.
    It only refuses to let the walk-up escape somewhere shared, so the
    contamination is a failure with a name instead of a wrong answer.
    """
    from connectonion.project import project_root

    yield

    try:
        resolved = project_root()
    except (FileNotFoundError, OSError):
        # A test whose working directory was a tmp dir that has since been
        # removed has no cwd to resolve from. That is not contamination, and
        # raising here turned a passing test into an error on CI -- where tmp
        # dirs are cleaned more eagerly than on my machine, which is why this
        # only showed there.
        return
    tmp_root = tmp_path_factory.getbasetemp().resolve()
    repo = Path(__file__).resolve().parent.parent

    allowed = resolved == repo or resolved.is_relative_to(tmp_root) \
        or resolved.is_relative_to(repo)
    assert allowed, (
        f"this test's project resolved to {resolved}, which is neither the repo "
        f"nor its own tmp dir — a stray .co/ above the working directory is "
        f"deciding what the code under test reads. Remove it ({resolved / '.co'}) "
        f"or chdir somewhere isolated."
    )


# ---- no test writes into the repository's own .co/ ---------------------------
#
# The suite runs from the repository root, so any code path that writes
# `.co/...` relative to the working directory — an Agent's default log and
# eval files, a host's session store, `co trust admin add` — wrote into the
# checkout itself. Under `-n auto` every worker shares that one directory:
# `.co/evals/hi.yaml` was written by several processes at once, and
# `session_results.jsonl` was compacted by one worker while another read it,
# the same kind of shared state behind #1653's flake. A full run left
# admins.txt, contacts.txt, logs/, evals/, replay.sqlite3 and
# session_results.jsonl in the repo, written by about ninety tests in
# seventeen files.
#
# An audit hook sees every write in this process whoever makes it (Path,
# open, os.open, sqlite3, os.replace), and it is per process, so under xdist
# it blames exactly the test that did it rather than whichever test happened
# to run next to it — which a before/after listing of the directory could not.
_REPO_CO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".co")
_REPO_CO_REAL = os.path.realpath(_REPO_CO)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_repo_co_writes = None  # a list while a test runs; None between tests


def _under_repo_co(path):
    """The absolute path if it is inside the repo's .co/, else None."""
    try:
        text = os.path.abspath(os.fsdecode(path))
    except (TypeError, ValueError):
        return None  # a path-like that is not a path
    if any(text == root or text.startswith(root + os.sep) for root in (_REPO_CO, _REPO_CO_REAL)):
        return text
    return None


def _watch_repo_co(event, args):
    if _repo_co_writes is None:
        return
    if event == "open":
        path, mode, flags = args
        if isinstance(flags, int):
            if not flags & _WRITE_FLAGS:
                return
        elif not (isinstance(mode, str) and any(c in mode for c in "wax+")):
            return
    elif event in ("os.mkdir", "sqlite3.connect"):
        path = args[0]
    elif event in ("os.rename", "os.replace"):
        path = args[1]
    else:
        return
    if isinstance(path, (str, bytes, os.PathLike)):  # not a file descriptor
        hit = _under_repo_co(path)
        if hit:
            _repo_co_writes.append(hit)


sys.addaudithook(_watch_repo_co)


@pytest.fixture
def own_project(tmp_path, monkeypatch):
    """Run the test from an empty tmp dir, so the `.co/` it writes is its own.

    Apply it to a module with `pytestmark = pytest.mark.usefixtures("own_project")`.
    """
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def _nothing_written_into_the_repos_own_project():
    """A test that writes under the repository's .co/ fails, naming the paths.

    The fix is to give the test a project of its own: `monkeypatch.chdir(tmp_path)`
    before building the Agent or host, or `log=False` when it does not care
    about logs.
    """
    global _repo_co_writes
    _repo_co_writes = []
    try:
        yield
        written = _repo_co_writes
    finally:
        _repo_co_writes = None
    if written:
        shown = sorted({".co" + path[len(_REPO_CO if path.startswith(_REPO_CO) else _REPO_CO_REAL):] for path in written})
        pytest.fail(
            "this test wrote into the repository's own .co/ "
            f"({', '.join(shown[:6])}{', ...' if len(shown) > 6 else ''}). Every xdist worker "
            "shares that directory, so it is state one test hands another. "
            "monkeypatch.chdir(tmp_path) first, or pass log=False."
        )


@pytest.fixture(autouse=True)
def _no_weather_request(monkeypatch):
    """The night's calendar step also asks a provider for a forecast (rem/weather.py). No test may: the one
    function that talks to it answers as a dead network would, and a test of the forecast replaces it."""
    def refused(url, params):
        raise ConnectionError("tests do not reach a weather provider; replace connectonion.forecast.fetch.get_json")
    monkeypatch.setattr("connectonion.forecast.fetch.get_json", refused)
