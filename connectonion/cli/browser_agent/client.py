"""
Purpose: Browser daemon client — sends short browser commands over the platform transport and runs the natural-language browser agent locally so model waits never occupy the daemon.
LLM-Note:
  Dependencies: imports from [socket, os, sys, time, shlex, inspect, functools, pathlib, OIP framing, browser_agent.artifacts, browser_agent.transport | lazy: BrowserAutomation and browser_agent.agent for a quoted browser task] | imported by [cli/commands/browser_commands.py] | tested by [tests/e2e/cli/test_browser_daemon.py]
  Data flow: direct verb → typed OIP 0.2 BrowserCommand argv → BrowserResult and optional Artifact Stream → verified caller-owned file; Host request_target_as() selects an explicit private endpoint/profile/authkey/log and forces engine=onion; an explicit Onion request probes the warm daemon before any page action; a quoted task keeps model calls local and sends only short tool requests
  State/Effects: may spawn the daemon via `python -m connectonion.cli.browser_agent.daemon <sock> [--headless] [--engine=MODE]` detached, logging to ~/.co/browser.log or the explicit private target log | private proxy credentials never enter daemon argv | writes to stdout/stderr
  Integration: exposes _caller() -> str, send(line, headless=False, tab=None, engine_mode="auto") -> int and Host-only request_target_as(); system/auto may provision per-user Chromium, while explicit Onion/private-target requests never install or fall back to a system browser; PAGELESS_VERBS never provision
  Performance: direct verbs import only the lightweight transport client, then make one connect + request/response; Agent/Playwright and browser tool schemas load only for a quoted browser task or inside the daemon | daemon spawn adds browser launch latency on first call | model thinking happens in the caller process and holds no daemon lane
  Errors: _connect() retries transient refusal/backpressure and never unlinks an endpoint whose recorded owner is alive; only a truly stale POSIX socket is removed | missing endpoint → spawn daemon and wait until ready or timeout | setup RuntimeErrors become one clean stderr line, never a traceback containing HMAC-path locals | daemon death, overload shedding, or disconnect mid-request becomes a clean exit 1
"""

import ast
import contextlib
import errno
import functools
import inspect
import os
import shlex
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from connectonion.network.oip import browser_daemon_pb2 as oip_wire
from connectonion.network.oip.framing import (
    PROTOCOL_VERSION as OIP_VERSION,
    ProtocolError,
    decode_frame,
    encode_frame,
    recv_socket_frame,
)

from connectonion import _browser_preparation as preparation
from . import transport
from .artifacts import ArtifactReceiver, ArtifactTransferError


def default_sock_path() -> str:
    """The endpoint of the running daemon, or where a new one will listen.

    Resolved without importing the browser-owning daemon module. It may be an
    address an older client used, so an upgraded client still reaches — and can
    close — the daemon it did not start (see transport.running_address).
    """
    return transport.running_address()


def _owner_pid(sock_path: str) -> int | None:
    """Return the live daemon pid recorded beside the endpoint, if there is one."""
    pid_file = Path(transport.pid_path(sock_path))
    if not pid_file.exists():
        return None
    raw = pid_file.read_text(encoding="utf-8").strip()
    if not raw.isdigit():
        return None
    pid = int(raw)
    return pid if transport.pid_alive(pid) else None


def _owner_alive(sock_path: str) -> bool:
    """Read the daemon pid sidecar without importing Playwright or browser tools."""
    return _owner_pid(sock_path) is not None


def _check_managed_daemon(sock_path, pinned_pid, connection=None):
    """A supervised client never follows a missing or replaced local owner."""
    if pinned_pid is not None and _owner_pid(sock_path) != pinned_pid:
        if connection is not None:
            connection.close()
        raise RuntimeError("managed browser daemon is gone or changed; inspect its supervisor before continuing")


def _not_answering(sock_path: str, what: str) -> str:
    """Say the daemon is stuck, and the one command that ends it."""
    pid = _owner_pid(sock_path)
    who = f"the browser daemon (pid {pid})" if pid else "the browser daemon"
    return (
        f"{who} is running but did not {what} — it is stopped or stuck.\n"
        "Next: co browser close   (it stops a daemon that does not answer by force; "
        "logins are kept in the profile)"
    )


_mode_warned = False


def _daemon_headless(pid) -> bool | None:
    """Whether the daemon `pid` was started --headless, from its command line.

    None when that cannot be read. The pid file holds only a pid (older
    clients read anything else as a dead daemon), so the command line is the
    one place the mode is recorded without changing a file they share.
    """
    if pid is None:
        return None
    if transport.IS_WINDOWS:
        try:
            import psutil

            args = psutil.Process(pid).cmdline()
        except Exception:
            return None  # psutil is optional; without it there is no warning
    else:
        try:
            args = subprocess.run(["ps", "-o", "args=", "-p", str(pid)],
                                  capture_output=True, text=True, timeout=5).stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            return None
    if not any("browser_agent" in arg for arg in args):
        return None  # not our daemon (a recycled pid): say nothing rather than guess
    return "--headless" in args


def _warn_if_headed(sock_path: str) -> None:
    """Say so when --headless reaches a daemon that already runs with a window.

    The window mode is fixed when the daemon starts. `--headless` on a later
    command was ignored without a word, and a window opened on a machine
    whose user had asked for none.
    """
    global _mode_warned
    if _mode_warned:
        return
    from ...useful_tools.browser_tools.chrome_finder import has_a_display
    if not has_a_display():
        return  # with no display the daemon is headless whatever it was told
    pid = _owner_pid(sock_path)
    if pid is None or pid == os.getpid() or _daemon_headless(pid) is not False:
        return
    _mode_warned = True
    print(
        "note: --headless has no effect here — the browser daemon already running "
        "was started with a visible window, and the first command decides.\n"
        "      To switch: co browser close, then run this again with --headless.",
        file=sys.stderr,
    )


def _reply_deadline(argv: list, *, engine="system") -> float:
    """How long to wait for this command's answer before calling the daemon stuck."""
    if argv[:1] == ["status"] or argv[:2] in (["tab", "ls"], ["tab", "list"]):
        return QUICK_REPLY_DEADLINE
    asked = 0.0
    for index, token in enumerate(argv):
        name, eq, value = token.partition("=")
        if name not in ("--timeout", "--timeout-ms", "--timeout_ms"):
            continue
        if not eq and index + 1 < len(argv):
            value = argv[index + 1]
        try:
            seconds = float(value)
        except ValueError:
            continue  # the daemon answers a bad value with a usage error
        asked = max(asked, seconds / 1000 if name != "--timeout" else seconds)
    budget = max(OPERATION_TIMEOUT, asked + OPERATION_MARGIN) + ANSWER_SLACK
    if engine != "system" and argv and argv[0] in preparation.LAUNCH_VERBS:
        budget += preparation.ALLOWANCE
    return budget


