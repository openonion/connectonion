"""
LLM-Note: Browser daemon dispatch + socket round-trip tests

What it tests:
- Pure helpers: _coerce, _split_tokens, _is_verb, _stringify
- dispatch(): verb matches a BrowserAutomation method → executes it; resident `do` is refused; unknown → error
- Full socket round-trip: client.send() ↔ a running BrowserDaemon over a real AF_UNIX socket

Components under test:
- connectonion.cli.browser_agent.daemon (BrowserDaemon, helpers)
- connectonion.cli.browser_agent.client (send)

Strategy: a StubBrowser stands in for BrowserAutomation so no real Chrome/Playwright
or network is needed. The daemon's lazy BrowserAutomation is swapped for the stub.
"""

import asyncio
import contextlib
import io
import json as _json
import os
import shlex
import socket
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from connectonion.cli.browser_agent import client as c
from connectonion.cli.browser_agent import daemon as d
from connectonion.cli.browser_agent import transport as tp
from connectonion.useful_tools.browser_tools._async_browser import AsyncBrowserCore

IS_WINDOWS = tp.IS_WINDOWS
posix_only = pytest.mark.skipif(IS_WINDOWS, reason="exercises the raw AF_UNIX socket mechanism (POSIX)")
_CREATED_DAEMONS = []


@pytest.fixture(autouse=True)
def stop_created_daemons():
    """Every test-created daemon must release its loop and Windows worker pool.

    The server thread is daemonized in these socket tests, but the bounded named-
    pipe executor deliberately is not. Letting a test return without stopping its
    daemon therefore leaves pytest alive forever on Windows even though all tests
    passed. Keep cleanup centralized so assertion failures take the same path.
    """
    start = len(_CREATED_DAEMONS)
    yield
    created = _CREATED_DAEMONS[start:]
    del _CREATED_DAEMONS[start:]
    for daemon in reversed(created):
        daemon._cleanup()
    deadline = time.time() + 5
    while time.time() < deadline and any(
        daemon._transport_pool is not None for daemon in created
    ):
        time.sleep(0.01)
    assert all(daemon._transport_pool is None for daemon in created)


@pytest.fixture
def short_sock():
    """A unique daemon endpoint. POSIX: a short AF_UNIX path (macOS caps paths at 104 chars,
    so tmp_path is too long). Windows: a unique named pipe."""
    if IS_WINDOWS:
        address = rf"\\.\pipe\co_test_{os.getpid()}_{time.time_ns()}"
    else:
        address = f"/tmp/co_test_{os.getpid()}_{time.time_ns()}.sock"
    yield address
    for leftover in (address, tp.pid_path(address), tp.lock_path(address)):
        # Windows cannot unlink the .lock file while a daemon thread in this same
        # process still holds its byte-range lock — the OS frees it at process exit,
        # so a failed cleanup here is expected, not a bug being hidden.
        with contextlib.suppress(OSError):
            if os.path.exists(leftover):
                os.unlink(leftover)


class StubBrowser:
    """Stand-in for BrowserAutomation: same method shapes, no real browser.

    Mirrors the session-per-tab model: tabs live in `_pages` keyed by a session
    key (None = default/base tab); `_bind_session` records the active key.
    """

    def __init__(self):
        self.calls = []
        self._headless = True
        self._pages = {None: object()}   # default/base tab always exists
        self._tab_meta = {}
        self._session = None

    def _bind_session(self, key):
        self._session = key

    def _bound_session_key(self):
        return self._session

    def go_to(self, url: str, purpose: str = "", who: str = "", hours: float = 0.0) -> str:
        self.calls.append(("go_to", url))
        if purpose or who:
            self._tab_meta[self._session] = {"who": who, "purpose": purpose}
        return f"Navigated to {url}"

    def newtab(self, url: str = "", purpose: str = "", who: str = "") -> str:
        if not purpose or not who:
            raise ValueError("newtab requires --purpose and --who")
        key = self._session
        self._pages[key] = object()
        self._tab_meta[key] = {"who": who, "purpose": purpose}
        self.calls.append(("newtab", url, purpose, who))
        if url:
            return self.go_to(url, purpose=purpose, who=who)
        return f"Opened new tab · who={who} · purpose={purpose!r}"

    def tab_status(self) -> str:
        lines = [f"Tabs ({len(self._pages)}):"]
        for key, meta in self._tab_meta.items():
            name = "default" if key is None else key
            marker = "*" if key == self._session else " "
            lines.append(f"  {marker}[{name}] who={meta.get('who', '-')}  purpose={meta.get('purpose', '-')!r}")
        return "\n".join(lines)

    def close_tab(self, key=None) -> str:
        # Mirrors the real method: no argument means the bound session's own tab,
        # "main" is the shared tab's printed name (stored as None), and a
        # reserved/reclaimed tab (meta, no page) is still releasable.
        if key is None:
            key = self._session
        elif key == "main":
            key = None
        if key not in self._pages and key not in self._tab_meta:
            return f"No open tab for {key!r}"
        self._pages.pop(key, None)
        self._tab_meta.pop(key, None)
        return "Tab closed"

    def take_screenshot(self, path: str = None, full_page: bool = False) -> str:
        return f"shot path={path} full={full_page}"

    def get_links_from_page(self, domain_filter: str = "") -> list:
        return ["https://a.com", "https://b.com"]

    def get_focused_element(self, value_preview_chars: int = 160) -> str:
        self.calls.append(("get_focused_element", value_preview_chars))
        return '{"tag":"input","is_editable":true}'

    def keyboard_press(self, key: str, allow_non_editable: bool = False) -> str:
        self.calls.append(("keyboard_press", key, allow_non_editable))
        return f"Pressed {key} allow_non_editable={allow_non_editable}"

    def _browser_is_usable(self) -> bool:
        return True

    def _context_is_alive(self) -> bool:
        return True

    def _launch_failed(self) -> bool:
        return False

    def close(self) -> str:
        return "Browser closed"


def _wait_until_listening(sock_path, timeout=5.0):
    """Wait until the daemon has bound (its pid file appears), without leaking a connection.
    The pid file is written at bind time on both platforms, so this is transport-agnostic
    (a Windows named pipe is not a filesystem path, so os.path.exists on it wouldn't work)."""
    pid_file = tp.pid_path(sock_path)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(pid_file):
            return
        time.sleep(0.02)
    raise RuntimeError("daemon did not bind in time")


def make_daemon(sock_path, stub=None):
    """Build a daemon whose lazy BrowserAutomation is replaced by a stub."""
    daemon = d.BrowserDaemon(sock_path, headless=True)
    daemon.browser = stub or StubBrowser()
    _CREATED_DAEMONS.append(daemon)
    return daemon


@pytest.fixture(autouse=True)
def no_ambient_identity(monkeypatch):
    """An agent running these tests may export CO_WHO; client requests here are anonymous
    unless a test names itself, so they act for the tab's opener (#2297)."""
    monkeypatch.delenv("CO_WHO", raising=False)


def _env(line, caller="", tab=None, account=""):
    """Build the v1 wire envelope the way client.send does."""
    return _json.dumps({
        "v": 1, "caller": caller, "account": account, "tab": tab, "line": line
    })


def _open_tab(daemon, name="t", who="tester", caller=""):
    """Open a named tab the way every agent must before a page command (#2297)."""
    ok, opened = daemon.dispatch(_env(f"tab open {name} --who {who} --for test", caller=caller))
    assert ok is True, opened
    assert opened == name
    return name


# ---- pure helpers --------------------------------------------------------

def test_coerce_types():
    assert d._coerce("true", bool) is True
    assert d._coerce("0", bool) is False
    assert d._coerce("7", int) == 7
    assert d._coerce("1.5", float) == 1.5
    assert d._coerce("x.com", str) == "x.com"


def test_split_tokens():
    pos, kw = d._split_tokens(["x.com", "--full-page", "--index=2"])
    assert pos == ["x.com"]
    assert kw == {"full_page": True, "index": "2"}


def test_stringify_list_is_one_per_line():
    assert d._stringify(["a", "b"]) == "a\nb"
    assert d._stringify(None) == ""
    assert d._stringify("hi") == "hi"


# ---- dispatch (the core: match function name → execute) ------------------