# How long `co browser close` waits for the daemon to answer before it stops
# the daemon's processes itself. Closing a paid browser is a clock that keeps
# running: a close that hung for 3h 12m billed the whole time (#1496).
CLOSE_DEADLINE = 60
CLOSE_GRACE = 10  # seconds the tree gets to exit on its own after the daemon
# How long a client waits for any other answer: the daemon's own deadline for
# the command — 120 s, or its --timeout plus 15 (daemon.OPERATION_TIMEOUT and
# OPERATION_MARGIN, not imported: direct verbs must not load the
# browser-owning module) — plus ANSWER_SLACK for the daemon's 5 s cancel grace
# and the reply's trip. Silence past that means the daemon itself is stopped or
# stuck: `kill -STOP` made `status` wait more than five minutes. 1.8.8b11 waited
# 150 s plus any --timeout, and a frozen daemon held get_current_url for 151 s
# while the notes promised 120.
OPERATION_TIMEOUT = 120.0
OPERATION_MARGIN = 15.0
ANSWER_SLACK = 10.0
# A read verb (get_current_url, list_pages, cookies...) may queue behind a slow
# command on its tab, so it cannot be given status's 30 s outright. Instead,
# every LIVENESS_WINDOW without an answer the client asks `status` on a second
# connection: a daemon that answers that is busy and is waited on, one that
# does not is frozen, and the read gives up as soon as status would.
LIVENESS_WINDOW = 10.0
# `status` and `tab ls` answer from the daemon's own bookkeeping with deadlines
# of their own (about 20 s at worst), so they need not wait as long.
QUICK_REPLY_DEADLINE = 30
CONNECT_DEADLINE = 10


class _DaemonNotAnswering(RuntimeError):
    """The daemon's process is alive but it does not accept or answer."""


def _connect_denied(sock_path: str, exc: OSError) -> str:
    """Say that this process may not open the daemon's socket, and why that is not "busy".

    A process sandbox (Codex's workspace-write, macOS seatbelt) refuses the
    connect with EPERM/EACCES. That was reported as "connection capacity" after
    a 15 s spawn wait, so agents asked someone to free a browser nobody was
    using (#3790).
    """
    pid = _owner_pid(sock_path)
    who = f"The browser daemon (pid {pid})" if pid else "The browser daemon"
    return (
        f"{who} is running, but this process may not connect to its socket "
        f"({sock_path}): {exc.strerror or exc}.\n"
        "This is usually a sandbox around the calling program (for example Codex's "
        "workspace-write sandbox), not a busy browser.\n"
        "Next: allow this command to reach that socket (run it outside the sandbox, "
        "or allow local socket access in the sandbox settings), then run it again"
    )


class _Proc:
    """One process, known by pid *and* start time, so a recycled pid never matches."""

    def __init__(self, pid: int, started: str, name: str, handle=None):
        self.pid, self.started, self.name, self.handle = pid, started, name, handle

    def __str__(self):
        return f"{self.name}[{self.pid}]"


def _ps_table() -> dict:
    """{pid: (ppid, start time, command)} from one `ps`; {} if there is no ps.

    Standard library only: psutil is a dev extra, and a check that needs it
    would crash `close` on every ordinary install.
    """
    try:
        # lstart is localized: under ko_KR or ja_JP it is not five English
        # words, the split below misreads every row, and close would find none
        # of the browser's processes. The C locale pins the format.
        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,lstart=,comm="],
                             capture_output=True, text=True, timeout=10, env=env).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}  # a slim container with no procps: the check is skipped, not a crash
    table = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 8 and parts[0].isdigit() and parts[1].isdigit():
            # lstart is always five words: "Thu Sep 24 19:30:00 2026"
            table[int(parts[0])] = (int(parts[1]), " ".join(parts[2:7]), " ".join(parts[7:]))
    return table


def _process_tree(pid):
    """The daemon and everything under it, captured while the tree is intact.

    Playwright starts Chrome in its own process group, so killing the daemon's
    group — or the daemon — leaves the browser running, orphaned, still billed.
    Walking the tree before the close is the only moment the parent links still
    say which Chrome is ours.
    """
    if pid is None:
        return []
    if transport.IS_WINDOWS:
        return _windows_tree(pid)
    table = _ps_table()
    if pid not in table:
        return []
    tree, frontier = [pid], [pid]
    while frontier:
        parent = frontier.pop()
        children = [child for child, (ppid, _, _) in table.items() if ppid == parent]
        tree += children
        frontier += children
    return [_Proc(p, table[p][1], os.path.basename(table[p][2])) for p in tree]


def _windows_tree(pid):
    # No ps on Windows. psutil when it happens to be installed; otherwise the
    # close keeps its old barrier (wait for the daemon's pid) and nothing more.
    try:
        import psutil
    except ImportError:
        return []
    try:
        root = psutil.Process(pid)
        return [_Proc(p.pid, str(p.create_time()), p.name(), p)
                for p in (root, *root.children(recursive=True))]
    except psutil.Error:
        return []


def _still_running(processes):
    if not processes:
        return []
    if transport.IS_WINDOWS:
        return [p for p in processes if p.handle.is_running()]
    table = _ps_table()
    return [p for p in processes if p.pid in table and table[p.pid][1] == p.started]


def _wait_gone(processes, timeout: float):
    """The ones still running after up to `timeout` seconds."""
    deadline = time.monotonic() + timeout
    left = _still_running(processes)
    while left and time.monotonic() < deadline:
        time.sleep(0.2)
        left = _still_running(left)
    return left


def _stop(process, hard: bool) -> None:
    if process.handle is not None:
        (process.handle.kill if hard else process.handle.terminate)()
        return
    import signal

    try:
        os.kill(process.pid, signal.SIGKILL if hard else signal.SIGTERM)
    except ProcessLookupError:
        pass  # it exited between the check and the signal, which is what we wanted


def _remove_leftovers(sock_path, owner_pid) -> None:
    """After a forced close, the socket, pidfile and lock the stopped daemon
    would have removed on a clean exit. 1.8.8b11 left all three, the pidfile
    naming a dead pid. Only when the pidfile still names the daemon that was
    stopped: a replacement started meanwhile owns its own files."""
    if sock_path is None or owner_pid is None:
        return
    try:
        recorded = Path(transport.pid_path(sock_path)).read_text(encoding="utf-8").strip()
    except OSError:
        recorded = ""
    if recorded != str(owner_pid):  # read as written: the pid is dead now, so _owner_pid says None
        return
    leftovers = [transport.pid_path(sock_path), transport.lock_path(sock_path)]
    if not transport.IS_WINDOWS:
        leftovers.insert(0, sock_path)  # a named pipe goes with its process
    for path in leftovers:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass  # already gone is the state we want


def _finish_close(owner_pid, watched, *, answered: bool, reason: str, payload: str = "",
                  sock_path=None):
    """Verify a whole-browser close actually ended every process it owned.

    A process still running after the daemon should have gone is stopped here,
    and the close exits 1 naming it: exiting 0 over a live paid runtime is what
    made the waste invisible to every scheduler checking the exit code.
    """
    if answered:
        # Chrome's helpers finish a moment after the daemon; a clean close must
        # not be reported as forced because they were still on their way out.
        # A daemon that never answered is not shutting anything down: no wait.
        if owner_pid is not None:
            _wait_for_pid_exit(owner_pid)
        left = _wait_gone(watched, CLOSE_GRACE)
    else:
        left = _still_running(watched)
    if not left and answered:
        return 0, payload
    if not left:
        _remove_leftovers(sock_path, owner_pid)
        return 1, f"Browser close failed: {reason}"
    names = ", ".join(sorted({str(p) for p in left}))
    for process in left:
        _stop(process, hard=False)
    alive = _wait_gone(left, 5)
    for process in alive:
        _stop(process, hard=True)
    alive = _wait_gone(alive, 5)
    what = "did not answer" if not answered else "answered but left processes running"
    if not alive:
        _remove_leftovers(sock_path, owner_pid)
    if alive:
        return 1, (f"Browser close {what}; {len(alive)} process(es) survived SIGKILL: "
                   f"{', '.join(sorted({str(p) for p in alive}))}")
    return 1, (f"Browser close {what}, so it was finished by force: stopped "
               f"{len(left)} process(es) ({names}). Nothing from that browser is "
               "running now; the exit code is 1 so a script notices it was not clean.")