def test_dispatch_matched_verb_executes(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    ok, payload = daemon.dispatch(_env("go_to x.com", tab="t"))
    assert ok is True
    assert payload == "Navigated to x.com"
    assert daemon.browser.calls == [("go_to", "x.com")]


def test_dispatch_coerces_bool_flag(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    ok, payload = daemon.dispatch(_env("take_screenshot --full-page", tab="t"))
    assert ok is True
    assert payload == "shot path=None full=True"


def test_dispatch_exposes_focus_json_and_destructive_shortcut_override(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)

    ok, payload = daemon.dispatch(_env("get_focused_element --value-preview-chars=42", tab="t"))
    assert ok is True
    assert payload == '{"tag":"input","is_editable":true}'
    assert daemon.browser.calls[-1] == ("get_focused_element", 42)

    ok, payload = daemon.dispatch(_env("keyboard_press Meta+a --allow-non-editable", tab="t"))
    assert ok is True
    assert payload == "Pressed Meta+a allow_non_editable=True"
    assert daemon.browser.calls[-1] == ("keyboard_press", "Meta+a", True)


def test_dispatch_image_payload_shows_path_not_base64(tmp_path):
    """A CLI verb returning a base64 image shows the saved path, not the blob."""
    class ImageBrowser(StubBrowser):
        def __init__(self):
            super().__init__()
            self.last_screenshot_path = ".tmp/screenshots/step_x.png"

        def take_screenshot(self, path: str = None, full_page: bool = False) -> str:
            return "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="

    daemon = make_daemon(str(tmp_path / "s.sock"), stub=ImageBrowser())
    _open_tab(daemon)
    ok, payload = daemon.dispatch(_env("take_screenshot", tab="t"))
    assert ok is True
    assert payload == "Screenshot saved to: .tmp/screenshots/step_x.png"
    assert "base64" not in payload


def test_agent_image_payload_stays_raw_for_vision(tmp_path):
    """The client-side agent still receives image data, not the shell summary."""
    class ImageBrowser(StubBrowser):
        def __init__(self):
            super().__init__()
            self.last_screenshot_path = ".tmp/screenshots/step_x.png"

        def take_screenshot(self, path: str = None, full_page: bool = False) -> str:
            return "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="

    daemon = make_daemon(str(tmp_path / "s.sock"), stub=ImageBrowser())
    _open_tab(daemon, who="agent", caller="agent")
    raw = _json.dumps({
        "v": 1, "caller": "agent", "account": "0xcaller", "tab": "t",
        "line": "take_screenshot", "raw": True,
    })

    ok, payload = daemon.dispatch(raw)

    assert ok is True
    assert payload.startswith("data:image/png;base64,")


def test_dispatch_list_result(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    ok, payload = daemon.dispatch(_env("get_links_from_page", tab="t"))
    assert ok is True
    assert payload == "https://a.com\nhttps://b.com"


def test_dispatch_unknown_command(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch("frobnicate now")
    assert ok is False
    assert payload.startswith("unknown command: frobnicate")
    # agent-friendly next steps
    assert "co browser help" in payload
    assert 'co browser -t <tab> "<instruction>"' in payload


def test_dispatch_wrong_args_shows_signature(tmp_path):
    """Wrong args are a usage error (exit 2) that shows the function's signature."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    ok, payload = daemon.dispatch(_env("go_to", tab="t"))  # missing required `url`
    assert ok == 2
    assert "TypeError" not in payload
    assert "missing a required argument: 'url'" in payload
    assert "usage: co browser go_to(url" in payload


def test_old_plain_line_client_is_told_to_upgrade(tmp_path):
    """A plain line (pre-envelope client) cannot name a tab, so its page commands stop
    with the upgrade command; browser-wide commands still answer it."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    ok, payload = daemon.dispatch("go_to x.com")
    assert ok == 2
    assert "too old to name a tab" in payload
    assert "pip install -U connectonion" in payload
    assert daemon.browser.calls == []
    assert daemon.last_command is None or daemon.last_command.get("line") != "go_to x.com"
    ok, payload = daemon.dispatch("status")
    assert ok is True and "Browser: open" in payload


def test_dispatch_empty(tmp_path):
    """An empty request is a usage error (exit 2), per the exit-code contract."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch("")
    assert ok == 2


def test_dispatch_do_refuses_a_resident_agent(tmp_path):
    """An old client cannot put its whole model loop back inside the daemon."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    code, payload = daemon.dispatch(_env(
        "do find the cheapest flight", account="0xsame-account"
    ))
    assert code == 2
    assert "do verb was removed" in payload
    assert daemon.browser._tab_meta == {}


# ---- status + tab accountability ----------------------------------------

def test_ago_formats_durations():
    assert d._ago(5) == "5s ago"
    assert d._ago(90) == "1m ago"
    assert d._ago(7200) == "2h ago"
    assert d._ago(200000) == "2d ago"


def test_status_reports_last_command_and_tabs(tmp_path):
    """`status` shows browser state, the active tab, the last command, and tabs (with who/purpose)."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    daemon.dispatch(_env('go_to x.com --purpose=launch --who=ellis', tab="t"))

    ok, payload = daemon.dispatch("status")
    assert ok is True
    assert "Browser: open" in payload
    assert "targeting is per-command" in payload
    assert "bare = main" not in payload  # a page command without -t is refused (#2297)
    assert "go_to x.com" in payload
    assert "who=ellis" in payload
    assert "launch" in payload
    assert "Tabs (1):" in payload


def test_use_and_switch_are_removed(tmp_path):
    """No server-side cursor: use/switch answer with the per-command targeting hint."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    for verb in ("use default", "switch 1", "use"):
        ok, payload = daemon.dispatch(verb)
        assert ok is False
        assert "-t <tab>" in payload


def test_newtab_allocates_incrementing_tab_ids(tmp_path):
    """Each `newtab` occupies a fresh tab id and makes it active."""
    daemon = make_daemon(str(tmp_path / "s.sock"))

    ok, payload = daemon.dispatch('newtab a.com --purpose=work --who=ellis')
    assert ok is True
    assert payload.startswith("[tab 1]")

    ok, payload = daemon.dispatch('newtab b.com --purpose=inbox --who=greta')
    assert ok is True
    assert payload.startswith("[tab 2]")
    assert {"1", "2"} <= set(daemon.browser._pages)


def test_newtab_missing_who_rolls_back(tmp_path):
    """A refused newtab (missing who/purpose) must not leave a half-created active tab."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch('newtab a.com --purpose=work')  # who missing
    assert ok is False
    assert "requires --purpose and --who" in payload


# ---- closetab: close ONE tab, leave the rest open -----------------------

def test_closetab_closes_a_tab(tmp_path):
    """`closetab <id>` closes just that tab; the others stay in _pages."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    p0, p1 = object(), object()
    daemon.browser._pages = {None: p0, "1": p1}

    ok, payload = daemon.dispatch("closetab 1")
    assert ok is True
    assert "1" not in daemon.browser._pages
    assert None in daemon.browser._pages   # the rest of the browser stays open
    assert "Closed tab 1" in payload


def test_closetab_unknown_tab_is_error(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch("closetab 9")
    assert ok == 3
    assert "no tab named '9'" in payload


def test_closetab_without_arg_shows_usage(tmp_path):
    """Missing argument is a usage error (exit 2), per the exit-code contract."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch("closetab")
    assert ok == 2
    assert "usage: co browser tab close" in payload


def test_closetab_releases_page_and_registration(tmp_path):
    """Closing a tab drops both its page and its board entry (claim included)."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    p0, p1 = object(), object()
    daemon.browser._pages = {None: p0, "1": p1}
    daemon.browser._tab_meta["1"] = {"who": "a", "purpose": "x"}

    ok, payload = daemon.dispatch("closetab 1")
    assert ok is True
    assert "1" not in daemon.browser._pages
    assert "1" not in daemon.browser._tab_meta


def test_status_does_not_become_the_last_command(tmp_path):
    """Running `status` must not overwrite the recorded last command."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon)
    daemon.dispatch(_env("go_to x.com", tab="t"))
    daemon.dispatch("status")
    assert daemon.last_command["line"] == "go_to x.com"


def test_engine_status_is_a_no_claim_no_launch_protocol_probe(tmp_path):
    class EngineBrowser(StubBrowser):
        def engine_status(self):
            return {"requested_engine": "onion", "resolved_engine": None}

    daemon = make_daemon(str(tmp_path / "s.sock"), stub=EngineBrowser())
    daemon.last_command = {"line": "go_to x.com", "at": 1}

    ok, payload = daemon.dispatch(_json.dumps({
        "v": 1,
        "caller": "probe",
        "account": "0xtest",
        "tab": None,
        "line": "engine_status",
        "raw": False,
        "engine": "auto",
    }))

    assert ok is True
    assert "requested_engine" in payload
    assert daemon.last_command["line"] == "go_to x.com"
    assert daemon.browser._tab_meta == {}


def test_status_before_any_command(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch("status")
    assert ok is True
    assert "Last command: (none yet)" in payload


# ---- self-describing help (no browser launched) -------------------------

def test_signature_str():
    assert d.signature_str(StubBrowser.go_to) == "(url, purpose='', who='', hours=0.0)"
    assert d.signature_str(StubBrowser.take_screenshot) == "(path=None, full_page=False)"


def test_list_functions_describes_real_methods():
    """`co browser help` introspects BrowserAutomation: name + signature + summary."""
    text = d.list_functions()
    assert "go_to(url" in text
    assert "— Navigate to a URL." in text
    # private methods are hidden
    assert "_browser_is_usable" not in text


def test_handle_browser_help_needs_no_browser(capsys):
    """`co browser help` prints functions and exits 0 without spawning a daemon."""
    from connectonion.cli.commands.browser_commands import handle_browser
    code = handle_browser(["help"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Functions:" in out
    assert "go_to(url" in out


def test_next_tip_rotates(tmp_path, monkeypatch):
    """Each run surfaces the next tip; the index wraps around and persists in ~/.co."""
    import pathlib

    from connectonion.cli.commands import browser_commands as bc

    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)

    seen = [bc._next_tip() for _ in range(len(bc.TIPS) + 1)]
    assert seen[0] == bc.TIPS[0]
    assert seen[1] == bc.TIPS[1]
    assert seen[len(bc.TIPS)] == bc.TIPS[0]          # wrapped back to the start
    assert (tmp_path / ".co" / ".browser_tip").exists()


def test_tip_hidden_when_not_a_tty(monkeypatch, capsys):
    """Piped/scripted output (and the NL agent) must not get a decorative tip."""
    from connectonion.cli.commands import browser_commands as bc

    monkeypatch.setattr(bc, "send", lambda *a, **k: 0)
    monkeypatch.setattr(bc.sys.stdout, "isatty", lambda: False)

    code = bc.handle_browser(["go_to", "x.com"], engine_mode="system")
    out = capsys.readouterr().out
    assert code == 0
    assert "💡" not in out


def test_tip_shown_on_success_tty(tmp_path, monkeypatch, capsys):
    """On an interactive terminal a successful command appends a rotating tip."""
    import pathlib

    from connectonion.cli.commands import browser_commands as bc

    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(bc, "send", lambda *a, **k: 0)
    monkeypatch.setattr(bc.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(bc.sys.stderr, "isatty", lambda: True)

    code = bc.handle_browser(["go_to", "x.com"], engine_mode="system")
    captured = capsys.readouterr()
    assert code == 0
    assert "💡" in captured.err          # advisory text on stderr, keeping stdout pure data
    assert "💡" not in captured.out


def test_tip_not_on_captured_stderr_on_windows(tmp_path, monkeypatch, capsys):
    """#3113: PowerShell 5.1 shows every captured stderr line as a red NativeCommandError."""
    import pathlib

    from connectonion.cli.commands import browser_commands as bc

    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(bc, "send", lambda *a, **k: 0)
    monkeypatch.setattr(bc.sys, "platform", "win32")
    monkeypatch.setattr(bc.sys.stderr, "isatty", lambda: False)

    assert bc.handle_browser(["go_to", "x.com"], engine_mode="system") == 0
    assert capsys.readouterr().err == ""


def test_handle_browser_no_args_is_usage_error(capsys):
    from connectonion.cli.commands.browser_commands import handle_browser
    code = handle_browser([])
    err = capsys.readouterr().err
    assert code == 2                     # usage error, matching the documented exit-code contract
    assert "co browser -t TAB <function>" in err


def test_type_text_can_read_secret_from_stdin_without_argv(monkeypatch):
    from connectonion.cli.commands import browser_commands as bc

    captured = {}
    monkeypatch.setattr(bc.sys, "stdin", io.StringIO("one-run secret"))
    monkeypatch.setattr(bc, "send", lambda line, **kwargs: captured.update(line=line, **kwargs) or 0)
    args = ["-t", "release", "type_text_by_selector", "#invite", "--stdin"]

    assert bc.handle_browser(args) == 0
    assert "one-run secret" not in args
    assert shlex.split(captured["line"]) == [
        "type_text_by_selector", "#invite", "one-run secret",
    ]
    assert captured["tab"] == "release"


def test_fill_text_can_read_secret_from_stdin_without_argv(monkeypatch):
    from connectonion.cli.commands import browser_commands as bc

    captured = {}
    monkeypatch.setattr(bc.sys, "stdin", io.StringIO("one-run secret"))
    monkeypatch.setattr(bc, "send", lambda line, **kwargs: captured.update(line=line, **kwargs) or 0)
    args = ["-t", "release", "fill_text_by_selector", "#invite", "--stdin"]

    assert bc.handle_browser(args) == 0
    assert "one-run secret" not in args
    assert shlex.split(captured["line"]) == [
        "fill_text_by_selector", "#invite", "one-run secret",
    ]
    assert captured["tab"] == "release"


def test_stdin_text_is_restricted_to_text_entry_commands(monkeypatch, capsys):
    from connectonion.cli.commands import browser_commands as bc

    monkeypatch.setattr(bc.sys, "stdin", io.StringIO("secret"))
    assert bc.handle_browser(["go_to", "--stdin"]) == 2
    assert "--stdin is only supported" in capsys.readouterr().err


# ---- full socket round-trip: client.send() ↔ daemon ----------------------

def test_socket_round_trip(short_sock, monkeypatch, capsys):
    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)

    daemon = make_daemon(sock_path)
    _open_tab(daemon)
    t = threading.Thread(target=daemon.serve, daemon=True)
    t.start()

    _wait_until_listening(sock_path)

    code = c.send("go_to example.com", headless=True, tab="t")
    out = capsys.readouterr().out.strip()
    assert code == 0
    assert out == "Navigated to example.com"
    assert daemon.browser.calls == [("go_to", "example.com")]


def test_socket_screenshot_streams_to_caller_without_base64_or_daemon_path(
    short_sock, monkeypatch, tmp_path
):
    """The same OIP request carries a multi-frame artifact larger than 1 MiB."""
    content = b"png" + (b"browser-artifact" * 80_000)

    class ScreenshotBrowser(StubBrowser):
        def take_screenshot(self, path: str = None, full_page: bool = False) -> str:
            assert path is not None
            Path(path).write_bytes(content)
            self.last_screenshot_path = path
            return "data:image/png;base64,this-must-not-cross-the-daemon-boundary"

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    browser = ScreenshotBrowser()
    daemon = make_daemon(short_sock, stub=browser)
    _open_tab(daemon)
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)

    code, payload = c._request("take_screenshot", headless=True, raw_result=True, tab="t")

    assert code == 0, payload
    assert payload.startswith("Screenshot saved to: ")
    assert "base64" not in payload
    caller_path = Path(payload.removeprefix("Screenshot saved to: "))
    assert caller_path.read_bytes() == content
    assert caller_path.stat().st_size > 1024 * 1024
    assert Path(browser.last_screenshot_path) != caller_path
    assert not Path(browser.last_screenshot_path).exists()
    daemon._cleanup()
    server.join(timeout=2)


def test_close_stops_a_fresh_async_daemon_without_launching_chrome(short_sock, monkeypatch):
    """The real async core returns a longer close message than the old stub."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    daemon = d.BrowserDaemon(short_sock, headless=True)
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)

    code, payload = c._request("close", headless=True)

    assert code == 0
    # Nothing was ever opened, so there is no session to have saved.
    assert payload.startswith("No browser is open")
    server.join(timeout=2)
    assert not server.is_alive()


def test_do_model_wait_does_not_hold_the_daemon_lane(short_sock, monkeypatch):
    """Regression for #933: status is served while the client-side model thinks."""
    from connectonion.cli.browser_agent import agent as agent_module

    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)
    daemon = make_daemon(sock_path)
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(sock_path)

    thinking = threading.Event()
    release = threading.Event()
    result = []

    class WaitingAgent:
        def input(self, command):
            thinking.set()
            assert release.wait(timeout=5)
            return "done"

    monkeypatch.setattr(c, "_caller_account", lambda: "0xcaller")
    monkeypatch.setattr(agent_module, "resolve_api_key", lambda: "key")
    monkeypatch.setattr(agent_module, "build_browser_agent", lambda browser, key: WaitingAgent())

    worker = threading.Thread(
        target=lambda: result.append(c._run_instruction('"wait for the model"', True, None))
    )
    worker.start()
    assert thinking.wait(timeout=2)

    code, payload = c._request("status", headless=True)
    assert code == 0
    assert "Browser: open" in payload

    release.set()
    worker.join(timeout=2)
    assert result == [(0, "done")]
    daemon._cleanup()