def _wait_for_pid_exit(pid: int, timeout: float = 15.0) -> bool:
    """Wait for one exact daemon process, never a replacement using its endpoint."""
    deadline = time.monotonic() + timeout
    while transport.pid_alive(pid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _connect(sock_path: str, authkey_path: str | Path | None = None):
    """Connect to the daemon. Returns a live connection, or None if the daemon is
    genuinely gone. A daemon at its bounded connection cap can momentarily refuse —
    that is NOT a dead daemon, so retry
    while its recorded owner is alive; a dead owner fails fast (the spawned daemon
    replaces it). POSIX uses a raw AF_UNIX socket (unchanged); Windows uses the
    authenticated named-pipe client from `transport`. Raises RuntimeError only for
    an authkey mismatch against a live daemon (send() turns it into a clean line)."""
    if transport.IS_WINDOWS:
        return _connect_windows(sock_path, authkey_path=authkey_path)
    return _connect_posix(sock_path)


def _connect_posix(sock_path: str):
    if not os.path.exists(sock_path):
        return None
    for attempt in range(20):  # ~2s of ECONNREFUSED tolerance for a busy daemon
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        # A connect to a live socket whose backlog is full blocks on Linux for
        # as long as the daemon does not accept — forever, if it is stopped.
        conn.settimeout(CONNECT_DEADLINE)
        try:
            conn.connect(sock_path)
            conn.settimeout(None)
            return conn
        except socket.timeout:
            conn.close()
            if not _owner_alive(sock_path):
                return None
            raise _DaemonNotAnswering(_not_answering(sock_path, f"accept a connection within {CONNECT_DEADLINE}s"))
        except ConnectionRefusedError:
            conn.close()
            if not _owner_alive(sock_path):
                return None  # stale socket, nobody home — don't burn the retry window
            time.sleep(0.1)
        except OSError as exc:
            conn.close()
            if exc.errno in (errno.EACCES, errno.EPERM) and _owner_alive(sock_path):
                # Not "nobody home" and not "busy": this process is not allowed
                # to connect. Spawning another daemon cannot change that.
                raise RuntimeError(_connect_denied(sock_path, exc)) from None
            # ConnectionRefused (handled above) is the only error that means
            # "nobody is listening". Any other OSError — EACCES from a process
            # sandbox, EMFILE, ENOBUFS — says nothing about whether the daemon
            # is alive, and unlinking on those took a live, idle daemon
            # permanently offline: it kept accept()ing on an unlinked inode
            # while every later client reported "daemon is busy".
            if not _owner_alive(sock_path) and os.path.exists(sock_path):
                os.unlink(sock_path)
            return None
    return None  # still refusing after the window — let the caller spawn a fresh daemon


def _connect_windows(sock_path: str, authkey_path: str | Path | None = None):
    authkey = transport.load_or_create_authkey(authkey_path)  # one 64-byte read, hoisted off the loop
    # Retry window for a briefly-unavailable pipe. (mpc's Client additionally waits out
    # PIPE_BUSY internally, so a genuinely busy daemon behaves like the POSIX backlog:
    # the client waits rather than erroring.)
    for attempt in range(20):
        try:
            return transport.win_connect(sock_path, authkey)
        except transport.AuthenticationError:
            # A daemon is listening but rejects our key (the authkey file was recreated
            # under a live daemon). Spawning another daemon can't help — it would yield
            # to the live one — so fail fast with the actual fix.
            raise RuntimeError(
                "browser daemon rejected this client's auth key — stop the old daemon "
                "and retry (it will restart with the current key)"
            )
        except FileNotFoundError:
            return None  # no pipe = no daemon (pipes die with their process) — spawn one
        except EOFError:
            return None  # daemon died mid-handshake — treat as gone; caller respawns
        except (ConnectionError, OSError):
            if not _owner_alive(sock_path):
                return None  # nobody home — don't burn the retry window
            time.sleep(0.1)
    return None  # still unavailable after the window — let the caller spawn a fresh daemon


def _spawn_daemon(
    sock_path: str,
    headless: bool,
    engine_mode: str = "auto",
    target=None,
):
    """Launch the daemon detached and wait until its socket accepts connections."""
    log_path = Path(target.log_path) if target is not None else Path.home() / ".co" / "browser.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "connectonion.cli.browser_agent.daemon", sock_path]
    if headless:
        cmd.append("--headless")
    if target is not None:
        cmd.extend(["--profile-dir", str(target.profile_dir)])
        cmd.extend(["--authkey-file", str(target.authkey_path)])
        if target.remote_egress:
            cmd.append("--remote-egress")
        if (
            target.shared_proxy_path is not None
            and Path(target.shared_proxy_path).is_file()
        ):
            cmd.extend(["--shared-proxy-file", str(target.shared_proxy_path)])
    cmd.append(f"--engine={engine_mode}")
    with open(log_path, "a", encoding="utf-8") as log:  # the child dups the handle; ours closes right away
        transport.spawn_detached(cmd, log)  # POSIX: new session · Windows: DETACHED_PROCESS

    # Wall-clock deadline, not an attempt count: against a busy daemon each _connect
    # can itself take ~2s of refused-retries, so counting attempts multiplies silently.
    deadline = time.time() + 15
    while time.time() < deadline:
        conn = (
            _connect(sock_path, authkey_path=target.authkey_path)
            if target is not None
            else _connect(sock_path)
        )
        if conn:
            return conn
        time.sleep(0.1)
    if _owner_alive(sock_path):
        # A daemon IS running — it just can't take our connection right now (its
        # bounded client capacity is full). "Did not start" would lie.
        raise RuntimeError("browser daemon is at connection capacity — try again")
    raise RuntimeError(f"browser daemon did not start (see {log_path})")


def _caller() -> str:
    """Stable-per-agent identity so the daemon can say WHO occupies a tab.

    CO_WHO when set; otherwise none. Each agent names itself when it opens its
    tab (`tab open NAME --who W --for P`), and every command after that names
    the tab, so the tab name is enough (#2297). No session id stands in for a
    name: an agent that never opened a tab has none.
    """
    who = os.environ.get("CO_WHO") or ""
    # Only trim surrounding whitespace — the JSON envelope carries any inner character
    # safely, so distinct names like "agent 1"/"agent-1" must stay distinct.
    return who.strip()


def _caller_account() -> str:
    """Public address of the account this invocation expects a browser task to bill."""
    from connectonion import address

    try:
        data = address.load(Path.cwd() / ".co") or address.load(Path.home() / ".co")
    except Exception:
        # Page-only commands and `status` must remain usable while diagnosing a
        # broken local identity. An empty account keeps compatibility; the
        # Page-only commands remain usable; the browser task refuses before starting its model.
        return ""
    return str((data or {}).get("address") or "")


# What `co vault fill` sends (vault_fill.VERB; spelled out here so a direct verb
# never imports the daemon's side of it).
VAULT_VERB = "vault-fill"
# Verbs that never launch Chrome: no point provisioning a browser for them.
PAGELESS_VERBS = {
    "status", "engine_status", "tab", "help", "use", "switch", "close", "closetab",
}
# Verbs that read or act on a page that is already open and never open one
# (only go_to, newtab and open_browser do). With no daemon running, each can
# only answer "the browser is not open", so none of them starts a daemon.
READ_VERBS = {
    "get_current_url", "get_text", "list_pages", "switch_page", "save_state",
    "cookies", "take_screenshot", "save_page_context", "get_focused_element",
    "extract_items_by_selector", "extract_data", "get_links_from_page",
    "count_elements_by_selector", "get_element_text_by_selector",
    "run_page_script", "run_frame_script", VAULT_VERB,
}

# The Host adapters still return OIP 0.1 text to their remote caller. Returning
# a Host-local filename would recreate the bug Artifact Stream removes, so file
# verbs fail closed until the secure remote stream carrier is connected.
_REMOTE_ARTIFACT_VERBS = {"take_screenshot", "save_state", "save_page_context"}
# Words a boolean flag accepts as its value (the daemon's BOOL_WORDS, kept here
# so a direct verb never imports the browser-owning daemon module).
_BOOL_WORDS = ("1", "true", "yes", "on", "0", "false", "no", "off")


def _remote_artifact_unavailable(line: str) -> tuple | None:
    try:
        verb = shlex.split(line)[:1]
    except ValueError:
        return None
    if verb and verb[0] == VAULT_VERB:
        return 7, "co vault fill works for the owner's own agents on this computer only."
    if verb and verb[0] in _REMOTE_ARTIFACT_VERBS:
        return 7, (
            "REMOTE_BROWSER_ARTIFACT_STREAM_UNAVAILABLE: this Host will not return "
            "base64 or a server-local path; enable the reviewed secure OIP artifact "
            "carrier first"
        )
    return None


def _oip_command(line: str, *, caller: str, account: str, tab, engine: str):
    """Build typed argv and keep a screenshot destination local to this caller."""
    argv = shlex.split(line)
    destination = None
    if argv[:1] == ["take_screenshot"]:
        daemon_argv = [argv[0]]
        index = 1
        while index < len(argv):
            token = argv[index]
            if token in {"--out", "--path"}:
                if index + 1 >= len(argv):
                    raise ValueError(f"{token} requires a local path")
                destination = argv[index + 1]
                index += 2
                continue
            if (
                token.startswith("--")
                and "=" not in token
                and index + 1 < len(argv)
                and argv[index + 1].lower() in _BOOL_WORDS
            ):
                # `--full-page true` is `--full-page=true`. Read as two tokens,
                # the bare word below became the destination: a PNG named `true`.
                daemon_argv.append(f"{token}={argv[index + 1]}")
                index += 2
                continue
            if token.startswith("--out=") or token.startswith("--path="):
                destination = token.split("=", 1)[1]
            elif not token.startswith("-") and destination is None:
                destination = token
            else:
                daemon_argv.append(token)
            index += 1
        argv = daemon_argv
    request_id = uuid.uuid4().hex
    return (
        oip_wire.Envelope(
            protocol_version=OIP_VERSION,
            request_id=request_id,
            sequence=0,
            command=oip_wire.BrowserCommand(
                caller=caller,
                account=account,
                tab=tab or "",
                has_tab=tab is not None,
                argv=argv,
                engine=engine,
            ),
        ),
        destination,
    )


def _says_no_browser(payload: str) -> bool:
    """Whether a warm daemon's answer means no browser is on disk.

    A launch failure reaches the client in two shapes: the launcher's own
    advice ("No browser is installed for this user") and, when the launch
    happens inside a tab that `tab open` already made, the page error
    ("go_to failed in the page: Executable doesn't exist at ...").
    Since every page command now needs `tab open` first, the first page
    command on a fresh machine meets a warm daemon, so both have to count.
    """
    return ("No browser is installed for this user" in payload
            or "xecutable doesn't exist" in payload)


def _ensure_browser_ready(line: str) -> bool:
    """First-run auto-install: if this command will drive a page and no browser
    exists, install one NOW — the user just runs `co browser ...` and it works.
    Nobody should have to learn about patchright or doctor commands first.

    Returns whether an install was attempted, so a caller that is retrying can
    tell "provisioned, worth another go" from "nothing to provision".

    Called on the cold-start path (no daemon yet), and again if a warm daemon
    answers that no browser is installed — a daemon that outlived the missing
    browser would otherwise never reach this and fail identically forever.
    `patchright install chrome` is idempotent — a re-run when the browser is
    already downloaded returns in about a second without downloading.
    """
    verb = line.split()[0] if line.strip() else ""
    if verb in PAGELESS_VERBS:
        return False
    from connectonion.useful_tools.browser_tools.chrome_finder import find_system_chrome
    if find_system_chrome():
        return False  # a real desktop Chrome is installed — nothing to provision
    import subprocess
    print("First run: setting up a browser for co browser (one-time download)...",
          file=sys.stderr)
    # chromium, NOT the branded chrome channel: `install chrome` runs a system-wide
    # installer on Windows (admin rights — corporate machines fail), while chromium
    # lands in the per-user browsers dir and works for everyone, headless shell included.
    result = subprocess.run([sys.executable, "-m", "patchright", "install", "chromium"])
    if result.returncode != 0:
        # Don't block the command: Chrome may live at a nonstandard path, and the
        # daemon's launch error is actionable if it truly can't start.
        print("Browser setup did not complete — trying to run anyway "
              "(if launch fails: python -m patchright install chromium)", file=sys.stderr)
    return True


def _request_with_identity(
    line: str,
    *,
    caller: str,
    account: str,
    headless: bool = False,
    tab: str = None,
    raw_result: bool = False,
    _provisioned: bool = False,
    target=None,
    engine_mode: str = "auto",
    _protocol_checked: bool = False,
    _connection=None,
) -> tuple:
    """Send one OIP command and materialize any artifacts for this caller."""
    effective_engine = (
        "onion" if target is not None and target.remote_egress else engine_mode
    )
    try:
        request_frame, artifact_destination = _oip_command(
            line,
            caller=caller,
            account=account,
            tab=tab,
            engine=effective_engine,
        )
        request = encode_frame(request_frame)
    except (ValueError, ProtocolError) as exc:
        return 2, f"unparseable request: {exc}"
    sock_path = target.address if target is not None else default_sock_path()
    authkey_path = target.authkey_path if target is not None else None
    pin = os.environ.get("CO_BROWSER_DAEMON_PID") if target is None else None
    if pin is not None and (not pin.isascii() or not pin.isdecimal() or int(pin) <= 0):
        if _connection is not None:
            _connection.close()
        return 2, "CO_BROWSER_DAEMON_PID must be a positive integer"
    pinned_pid = int(pin) if pin is not None else None
    owner_pid = None
    closing = tab is None and line.split() == ["close"]
    if closing:
        # A close ends every tab, including any a daemon whose browser died
        # kept for the next one (#2884): the next daemon starts with none.
        with contextlib.suppress(OSError):
            os.unlink(transport.tabs_path(sock_path))
    watched = []
    spawned = False
    reply_deadline = _reply_deadline(list(request_frame.command.argv), engine=effective_engine)
    try:
        conn = _connection
        _check_managed_daemon(sock_path, pinned_pid, conn)
        if conn is None:
            conn = (
                _connect(sock_path, authkey_path=authkey_path)
                if authkey_path is not None
                else _connect(sock_path)
            )
        _check_managed_daemon(sock_path, pinned_pid, conn)
        if pinned_pid is not None and conn is None:
            return 1, "managed browser daemon is unavailable; inspect its supervisor before continuing"
        if (conn is not None and effective_engine == "onion"
                and not _protocol_checked and line != "engine_status"):
            # A pre-1.8 daemon ignores unknown envelope fields. Sending an
            # explicit Onion request straight to it could therefore drive its
            # old system-Chrome context before the client notices. Probe the
            # new no-launch status verb first and refuse old daemons before the
            # requested command has any browser effect. Auto/system preserve
            # wire-v1 compatibility: an old daemon's system browser is a safe
            # realization of both modes and does not risk an unintended charge.
            probe_code, _probe_payload = _request_with_identity(
                "engine_status",
                caller=caller,
                account=account,
                headless=headless,
                target=target,
                engine_mode=effective_engine,
                _protocol_checked=True,
                _connection=conn,
            )
            if probe_code:
                if pinned_pid is not None:
                    return probe_code, _probe_payload
                # Stop this daemon, by the pid it recorded beside its socket —
                # `pkill -f` on the module name stopped every daemon this user
                # had, isolated test and automation daemons included.
                return 1, (
                    "the running browser daemon predates 1.8 engine pinning. "
                    "Restart it before using this client: "
                    f"kill \"$(cat {shlex.quote(transport.pid_path(sock_path))})\""
                )
            _check_managed_daemon(sock_path, pinned_pid)
            conn = (
                _connect(sock_path, authkey_path=authkey_path)
                if authkey_path is not None
                else _connect(sock_path)
            )
            _check_managed_daemon(sock_path, pinned_pid, conn)
            if conn is None:
                if pinned_pid is not None:
                    return 1, "managed browser daemon disconnected after its protocol probe; inspect its supervisor"
                return _request_with_identity(
                    line,
                    caller=caller,
                    account=account,
                    headless=headless,
                    tab=tab,
                    raw_result=raw_result,
                    _provisioned=_provisioned,
                    target=target,
                    engine_mode=effective_engine,
                    _protocol_checked=True,
                )
        if conn is None:
            if closing:
                # Starting a daemon — and on a first run, installing a browser —
                # only to close it answered "Browser closed. Session saved",
                # which claimed a session nobody had opened.
                return 0, "No browser is open — nothing to close."
            if line.split()[:1] == ["status"]:
                # Asking whether the browser is running must not start it. With
                # nobody listening the answer is already known, and obtaining it
                # by launching a Chrome — and creating ~/.co/browser.log to do
                # so — is both backwards and the thing that broke in a managed
                # sandbox: $HOME readable, writes only in the workspace, so the
                # open raised PermissionError, which the RuntimeError below does
                # not catch, and the CLI printed a traceback instead of a status
                # (#356).
                #
                # A failed connect is not "nobody listening": a daemon whose
                # bounded client capacity can refuse connections too.
                # Saying "not running — the next page command starts one" then
                # sends the reader in the wrong direction, and every command they
                # try answers "busy". _owner_alive reads the pidfile and asks
                # whether that pid lives — no spawn, no log, so the #356
                # constraint above still holds.
                if _owner_alive(sock_path):
                    return 0, "Browser daemon: running, busy at connection capacity — try again shortly"
                return 0, "Browser daemon: not running — the next page command starts one"
            words = line.split()
            if (target is None and words[:2] in (["tab", "ls"], ["tab", "list"], ["tab", "close"])
                    and not _owner_alive(sock_path)):
                # 1.8.8b11: `tab ls` with nothing running started a headed
                # daemon to list no tabs, and the `--headless` command after it
                # was then ignored with a note. No daemon means no tabs.
                if words[1] == "close":
                    return 0, "No browser is open — nothing to close."
                if "--json" in words:
                    return 0, "[]"
                return 0, ('No tabs: no browser is open. Next: '
                           'co browser tab open my-tab --who <your-name> --for "<what you are doing>"')
            verb = words[:1]
            # Tabs saved by a daemon whose browser died are the exception: the new
            # one opens them again, so the read has a page to answer from (#2884).
            if (target is None and verb and verb[0] in READ_VERBS and not _owner_alive(sock_path)
                    and not os.path.exists(transport.tabs_path(sock_path))):
                # With no daemon there is no browser, and the answer is the one
                # the daemon would give. Starting a daemon to give it also
                # fixed its window mode: `get_current_url` started a headed
                # one, and the `--headless go_to` after it opened a window.
                return 3, (f"the browser is not open. Next: co browser -t {shlex.quote(tab or 'my-tab')} "
                           f"go_to <url>")
            if effective_engine == "system":
                # `auto` opens the WTF Browser first. If it falls back and this
                # machine has no Chrome either, the retry below installs one.
                _ensure_browser_ready(line)
            spawned = True
            if target is None and effective_engine == "auto":
                # Keep the long-standing local auto-mode embedding seam: small
                # test/host adapters may implement the original two arguments.
                conn = _spawn_daemon(sock_path, headless)
            else:
                conn = _spawn_daemon(
                    sock_path,
                    headless,
                    effective_engine,
                    target=target,
                )
        # A whole-browser close is a lifecycle barrier. Record the exact process
        # serving this connection so a concurrently started replacement is never
        # mistaken for the daemon being closed — and everything under it, so a
        # paid runtime the daemon left behind can be found after it is gone.
        if closing:
            owner_pid = pinned_pid if pinned_pid is not None else _owner_pid(sock_path)
            _check_managed_daemon(sock_path, pinned_pid, conn)
            # Embedded users and socket round-trip tests may run the daemon in
            # another thread of this process. That process cannot exit while the
            # caller is waiting inside it; production's detached daemon always
            # has a different pid.
            if owner_pid == os.getpid():
                owner_pid = None
            watched = _process_tree(owner_pid)
            if not transport.IS_WINDOWS:
                # The teardown path must not be able to hang (#1496).
                conn.settimeout(CLOSE_DEADLINE)
        elif not transport.IS_WINDOWS and hasattr(conn, "settimeout"):
            # (Embedding adapters and test doubles may hand over a connection
            # object without socket timeouts; those bring their own bounds.)
            conn.settimeout(reply_deadline)
        if headless and not spawned and target is None:
            _warn_if_headed(sock_path)
    except _DaemonNotAnswering as exc:
        if pinned_pid is not None:
            return 1, "managed browser daemon is not answering; inspect its supervisor before continuing"
        if closing:
            # The one command that must work on a stuck daemon: stop it.
            owner_pid = _owner_pid(sock_path)
            watched = _process_tree(None if owner_pid == os.getpid() else owner_pid)
            if watched:
                return _finish_close(owner_pid, watched, answered=False, reason=str(exc),
                                     sock_path=sock_path)
        return 1, str(exc)
    except RuntimeError as exc:
        # Setup failures (authkey mismatch/corruption, daemon didn't start) must exit
        # with a clean one-line error, NEVER a traceback: typer's pretty exceptions
        # print frame locals, and connect-path frames hold the HMAC secret.
        return 1, str(exc)

    def receive_frame():
        if transport.IS_WINDOWS:
            wait = CLOSE_DEADLINE if closing else reply_deadline
            poll = getattr(conn, "poll", None)  # absent on test doubles
            if poll is not None and not poll(wait):
                raise TimeoutError(f"no answer within {wait:g}s")
            return decode_frame(conn.recv_bytes())
        return recv_socket_frame(conn)

    def send_frame(frame):
        encoded = encode_frame(frame)
        if transport.IS_WINDOWS:
            conn.send_bytes(encoded)
        else:
            conn.sendall(encoded)

    sent_at = time.monotonic()
    try:
        if pinned_pid is not None and _owner_pid(sock_path) != pinned_pid:
            return 1, "managed browser daemon changed before the request; inspect its supervisor before continuing"
        if transport.IS_WINDOWS:
            conn.send_bytes(request)
        else:
            conn.sendall(request)
        argv = request_frame.command.argv
        watch = argv and (argv[0] in READ_VERBS or (
            effective_engine != "system" and argv[0] in preparation.LAUNCH_VERBS
        ))
        if not transport.IS_WINDOWS and hasattr(conn, "settimeout") and watch:
            first = _answer_while_alive(
                receive_frame, conn, reply_deadline,
                alive=lambda: _daemon_answers_status(caller, account, target))
        else:
            first = receive_frame()
        if first.WhichOneof("frame") == "failure":
            return 1, first.failure.message
        if first.WhichOneof("frame") != "result":
            raise ProtocolError("browser daemon did not begin with BrowserResult")
        if first.request_id != request_frame.request_id:
            raise ProtocolError("browser response request_id does not match")
        code = int(first.result.exit_code)
        payload = first.result.text
        saved_paths = []
        for artifact_index in range(first.result.artifact_count):
            opened = receive_frame()
            receiver = ArtifactReceiver(Path.cwd() / ".tmp" / "screenshots")

            def following_frames():
                while True:
                    yield receive_frame()

            saved, finished = receiver.receive_stream(
                opened,
                following_frames(),
                destination=artifact_destination if artifact_index == 0 else None,
            )
            commit = receiver.commit_frame(opened, finished)
            send_frame(commit)
            confirmed = receive_frame()
            if confirmed.WhichOneof("frame") == "failure":
                raise ProtocolError(
                    "browser daemon rejected artifact commit: "
                    f"{confirmed.failure.message}"
                )
            if (
                confirmed.WhichOneof("frame") != "stream_commit"
                or confirmed.request_id != opened.request_id
                or confirmed.stream_id != opened.stream_id
                or confirmed.sequence != commit.sequence + 1
                or confirmed.offset != finished.stream_fin.actual_size
                or confirmed.stream_commit.actual_size
                != finished.stream_fin.actual_size
                or bytes(confirmed.stream_commit.sha256)
                != bytes(finished.stream_fin.sha256)
            ):
                raise ProtocolError(
                    "browser daemon did not confirm artifact cleanup "
                    f"(frame={confirmed.WhichOneof('frame')}, "
                    f"request={confirmed.request_id == opened.request_id}, "
                    f"stream={confirmed.stream_id}, sequence={confirmed.sequence}, "
                    f"offset={confirmed.offset}, "
                    f"size={confirmed.stream_commit.actual_size})"
                )
            saved_paths.append(saved)
        if saved_paths:
            payload = "\n".join(
                f"Screenshot saved to: {path}" for path in saved_paths
            )
    except (EOFError, OSError, ProtocolError, ArtifactTransferError) as exc:
        if pinned_pid is not None and _owner_pid(sock_path) != pinned_pid:
            return 1, "managed browser daemon disconnected; inspect its supervisor before continuing"
        if closing and watched:
            return _finish_close(owner_pid, watched, answered=False,
                                 reason=f"no answer within {CLOSE_DEADLINE}s ({exc})",
                                 sock_path=sock_path)
        if isinstance(exc, TimeoutError):  # socket.timeout is TimeoutError since 3.10
            waited = time.monotonic() - sent_at  # a read gives up early when status does
            verb = " ".join(request_frame.command.argv[:2 if line.startswith("tab ") else 1])
            return 1, _not_answering(sock_path, f"answer `{verb}` within {waited:.0f}s")
        return 1, (
            "browser daemon closed or rejected the OIP stream — "
            f"restart it and retry ({exc})"
        )
    finally:
        conn.close()

    if closing and watched:
        if pinned_pid is not None and _owner_pid(sock_path) not in (None, pinned_pid):
            return 1, "managed browser daemon was replaced during close; replacement left untouched"
        return _finish_close(owner_pid, watched, answered=code == 0, reason=payload,
                             payload=payload, sock_path=sock_path)
    if code == 0:
        if owner_pid is not None and not _wait_for_pid_exit(owner_pid):
            return 1, (
                "Browser closed, but its daemon did not stop within 15 seconds — "
                "try again"
            )
        return 0, _with_older_daemon_note(line, 0, payload)
    # A warm daemon reached the launcher and found no browser. The cold-start
    # provisioning above was skipped because the connect succeeded, so without
    # this every page command on this box fails identically forever. The daemon's
    # verdict is the signal: whether patchright's downloaded chromium exists is
    # not something to guess at from a version-numbered cache path.
    if (
        pinned_pid is None
        and effective_engine != "onion"
        and _says_no_browser(payload)
        and not _provisioned
    ):
        if _ensure_browser_ready(line):
            return _request_with_identity(
                line,
                caller=caller,
                account=account,
                headless=headless,
                tab=tab,
                raw_result=raw_result,
                _provisioned=True,
                target=target,
                engine_mode=effective_engine,
                _protocol_checked=_protocol_checked,
            )

    return code, payload


def _with_older_daemon_note(line: str, code: int, payload):
    """Say so when `status` came from a daemon older than its own staleness check.

    A daemon started before 1.9.9a1 prints no `Daemon:` line, no profile
    directory and no PID, and cannot say it is out of date; `status` then
    looked like #3622 was never fixed, from a daemon that had run for five days.
    """
    if code != 0 or not isinstance(payload, str) or line.split()[:1] != ["status"] or "Daemon: pid" in payload:
        return payload
    return (payload.rstrip("\n") + "\n\nThis browser daemon predates ConnectOnion 1.9.9a1, so this "
            "status leaves out its version, profile directory and PID.\n"
            "Next: co browser close when nobody is using it   (the next command starts one on the installed co; "
            "logins are kept in the profile)")


def _answer_while_alive(receive, conn, deadline: float, *, alive):
    """The first frame of a read or paid launch answer, waited for in LIVENESS_WINDOW
    slices; between slices `alive()` must say the daemon still answers, or the
    wait ends with the TimeoutError a frozen daemon deserves."""
    end = time.monotonic() + deadline
    while True:
        conn.settimeout(max(0.01, min(LIVENESS_WINDOW, end - time.monotonic())))
        try:
            return receive()
        except TimeoutError:
            if time.monotonic() >= end or not alive():
                raise
        finally:
            conn.settimeout(deadline)


def _daemon_answers_status(caller: str, account: str, target) -> bool:
    code, payload = _request_with_identity("status", caller=caller, account=account, target=target)
    return code == 0 and payload.startswith("Browser")


def _request(
    line: str,
    headless: bool = False,
    tab: str = None,
    raw_result: bool = False,
    _provisioned: bool = False,
    engine_mode: str = "auto",
    _protocol_checked: bool = False,
    _connection=None,
) -> tuple:
    """Send a request owned by this local CLI process."""
    return _request_with_identity(
        line,
        caller=_caller(),
        account=_caller_account(),
        headless=headless,
        tab=tab,
        raw_result=raw_result,
        _provisioned=_provisioned,
        engine_mode=engine_mode,
        _protocol_checked=_protocol_checked,
        _connection=_connection,
    )


def request_as(
    line: str,
    *,
    caller: str,
    account: str,
    headless: bool = False,
    tab: str = None,
) -> tuple:
    """Host-only daemon seam using an already authenticated remote identity.

    The caller value comes from OIP authentication, never from remote request
    arguments. Keeping this separate from ``_request`` prevents a local CLI
    option from spoofing another tab owner.
    """
    if not caller or not account:
        return 3, "authenticated caller and account are required"
    blocked = _remote_artifact_unavailable(line)
    if blocked is not None:
        return blocked
    code, payload = _request_with_identity(
        line,
        caller=caller,
        account=account,
        headless=headless,
        tab=tab,
    )
    return code, transport.note_inline(payload)


def request_target_as(
    target,
    line: str,
    *,
    caller: str,
    account: str,
    headless: bool = False,
    tab: str = None,
) -> tuple:
    """Send an authenticated Host command only to an explicit daemon target."""
    if not caller or not account:
        return 3, "authenticated caller and account are required"
    blocked = _remote_artifact_unavailable(line)
    if blocked is not None:
        return blocked
    code, payload = _request_with_identity(
        line,
        caller=caller,
        account=account,
        headless=headless,
        tab=tab,
        target=target,
    )
    return code, transport.note_inline(payload)


def _tool_line(name: str, args: tuple, kwargs: dict) -> str:
    """Serialize one proxy method call with the daemon's shell grammar."""
    tokens = [name]
    tokens.extend(str(value) for value in args if value is not None)
    for key, value in kwargs.items():
        if value is None:
            continue
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            tokens.append(f"{flag}={'true' if value else 'false'}")
        else:
            tokens.append(f"{flag}={value}")
    return shlex.join(tokens)


class DaemonBrowserProxy:
    """BrowserAutomation-shaped tools whose calls cross the daemon one at a time."""

    def __init__(self, headless: bool = False, tab: str = None, engine_mode: str = "auto"):
        self._headless = headless
        self._tab = tab
        self._engine_mode = engine_mode

    def _call(self, name: str, args: tuple, kwargs: dict):
        request_kwargs = {
            "headless": self._headless,
            "tab": self._tab,
            "raw_result": True,
        }
        if self._engine_mode != "auto":
            request_kwargs["engine_mode"] = self._engine_mode
        code, payload = _request(_tool_line(name, args, kwargs), **request_kwargs)
        # The agent reads the note (a reopened page) with the result.
        payload = transport.note_inline(payload)
        if code:
            raise RuntimeError(payload)
        return payload


def _proxy_method(name, method):
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        return self._call(name, args, kwargs)

    return call


_proxy_methods_installed = False


def _install_proxy_methods() -> None:
    """Mirror BrowserAutomation's tool schema only for the natural-language task path.

    Direct verbs already know their wire command and must not spend seconds importing
    Playwright, Agent, TUI, and provider integrations before they can connect to the
    persistent daemon. The daemon loads BrowserAutomation in its own long-lived process.
    """
    global _proxy_methods_installed
    if _proxy_methods_installed:
        return
    from connectonion.useful_tools.browser_tools import BrowserAutomation

    # Keep the agent's tool schema identical without duplicating dozens of signatures.
    # functools.wraps preserves each original signature and docstring for the tool
    # factory; every implementation delegates to _call().
    for name, method in inspect.getmembers(BrowserAutomation, predicate=inspect.isfunction):
        if not name.startswith("_"):
            setattr(DaemonBrowserProxy, name, _proxy_method(name, method))
    _proxy_methods_installed = True


def _run_instruction(line: str, headless: bool, tab: str, engine_mode: str = "auto") -> tuple:
    """Run the model loop here; only its browser tool calls enter the daemon."""
    account = _caller_account()
    if not account:
        return 5, (
            "cannot determine which OpenOnion account should pay for this browser task; "
            "run `co status` or `co auth` first"
        )
    tokens = shlex.split(line)
    if len(tokens) != 1 or not tokens[0].strip():
        return 2, 'usage: co browser -t <tab> "<instruction>"'
    command = tokens[0]

    from .agent import build_browser_agent, resolve_api_key

    _install_proxy_methods()

    api_key = resolve_api_key()
    if not api_key:
        return 5, "Browser agent requires authentication. Run: co auth"
    try:
        result = build_browser_agent(
            DaemonBrowserProxy(headless=headless, tab=tab, engine_mode=engine_mode), api_key
        ).input(command)
    except Exception as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return 0, "" if result is None else str(result)


def running_engine() -> dict | None:
    """What the local daemon's browser runs on, or None when no browser is open.

    Asking must not start a daemon, and one that does not answer has nothing
    to say here: the command that follows reports it.
    """
    address = default_sock_path()
    if not _owner_alive(address):
        return None
    code, payload = _request("engine_status")
    if code:
        return None
    try:
        status = ast.literal_eval(payload)  # the daemon prints the dict
    except (ValueError, SyntaxError):
        return None
    ended = not status.get("resolved_engine") or status.get("terminal_reason")
    return None if ended else status


def send(line: str, headless: bool = False, tab: str = None,
         _provisioned: bool = False, engine_mode: str = "auto") -> int:
    """Run a CLI command, print its result, and return its process exit code."""
    try:
        tokens = shlex.split(line)
    except ValueError as exc:
        print(f"unparseable request: {exc}", file=sys.stderr)
        return 2

    if tokens[:1] == ["do"]:
        code, payload = 2, 'The do verb was removed. Run: co browser -t <tab> "<instruction>"'
    elif len(tokens) == 1 and any(char.isspace() for char in tokens[0]) and tab is None:
        # Refuse before the model starts, so an unnamed task costs nothing (#2297).
        code, payload = 2, (
            "Name your tab first: a task runs in a tab of its own, the main tab included.\n"
            '  1. co browser tab open my-tab --who <your-name> --for "<what you are doing>"\n'
            f"  2. co browser -t my-tab {shlex.quote(tokens[0])}"
        )
    elif len(tokens) == 1 and any(char.isspace() for char in tokens[0]):
        code, payload = (
            _run_instruction(line, headless, tab)
            if engine_mode == "auto"
            else _run_instruction(line, headless, tab, engine_mode)
        )
    else:
        request_kwargs = {
            "headless": headless,
            "tab": tab,
            "_provisioned": _provisioned,
        }
        if engine_mode != "auto":
            request_kwargs["engine_mode"] = engine_mode
        code, payload = _request(line, **request_kwargs)
    note, payload = transport.split_note(payload)
    if note:
        # stdout stays the result alone: scripts parse it.
        print(note, file=sys.stderr)
    if payload:
        print(payload, file=sys.stderr if code else sys.stdout)
    return code