def test_socket_round_trip_error_to_stderr(short_sock, monkeypatch, capsys):
    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)

    daemon = make_daemon(sock_path)
    threading.Thread(target=daemon.serve, daemon=True).start()
    _wait_until_listening(sock_path)

    code = c.send("frobnicate", headless=True)
    err = capsys.readouterr().err.strip()
    assert code == 1
    assert "unknown command: frobnicate" in err


class TimedOutNavigationBrowser(StubBrowser):
    """A timed-out page is recoverable, but a post-timeout round trip deadlocks it."""

    def __init__(self):
        super().__init__()
        self.recovered = False
        self.liveness_calls = 0

    def go_to(self, url: str, purpose: str = "", who: str = "", hours: float = 0.0) -> str:
        raise TimeoutError("Page.goto: Timeout 30000ms exceeded.")

    def keyboard_press(self, key: str) -> str:
        self.recovered = True
        return f"Pressed {key}"

    def get_current_url(self) -> str:
        return "http://127.0.0.1:3100"

    def _context_is_alive(self) -> bool:
        self.liveness_calls += 1
        if not self.recovered:
            raise AssertionError("post-timeout liveness probe would block")
        return True


def test_navigation_timeout_keeps_daemon_available_for_recovery(short_sock, monkeypatch, capsys):
    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)
    browser = TimedOutNavigationBrowser()
    daemon = make_daemon(sock_path, stub=browser)
    _open_tab(daemon)
    threading.Thread(target=daemon.serve, daemon=True).start()
    _wait_until_listening(sock_path)

    assert c.send("go_to http://127.0.0.1:3100", headless=True, tab="t") == 1
    err = capsys.readouterr().err
    assert "go_to timed out: Timeout 30000ms exceeded." in err
    assert "TimeoutError" not in err and "Page.goto" not in err
    assert browser.liveness_calls == 0

    assert c.send("keyboard_press Escape", headless=True, tab="t") == 0
    assert capsys.readouterr().out.strip() == "Pressed Escape"
    assert browser.recovered is True
    assert browser.liveness_calls == 0

    assert c.send("get_current_url", headless=True, tab="t") == 0
    assert capsys.readouterr().out.strip() == "http://127.0.0.1:3100"
    assert browser.liveness_calls == 0


class LaunchFailBrowser(StubBrowser):
    """A browser whose launch aborts (e.g. Chrome SIGABRT): commands raise a huge
    patchright-style Call log, the context never comes up, and _launch_failed is True."""

    def go_to(self, url: str, purpose: str = "", who: str = "", hours: float = 0.0) -> str:
        raise RuntimeError("Target page, context or browser has been closed\n" +
                           "Call log:\n" + "  - <launching> chrome ...\n" * 20)

    def _browser_is_usable(self) -> bool:
        return False

    def _context_is_alive(self) -> bool:
        return False

    def _launch_failed(self) -> bool:
        return True


def test_launch_failure_makes_daemon_exit(short_sock, monkeypatch, capsys):
    """A daemon that can never open a browser must exit (release the socket), not linger
    as a zombie that every later `co browser` reuses."""
    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)

    daemon = make_daemon(sock_path, stub=LaunchFailBrowser())
    _open_tab(daemon)
    t = threading.Thread(target=daemon.serve, daemon=True)
    t.start()
    _wait_until_listening(sock_path)

    code = c.send("go_to example.com", headless=True, tab="t")
    assert code == 1
    t.join(timeout=2)
    assert not t.is_alive()  # serve loop broke out → daemon is exiting


def test_launch_failure_message_is_actionable(short_sock, monkeypatch, capsys):
    """The ERR payload for a failed launch is a short, actionable hint — not the raw
    multi-line patchright Call log dumped to the shell."""
    sock_path = short_sock
    monkeypatch.setenv("CO_BROWSER_SOCK", sock_path)

    daemon = make_daemon(sock_path, stub=LaunchFailBrowser())
    _open_tab(daemon)
    threading.Thread(target=daemon.serve, daemon=True).start()
    _wait_until_listening(sock_path)

    code = c.send("go_to example.com", headless=True, tab="t")
    err = capsys.readouterr().err
    assert code == 1
    assert "Chrome failed to start" in err
    assert "~/.co/browser.log" in err
    assert "<launching> chrome" not in err  # the giant Call log is not dumped


# --- the -t / tab noun grammar (one task = one tab) ---


def test_page_commands_remain_shared_across_billing_accounts(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, who="agent", caller="agent")

    ok, _ = daemon.dispatch(
        _env("go_to example.com", caller="agent", tab="t", account="0xcaller-account")
    )

    assert ok is True
    assert daemon.browser.calls == [("go_to", "example.com")]


def test_do_thinks_in_the_client_without_opening_a_daemon_request(monkeypatch, capsys):
    from connectonion.cli.browser_agent import agent as agent_module

    captured = {}

    class FakeAgent:
        def input(self, command):
            captured["command"] = command
            return "done"

    monkeypatch.setattr(c, "_caller_account", lambda: "0xcaller")
    monkeypatch.setattr(c, "_connect", Mock(side_effect=AssertionError("model wait held a socket")))
    monkeypatch.setattr(agent_module, "resolve_api_key", lambda: "key")
    monkeypatch.setattr(agent_module, "build_browser_agent", lambda browser, key: FakeAgent())

    assert c.send('"send the form"', tab="t") == 0
    assert captured["command"] == "send the form"
    assert capsys.readouterr().out.strip() == "done"


def test_do_tool_calls_are_short_raw_daemon_requests(monkeypatch, capsys):
    from connectonion.cli.browser_agent import agent as agent_module

    requests = []

    class FakeAgent:
        def __init__(self, browser):
            self.browser = browser

        def input(self, command):
            assert self.browser.go_to("https://example.com") == "navigated"
            return "done"

    def fake_request(line, **kwargs):
        requests.append((line, kwargs))
        return 0, "navigated"

    monkeypatch.setattr(c, "_caller_account", lambda: "0xcaller")
    monkeypatch.setattr(c, "_request", fake_request)
    monkeypatch.setattr(agent_module, "resolve_api_key", lambda: "key")
    monkeypatch.setattr(
        agent_module, "build_browser_agent", lambda browser, key: FakeAgent(browser)
    )

    assert c.send('"visit the site"', headless=True, tab="research") == 0
    assert requests == [(
        "go_to https://example.com",
        {"headless": True, "tab": "research", "raw_result": True},
    )]
    assert capsys.readouterr().out.strip() == "done"


def test_client_derives_only_the_public_billing_address(tmp_path, monkeypatch):
    from connectonion import address

    monkeypatch.setattr(Path, "cwd", lambda: tmp_path)
    monkeypatch.setattr(
        address,
        "load",
        lambda path: {"address": "0xpublic", "private_key": "never-sent"},
    )

    assert c._caller_account() == "0xpublic"


def test_client_refuses_do_when_it_cannot_name_the_payer(monkeypatch, capsys):
    monkeypatch.setattr(c, "_caller_account", lambda: "")
    monkeypatch.setattr(c, "_connect", Mock(side_effect=AssertionError("no socket")))

    assert c.send('"submit the form"', tab="t") == 5
    assert "cannot determine" in capsys.readouterr().err


def test_tab_open_prints_only_the_name(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch('tab open pr-142 --who claude-a --for "review PR"')
    assert ok is True
    assert payload == "pr-142"
    assert daemon.browser._tab_meta["pr-142"]["who"] == "claude-a"
    assert daemon.browser._tab_meta["pr-142"]["purpose"] == "review PR"


def test_tab_open_requires_who_and_for_and_autogenerates_a_name(tmp_path):
    """--who and --for are required (#2297); the guard identity is the CO_WHO the
    opener sent, else its --who; a name is generated when none is given."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    for line in ("tab open", "tab open --for test", "tab open job --who tester"):
        ok, payload = daemon.dispatch(_env(line, caller="codex-b"))
        assert ok == 2, line
        assert "--who" in payload and "--for" in payload
    assert daemon.browser._tab_meta == {}

    ok, name = daemon.dispatch(_env("tab open --who tester --for test", caller="codex-b"))
    assert ok is True
    meta = daemon.browser._tab_meta[name]
    assert meta["who"] == "tester"            # what the board shows
    assert meta["opened_by"] == "codex-b"     # CO_WHO is the guard identity when sent

    ok, solo = daemon.dispatch(_env("tab open --who solo --for test"))
    assert ok is True and solo != name
    assert daemon.browser._tab_meta[solo]["opened_by"] == "solo"  # no CO_WHO: --who


def test_tab_open_collision_is_exit_4_naming_the_owner(tmp_path):
    """A second agent taking an existing name must NOT silently share the page."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch(_env("tab open task --who claude-a --for test", caller="claude-a"))
    ok, payload = daemon.dispatch(_env("tab open task --who codex-b --for test", caller="codex-b"))
    assert ok == 4
    assert "in use by claude-a" in payload
    # the refusal hands over a ready command for a free name of its own
    assert "co browser tab open task-codex-b --who codex-b --for test" in payload
    assert "co browser -t task-codex-b <verb>" in payload
    assert daemon.browser._tab_meta["task"]["opened_by"] == "claude-a"
    # re-opening your OWN tab is idempotent
    ok, payload = daemon.dispatch(_env("tab open task --who tester --for test", caller="claude-a"))
    assert (ok, payload) == (True, "task")


def test_targeting_unknown_tab_is_exit_3_and_teaches_lifecycle(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch(_env("go_to x.com", tab="nope"))
    assert ok == 3
    assert "no tab named 'nope'" in payload
    assert "tab open nope" in payload
    assert "-t nope" in payload
    assert "tab close nope" in payload


def test_targeting_registered_tab_binds_its_session(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch("tab open mytask --who me --for work")
    ok, _ = daemon.dispatch(_env("go_to x.com", tab="mytask"))
    assert ok is True
    assert daemon.browser._session == "mytask"


def test_main_is_no_escape_from_naming_a_tab(tmp_path):
    """-t main is the old unnamed tab: a page command there is refused like no -t at all,
    and `tab open main` is refused too, so every agent works in a tab it named."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch(_env("go_to x.com", tab="main"))
    assert ok == 2
    assert "Name your tab first" in payload
    assert daemon.browser.calls == []
    ok, payload = daemon.dispatch(_env("tab open main --who a --for test", caller="a"))
    assert ok == 2
    assert "'main' is not a tab you can open" in payload
    assert None not in daemon.browser._tab_meta


def test_page_command_without_a_tab_is_exit_2_and_taught_to_open_one(tmp_path):
    """No agent drives an unnamed tab any more (#2297): a bare page command, named
    caller or not, is refused before it claims or touches anything, and the refusal
    is the command that opens a tab plus the retry."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    for caller in ("agent-a", ""):
        ok, payload = daemon.dispatch(_env("go_to y.com", caller=caller))
        assert ok == 2
        assert 'co browser tab open my-tab --who <your-name> --for "<what you are doing>"' in payload
        assert "co browser -t my-tab go_to y.com" in payload
    assert daemon.browser.calls == []
    assert daemon.browser._tab_meta == {}  # nothing claimed
    assert daemon.last_command is None
    _open_tab(daemon, name="a", who="agent-a", caller="agent-a")
    ok, _ = daemon.dispatch(_env("go_to z.com", caller="agent-a", tab="a"))  # named, it works
    assert ok is True


def test_named_tabs_are_guarded_too(tmp_path):
    """The claim guard covers EVERY tab, and the tab ls holder is the opener's --who."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch(_env("tab open jobx --who agent-a --for test", caller="agent-a"))
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))
    ok, payload = daemon.dispatch(_env("go_to y.com", caller="agent-b", tab="jobx"))
    assert ok == 4
    assert "in use by agent-a" in payload
    assert "tab open" in payload  # taught to open its own
    assert daemon.browser.calls == [("go_to", "x.com")]


def test_tab_close_by_other_agent_is_refused(tmp_path):
    """Destroying someone's mid-task tab gets the same guard as driving it."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))  # agent-a mid-task
    ok, payload = daemon.dispatch(_env("tab close jobx", caller="agent-b"))
    assert ok == 4
    assert "in use by agent-a" in payload
    assert "jobx" in daemon.browser._tab_meta
    ok, _ = daemon.dispatch(_env("tab close jobx", caller="agent-a"))  # the owner may release
    assert ok is True
    assert "jobx" not in daemon.browser._tab_meta


def test_close_released_tab_clears_the_claim(tmp_path):
    """After the owner releases its tab, another agent takes the name immediately — no stale busy."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))
    daemon.dispatch(_env("tab close jobx", caller="agent-a"))
    _open_tab(daemon, name="jobx", who="agent-b", caller="agent-b")
    ok, _ = daemon.dispatch(_env("go_to y.com", caller="agent-b", tab="jobx"))
    assert ok is True
    assert daemon.browser._tab_meta["jobx"]["who"] == "agent-b"  # board shows the new occupant


def test_quotes_in_caller_and_tab_are_harmless(tmp_path):
    """The JSON envelope means names with quotes/spaces can never break shlex."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    import shlex as _shlex
    line = _shlex.join(["tab", "open", "my task", "--who", "O'Brien", "--for", "it's a test"])  # what client.send builds
    ok, name = daemon.dispatch(_env(line, caller="O'Brien's mac"))
    assert (ok, name) == (True, "my task")
    ok, _ = daemon.dispatch(_env("go_to x.com", caller="O'Brien's mac", tab="my task"))
    assert ok is True
    assert daemon.browser._tab_meta["my task"]["who"] == "O'Brien"


def test_unparseable_line_is_a_usage_error_not_a_crash(tmp_path):
    """Broken quoting in the command line ERRs that one request (exit 2)."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, payload = daemon.dispatch(_env('go_to "unclosed'))
    assert ok == 2
    assert "unparseable" in payload


def test_same_agent_keeps_its_tab_and_status_is_never_blocked(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="a", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="a"))
    ok, _ = daemon.dispatch(_env("take_screenshot", caller="agent-a", tab="a"))
    assert ok is True
    ok, _ = daemon.dispatch(_env("status", caller="agent-b"))  # browser-wide, read-only: always allowed
    assert ok is True
    ok, _ = daemon.dispatch(_env("tab ls", caller="agent-b"))
    assert ok is True


def test_browser_wide_commands_need_no_tab_and_claim_none(tmp_path):
    """list_pages acts on the browser, not a page: it needs no -t, and one agent's
    call does not lock the next agent out with a 'main is in use' exit 4."""
    class PagesBrowser(StubBrowser):
        def list_pages(self) -> str:
            return "0: about:blank"

    daemon = make_daemon(str(tmp_path / "s.sock"), stub=PagesBrowser())
    assert daemon.dispatch(_env("list_pages", caller="agent-a")) == (True, "0: about:blank")
    assert daemon.dispatch(_env("list_pages", caller="agent-b")) == (True, "0: about:blank")
    assert "caller" not in daemon.browser._tab_meta.get(None, {})
    # and from an old plain-line client too
    assert daemon.dispatch("list_pages") == (True, "0: about:blank")


def test_tab_ls_json(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch("tab open jobx --who codex --for publish")
    ok, payload = daemon.dispatch("tab ls --json")
    assert ok is True
    board = _json.loads(payload)
    entry = [e for e in board if e["tab"] == "jobx"][0]
    assert entry["who"] == "codex"
    assert entry["purpose"] == "publish"


# ============ regression tests for the deep-review fixes ============

def test_anonymous_caller_cannot_stomp_a_named_claim(tmp_path):
    """An anonymous request (caller="") with no tab cannot reach a tab a NAMED agent
    is mid-task on: with no -t it is refused (#2297) and the claim is untouched."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))  # agent-a claims jobx
    ok, payload = daemon.dispatch(_env("go_to y.com", caller=""))       # anonymous bare command
    assert ok == 2
    assert "Name your tab first" in payload
    meta = daemon.browser._tab_meta["jobx"]
    assert meta["caller"] == "agent-a"
    assert meta["last_line"] == "go_to x.com"
    assert daemon.browser.calls == [("go_to", "x.com")]


def test_anonymous_caller_cannot_close_a_named_claim(tmp_path):
    """A bare `tab close main` from an anonymous caller releases nothing of agent-a's;
    a closer that names itself as someone else is refused."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))
    ok, payload = daemon.dispatch(_env("tab close main", caller=""))
    assert ok is True and "jobx" not in payload
    assert "jobx" in daemon.browser._tab_meta
    ok, payload = daemon.dispatch(_env("tab close jobx", caller="agent-b"))
    assert ok == 4
    assert "in use by agent-a" in payload
    assert "jobx" in daemon.browser._tab_meta


def test_anonymous_commands_on_a_named_tab_act_for_its_opener(tmp_path):
    """Each `co browser` call is its own process; with no CO_WHO it carries no name, so
    -t X acts for X's opener (#2297): a solo agent keeps working command after command
    and the claim stays its own, never an anonymous ""."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="solo-tab", who="solo")
    assert daemon.dispatch(_env("go_to x.com", caller="", tab="solo-tab"))[0] is True
    assert daemon.dispatch(_env("go_to y.com", caller="", tab="solo-tab"))[0] is True
    meta = daemon.browser._tab_meta["solo-tab"]
    assert meta["caller"] == "solo"
    # the opener's own CO_WHO works too; a different CO_WHO is refused
    assert daemon.dispatch(_env("go_to z.com", caller="solo", tab="solo-tab"))[0] is True
    ok, payload = daemon.dispatch(_env("go_to w.com", caller="intruder", tab="solo-tab"))
    assert ok == 4 and "in use by solo" in payload
    assert [url for _, url in daemon.browser.calls] == ["x.com", "y.com", "z.com"]


def test_named_takeover_after_claim_expiry(tmp_path):
    """Fix coverage: once agent-a's claim ages past GUARD_WINDOW, agent-b takes the tab
    and the board shows the new occupant."""
    import connectonion.cli.browser_agent.daemon as d
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))
    daemon.browser._tab_meta["jobx"]["claim_at"] = time.time() - d.GUARD_WINDOW - 1  # expire it
    ok, _ = daemon.dispatch(_env("go_to y.com", caller="agent-b", tab="jobx"))
    assert ok is True
    assert daemon.browser._tab_meta["jobx"]["who"] == "agent-b"
    assert daemon.browser._tab_meta["jobx"]["caller"] == "agent-b"


def test_tab_open_reclaims_name_after_owner_claim_expires(tmp_path):
    import connectonion.cli.browser_agent.daemon as d
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch(_env("tab open scan --who a --for test", caller="agent-a"))
    daemon.browser._tab_meta["scan"]["claim_at"] = time.time() - d.GUARD_WINDOW - 1
    ok, name = daemon.dispatch(_env("tab open scan --who b --for test", caller="agent-b"))
    assert ok is True and name == "scan"
    assert daemon.browser._tab_meta["scan"]["caller"] == "agent-b"


def test_targeted_close_of_own_tab_is_allowed_bare_close_is_whole_browser(tmp_path):
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.dispatch(_env("tab open jobx --who tester --for test", caller="agent-a"))
    daemon.dispatch(_env("go_to x.com", caller="agent-a", tab="jobx"))
    ok, _ = daemon.dispatch(_env("tab close jobx", caller="agent-a"))   # owner closes own tab
    assert ok is True
    ok, payload = daemon.dispatch(_env("close", caller="agent-a"))      # bare close = whole browser
    assert ok is True
    assert "closed" in payload.lower()


def test_do_instruction_is_not_quote_mangled(monkeypatch):
    """Fix: the NL instruction was re-derived from the shlex-joined line, leaking quotes.
    A multi-word instruction must reach the agent as clean text."""
    import shlex as _shlex

    from connectonion.cli.browser_agent import agent as agent_module

    captured = {}
    class FakeAgent:
        def input(self, command):
            captured["cmd"] = command
            return "ok"

    monkeypatch.setattr(c, "_caller_account", lambda: "0xsame-account")
    monkeypatch.setattr(agent_module, "resolve_api_key", lambda: "key")
    monkeypatch.setattr(agent_module, "build_browser_agent", lambda browser, key: FakeAgent())
    line = _shlex.join(["log in and download my invoices"])   # what client.send builds
    assert c.send(line, tab="t") == 0
    assert captured["cmd"] == "log in and download my invoices"


def test_old_do_form_is_rejected_without_running_a_model(monkeypatch, capsys):
    monkeypatch.setattr(c, "_caller_account", lambda: (_ for _ in ()).throw(
        AssertionError("model path must not run")))
    assert c.send('do "submit the form"') == 2
    assert 'co browser -t <tab> "<instruction>"' in capsys.readouterr().err


def test_quoted_browser_task_reaches_client_as_one_argument(monkeypatch):
    import shlex
    from typer.testing import CliRunner
    from connectonion.cli import main
    from connectonion.cli.commands import browser_commands

    received = []
    monkeypatch.setattr(browser_commands, "send", lambda line, **kwargs: received.append(
        (line, kwargs)) or 0)
    monkeypatch.setattr(browser_commands, "_next_tip", lambda: "")
    monkeypatch.setattr(browser_commands, "_ensure_paid_client", lambda: None)
    result = CliRunner().invoke(main.app, ["browser", "find the pricing page"])

    assert result.exit_code == 0, result.output
    assert shlex.split(received[0][0]) == ["find the pricing page"]


def test_readonly_verb_on_unregistered_tab_is_not_exit_3(tmp_path):
    """status/tab on a not-yet-registered -t target should inspect, not error 3."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, _ = daemon.dispatch(_env("status", tab="ghost"))
    assert ok is True


def test_extract_tab_does_not_eat_a_verb_argument():
    from connectonion.cli.commands.browser_commands import _extract_tab
    # -t as a VALUE to a browser function must pass through, not be consumed as targeting
    tab, rest = _extract_tab(["type_text", "#q", "-t"])
    assert tab is None
    assert rest == ["type_text", "#q", "-t"]
    # leading -t IS targeting
    tab, rest = _extract_tab(["-t", "jobx", "go_to", "x.com"])
    assert tab == "jobx" and rest == ["go_to", "x.com"]
    # empty tab value is a usage error
    assert _extract_tab(["--tab=", "go_to", "x"]) == (None, None)


def test_socket_round_trip_structured_exit_codes(short_sock, monkeypatch, capsys):
    """client.send() mirrors the daemon's int codes: 4 busy, 3 unknown tab, 2 usage."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    monkeypatch.setenv("CO_WHO", "agent-a")
    daemon = make_daemon(short_sock)
    _open_tab(daemon, name="work", who="agent-a", caller="agent-a")
    t = threading.Thread(target=daemon.serve, daemon=True)
    t.start()
    _wait_until_listening(short_sock)

    assert c.send("go_to example.com", headless=True, tab="work") == 0  # agent-a in its tab
    capsys.readouterr()
    monkeypatch.setenv("CO_WHO", "agent-b")
    assert c.send("go_to other.com", headless=True, tab="work") == 4    # busy → exit 4
    capsys.readouterr()
    assert c.send("go_to x.com", headless=True, tab="nope") == 3  # unknown tab → exit 3
    capsys.readouterr()
    assert c.send("go_to x.com", headless=True) == 2              # no tab → exit 2
    assert "Name your tab first" in capsys.readouterr().err
    # an unparseable command line → exit 2
    assert c.send('go_to "unclosed', headless=True, tab="work") == 2


# ---- _bind: busy daemon vs stale socket ----------------------------------

@posix_only
def test_bind_yields_to_a_live_busy_daemon(short_sock):
    """A refused probe against a socket whose owner is STILL RUNNING means busy
    (backlog full during a long command), not stale. The newcomer must exit —
    unlinking a live daemon's socket forks the world into two daemons."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(short_sock)
    Path(short_sock + ".pid").write_text(str(os.getpid()))  # owner: this live process
    srv.close()  # file left behind; connect now refuses — same signal as a full backlog

    with pytest.raises(SystemExit):
        make_daemon(short_sock)._bind()
    assert os.path.exists(short_sock)  # the busy owner's socket was NOT unlinked


@posix_only
def test_bind_replaces_a_stale_socket_of_a_dead_daemon(short_sock):
    """A refused probe whose recorded owner is DEAD is a stale socket: unlink,
    bind fresh, and record our own pid as the new owner."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(short_sock)
    srv.close()
    proc = subprocess.Popen(["true"])
    proc.wait()
    Path(short_sock + ".pid").write_text(str(proc.pid))  # owner exited

    daemon = make_daemon(short_sock)
    daemon._bind()
    assert daemon._srv is not None
    assert Path(short_sock + ".pid").read_text() == str(os.getpid())
    daemon._srv.close()


@posix_only
def test_bind_replaces_a_stale_socket_without_pidfile(short_sock):
    """No pid file (pre-pidfile daemon, or cleanup already ran) reads as dead:
    the refused socket is stale and gets replaced."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(short_sock)
    srv.close()

    daemon = make_daemon(short_sock)
    daemon._bind()
    assert daemon._srv is not None
    daemon._srv.close()


# ---- newtab id allocation vs named tabs -----------------------------------

def test_newtab_skips_ids_taken_by_named_tabs(tmp_path):
    """A numeric id that collides with a `tab open` NAME is skipped — newtab must
    never occupy (and overwrite the claim of) another agent's registered tab."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    ok, name = daemon.dispatch("tab open 1 --who alice --for scraping")
    assert ok is True and name == "1"

    ok, payload = daemon.dispatch("newtab a.com --purpose=work --who=bob")
    assert ok is True
    assert payload.startswith("[tab 2]")
    assert daemon.browser._tab_meta["1"]["who"] == "alice"  # untouched


def test_unknown_verb_does_not_claim_the_tab(tmp_path):
    """A typo executes nothing, so it must acquire nothing: once agent-a's claim has
    lapsed, its failed 'clck' does not renew it, and agent-b takes the tab at once."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    _open_tab(daemon, name="jobx", who="agent-a", caller="agent-a")
    meta = daemon.browser._tab_meta["jobx"]
    meta["claim_at"] = lapsed = time.time() - d.GUARD_WINDOW - 1
    ok, payload = daemon.dispatch(_env("clck #btn", caller="agent-a", tab="jobx"))
    assert ok is False and "unknown command" in payload
    assert meta["claim_at"] == lapsed and "last_line" not in meta
    ok, _ = daemon.dispatch(_env("go_to x.com", caller="agent-b", tab="jobx"))
    assert ok is True
    assert daemon.browser._tab_meta["jobx"]["who"] == "agent-b"


def test_close_main_before_any_command_is_a_clean_noop(tmp_path):
    """`tab close main` on a fresh daemon must not say "no tab named 'main'" —
    main always exists; with nothing to release it succeeds as a no-op."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.browser._pages = {}  # truly fresh: no page, no meta
    ok, payload = daemon.dispatch("tab close main")
    assert ok is True
    assert "already free" in payload


def test_tab_usage_errors_exit_2(tmp_path):
    """The advertised exit-code contract: usage errors are 2, not generic 1."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    assert daemon.dispatch("tab")[0] == 2
    assert daemon.dispatch("tab frobnicate")[0] == 2
    assert daemon.dispatch("tab open main")[0] == 2
    assert daemon.dispatch("tab open main --who a --for test")[0] == 2  # main is never opened


def test_close_reserved_tab_before_browser_launch_forgets_it(tmp_path):
    """Closing a tab that was registered but never navigated (browser not launched)
    must drop the registration and its claim — 'closed' must never leave a phantom
    on the board locking the name for GUARD_WINDOW."""
    daemon = d.BrowserDaemon(str(tmp_path / "s.sock"), headless=True)  # REAL browser, never launched
    ok, _ = daemon.dispatch(_env("tab open research --who tester --for test", caller="agent-a"))
    assert ok is True

    ok, payload = daemon.dispatch(_env("tab close research", caller="agent-a"))
    assert ok is True
    assert "failed" not in payload                          # a page-less close is a clean no-op
    assert "research" not in daemon.browser._tab_meta      # no ghost registration

    ok, _ = daemon.dispatch(_env("tab open research --who tester --for test", caller="agent-b"))
    assert ok is True                                       # name free immediately
    # The 1.8 daemon owns the asyncio core directly; there is deliberately no
    # synchronous one-worker executor left to shut down in this no-launch test.


def test_newtab_with_tab_target_is_rejected(tmp_path):
    """Legacy newtab allocates its own tab; silently ignoring a -t target would lie."""
    daemon = make_daemon(str(tmp_path / "s.sock"))
    daemon.browser._tab_meta["x"] = {"who": "a", "purpose": "x"}
    ok, payload = daemon.dispatch(_env("newtab a.com --purpose=w --who=b", tab="x"))
    assert ok == 2
    assert "tab open" in payload


@posix_only
def test_bind_holds_an_exclusive_lock_for_life(short_sock):
    """The whole probe-and-bind sequence runs under a lifetime flock: a rival
    daemon starting at the same instant must lose at the lock, never reach the
    stale check, and never unlink the winner's live socket. (Two terminals'
    first commands racing produced two daemons in practice.)"""
    import fcntl

    daemon = make_daemon(short_sock)
    daemon._bind()
    rival_lock = open(short_sock + ".lock", "w")
    with pytest.raises(OSError):
        fcntl.flock(rival_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)   # winner holds it
    rival_lock.close()
    daemon._srv.close()
    daemon._bind_lock.close()                                    # release → lockable again
    fresh_lock = open(short_sock + ".lock", "w")
    fcntl.flock(fresh_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fresh_lock.close()


# ---- concurrency: many clients, one asyncio-owned daemon ------------------

def test_concurrent_clients_are_all_served(short_sock, monkeypatch):
    """8 clients firing at once against the asyncio daemon, each in its own tab: every
    request must be served (bounded, not dropped or deadlocked) and every reply delivered.
    On Windows this drives real named-pipe contention (mpc PIPE_BUSY waits); on
    POSIX the AF_UNIX accept backlog. This is the multi-agent daily reality."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    daemon = make_daemon(short_sock)
    for i in range(8):
        _open_tab(daemon, name=f"t{i}", who=f"agent-{i}")
    threading.Thread(target=daemon.serve, daemon=True).start()
    _wait_until_listening(short_sock)

    codes = []
    def one_client(i):
        codes.append(c.send(f"go_to site{i}.com", headless=True, tab=f"t{i}"))

    workers = [threading.Thread(target=one_client, args=(i,)) for i in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=30)

    assert len(codes) == 8 and all(code == 0 for code in codes)
    assert len(daemon.browser.calls) == 8  # nothing dropped under contention


class AsyncSocketBrowser(AsyncBrowserCore):
    """Real per-tab scheduling, with no Chrome needed for transport E2E."""

    def __init__(self):
        super().__init__(headless=True)
        self.intervals = []
        self.started = threading.Event()

    async def slow(self, seconds: float = 0.2) -> str:
        async with self._tab_operation(ensure_page=False):
            key = self._bound_session_key()
            start = time.monotonic()
            self.started.set()
            try:
                await asyncio.sleep(seconds)
            finally:
                self.intervals.append((key, start, time.monotonic()))
            return f"finished {key}"


def test_independent_tabs_overlap_through_the_native_transport(short_sock, monkeypatch):
    """The issue's end-to-end claim: concurrency survives the actual IPC boundary."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    monkeypatch.setattr(c, "_caller", lambda: threading.current_thread().name)
    daemon = make_daemon(short_sock, stub=AsyncSocketBrowser())
    assert daemon.dispatch(_env("tab open left --who tester --for test", caller="left-agent"))[0] is True
    assert daemon.dispatch(_env("tab open right --who tester --for test", caller="right-agent"))[0] is True
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)

    replies = []

    def drive(tab):
        replies.append(c._request("slow 0.2", headless=True, tab=tab))

    workers = [
        threading.Thread(target=drive, name="left-agent", args=("left",)),
        threading.Thread(target=drive, name="right-agent", args=("right",)),
    ]
    started = time.monotonic()
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=3)
    elapsed = time.monotonic() - started

    assert sorted(code for code, _ in replies) == [0, 0]
    assert elapsed < 1.5, "parallel clients did not finish promptly"
    left, right = daemon.browser.intervals
    assert min(left[2], right[2]) > max(left[1], right[1])
    daemon._cleanup()
    server.join(timeout=2)


def test_same_tab_stays_ordered_through_the_native_transport(short_sock, monkeypatch):
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    monkeypatch.setattr(c, "_caller", lambda: "owner")
    daemon = make_daemon(short_sock, stub=AsyncSocketBrowser())
    assert daemon.dispatch(_env("tab open work --who tester --for test", caller="owner"))[0] is True
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)

    replies = []
    workers = [
        threading.Thread(
            target=lambda: replies.append(
                c._request("slow 0.08", headless=True, tab="work")
            )
        )
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=2)

    assert sorted(code for code, _ in replies) == [0, 0]
    first, second = daemon.browser.intervals
    assert first[2] <= second[1]
    daemon._cleanup()
    server.join(timeout=2)


def test_claim_race_through_native_transport_has_one_winner(short_sock, monkeypatch):
    """Two named agents race for a tab whose claim has lapsed: exactly one wins."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    monkeypatch.setattr(c, "_caller", lambda: threading.current_thread().name)
    daemon = make_daemon(short_sock, stub=AsyncSocketBrowser())
    _open_tab(daemon, name="work", who="gone", caller="gone")
    daemon.browser._tab_meta["work"]["claim_at"] = time.time() - d.GUARD_WINDOW - 1
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)
    gate = threading.Barrier(3)
    replies = []

    def contend():
        gate.wait(timeout=2)
        replies.append(c._request("slow 0.05", headless=True, tab="work"))

    workers = [
        threading.Thread(target=contend, name="agent-a"),
        threading.Thread(target=contend, name="agent-b"),
    ]
    for worker in workers:
        worker.start()
    gate.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=2)

    assert sorted(code for code, _ in replies) == [0, 4]
    assert len(daemon.browser.intervals) == 1
    assert daemon.browser._tab_meta["work"]["caller"] in {"agent-a", "agent-b"}
    assert "active_requests" not in daemon.browser._tab_meta["work"]
    daemon._cleanup()
    server.join(timeout=2)


def test_disconnect_does_not_orphan_the_active_request_lease(short_sock, monkeypatch):
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    browser = AsyncSocketBrowser()
    daemon = make_daemon(short_sock, stub=browser)
    assert daemon.dispatch(_env("tab open work --who tester --for test", caller="owner"))[0] is True
    server = threading.Thread(target=daemon.serve, daemon=True)
    server.start()
    _wait_until_listening(short_sock)

    conn = c._connect(short_sock)
    request = _env("slow 0.05", caller="owner", tab="work").encode()
    if IS_WINDOWS:
        conn.send_bytes(request)
    else:
        conn.sendall(request)
        conn.shutdown(socket.SHUT_WR)
    conn.close()  # disappear before the reply

    assert browser.started.wait(timeout=1)
    deadline = time.time() + 2
    while time.time() < deadline and "active_requests" in browser._tab_meta["work"]:
        time.sleep(0.01)
    meta = browser._tab_meta["work"]
    assert "active_requests" not in meta
    assert meta["caller"] == "owner"
    assert browser._active_operations == 0
    daemon._cleanup()
    server.join(timeout=2)


def test_second_daemon_yields_at_the_singleton_lock(short_sock, monkeypatch):
    """Two daemons cold-starting on the same endpoint: the loser must exit at the
    lifetime singleton lock (fcntl.flock on POSIX, msvcrt.locking on Windows) —
    never double-bind, never disturb the winner. Cross-platform: this is the
    Windows counterpart of the POSIX-only flock tests above."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    winner = make_daemon(short_sock)
    _open_tab(winner)
    winner_thread = threading.Thread(target=winner.serve, daemon=True)
    winner_thread.start()
    _wait_until_listening(short_sock)

    rival = make_daemon(short_sock)
    with pytest.raises(SystemExit):
        rival._bind()  # loses the lifetime lock and yields

    # The winner is unharmed: a client round-trip still works.
    code = c.send("go_to survivor.com", headless=True, tab="t")
    assert code == 0
    assert ("go_to", "survivor.com") in winner.browser.calls


@pytest.mark.skipif(os.name == "nt", reason="POSIX socket path")
def test_permission_error_never_unlinks_a_live_socket(short_sock, monkeypatch):
    """A sandbox that denies connect() must not take a healthy daemon offline.

    _connect_posix used to treat every non-ConnectionRefused OSError as proof of
    a stale socket. An EACCES from a restricted process therefore unlinked the
    socket of a live, idle daemon, which kept accept()ing on the now-unlinked
    inode while every later client reported "daemon is busy".
    """
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    daemon = make_daemon(short_sock)
    _open_tab(daemon)
    thread = threading.Thread(target=daemon.serve, daemon=True)
    thread.start()
    _wait_until_listening(short_sock)

    real_connect = socket.socket.connect

    def denied(self, addr):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(socket.socket, "connect", denied)
    # A live owner plus EACCES means a sandbox, not a dead daemon: say so
    # instead of returning None, which would start a second daemon (#3790).
    with pytest.raises(RuntimeError, match="may not connect to its socket"):
        c._connect_posix(short_sock)
    monkeypatch.setattr(socket.socket, "connect", real_connect)

    # The live daemon keeps its socket, and a normal client still reaches it.
    assert os.path.exists(short_sock), "live daemon's socket was unlinked"
    assert c.send("go_to survivor.com", headless=True, tab="t") == 0
    assert ("go_to", "survivor.com") in daemon.browser.calls


@pytest.mark.skipif(os.name == "nt", reason="POSIX socket path")
def test_a_client_never_reads_a_half_written_pid_file(short_sock):
    """The pid file is absent or whole, never empty, while a daemon binds.

    A client that read it empty took the live daemon for a dead one and unlinked
    its socket (the test above failed main that way, run 43215710328). Two
    hundred binds against a reader that never stops looking: before the pid was
    published by rename, a few of them were caught empty on every run.
    """
    pid_file = tp.pid_path(short_sock)
    seen, binding = set(), threading.Event()
    binding.set()

    def read_while_binding():
        while binding.is_set():
            with contextlib.suppress(FileNotFoundError):
                seen.add(Path(pid_file).read_text(encoding="utf-8"))

    reader = threading.Thread(target=read_while_binding, daemon=True)
    reader.start()
    try:
        for _ in range(200):
            daemon = d.BrowserDaemon(short_sock, headless=True)
            daemon._bind_posix()
            daemon._srv.close()
            os.unlink(short_sock)
            os.unlink(pid_file)
    finally:
        binding.clear()
        reader.join(timeout=5)
    assert seen <= {str(os.getpid())}, f"a client read the pid file as {sorted(seen - {str(os.getpid())})!r}"


@pytest.mark.skipif(os.name == "nt", reason="POSIX socket path")
def test_permission_error_still_clears_a_dead_owners_socket(short_sock, monkeypatch):
    """The cleanup this guard replaced must still happen when nobody is home."""
    monkeypatch.setenv("CO_BROWSER_SOCK", short_sock)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(short_sock)  # a socket file with no live owner recorded
    sock.close()

    def denied(self, addr):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(socket.socket, "connect", denied)
    assert c._connect_posix(short_sock) is None
    assert not os.path.exists(short_sock), "stale socket should have been removed"


GUARD = d.GUARD_WINDOW


class TestDeclaredOccupancy:
    """Many agents, one machine, one browser, all cooperative.

    An agent says at `tab open` how long it needs the tab — something the
    framework cannot infer, since a login handoff needs minutes and a scrape
    needs an hour. Others leave it alone until then. Afterwards they may clean
    up: a declaration that elapsed with the tab still open means the owner is
    gone, not that it is still working.
    """

    def test_declared_window_protects_the_tab_from_others(self, short_sock):
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open research --who scraper --needs 10m --for test", caller="scraper"))

        code, msg = daemon.dispatch(_env("tab close research", caller="other-agent"))

        assert code == 4
        assert "in use by scraper" in msg
        assert "declared for" in msg

    def test_others_may_clean_up_once_the_declaration_elapses(self, short_sock):
        """The cooperative part: an elapsed declaration means the owner is gone."""
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open research --who scraper --needs 30s --for test", caller="scraper"))
        meta = daemon.browser._tab_meta["research"]
        meta["needs_until"] = time.time() - 1      # declaration has passed
        meta["claim_at"] = time.time() - GUARD - 1  # and no fresh activity

        ok, msg = daemon.dispatch(_env("tab close research", caller="other-agent"))

        assert ok is True
        assert "Closed tab research" in msg

    def test_the_owner_can_always_close_its_own_tab(self, short_sock):
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open research --who scraper --needs 10m --for test", caller="scraper"))

        ok, _ = daemon.dispatch(_env("tab close research", caller="scraper"))

        assert ok is True

    def test_a_long_declaration_outlives_the_claim_window(self, short_sock):
        """The point of declaring: 120s of silence is not evidence a task ended.

        Without a declaration the tab would be free to take after GUARD_WINDOW.
        """
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open slow --who scraper --needs 2h --for test", caller="scraper"))
        daemon.browser._tab_meta["slow"]["claim_at"] = time.time() - GUARD - 1

        code, msg = daemon.dispatch(_env("tab close slow", caller="other-agent"))

        assert code == 4, "an idle-but-declared tab must not be closable by others"
        assert "declared for" in msg

    def test_undeclared_tabs_keep_the_old_claim_behaviour(self, short_sock):
        """No declaration -> the existing 120s claim window still governs."""
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open quick --who scraper --for test", caller="scraper"))
        daemon.browser._tab_meta["quick"]["claim_at"] = time.time() - GUARD - 1

        ok, _ = daemon.dispatch(_env("tab close quick", caller="other-agent"))

        assert ok is True

    def test_ls_shows_what_was_declared(self, short_sock):
        daemon = make_daemon(short_sock)
        daemon.dispatch(_env("tab open research --who scraper --needs 10m --for test", caller="scraper"))

        meta = daemon.browser._tab_meta["research"]
        assert meta["needs_until"] > time.time()
        assert meta["opened_by"] == "scraper"


def test_duration_parsing():
    assert d._parse_duration("30s") == 30
    assert d._parse_duration("10m") == 600
    assert d._parse_duration("2h") == 7200
    assert d._parse_duration("90") == 90
    assert d._parse_duration("") == 0
    assert d._parse_duration("garbage") == 0
