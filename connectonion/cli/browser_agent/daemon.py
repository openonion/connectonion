"""
Purpose: Persistent concurrent browser daemon — owns one AsyncBrowserCore/event loop and dispatches authenticated CLI requests over POSIX Unix sockets or Windows named pipes.
LLM-Note:
  Dependencies: asyncio + bounded Windows transport executor + AsyncBrowserCore + browser_agent.transport; private mode lazily imports EgressGateway and its immutable launch-policy factory; BrowserAutomation remains the public help/schema source; browser_tools.engine supplies the status line about the app in /Applications | imported by browser_agent.client and browser_commands | tested by daemon, engine, transport, and Remote Browser runtime suites
  Data flow: typed OIP 0.2 BrowserCommand argv (bounded wire-v1 migration reader retained) → immutable engine check (exempting the verbs that touch no page — close/closetab/status/engine_status/help/`tab ls`/`tab close` — so a mismatched pin is always escapable) → private gateway-health check → atomic registry/claim admission → awaited async browser verb → text result or committed Artifact Stream; private mode forces engine=onion before any paid session or page effect
  State/Effects: one asyncio-owned AsyncBrowserCore and persistent context | private mode starts its gateway, canonical credential file, and fixed paid launch policy before IPC bind; gateway loss rejects before browser mutation; shutdown closes browser, removes credentials, then stops gateway | independent tab tasks interleave behind per-tab locks | bounded POSIX/Windows transports and lifetime ownership sidecars preserve admission and cleanup
  Integration: launched detached via `python -m connectonion.cli.browser_agent.daemon <address> [--headless] [--engine=MODE] [--profile-dir=PATH] [--authkey-file=PATH] [--remote-egress]`; dispatch() remains the non-loop compatibility seam
  Performance: page operations on separate tabs overlap; same-tab work queues; browser/model/image blocking work never owns the event-loop thread; first browser launch remains 1-3s
  Errors: malformed/oversized/stalled clients are bounded at their own connection boundary; every command is cancelled past OPERATION_TIMEOUT (or its own longer --timeout) and when its POSIX client disconnects; status/close/tab ls/tab close keep RESERVED_SLOTS past capacity; cancellation clears only its request lease; vanished readers are logged and cannot stop the daemon; launch failure or closed shared runtime releases the endpoint
"""

import argparse
import asyncio
import atexit
import contextlib
from contextlib import closing
import inspect
import json
import os
import platform
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from connectonion.useful_tools.browser_tools import BrowserAutomation
from connectonion.useful_tools.browser_tools import engine as browser_engine
from connectonion.useful_tools.browser_tools._async_browser import AsyncBrowserCore
from connectonion.useful_tools.browser_tools.browser import (
    driver_stealth_status,
    installed_browser_path,
)
from connectonion.network.oip import browser_daemon_pb2 as oip_wire
from connectonion.network.oip.framing import (
    MAGIC as OIP_MAGIC,
    PROTOCOL_VERSION as OIP_VERSION,
    ProtocolError,
    decode_frame,
    encode_frame,
    frame_size_from_header,
    read_async_frame,
)

from connectonion._version import __version__ as DAEMON_CO_VERSION

from connectonion import _browser_preparation as preparation
from . import transport, vault_fill
from .artifacts import ArtifactStager, StagedArtifact


def default_sock_path() -> str:
    """The daemon endpoint address (cross-platform).

    POSIX: a Unix-socket path ($CO_BROWSER_SOCK, else <per-user temp dir>/co-<user>/browser.sock).
    Windows: a per-user named pipe. See transport.default_address().
    """
    return transport.default_address()


BOOL_WORDS = ("1", "true", "yes", "on", "0", "false", "no", "off")


def _coerce(value: str, annotation):
    """Coerce a shell string token to the parameter's annotated type."""
    if annotation is bool:
        return value.lower() in ("1", "true", "yes", "on")
    if annotation is int:
        return int(value)
    if annotation is float:
        return float(value)
    return value


def _split_tokens(tokens, params=()):
    """Split shell tokens into positional args and --key[=value] kwargs.

    `--key value` works too when `key` is a parameter that takes a value — the
    way `tab open --who me --for "..."` always has, and the way every other CLI
    an agent knows does. Knowing the parameters is what makes that safe: a bare
    `--raw` on a bool stays a switch, and a word after it stays positional —
    unless that word is itself a boolean (`--full-page true`), which is what the
    caller meant by it and was otherwise taken as a file name.

    A flag and its value quoted into one token (`"--status 4x"`) is the same
    request as the two tokens; read as one, it became a keyword argument named
    `status 4x` and a TypeError instead of the validation message.
    """
    params = list(params)
    takes_value = {
        p.name for p in params
        if p.annotation not in (bool, inspect.Parameter.empty)
    }
    is_switch = {p.name for p in params if p.annotation is bool}
    positional, kwargs = [], {}
    index = 0
    while index < len(tokens):
        tok = tokens[index]
        index += 1
        if not tok.startswith("--"):
            positional.append(tok)
            continue
        key, eq, val = tok[2:].partition("=")
        if not eq and " " in key.strip():
            key, _, val = key.strip().partition(" ")
            eq, val = "=", val.strip()
        name = key.replace("-", "_")
        if eq:
            kwargs[name] = val
        elif name in takes_value and index < len(tokens) and not tokens[index].startswith("--"):
            kwargs[name] = tokens[index]
            index += 1
        elif name in is_switch and index < len(tokens) and tokens[index].lower() in BOOL_WORDS:
            kwargs[name] = tokens[index]
            index += 1
        else:
            kwargs[name] = True
    return positional, kwargs


# The browser functions report some failures as sentences rather than raising,
# because the `do` agent reads their return value as tool output. At the CLI
# boundary those sentences are what the exit-code table calls "the action
# failed", and exiting 0 on them let `click '#nope' && next-step` run the next
# step on a page nothing had been clicked on.
_ACTION_FAILED = (
    "No element found for selector:",
    "No visible element found for selector:",
    "Could not find element matching:",
    "Could not find target near anchor",
    "File not found:",
    "Path is not a file:",
    "Script not found:",
    "No file input found for selector:",
    "No upload trigger found for selector:",
    # switch_page: an index the browser does not have is a failed switch, and
    # exiting 0 on it let the next command drive the page you were already on.
    "no page ",
    "page index must be a number",
)
_INDEX_OUT_OF_RANGE = re.compile(r"^Selector matched \d+ .*; index -?\d+ is out of range$")
_PAGE_DRIVEN_ELSEWHERE = re.compile(r"^page \d+ is being driven by ")
# run_page_script returns the page's value as JSON, so its answer always starts
# with a JSON token. These sentences come from reading the script file before
# anything reaches the page, and so can only mean the script never ran.
_SCRIPT_NOT_RUN = ("Script not found:", "Script path is not a file:", "Invalid args_json:")
# These return what is on the page. A page may say anything, including one of
# the sentences above, so for them only "no browser at all" is a failure.
_PAGE_CONTENT_VERBS = frozenset({
    "get_text", "extract_items_by_selector", "extract_data", "get_links_from_page",
    "run_page_script", "run_frame_script", "get_focused_element", "save_page_context",
    "get_current_url", "get_system_info", "list_pages", "network", "cookies",
})


def _result_code(verb: str, payload, tab) -> tuple:
    """(ok, payload) for a browser function's result, with sentence failures made codes.

    "Browser not open" is exit 3, the code for "there is nothing here to act
    on" (as for a tab that was never opened), and names the way to open it.
    """
    if not isinstance(payload, str):
        return True, payload
    flag = "" if tab is None else f" -t {shlex.quote(str(tab))}"
    if payload == "Browser not open":
        return 3, f"the browser is not open. Next: co browser{flag} go_to <url>"
    if verb in ("run_page_script", "run_frame_script") and payload.startswith(_SCRIPT_NOT_RUN):
        return False, payload
    if verb in _PAGE_CONTENT_VERBS:
        return True, payload
    if (
        payload.startswith(_ACTION_FAILED)
        or _INDEX_OUT_OF_RANGE.match(payload)
        or _PAGE_DRIVEN_ELSEWHERE.match(payload)
    ):
        return False, payload
    return True, payload


# The API prefix a driver error starts with ("Page.goto: ", "Locator.click: ").
# It names the driver's internals, not anything the caller typed.
_DRIVER_API_PREFIX = re.compile(r"^[A-Z]\w*\.\w+: ")


def _driver_error_text(verb: str, exc: BaseException, tab) -> str | None:
    """A driver exception as a sentence with a next step, or None to leave it alone.

    Patchright raises `TimeoutError: Page.goto: Timeout 30000ms exceeded.
    Call log: ...` and `Error: Page.evaluate: SyntaxError: ...`. The class
    name, the API prefix and the call log all describe the driver; what the
    caller needs is which command failed and what to run next.
    """
    name = type(exc).__name__
    module = type(exc).__module__ or ""
    from_driver = module.startswith(("patchright", "playwright", "onionwright"))
    if name != "TimeoutError" and not (from_driver and name == "Error"):
        return None
    text = str(exc).split("Call log:", 1)[0].strip()
    text = _DRIVER_API_PREFIX.sub("", text.splitlines()[0] if text else "")
    flag = "" if tab is None else f" -t {shlex.quote(str(tab))}"
    if name == "TimeoutError":
        if verb == "go_to":
            # A big page can need more than the default 30 seconds (#2884).
            return (f"{verb} timed out: {text or 'no answer'}\n"
                    f"Next: retry, giving a big page longer: co browser{flag} go_to <url> --timeout 120; "
                    f"co browser{flag} get_current_url shows where the tab is")
        return (f"{verb} timed out: {text or 'no answer'}\n"
                f"Next: retry; co browser{flag} get_current_url shows where the tab is")
    if verb in ("run_page_script", "run_frame_script"):
        next_step = "fix the script, then run it again"
    else:
        next_step = f"co browser{flag} get_current_url shows where the tab is; then retry"
    return f"{verb} failed in the page: {text}\nNext: {next_step}"


# What a command was waiting on when it ran out of time, where that is worth
# saying. The cookie verbs read Chrome's cookie store, which on macOS waits on
# a Keychain prompt for as long as nobody answers it — a stall no one can guess
# from "timed out".
_KEYCHAIN = ("Chrome's cookie store — on macOS it waits on a Keychain prompt "
             "until someone answers it (look behind other windows)")
_TYPING = ("text being typed key by key; part of it is already in the field, "
           "so clear the field before retrying")
# A timed-out command whose browser then fails the liveness round trip too is
# not a slow page: on macOS that is a Keychain dialog nobody has answered, and
# "Next: retry" sent unattended callers into retries that could not succeed (#1749).
_UNANSWERED_ON_MAC = (
    "The browser is not answering at all. On macOS that is almost always a "
    "Keychain approval dialog (\"... Safe Storage\") waiting on this Mac's screen, "
    "and retrying cannot succeed until someone answers it.\n"
    "Next: approve the Keychain dialog on the Mac's screen (look behind other "
    "windows), then run the command again; or start over: co browser close"
)
_WAITS_ON = {"cookies": _KEYCHAIN, "save_state": _KEYCHAIN, "go_to": "the page to load",
             "keyboard_type": _TYPING, "type_text_by_selector": _TYPING}


def _installed_co_version() -> str | None:
    """The co version on disk now, or None when the copy this daemon came from is gone.

    A running daemon keeps the modules it imported at start. An upgrade that
    rebuilds the environment under it (uv tool install --force) leaves it
    importing from files that changed or vanished: "No module named
    ...private_browser_runtime", "No package metadata was found for
    patchright" (#3674), and fixes that were installed but not running (#3366).
    """
    try:
        text = (Path(__file__).resolve().parents[2] / "_version.py").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"""__version__\s*=\s*["']([^"']+)["']""", text)
    return found.group(1) if found else None


def _stale_daemon_note() -> str | None:
    """Say that this daemon is older than the installed co, or None when it is not."""
    installed = _installed_co_version()
    if installed == DAEMON_CO_VERSION:
        return None
    now = (f"co {installed} is installed now" if installed
           else "the co it was started from is no longer installed where it was")
    return (f"This browser daemon still runs co {DAEMON_CO_VERSION}, but {now} "
            "(it was upgraded while the daemon ran).\n"
            "Next: co browser close   (the next command starts a daemon on the installed co; "
            "logins are kept in the profile)")


def _is_verb(browser, name: str) -> bool:
    """True when `name` is a public, callable method on the browser instance."""
    if name.startswith("_"):
        return False
    attr = getattr(browser, name, None)
    return callable(attr)


def signature_str(method) -> str:
    """Render a method's call signature without `self`, e.g. '(url)' or '(path=None, full_page=False)'."""
    parts = []
    for p in inspect.signature(method).parameters.values():
        if p.name == "self":
            continue
        parts.append(p.name if p.default is inspect.Parameter.empty else f"{p.name}={p.default!r}")
    return "(" + ", ".join(parts) + ")"


def list_functions() -> str:
    """One line per public browser function: `name(args) — first docstring line`.

    Introspects the BrowserAutomation class (no browser launched) so the CLI is
    self-describing — an agent can run `co browser help` to discover what it can call.
    """
    lines = []
    for name, method in inspect.getmembers(BrowserAutomation, predicate=inspect.isfunction):
        if name.startswith("_"):
            continue
        doc = (inspect.getdoc(method) or "").splitlines()
        summary = doc[0] if doc else ""
        lines.append(f"  {name}{signature_str(method)}" + (f" — {summary}" if summary else ""))
    return "\n".join(lines)


GUARD_WINDOW = 120  # seconds a tab's last claim keeps excluding other callers

REQUEST_TIMEOUT = 120.0
REPLY_TIMEOUT = 120.0
# The same 120 seconds for the command itself, from admission to answer. The
# docs promised it and nothing enforced it: on a Mac whose cookie store waited
# on the Keychain, `cookies --all` and `save_state` waited forever, held their
# tab's lock forever, and every later command on that tab queued behind them.
# A command whose own --timeout is longer gets that plus OPERATION_MARGIN.
OPERATION_TIMEOUT = 120.0
OPERATION_MARGIN = 15.0
# How long the tab board of a browser that died is kept for the next daemon.
# Past this, nobody is coming back for those tabs (#2884).
KEPT_TABS_FOR = 600.0
_KEPT_TAB_FIELDS = ("who", "purpose", "opened_by", "opened_at", "caller",
                    "claim_at", "needs_until", "hours")
# How long a cancelled command gets to unwind before its caller is answered
# anyway. Cleanup can shield itself from cancellation; the answer cannot wait.
CANCEL_GRACE = 5.0
# How often a running command checks that its client is still connected.
DISCONNECT_POLL = 0.25
MAX_REQUEST_BYTES = 1024 * 1024
MAX_IN_FLIGHT = 32
# Connections kept back for the commands people run when everything else is
# stuck. A full daemon answered `close` "busy" — the one command that fixes it.
RESERVED_SLOTS = 8
_ALWAYS_ANSWERED = (["status"], ["close"], ["tab", "ls"], ["tab", "list"], ["tab", "close"])
# How long the daemon waits for Chrome to answer "are you still there?". The
# answer is a round trip (see AsyncBrowserCore.is_alive), and on macOS the
# cookie store it reads can sit behind a Keychain prompt for as long as nobody
# clicks it. Waiting for that without a deadline, while holding the client's
# connection, is what filled all 32 slots in 1.8.7: one leaked connection per
# command. Silence past this deadline is "unknown", never "dead" — a dead
# browser answers at once, with TargetClosedError.
LIVENESS_TIMEOUT = 3.0
# Status reads a few more things from the runtime (engine, tab board, binary);
# each gets this long before the report says what it could not read.
STATUS_STEP_TIMEOUT = 5.0
# What a client hears when every admitted slot is taken — the docs promise it.
BUSY_MESSAGE = (
    f"browser daemon is busy at connection capacity ({MAX_IN_FLIGHT} commands in "
    "flight) — try again shortly"
)
# How long a shed client gets to send the request it is being refused for.
SHED_READ_TIMEOUT = 2.0
WINDOWS_TRANSPORT_WORKERS = 8

# Tabs are closed by the agent that opened them. This is only a janitor for tabs
# whose opener is never coming back — a crashed process, a machine left running
# for weeks. It is deliberately far longer than any real task: reclaiming early
# would close a page someone is still using, which is exactly what owner-only
# closing exists to prevent. Three days, not three minutes.
ABANDONED_AFTER = 3 * 24 * 3600


def _key(name):
    """Canonical session key — the shared main tab is stored as None."""
    return None if name in (None, "main", "default", "none") else name


def _tab_label(key) -> str:
    return "main" if key is None else key


def _engine_label(mode: str) -> str:
    """What a person types for this engine. `onion` is only the wire spelling."""
    return "wtf" if mode == "onion" else mode


# Verbs that neither drive nor create a page: which browser is running does not
# change what they do, so the engine pin must not gate them. `close` above all —
# it is the documented way out of a mismatched pin, and guarding it is what made
# #1510 unrecoverable rather than merely annoying. `tab open` is deliberately NOT
# here: it allocates a page, and on a paid pin that spends money.
_ENGINE_AGNOSTIC_VERBS = ("close", "closetab", "status", "engine_status", "help")
_ENGINE_AGNOSTIC_TAB_SUBCOMMANDS = ("ls", "close")


def _engine_agnostic(verb: str, tokens: list) -> bool:
    if verb in _ENGINE_AGNOSTIC_VERBS:
        return True
    if verb != "tab":
        return False
    # A bare `tab` prints usage, which no engine can get wrong.
    return len(tokens) < 2 or tokens[1] in _ENGINE_AGNOSTIC_TAB_SUBCOMMANDS


def _owner_alive(sock_path: str) -> bool:
    """True when the daemon that bound `sock_path` is still a running process.
    No pid file (pre-pidfile daemon, or already cleaned up) reads as dead."""
    pid_file = Path(transport.pid_path(sock_path))
    if not pid_file.exists():
        return False
    raw = pid_file.read_text(encoding="utf-8").strip()
    if not raw.isdigit():
        return False
    return transport.pid_alive(int(raw))


def _parse_duration(text: str) -> float:
    """'30s' '10m' '2h' or a bare number of seconds -> seconds. 0 when unparseable."""
    text = (text or "").strip().lower()
    if not text:
        return 0.0
    unit = {"s": 1, "m": 60, "h": 3600}.get(text[-1])
    number = text[:-1] if unit else text
    try:
        return float(number) * (unit or 1)
    except ValueError:
        return 0.0


def _fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"
    if seconds >= 60:
        return f"{seconds // 60}m"
    return f"{seconds}s"


def _declared_hold(meta) -> float:
    """Seconds left on the tab's declared occupancy, 0 once it has elapsed.

    An agent that says at `tab open` how long it needs the tab is stating
    something the framework cannot infer: a login handoff needs minutes, a
    long scrape needs an hour. While that window is live the tab is its own.
    Once it passes, another agent may clean up — everyone here is cooperative,
    and a declaration that has elapsed with the tab still open means the owner
    is gone, not that it is still working.
    """
    until = meta.get("needs_until") or 0
    return max(0.0, until - time.time())


def _held_by_other(meta, caller: str) -> bool:
    """True when this tab carries a live claim (within GUARD_WINDOW) by a DIFFERENT
    identity than `caller`. An anonymous request (caller="") is still held OUT of a
    named claim; two anonymous requests cannot be told apart, so they are not guarded."""
    holder = meta.get("caller") or meta.get("opened_by")
    if not holder or holder == caller:
        return False
    if _declared_hold(meta):
        return True  # inside the window its owner asked for
    return time.time() - (meta.get("claim_at") or 0) < GUARD_WINDOW


# What _parse_envelope reports as the tab of a plain-line (pre-envelope) client.
_OLD_CLIENT_TAB = object()

# Commands that act on the browser as a whole, not on one tab's page. Every
# other command names its tab with -t (#2297): with several agents on one
# browser, an unnamed command cannot be told apart from anyone else's.
_BROWSER_WIDE_VERBS = frozenset({"open_browser", "list_pages", "help"})


def _browser_wide(verb: str, tokens) -> bool:
    """True when this command needs no tab: it acts on the browser as a whole."""
    if verb in _BROWSER_WIDE_VERBS:
        return True
    return verb == "cookies" and "--all" in tokens


def _owner_of(meta) -> str:
    """Who opened (or has since taken over) this tab: its identity for the guard."""
    return meta.get("caller") or meta.get("opened_by") or ""


def _acting_as(meta, caller: str) -> str:
    """The identity a command on this tab acts as (#2297).

    Each `co browser` call is its own process and carries a name only when
    CO_WHO is set. The tab name is what an agent repeats on every command, so
    a command with -t X and no name acts for X's opener; a command that does
    carry a name keeps it, and a name other than the opener's is refused.
    """
    return caller or _owner_of(meta)


def _name_your_tab(verb: str, tokens) -> str:
    """The refusal for a page command with no -t: one ready command, then the retry."""
    rest = shlex.join(tokens)
    return (
        "Name your tab first: every agent on this browser works in a tab of its own,\n"
        "the main tab included, so two agents never drive one page.\n"
        "  1. co browser tab open my-tab --who <your-name> --for \"<what you are doing>\"\n"
        f"  2. co browser -t my-tab {rest}\n"
        "Add -t my-tab to every command, including quoted tasks; close it when done:\n"
        "  co browser tab close my-tab"
    )


_OLD_CLIENT = (
    "This co is too old to name a tab, and every page command now needs one (#2297).\n"
    "Upgrade co, then run the command again:\n"
    "  pip install -U connectonion"
)


def _macos_session() -> str:
    """launchd's name for this shell's session: Aqua for a logged-in window session, else e.g. Background."""
    try:
        return subprocess.run(["launchctl", "managername"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def launch_failure_advice(first_line: str, headless: bool = False) -> str:
    """What to tell someone whose browser would not start.

    Two different failures wear the same exception and the advice for one is
    nonsense for the other. A deployed agent on a Linux server was told to run
    `co browser` from a desktop Terminal, when what it needed was the browser
    installed — the executable was simply not on disk.

    On macOS a headed launch from a shell outside the login window session (a
    tmux server started elsewhere, ssh, launchd) dies as a bare
    TargetClosedError: Chrome cannot reach the window server. launchd names
    that session Background, not Aqua, and --headless works from it
    (onionwright#77).
    """
    log = "Full log at ~/.co/browser.log."
    if "xecutable doesn't exist" in first_line:
        return ("No browser is installed for this user.\n"
                f"Install it with:  patchright install chromium\n{log}")
    if platform.system() == "Darwin":
        session = "" if headless else _macos_session()
        if session and session != "Aqua":
            return (f"This shell has no window session (launchctl managername: {session}; a tmux, ssh "
                    "or launchd shell started outside the login window), so a browser with a window "
                    "cannot open here. That is the shell, not a co browser bug.\n"
                    "Next: co browser close && co browser --headless <command>, or run co browser "
                    f"from a Terminal window.\n{log}")
        return ("Run `co browser` from a desktop Terminal (a logged-in window "
                f"session), not over ssh/cron/detached, or add --headless.\n{log}")
    display = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if platform.system() == "Linux" and display and "has been closed" in first_line:
        # A headed launch against a display that is configured but dead fails
        # exactly this way, and the exception says nothing. Both conditions are
        # required, or this becomes the mistake the docstring above describes:
        # with DISPLAY unset the text contradicted itself ("DISPLAY='' is set"),
        # and on any other Linux failure — a profile lock, an OOM kill — it
        # blamed the display confidently and sent the reader nowhere.
        #
        # `ENV DISPLAY=:99` with no Xvfb behind it is what this looks like.
        return (f"DISPLAY={display!r} is set but no display answered, so a headed "
                "browser could not start.\n"
                "Either start the X server (Xvfb) or unset DISPLAY — with no "
                "display set, the browser runs headless by itself.\n" + log)
    return log


class BrowserDaemon:
    """Concurrent server owning one asyncio-native browser runtime."""

    def __init__(
        self,
        sock_path: str,
        headless: bool = False,
        engine_mode: str = "auto",
        *,
        profile_dir: str | Path | None = None,
        remote_egress: bool = False,
        authkey_path: str | Path | None = None,
        shared_proxy_path: str | Path | None = None,
        gateway_factory=None,
        browser_factory=AsyncBrowserCore,
    ):
        if engine_mode not in ("auto", "system", "onion"):
            raise ValueError(f"invalid browser engine mode: {engine_mode}")
        if remote_egress and engine_mode != "onion":
            raise ValueError("remote browser daemon requires engine=onion")
        self.sock_path = sock_path
        self.engine_mode = engine_mode
        self._headless = headless
        self._profile_dir = (
            Path(profile_dir).expanduser().resolve() if profile_dir is not None else None
        )
        self._remote_egress = remote_egress
        self._authkey_path = Path(authkey_path) if authkey_path is not None else None
        self._shared_proxy_path = (
            Path(shared_proxy_path).expanduser().resolve()
            if shared_proxy_path is not None
            else None
        )
        if self._shared_proxy_path is not None and not self._remote_egress:
            raise ValueError("a shared proxy requires --remote-egress")
        self._gateway_factory = gateway_factory
        self._browser_factory = browser_factory
        self._proxy_auth_path = None
        if self._remote_egress and self._profile_dir is None:
            raise ValueError("remote browser daemon requires an explicit profile")
        if not self._remote_egress and self._profile_dir is not None:
            # A profile only reaches the browser through the launch policy, which
            # exists in remote-egress mode. Accepting it here and using the
            # shared local profile anyway would give a caller its own socket,
            # lock and log while silently pooling cookies with `co browser`.
            raise ValueError("a profile directory requires --remote-egress")
        self._gateway = None
        self.browser = (
            None
            if self._remote_egress
            else self._browser_factory(headless=headless, engine_mode=engine_mode)
        )
        self._srv = None
        # Set by _cleanup before it closes the listener, so serve() can tell "we are
        # stopping" from "the socket broke while we were meant to be serving".
        self._closing = False
        self._shutdown_started = False
        self._had_browser = False
        self._defer_context_probe = False
        self.last_command = None  # {"line": str, "at": float} of the last real command
        self._next_tab = 1        # id allocator for auto-named tabs
        self._registry_lock = asyncio.Lock()
        self._health_lock = asyncio.Lock()
        self._loop = None
        self._client_tasks = set()
        # Work that runs after a reply is sent and its connection closed: the
        # post-reply health check, and busy answers to clients over capacity.
        # Neither may hold one of the MAX_IN_FLIGHT client slots.
        self._health_tasks = set()
        self._shed_tasks = set()
        # status/close/tab ls/tab close served past capacity, at most RESERVED_SLOTS.
        self._reserved_tasks = set()
        # Every command running right now, so a bare `close` can cancel them
        # instead of waiting behind one that will never finish.
        self._operations = {}
        self._alive_probe = None  # the one liveness round trip in flight, shared
        self._transport_pool = None
        artifact_root = (
            Path(tempfile.gettempdir())
            / f"connectonion-browser-artifacts-{uuid.uuid5(uuid.NAMESPACE_URL, sock_path).hex[:16]}"
        )
        self._artifact_stager = ArtifactStager(artifact_root)

    def _parse_envelope(self, raw: str) -> tuple:
        """Wire v1: JSON {caller,account,tab,line,raw,engine} — quote-safe by construction
        (a caller or tab name can hold any character without breaking shlex). A plain
        line (old client) is accepted as an anonymous request for the main tab."""
        if not raw.startswith("{"):
            # An old client: it cannot send a tab name, so it gets no tab.
            return "", "", _OLD_CLIENT_TAB, raw, False, self.engine_mode
        req = json.loads(raw)
        tab = req.get("tab")
        return (
            str(req.get("caller") or ""),
            str(req.get("account") or ""),
            (str(tab) if tab is not None else None),
            str(req.get("line") or ""),
            bool(req.get("raw", False)),
            str(req.get("engine") or "auto"),
        )

    # Verbs that neither drive nor destroy a page: never guarded, and a not-yet-registered
    # -t target is fine (you may inspect or create it). `help` never reaches the daemon —
    # the CLI answers it locally.
    READONLY = ("tab", "status", "engine_status", "use", "switch")

    async def _engine_conflict(self, requested_engine: str) -> str | None:
        """The refusal text when this request cannot use the pinned engine, else None.

        `auto` means "no preference", and the guard used to read it as a
        conflicting preference — which is why every bare `co browser <verb>`
        was refused by a daemon someone had once started with --engine wtf
        (#1501, #1510).  A named engine that differs is a real conflict and
        still refuses.

        A daemon started by a bare command is on `auto` itself: whichever
        engine it opened is the one it is pinned to, and naming that one is no
        conflict. Until it opens one, it becomes what the caller names.

        On a daemon someone started with --engine wtf, `auto` must still ask
        once the session has ended.  A *running* paid session is consent
        already given: while it is up, `auto` rides it and nothing further is
        charged.
        """
        if requested_engine == self.engine_mode:
            return None
        if self.engine_mode == "auto":
            return await self._name_the_engine(requested_engine)
        if requested_engine == "system" and await self._fall_back_to_system():
            return None
        if requested_engine != "auto":
            return self._engine_pin_refusal(requested_engine, self.engine_mode)
        if self.engine_mode != "onion":
            return None
        if await self._paid_browser_is_live():
            return None
        return self._paid_relaunch_refusal()

    async def _name_the_engine(self, requested_engine: str) -> str | None:
        """A command that names an engine, on a daemon that started on the default."""
        if self.browser._lifecycle_lock.locked() or await self._browser_is_alive():
            resolution = getattr(self.browser, "_engine_resolution", None)
            running = resolution.resolved if resolution is not None else None
            if requested_engine == running:
                return None
            # Still choosing: name the engine it tries first.
            return self._engine_pin_refusal(requested_engine, running or "onion")
        self.engine_mode = requested_engine
        self.browser._engine_mode = requested_engine
        return None

    async def _fall_back_to_system(self) -> bool:
        """Re-pin a paid daemon with no paid browser running to system Chrome.

        A pin protects running pages. When the paid engine is not running —
        it ended, or it could not start at all (#3294) — there is nothing on
        it to protect, and the old way out, `co browser close`, ended every
        other session's tabs (#3299). The tab board is kept, so each session
        gets its tab back on system Chrome with its next command.

        Never for a Remote Browser daemon (its egress policy needs the paid
        engine), and never while a launch is under way: that launch already
        chose the paid engine and would come up under the wrong pin.
        """
        if self.engine_mode != "onion" or self._remote_egress:
            return False
        if await self._browser_is_alive():
            return False
        if self.browser._lifecycle_lock.locked():
            return False
        self.engine_mode = "system"
        self.browser._engine_mode = "system"
        return True

    async def _paid_browser_is_live(self) -> bool:
        """Is the paid session this daemon was pinned for still open?"""
        if getattr(self.browser, "is_alive", None) is None:
            return False
        try:
            # Bounded like every other liveness question: this one runs before
            # each command on a paid pin, so an unbounded wait here would hang
            # every command. A session that ended upstream answers False at
            # once (is_alive checks terminal_reason before any round trip).
            alive = await self._probe_alive()
        except Exception:
            return False
        return alive is not False

    def _paid_relaunch_refusal(self) -> str:
        """A bare command must not restart a paid browser on the caller's behalf."""
        # Only commands this daemon would actually accept, in this state: with
        # no paid browser running, `--engine system` re-pins the daemon
        # (_fall_back_to_system), so it is offered before `close`, which ends
        # every session's tabs.
        return (
            "browser daemon is pinned to engine=wtf and its paid session is no "
            "longer open. Starting it again bills, so a command with no engine "
            "of its own has to say:\n\n"
            "Start a new paid session:\n"
            "  co browser --engine wtf <verb> ...\n\n"
            "Or switch this daemon to system Chrome — free, and other sessions "
            "keep their tabs:\n"
            "  co browser --engine system <verb> ...\n\n"
            "Or close this daemon, which ends every session's tabs:\n"
            "  co browser close"
        )

    def _engine_pin_refusal(self, requested_engine: str, running: str) -> str:
        """Say which engine is running, and name only commands that would work.

        Every `co browser ...` on this page is admitted by the guard above; a
        remedy the guard itself rejects sends the reader in a circle with the
        confidence of an instruction, which is how #1510 became unrecoverable.
        """
        pinned = _engine_label(running)
        return (
            f"browser daemon is pinned to engine={pinned}; this request asked for "
            f"engine={_engine_label(requested_engine)}.\n\n"
            f"Run this command on the engine that is running:\n"
            f"  co browser --engine {pinned} <verb> ...\n\n"
            f"Stop repeating the flag — make it this machine's default:\n"
            f"  co browser config {pinned}\n\n"
            f"Or start over on the engine you asked for — this ends every "
            f"session's tabs:\n"
            f"  co browser close"
        )

    def dispatch(self, raw: str) -> tuple:
        """Synchronous test/embedding bridge; production uses ``dispatch_async``.

        The daemon process calls the async method on its one owned event loop.  This
        bridge preserves the long-standing pure-dispatch test seam without creating
        a second browser worker or being callable from the runtime loop itself.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.dispatch_async(raw))
        raise RuntimeError("dispatch() cannot run inside an event loop; await dispatch_async()")

    async def dispatch_async(
        self,
        raw: str,
        *,
        artifact_stager: ArtifactStager | None = None,
        request_id: str | None = None,
    ) -> tuple:
        """Run one request without blocking unrelated tabs, within its deadline.

        Returns ``(ok, payload)``; ok is True, False, or an integer error code
        mirrored by the client (2 usage · 3 unknown tab or no browser open · 4 tab busy).
        Claim admission and active-request audit leases are atomic even though the
        browser operation itself may overlap work on independent tabs.

        Every request is answered within its deadline (OPERATION_TIMEOUT, or a
        longer --timeout of its own plus a margin). Past it the work is
        cancelled — which releases its tab and its active-request entry — and
        the caller hears what it was waiting on. Cancelling this coroutine (the
        client hung up) cancels the work the same way.
        """
        request_id = request_id or uuid.uuid4().hex
        operations = self.__dict__.setdefault("_operations", {})  # tests may use __new__
        # Only the task doing its own paid preparation gets that time back.
        clock = preparation.Preparation()
        token = preparation.current.set(clock)
        try:
            work = asyncio.ensure_future(self._dispatch_unbounded(
                raw, artifact_stager=artifact_stager, request_id=request_id,
            ))
        finally:
            preparation.current.reset(token)
        operations[request_id] = work
        deadline = self._deadline_for(raw)
        try:
            done, _ = await asyncio.wait({work}, timeout=deadline)
            granted = 0.0
            while not done and (extra := clock.elapsed() - granted) > 0:
                granted += extra
                deadline += extra
                done, _ = await asyncio.wait({work}, timeout=extra)
        except asyncio.CancelledError:
            await self._abandon(work)
            raise
        finally:
            if operations.get(request_id) is work and work.done():
                operations.pop(request_id, None)
        if work in done:
            if work.cancelled():  # a bare `close` stopped it
                return 1, ("cancelled: the browser was closed while this command ran. "
                           "Next: run it again — the next command starts the browser")
            return work.result()
        # Read who else is on the tab before cancelling: the cancelled work's
        # own entry leaves the board as it unwinds.
        report = await self._deadline_report(raw, request_id, deadline)
        await self._abandon(work)
        operations.pop(request_id, None)
        return report

    async def _abandon(self, work: asyncio.Future) -> None:
        """Cancel `work` and give it CANCEL_GRACE to unwind; never wait longer."""
        work.cancel()
        await asyncio.wait({work}, timeout=CANCEL_GRACE)
        # Whatever it ends with, nobody is left to read it; say so to asyncio
        # rather than have it log "exception was never retrieved".
        work.add_done_callback(lambda task: task.cancelled() or task.exception())

    def _deadline_for(self, raw: str) -> float:
        """OPERATION_TIMEOUT, or a longer --timeout the command asked for plus a margin."""
        try:
            _, _, _, line, _, _ = self._parse_envelope(raw)
            tokens = shlex.split(line)
            method = getattr(self.browser, tokens[0], None) if tokens else None
            if not callable(method):
                return OPERATION_TIMEOUT
            params = [p for p in inspect.signature(method).parameters.values() if p.name != "self"]
            positional, kwargs = _split_tokens(tokens[1:], params)
            bound = dict(zip((p.name for p in params), positional))
            bound.update(kwargs)
            if "timeout" in bound:
                asked = float(bound["timeout"])
            elif "timeout_ms" in bound:
                asked = float(bound["timeout_ms"]) / 1000
            else:
                return OPERATION_TIMEOUT
        except (ValueError, TypeError, IndexError):
            return OPERATION_TIMEOUT  # the command itself will say what is wrong
        return max(OPERATION_TIMEOUT, asked + OPERATION_MARGIN)

    async def _deadline_report(self, raw: str, request_id: str, deadline: float) -> tuple:
        """What to tell a caller whose command ran out of time."""
        try:
            _, _, tab, line, _, _ = self._parse_envelope(raw)
            tokens = shlex.split(line) or [""]
            verb, line = tokens[0], _recorded_line(line, tokens)
        except (ValueError, TypeError):
            tab, line, verb = None, raw, ""
        label = _tab_label(_key(tab))
        # Queued behind another command on the same tab: that one is what is
        # stuck, and this one never ran. That is "tab busy", exit 4.
        meta = getattr(self.browser, "_tab_meta", {}).get(_key(tab)) or {}
        mine = (meta.get("active_requests") or {}).get(request_id)
        ahead = [
            request for rid, request in (meta.get("active_requests") or {}).items()
            if rid != request_id and (mine is None or request["started_at"] <= mine["started_at"])
        ]
        if ahead:
            first = min(ahead, key=lambda request: request["started_at"])
            return 4, (
                f"tab '{label}' is still running an earlier command — {first['line']} "
                f"(by {first['caller'] or 'an anonymous caller'}, started "
                f"{_ago(time.time() - first['started_at'])}) — so `{line}` waited "
                f"{deadline:g}s and was cancelled without running.\n"
                f"Next: co browser tab ls   (who is running what)   ·   "
                f"or open your own tab: co browser tab open <name>   ·   "
                f"or start over: co browser close"
            )
        if (
            verb in preparation.LAUNCH_VERBS
            and getattr(self.browser, "_engine_mode", None) in ("onion", "auto")
            and self.browser.browser is None
        ):
            if getattr(self.browser, "_preparing_engine", False):
                # The page was never asked for: the time went on preparing the
                # paid browser, which on a first run is a one-time download.
                return 1, (
                    f"{verb} timed out after {deadline:g}s while WTF Browser was still being "
                    "prepared — on a first run that is the one-time browser download, which "
                    "carries on in the background.\n"
                    "Next: run the same command again in a minute or two"
                )
            return 1, (
                f"{verb} timed out after {deadline:g}s before WTF Browser opened or attached.\n"
                "Retry the command with WTF Browser visible and check for a connection approval prompt."
            )
        what = _WAITS_ON.get(verb, "the browser, which did not answer")
        note = await self._unanswered_note()
        if note is not None:
            return 1, (
                f"{verb or 'the command'} did not finish within {deadline:g}s — it was "
                f"waiting on {what}.\n"
                f"It was cancelled; tab '{label}' is free again.\n{note}"
            )
        return 1, (
            f"{verb or 'the command'} did not finish within {deadline:g}s — it was "
            f"waiting on {what}.\n"
            f"It was cancelled; tab '{label}' is free again.\n"
            f"Next: retry once that answers, or start over (logins are kept): "
            f"co browser close"
        )

    async def _cancel_operations(self, keep: str | None) -> None:
        """Cancel every running command except `keep`, before a whole-browser close.

        Close waited for every running command to finish first, and a command
        waiting on the Keychain never finishes — so `close` hung behind it.
        """
        operations = self.__dict__.setdefault("_operations", {})
        running = [work for rid, work in operations.items() if rid != keep and not work.done()]
        for work in running:
            work.cancel()
        if running:
            await asyncio.wait(running, timeout=CANCEL_GRACE)

    async def _dispatch_unbounded(
        self,
        raw: str,
        *,
        artifact_stager: ArtifactStager | None = None,
        request_id: str | None = None,
    ) -> tuple:
        """The request itself; dispatch_async bounds it."""
        try:
            caller, _caller_account, tab, line, raw_result, requested_engine = self._parse_envelope(raw)
            tokens = shlex.split(line)
        except (ValueError, TypeError) as exc:  # malformed envelope/quoting is the CLIENT's error
            return 2, f"unparseable request: {exc}"
        if not tokens:
            return 2, "empty request"
        # Not `getattr(..., False)`: a missing attribute here would skip the
        # gateway-health gate entirely, which is the wrong direction to fail
        # for the check that keeps an unproven browser from serving commands.
        if self._remote_egress and (
            self._gateway is None or not self._gateway.is_running
        ):
            return False, "EGRESS_GATEWAY_UNAVAILABLE"
        verb = tokens[0]
        old_client = tab is _OLD_CLIENT_TAB
        if old_client:
            tab = None
        if not _engine_agnostic(verb, tokens):
            conflict = await self._engine_conflict(requested_engine)
            if conflict is not None:
                return 6, conflict

        # -t targeting: each task drives its OWN tab. Unknown-tab is only an error for a
        # command that would DRIVE the tab — read-only/lifecycle verbs may name a tab that
        # is not registered yet (to inspect it, or `tab open` it).
        session = _key(tab)
        async with self._registry_lock:
            if session is not None and session not in self.browser._tab_meta and verb not in self.READONLY:
                return 3, await self._unknown_tab_async(session)
        self.browser._bind_session(session)

        if verb == "tab":  # tab lifecycle: open / ls / close
            return await self._tab_async(tokens[1:], caller)
        if verb == "status":  # read-only report; does not count as the last command
            return await self._status_async()
        if verb == "engine_status":  # protocol/diagnostic probe; no claim and no launch
            return await self._call_verb_async("engine_status", [])
        if verb in ("use", "switch"):  # removed: no server-side cursor, targeting is per-command
            # Two different things get called "switch", and answering only the
            # one we removed sent people away from the one they wanted.
            return False, (
                "use/switch removed — which tab a command means is per command:\n"
                "  co browser -t <tab> <verb>\n\n"
                "Looking for a page the site opened for itself?\n"
                "  co browser list_pages\n"
                "  co browser -t <tab> switch_page <index>"
            )
        if verb == "newtab":  # legacy spelling of `tab open` + go_to
            if session is not None:  # it allocates its OWN tab — a -t target would be ignored
                return 2, "newtab allocates its own tab and ignores -t — use:  co browser tab open <name>, then  co browser -t <name> go_to <url>"
            return await self._newtab_async(line, tokens, caller)
        if verb == "closetab":  # legacy spelling of `tab close`
            return await self._closetab_async(tokens[1:], caller)

        # `close` with no -t is a deliberate whole-browser shutdown (unguarded). `-t X close`
        # closes ONE tab and so must pass the same ownership guard as any destructive write.
        if verb == "close" and session is None:
            await self._cancel_operations(keep=request_id)
            return await self._call_verb_async("close", tokens[1:])

        # A command that would execute nothing must not acquire anything: reject an
        # unknown verb BEFORE the claim, or a typo would hold the tab for GUARD_WINDOW.
        if verb == "do":
            return 2, (
                'The do verb was removed. Upgrade this client and run: co browser -t <tab> "<instruction>"'
            )
        if verb == vault_fill.VERB and self._remote_egress:
            return False, vault_fill.OWN_BROWSER_ONLY
        if verb != vault_fill.VERB and not _is_verb(self.browser, verb):
            return False, (
                f"unknown command: {verb}\n"
                f"Run 'co browser help' to list functions, or "
                f"'co browser -t <tab> \"<instruction>\"' for natural language."
            )

        # A page command must name its tab (#2297): the main tab is no exception.
        if session is None and not _browser_wide(verb, tokens):
            return 2, (_OLD_CLIENT if old_client else _name_your_tab(verb, tokens))

        line = _recorded_line(line, tokens)
        # Every page-driving command (and a targeted close) claims its tab: a DIFFERENT
        # agent mid-task there fails loudly (exit 4) and is taught the tab lifecycle —
        # never silent interleaving on one page.
        # Preserve the authenticated transaction ID supplied by OIP. Legacy
        # in-process callers do not have one, so allocate it only for them.
        request_id = request_id or uuid.uuid4().hex
        async with self._registry_lock:
            meta = self._register_tab(session, caller)
            if session is not None:
                caller = _acting_as(meta, caller)
                if _held_by_other(meta, caller):
                    return 4, self._tab_busy(session, meta)
                self._stamp_claim(meta, caller, line)
            else:
                # Only a browser-wide command gets here without a tab (#2297). It
                # drives no page, so it claims nothing: a second agent's
                # `list_pages` is not "tab 'main' is in use".
                meta["last_line"], meta["last_at"] = line, time.time()
            meta.setdefault("active_requests", {})[request_id] = {
                "caller": caller,
                "line": line,
                "started_at": time.time(),
            }
            self.last_command = {"line": line, "at": time.time()}
        try:
            if verb == vault_fill.VERB:
                return await vault_fill.run(self.browser, tokens[1:], meta)
            ok, payload = await self._call_verb_async(
                verb,
                tokens[1:],
                raw_result=raw_result,
                artifact_stager=artifact_stager,
                request_id=request_id,
            )
            ok, payload = _result_code(verb, payload, tab) if ok is True else (ok, payload)
            return ok, self._with_reopen_note(session, payload)
        finally:
            async with self._registry_lock:
                active = meta.get("active_requests")
                if active is not None:
                    active.pop(request_id, None)
                    if not active:
                        meta.pop("active_requests", None)

    def _with_reopen_note(self, key, payload):
        """The reply, carrying the note about a tab whose page was reopened (#2884).

        The tab's page was recreated -- its browser restarted, or it sat idle
        and was closed to save memory -- and reopened by address. Whoever
        drives the tab is told once, on this reply, that in-page state (form
        input, scroll position, script state) did not come back.
        """
        take = getattr(self.browser, "_take_reopen_note", None)
        note = take(key) if callable(take) else None
        if not note:
            return payload
        if not isinstance(payload, str) or payload.startswith("data:image/"):
            # An image or a file: no room for words. The next reply says it.
            self.browser._reopen_notes[key] = note
            return payload
        return f"{transport.NOTE_MARK}{note}{transport.NOTE_MARK}{payload}"

    def _save_tabs_for_restart(self) -> None:
        """Keep the tab board of a browser that died, for the daemon after this one.

        A dead browser stops this daemon, and the next command starts a new
        one. Each agent's tab used to be gone with it ("no tab named ..."), so
        an agent mid-task lost its place for something it did not do (#2884).
        The board and each tab's address go in a file only this user can
        read; the next daemon takes them back and reopens each tab at its
        address on that tab's next command.
        """
        if self._remote_egress or self.browser is None:
            return
        ended = getattr(self.browser, "_paid_session_ended", None)
        if callable(ended) and ended():
            return  # "its tabs went with it" is what the caller was told
        keep = getattr(self.browser, "_keep_tabs_through_restart", None)
        if not callable(keep):
            return
        tabs = []
        for key, (meta, url) in keep().items():
            entry = {"name": _tab_label(key), "url": url}
            for field in _KEPT_TAB_FIELDS:
                value = meta.get(field)
                if isinstance(value, datetime):
                    value = value.isoformat()
                if isinstance(value, (str, int, float)):
                    entry[field] = value
            tabs.append(entry)
        if not tabs:
            return
        running = getattr(self.browser, "_running_engine", None)
        engine = running() if callable(running) else None
        path = Path(transport.tabs_path(self.sock_path))
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"saved_at": time.time(), "engine": engine, "tabs": tabs}, handle)

    def _adopt_saved_tabs(self) -> None:
        """Take back the tabs a daemon whose browser died left behind (#2884)."""
        path = Path(transport.tabs_path(self.sock_path))
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        finally:
            with contextlib.suppress(OSError):
                path.unlink()
        adopt = getattr(self.browser, "_adopt_tabs_after_restart", None)
        if self._remote_egress or not callable(adopt) or not isinstance(saved, dict):
            return
        if time.time() - float(saved.get("saved_at") or 0) > KEPT_TABS_FOR:
            return
        kept = {}
        for entry in saved.get("tabs") or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                continue
            meta = {field: entry[field] for field in _KEPT_TAB_FIELDS if field in entry}
            opened = meta.get("opened_at")
            try:
                meta["opened_at"] = datetime.fromisoformat(opened)
            except (TypeError, ValueError):
                meta["opened_at"] = datetime.now()
            kept[_key(entry["name"])] = (meta, str(entry.get("url") or ""))
        engine = saved.get("engine")
        adopt(kept, engine if isinstance(engine, str) else None)

    def _register_tab(self, key, caller: str) -> dict:
        """Return the tab's board entry, creating the shared main tab's on first use.

        The default who/purpose deliberately satisfies go_to's occupancy ceremony,
        which is the DIRECT-API declaration layer. Through the daemon, declaring
        happens at the tab layer instead (`tab open --who/--for`; bare main needs
        no ceremony, per docs). A named -t target was validated before this point."""
        return self.browser._tab_meta.setdefault(
            key, {"who": caller or "main",
                  # `who` is the CURRENT occupant — _stamp_claim reassigns it when a
                  # claim expires and someone else takes over. `opened_by` is who
                  # created the tab and is never reassigned: it is what "your tab"
                  # means. Anonymous callers cannot own anything, because two
                  # anonymous callers are indistinguishable.
                  "opened_by": caller or "",
                  "purpose": "shared main tab" if key is None else key,
                  "opened_at": datetime.now()}
        )

    def _stamp_claim(self, meta: dict, caller: str, line: str) -> None:
        """Record who is driving the tab right now. Only a NAMED caller holds a claim
        (two anonymous callers can't be told apart); each successful command refreshes
        it, so an active owner is never expired out from under a running task."""
        if caller:
            if meta.get("caller") != caller:
                meta["who"] = caller  # takeover after expiry: the board shows the current occupant
            meta["caller"], meta["claim_at"] = caller, time.time()
        meta["last_line"], meta["last_at"] = line, time.time()

    def _call_verb(self, verb: str, raw_args, raw_result: bool = False) -> tuple:
        """Synchronous compatibility bridge for pure dispatch tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._call_verb_async(verb, raw_args, raw_result))
        raise RuntimeError("await _call_verb_async() inside an event loop")

    def _launch_failed(self) -> bool:
        probe = getattr(self.browser, "_launch_failed", None)
        if callable(probe):
            return bool(probe())
        return (
            getattr(self.browser, "playwright", None) is not None
            and getattr(self.browser, "browser", None) is None
        )

    async def _call_verb_async(
        self,
        verb: str,
        raw_args,
        raw_result: bool = False,
        *,
        artifact_stager: ArtifactStager | None = None,
        request_id: str | None = None,
    ) -> tuple:
        """Match a verb to an async browser method and await its result."""
        method = getattr(self.browser, verb)
        params = list(inspect.signature(method).parameters.values())
        positional, kwargs = _split_tokens(raw_args, params)
        usage = f"usage: co browser {verb}{signature_str(method)}"

        param_by_name = {p.name: p for p in params}
        kw = {}
        try:
            args = [_coerce(v, params[i].annotation if i < len(params) else str)
                    for i, v in enumerate(positional)]
            for k, v in kwargs.items():
                ann = param_by_name[k].annotation if k in param_by_name else str
                kw[k] = v if v is True else _coerce(v, ann)
        except ValueError:
            # `wait abc` answered "could not convert string to float: 'abc'",
            # which names Python's conversion rather than the argument.
            wanted = [
                f"{p.name} is a number" for p in params
                if p.annotation in (int, float)
            ]
            return 2, (f"{verb}: {' and '.join(wanted) or 'an argument has the wrong type'}"
                       f" — got {' '.join(raw_args)!r}\n{usage}")
        try:
            # Checked before the call, so a wrong-argument call is a usage error
            # (exit 2) that shows the signature, and a TypeError raised inside a
            # function still reads as the bug it is.
            inspect.signature(method).bind(*args, **kw)
        except TypeError as exc:
            return 2, f"{verb}: {exc}\n{usage}"

        staged_path = None
        if artifact_stager is not None and verb == "take_screenshot":
            if positional or "path" in kw:
                return 2, (
                    "the screenshot destination belongs to the caller; use the local "
                    "output path option instead of sending a daemon path"
                )
            staged_path = artifact_stager.reserve(request_id or uuid.uuid4().hex)
            kw["path"] = str(staged_path)

        try:
            result = method(*args, **kw)
            if inspect.isawaitable(result):
                result = await result
        except Exception as exc:  # dispatch boundary: report to client as ERR
            if staged_path is not None:
                staged_path.unlink(missing_ok=True)
                with contextlib.suppress(OSError):
                    staged_path.parent.rmdir()
            if self._launch_failed():
                # Chrome aborted at startup: str(exc) is a huge patchright "Call log".
                # Keep the first line and point at the full log instead of dumping it.
                first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
                advice = launch_failure_advice(first, headless=self._headless)
                return False, (
                    f"{type(exc).__name__}: {first}\n"
                    f"Chrome failed to start. {advice}"
                )
            code = getattr(exc, "exit_code", None)
            if isinstance(code, int):
                return code, str(exc)  # a refusal that names its own exit code (usage: 2)
            if isinstance(exc, ImportError) or type(exc).__name__ == "PackageNotFoundError":
                stale = _stale_daemon_note()
                if stale is not None:
                    return False, f"{type(exc).__name__}: {exc}\n{stale}"
            key = getattr(self.browser, "_bound_session_key", lambda: None)()
            friendly = _driver_error_text(verb, exc, None if key is None else key)
            if friendly is not None:
                if type(exc).__name__ == "TimeoutError":
                    note = await self._unanswered_note()
                    if note is not None:
                        friendly = friendly.split("\nNext:", 1)[0] + "\n" + note
                return False, friendly
            # On wrong arguments, show the expected signature so an agent can self-correct.
            hint = f"\nusage: {verb}{signature_str(method)}" if isinstance(exc, TypeError) else ""
            if type(exc) is ValueError:
                # Our own refusals are written as sentences with a Next step;
                # "ValueError: " in front of one read as a crash. Other classes
                # keep their names: TargetClosedError is what the health check
                # reads, and a real crash should look like one. (Timeouts and
                # driver errors are rewritten above; _should_stop reads the
                # "<verb> timed out" form.)
                return False, f"{exc}{hint}"
            return False, f"{type(exc).__name__}: {exc}{hint}"

        if staged_path is not None and staged_path.is_file():
            return True, artifact_stager.adopt(
                staged_path,
                proposed_name=f"screenshot-{(request_id or uuid.uuid4().hex)[:12]}.png",
                media_type="image/png",
                request_id=request_id or uuid.uuid4().hex,
            )
        if staged_path is not None:
            with contextlib.suppress(OSError):
                staged_path.parent.rmdir()

        payload = _stringify(result)
        if payload.startswith("data:image/") and not raw_result:
            # A human at the shell doesn't want a base64 blob — the image is on disk.
            # The client-side NL agent asks for raw results so vision still gets the data URL.
            return True, f"Screenshot saved to: {self.browser.last_screenshot_path}"
        return True, payload

    def _status(self) -> tuple:
        """Synchronous compatibility bridge for status tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._status_async())
        raise RuntimeError("await _status_async() inside an event loop")

    async def _probe_alive(self):
        """True or False from a round trip to the browser, or None for no answer.

        None means the browser did not answer within LIVENESS_TIMEOUT. Callers
        must read it as "unknown", not "dead": a Chrome whose cookie store waits
        on the Keychain is alive, and tearing it down would lose the session.

        One round trip is shared by everyone asking. Without that, each command
        added another cookie read to the queue in front of a Chrome that was not
        answering the first one.
        """
        probe = getattr(self.browser, "is_alive", None)
        if probe is None:
            probe = getattr(self.browser, "_context_is_alive", None)
        if probe is None:
            return False
        task = getattr(self, "_alive_probe", None)  # tests build daemons with __new__
        if task is None or task.done():
            result = probe()
            if not inspect.isawaitable(result):
                return bool(result)
            task = self._alive_probe = asyncio.ensure_future(result)
        try:
            return bool(await asyncio.wait_for(asyncio.shield(task), LIVENESS_TIMEOUT))
        except asyncio.TimeoutError:
            return None

    async def _unanswered_note(self) -> str | None:
        """On macOS, what to say when a browser that is open fails the liveness round trip."""
        if platform.system() != "Darwin" or getattr(self.browser, "browser", None) is None:
            return None
        if await self._probe_alive() is not None:
            return None
        return _UNANSWERED_ON_MAC

    async def _browser_is_alive(self) -> bool:
        """Liveness where a caller needs a yes or no: no answer counts as alive."""
        return await self._probe_alive() is not False

    async def _browser_tab_status(self) -> str:
        result = self.browser.tab_status()
        return await result if inspect.isawaitable(result) else result

    async def _status_async(self) -> tuple:
        """Report browser state, the last command, and the tab board."""
        # Status is what someone runs when things are stuck, so no step of it
        # may wait forever: in 1.8.8b7 it hung 4.5 minutes on the same cookie
        # read that was starving the connection slots.
        alive = await self._probe_alive()
        if alive is None:
            open_state = (
                f"open, but Chrome did not answer a liveness check within "
                f"{LIVENESS_TIMEOUT:g}s (it reads the cookie store, which on macOS "
                "can wait on a Keychain prompt) — commands may be slow or stuck"
            )
        else:
            open_state = "open" if alive else "not open"
        headless = str(getattr(self.browser, "_headless", False)).lower()
        lines = [f"Browser: {open_state} · headless={headless} · targeting is per-command (-t <tab> on every page command)"]
        stale = _stale_daemon_note()
        lines.append(f"Daemon: pid {os.getpid()} · co {DAEMON_CO_VERSION}"
                     + ("" if stale is None else f"\n⚠ {stale}"))
        engine_status = getattr(self.browser, "engine_status", None)
        try:
            engine = engine_status() if callable(engine_status) else {
                "requested_engine": "auto",
                "resolved_engine": None,
                "reason": "not_started",
                "artifact_id": None,
            }
            if inspect.isawaitable(engine):
                engine = await asyncio.wait_for(engine, STATUS_STEP_TIMEOUT)
        except Exception:
            # Status is the diagnostic path. A broken optional paid client must
            # be reported as unresolved, not take the whole report down.
            engine = {
                "requested_engine": getattr(self.browser, "_engine_mode", "auto"),
                "resolved_engine": None,
                "reason": "status_unavailable",
                "artifact_id": None,
            }
        # The paid engine charges per interval the moment a command uses it —
        # like tokens, no confirmation. So the price and the live session ride
        # here in status, which is where an operator looks to see what a running
        # browser is doing and costing.
        price = engine.get("interval_usd")
        cost = (
            f" · {engine['price']}"
            if engine.get("price")
            else f" · ${price:.3f}/interval"
            if isinstance(price, (int, float))
            else ""
        )
        session = (
            f" · paid session {engine['paid_session_id']}"
            if engine.get("paid_session_id")
            else ""
        )
        preparing = (engine["requested_engine"] != "system"
                     and getattr(self.browser, "_preparing_engine", False))
        if preparing:
            engine = dict(engine, resolved_engine="preparing", reason="preparing_wtf")
        lines.append(
            "Engine: "
            f"requested={engine['requested_engine']} · "
            f"resolved={engine['resolved_engine'] or 'not-started'} · "
            f"reason={engine['reason']}"
            + (f" · artifact={engine['artifact_id']}" if engine.get("artifact_id") else "")
            + cost
            + session
            + (f" · ended={engine['terminal_reason']}" if engine.get("terminal_reason") else "")
        )
        if not getattr(self, "_remote_egress", False) and isinstance(self.browser, AsyncBrowserCore):
            lines.append(self.browser._profile_status())
        # Surface stealth-driver health here so a misconfigured driver (webdriver leak) is
        # visible where users look for browser state, not only in `co doctor`.
        try:
            stealth, version, detail = driver_stealth_status()
        except Exception as exc:  # e.g. the driver's metadata vanished under a stale daemon
            stealth, version, detail = "missing", "", f"could not be read ({type(exc).__name__}: {exc})"
        mark = {"ok": "✓", "broken": "✗", "missing": "○"}[stealth]
        lines.append(f"Stealth driver: {mark} patchright {version} — {detail}".rstrip(" —"))
        # That line is about the PACKAGE. On a deployed agent it read ✓ while
        # every page command answered "Executable doesn't exist at
        # .../chromium-1228/chrome-linux64/chrome", so the one thing that has to
        # be true before anything works was the one thing not reported.
        # A paid resolution runs the downloaded artifact, not the driver's
        # default install. Reporting the default here said "/usr/bin/google-chrome"
        # while every page was served by a Chromium under .onionwright/runtimes,
        # which is the wrong answer to the one question this line exists for.
        binary = engine.get("executable")
        if not binary and not preparing:
            try:
                # The fallback starts Patchright's synchronous driver. Running it
                # on this event loop raises and falsely reports Chromium missing.
                binary = await asyncio.wait_for(
                    asyncio.to_thread(installed_browser_path), STATUS_STEP_TIMEOUT
                )
            except Exception:
                binary = None  # status is what you run when things are broken
        if preparing:
            lines.append("Browser binary: Preparing WTF Browser. A first download can take several minutes.")
        else:
            lines.append(f"Browser binary: ✓ {binary}" if binary else
                         "Browser binary: ✗ none installed — run: patchright install chromium")
        app_line = browser_engine.applications_app_line(
            engine.get("executable"), browser_engine.APPLICATIONS,
            running=alive is True and not preparing,
        )
        if app_line:
            lines.append(app_line)
        # "Last command" alone cannot say whether that command is still running,
        # which is the question a caller choosing between waiting and restarting has.
        running = [f'"{_short_line(request["line"])}" on tab {_tab_label(key)}, '
                   f'running {_fmt_duration(time.time() - request["started_at"])}'
                   for key, meta in getattr(self.browser, "_tab_meta", {}).items()
                   for request in (meta.get("active_requests") or {}).values()]
        if running:
            lines.append("Busy: " + "; ".join(running))
        idle = "" if running else "Idle. "
        if self.last_command:
            lines.append(f'{idle}Last command: "{self.last_command["line"]}" · {_ago(time.time() - self.last_command["at"])}')
        else:
            lines.append(f"{idle}Last command: (none yet)")
        lines.append("")
        try:
            lines.append(
                await asyncio.wait_for(self._browser_tab_status(), STATUS_STEP_TIMEOUT)
            )
        except asyncio.TimeoutError:
            # The board waits for the tab locks; a command that is itself stuck
            # holds one. Say so rather than inherit its wait.
            lines.append(
                f"Tabs: not read — the tab board waited {STATUS_STEP_TIMEOUT:g}s for a "
                "command that is still running to let go of its tab"
            )
        return True, "\n".join(lines)

    def _tab(self, args, caller: str = "") -> tuple:
        """Synchronous compatibility bridge for tab lifecycle tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._tab_async(args, caller))
        raise RuntimeError("await _tab_async() inside an event loop")

    async def _tab_async(self, args, caller: str = "") -> tuple:
        """Tab lifecycle: open/list/close with atomic registry transitions."""
        if not args:
            return 2, self._tab_usage()
        action, rest = args[0], args[1:]
        if action == "open":
            async with self._registry_lock:
                return self._tab_open(rest, caller)
        if action in ("ls", "list"):
            await self._reap_abandoned_tabs()
            if "--json" in rest:
                async with self._registry_lock:
                    board = [
                        {
                            "tab": _tab_label(k),
                            **{
                                field: m.get(field)
                                for field in ("who", "purpose", "last_line", "last_at")
                            },
                            "active_requests": [
                                {"request_id": request_id, **request}
                                for request_id, request in m.get(
                                    "active_requests", {}
                                ).items()
                            ],
                        }
                        for k, m in self.browser._tab_meta.items()
                    ]
                return True, json.dumps(board)
            return await self._status_async()
        if action == "close":
            return await self._closetab_async(rest, caller)
        return 2, self._tab_usage()

    def _tab_open(self, rest, caller: str = "") -> tuple:
        """Register a named tab (page is created lazily on its first command). Prints ONLY the name."""
        name, who, purpose, needs = "", "", "", ""
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok in ("--who", "--for", "--needs") and i + 1 < len(rest):
                i += 1
                if tok == "--who":
                    who = rest[i]
                elif tok == "--needs":
                    needs = rest[i]
                else:
                    purpose = rest[i]
            elif tok.startswith("--who="):
                who = tok.split("=", 1)[1]
            elif tok.startswith("--for="):
                purpose = tok.split("=", 1)[1]
            elif tok.startswith("--needs="):
                needs = tok.split("=", 1)[1]
            elif not tok.startswith("-") and not name:
                name = tok
            i += 1
        if not who.strip() or not purpose.strip():
            # Both are required (#2297): --who is how other agents see whose tab
            # it is, and the guard keeps them out of it; --for says what it is for.
            shown = name or "my-tab"
            return 2, (
                "tab open needs --who and --for, so other agents on this browser see\n"
                "whose tab it is and what it is for:\n"
                f"  co browser tab open {shown} --who <your-name> --for \"<what you are doing>\""
            )
        # The opener's identity for the guard: the CO_WHO it sent, else --who.
        opener = caller or who.strip()
        if not name:  # auto-name only when none given; guarantee it is fresh
            while f"t-{self._next_tab}" in self.browser._tab_meta:
                self._next_tab += 1
            name = f"t-{self._next_tab}"
            self._next_tab += 1
        if _key(name) is None:
            return 2, (
                "'main' is not a tab you can open: every agent names a tab of its own.\n"
                f"  co browser tab open my-tab --who {who.strip()} --for {shlex.quote(purpose.strip())}"
            )
        existing = self.browser._tab_meta.get(name)
        if existing is not None:
            if not _held_by_other(existing, opener):
                # yours, or the previous owner's claim has expired → (re)claim the name
                existing.update(who=who, purpose=purpose,
                                caller=opener, claim_at=time.time(),
                                needs_until=time.time() + _parse_duration(needs) if needs else 0)
                if existing.get("opened_by") != opener:
                    existing["opened_by"] = opener
                return True, name
            # A DIFFERENT agent is mid-task under this name: sharing would collide.
            return 4, self._tab_busy(name, existing, who=who, purpose=purpose)
        self.browser._tab_meta[name] = {
            "who": who, "purpose": purpose,
            "opened_by": opener,
            "opened_at": datetime.now(), "caller": opener, "claim_at": time.time(),
            # How long the opener says it needs the tab. Other agents leave it
            # alone until then, and may clean it up afterwards.
            "needs_until": time.time() + _parse_duration(needs) if needs else 0,
        }
        return True, name

    def _tab_usage(self) -> str:
        return (
            "usage: co browser tab open [NAME] [--who <agent>] [--for \"<purpose>\"] [--needs 10m]\n"
            "       co browser tab ls [--json]                                        # who runs where\n"
            "       co browser tab close <NAME>                                       # release when done\n"
            "then target your tab on EVERY command, including quoted tasks:\n"
            "       co browser -t <NAME> <verb> [args]\n\n"
            "--needs is your estimate of how long you will hold the tab (30s / 10m / 2h).\n"
            "Other agents leave it alone until then, and may close it afterwards — an\n"
            "estimate that ran out with the tab still open reads as 'crashed', not 'busy'.\n"
            "Without it, 120s of silence is enough for another agent to take the tab."
        )

    def _tab_busy(self, key, meta, who: str = "", purpose: str = "") -> str:
        """Error-as-documentation: another agent owns this tab right now — get your own."""
        holder = meta.get("who") or meta.get("caller") or "someone"
        ago = _ago(time.time() - (meta.get("claim_at") or meta.get("last_at") or time.time()))
        left = _declared_hold(meta)
        window = (f" · declared for {_fmt_duration(left)} more" if left
                  else "")
        # The line is already shell-quoted; wrapping it in quotes of our own
        # made `"go_to 'data:…'"`, and a tab opened but not yet used showed `last: ""`.
        last = _short_line(meta.get("last_line") or "")
        doing = f"last: {last} · {ago}" if last else f"claimed {ago}, no command yet"
        mine = self._free_name(f"{_tab_label(key)}-{who}" if who else "my-tab")
        who_arg = shlex.quote(who) if who else "<your-name>"
        for_arg = shlex.quote(purpose) if purpose else '"<what you are doing>"'
        return (
            f"tab '{_tab_label(key)}' is in use by {holder} — {doing}{window}\n\n"
            f"You are a second agent on this browser. Two agents cannot share one tab.\n"
            f"Run your task in your own tab — three commands:\n"
            f"  1. co browser tab open {mine} --who {who_arg} --for {for_arg}\n"
            f"  2. co browser -t {mine} <verb> [args]      # add -t {mine} to EVERY command, including quoted tasks\n"
            f"  3. co browser tab close {mine}             # when your task is done\n\n"
            f"see who owns what:  co browser tab ls"
        )

    def _free_name(self, base: str) -> str:
        """A tab name nobody holds, for a ready-to-run command."""
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", base).strip("-") or "my-tab"
        name, n = base, 2
        while name in self.browser._tab_meta:
            name, n = f"{base}-{n}", n + 1
        return name

    async def _reap_abandoned_tabs(self) -> None:
        """Close tabs whose opener never came back. Runs before tab listings.

        Owner-only closing means a crashed agent's tab would otherwise live as
        long as the daemon. This is the only path that closes someone else's
        tab, so it is deliberately hard to trigger: no live claim, and untouched
        for ABANDONED_AFTER (3 days). Every reclamation is logged, so the first
        person surprised by one can find out why.
        """
        async with self._registry_lock:
            now = time.time()
            for key, meta in list(self.browser._tab_meta.items()):
                if key is None:  # main is shared and never reaped
                    continue
                if _held_by_other(meta, ""):  # someone is actively driving it
                    continue
                last = meta.get("last_at") or meta.get("claim_at")
                if not last or now - last < ABANDONED_AFTER:
                    continue
                owner = meta.get("opened_by") or meta.get("who") or "unknown"
                result = self.browser.close_tab(_tab_label(key))
                if inspect.isawaitable(result):
                    await result
                print(
                    f"[reap] closed tab '{_tab_label(key)}' opened by {owner} — "
                    f"idle {_ago(now - last)}",
                    file=sys.stderr,
                    flush=True,
                )

    def _tab_not_yours(self, key, owner: str) -> str:
        """Error-as-documentation: you may close your own tabs, not other agents'."""
        return (
            f"tab '{_tab_label(key)}' was opened by {owner}, not you — only its "
            f"opener closes it.\n\n"
            f"This does not expire. An idle tab is not an abandoned one: the agent "
            f"that opened it may be waiting on a login, a long page, or a human.\n"
            f"Close your own tabs when your task ends; leave other agents' alone.\n\n"
            f"see who owns what:  co browser tab ls"
        )

    def _unknown_tab(self, name: str) -> str:
        """Error-as-documentation: list what exists and teach the full tab lifecycle."""
        return (
            f"no tab named '{name}'\n\n"
            f"{self.browser.tab_status()}\n\n"
            f"create it first:  co browser tab open {name} --who <your-name> --for \"<one-line purpose>\"\n"
            f"then target it on every command, including quoted tasks:\n"
            f"                  co browser -t {name} <verb> [args]\n"
            f"when finished:    co browser tab close {name}"
        )

    async def _board_or_note(self) -> str:
        """The tab board, or a note saying why it could not be read in time.

        The board waits for tab locks, and a stuck command holds one; an error
        message that waited on it inherited the stuck command's wait.
        """
        try:
            return await asyncio.wait_for(self._browser_tab_status(), STATUS_STEP_TIMEOUT)
        except asyncio.TimeoutError:
            return ("Tabs: not read — a command that is still running holds its tab. "
                    "co browser tab ls --json lists what is running")

    async def _unknown_tab_async(self, name: str) -> str:
        board = await self._board_or_note()
        return (
            f"no tab named '{name}'\n\n"
            f"{board}\n\n"
            f"create it first:  co browser tab open {name} --who <your-name> --for \"<one-line purpose>\"\n"
            f"then target it on every command, including quoted tasks:\n"
            f"                  co browser -t {name} <verb> [args]\n"
            f"when finished:    co browser tab close {name}"
        )

    def _newtab(self, line, tokens, caller: str = "") -> tuple:
        """Synchronous compatibility bridge for the legacy newtab tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._newtab_async(line, tokens, caller))
        raise RuntimeError("await _newtab_async() inside an event loop")

    async def _newtab_async(self, line, tokens, caller: str = "") -> tuple:
        """Register and occupy a fresh tab without changing bare targeting."""
        # A numeric id can collide with a NAME someone registered via `tab open` —
        # skip taken keys or this would occupy another agent's live tab.
        async with self._registry_lock:
            while str(self._next_tab) in self.browser._tab_meta:
                self._next_tab += 1
            key = str(self._next_tab)
            self._next_tab += 1
            self.browser._bind_session(key)
            self.last_command = {"line": line, "at": time.time()}
            ok, payload = await self._call_verb_async("newtab", tokens[1:])
            if not ok:
                return False, payload
            meta = self.browser._tab_meta.get(key)
            if meta is not None and caller:
                meta["caller"], meta["claim_at"] = caller, time.time()
            return True, f"[tab {key}] {payload}"

    def _closetab(self, args, caller: str = "") -> tuple:
        """Synchronous compatibility bridge for close-tab tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._closetab_async(args, caller))
        raise RuntimeError("await _closetab_async() inside an event loop")

    async def _close_task_async(self, args, caller: str) -> tuple:
        """`tab close --for "<purpose>" [--who <agent>]`: every tab one agent opened for one task."""
        flags = {"--for": "", "--who": ""}
        words = iter(args)
        for word in words:
            flag, given, value = word.partition("=")
            if flag not in flags:
                return 2, ('usage: co browser tab close <tab>\n'
                           '   or: co browser tab close --for "<purpose>" [--who <agent>]   every tab of one task')
            flags[flag] = value if given else next(words, "")
        purpose, who = flags["--for"], flags["--who"] or caller
        tabs = {key: meta for key, meta in self.browser._tab_meta.items()
                if key is not None and meta.get("purpose") == purpose
                and (not who or who in (meta.get("opened_by"), meta.get("who")))}
        if not tabs:
            return 3, (f"{who or 'nobody'} has no tab open for {purpose!r} — nothing to close.\n"
                       f"Next: co browser tab ls   (who has which tab, and for what)")
        owners = sorted({meta.get("who") for meta in tabs.values()})
        if len(owners) > 1:
            # Two agents can be on the same task. Each closes its own half.
            return 2, (f"{', '.join(owners)} each have tabs for {purpose!r}. Say whose to close:\n"
                       f"  co browser tab close --for {shlex.quote(purpose)} --who {shlex.quote(owners[0])}")
        for name, meta in tabs.items():
            # --who names the opener, so it acts for them where CO_WHO is not set.
            # A tab another agent has since taken over is still refused.
            acting = caller or (who and meta.get("opened_by") or "")
            ok, message = await self._closetab_async([name], acting)
            if ok is not True:
                return ok, message
        return True, f"Closed {len(tabs)} tab(s) for {purpose!r}: {', '.join(tabs)}"

    async def _closetab_async(self, args, caller: str = "") -> tuple:
        """Close one tab atomically with respect to claim admission."""
        if not args:
            return 2, "usage: co browser tab close <tab>   (a name from `co browser tab ls`)"
        if args[0].startswith("--"):
            return await self._close_task_async(args, caller)
        target = args[0]
        key = _key(target)
        async with self._registry_lock:
            meta = self.browser._tab_meta.get(key)
            if key not in self.browser._pages and meta is None:
                if key is None:  # main always exists conceptually; nothing to release is fine
                    return True, "main is already free — nothing to close."
                # Not the unknown-tab text every other verb gets: "create it
                # first: tab open Y" is the wrong advice to someone closing Y.
                return 3, (f"no tab named '{target}' — nothing to close.\n\n"
                           f"{await self._board_or_note()}")
            # Closing someone else's tab is fine once the time they asked for has
            # passed — every agent here is cooperative, and a declaration that
            # elapsed with the tab still open means its owner is gone, not busy.
            # Before that, refuse: 120s of silence is not evidence a task ended.
            if meta and key is not None:
                caller = _acting_as(meta, caller)
            if meta and _held_by_other(meta, caller):
                return 4, self._tab_busy(key, meta)
            # What the person typed, not the legacy verb it is routed through.
            self.last_command = {"line": "tab close " + shlex.quote(target), "at": time.time()}
            # close_tab releases the page, registration/claim, and remembered URL.
            result = self.browser.close_tab(_tab_label(key))
            message = await result if inspect.isawaitable(result) else result
            if message == "Tab closed":  # the same news twice read as a stutter
                return True, f"Closed tab {_tab_label(key)}."
            return True, f"Closed tab {_tab_label(key)}. {message}"

    def serve(self):
        """Own one event loop for the daemon's complete lifetime."""
        asyncio.run(self.serve_async())

    async def serve_async(self):
        self._loop = asyncio.get_running_loop()
        self._loop.set_exception_handler(_quiet_closed_targets)
        try:
            # Bind before preparing the runtime, not after. `_bind` takes the
            # singleton lock and a loser exits there; preparing first meant a
            # loser had already written proxy-auth.json (its path derives from
            # the shared profile) and started a gateway, and its
            # `finally: _shutdown_async()` then removed the *winner's* live
            # credential on the way out — a silent, unattributable 407 for the
            # daemon that actually owns the socket.
            self._bind()
            await self._prepare_runtime()
            self._adopt_saved_tabs()
            atexit.register(self._cleanup)
            if threading.current_thread() is threading.main_thread():
                with contextlib.suppress(NotImplementedError, RuntimeError):
                    self._loop.add_signal_handler(signal.SIGTERM, self._begin_shutdown)
            if transport.IS_WINDOWS:
                self._transport_pool = ThreadPoolExecutor(
                    max_workers=WINDOWS_TRANSPORT_WORKERS,
                    thread_name_prefix="browser-transport",
                )
                await self._serve_windows()
            else:
                raw_listener = self._srv
                self._srv = await asyncio.start_unix_server(
                    self._accept_posix_client,
                    sock=raw_listener,
                    limit=MAX_REQUEST_BYTES + 1,
                    backlog=MAX_IN_FLIGHT,
                )
                await self._srv.serve_forever()
        except asyncio.CancelledError:
            if not self._closing:
                raise
        except OSError:
            if not self._closing:
                raise
        finally:
            await self._shutdown_async()

    async def _prepare_runtime(self) -> None:
        """Start private network authority before exposing the daemon endpoint."""
        if not self._remote_egress:
            return
        if self._gateway is not None or self.browser is not None:
            if (
                self._gateway is not None
                and self.browser is not None
                and self._gateway.is_running
            ):
                return
            raise RuntimeError("private browser runtime is only prepared once")
        from connectonion.network.host.egress_gateway import EgressGateway
        from connectonion.network.host.private_browser_runtime import (
            load_shared_proxy_file,
            proxy_auth_path_for_profile,
            remote_browser_launch_policy,
            remove_proxy_auth_file,
            write_proxy_auth_file,
        )
        from connectonion.network.proxy_egress import shared_egress_gateway

        gateway = (
            self._gateway_factory()
            if self._gateway_factory is not None
            else (
                shared_egress_gateway(load_shared_proxy_file(self._shared_proxy_path))
                if self._shared_proxy_path is not None
                else EgressGateway()
            )
        )
        endpoint = await gateway.start()
        proxy_auth_path = proxy_auth_path_for_profile(self._profile_dir)
        try:
            write_proxy_auth_file(proxy_auth_path, endpoint)
            policy = remote_browser_launch_policy(
                self._profile_dir,
                endpoint,
                proxy_auth_path,
            )
            browser = self._browser_factory(
                headless=self._headless,
                engine_mode=self.engine_mode,
                launch_policy=policy,
                egress_gateway=gateway,
            )
        except BaseException:
            remove_proxy_auth_file(proxy_auth_path)
            await gateway.stop()
            raise
        self._gateway = gateway
        self._proxy_auth_path = proxy_auth_path
        self.browser = browser

    def _accept_posix_client(self, reader, writer) -> None:
        """Admit at most ``MAX_IN_FLIGHT`` clients; answer the excess "busy"."""
        if self._closing or len(self._shed_tasks) >= MAX_IN_FLIGHT:
            writer.transport.abort()
            return
        if len(self._client_tasks) >= MAX_IN_FLIGHT:
            # Dropping the connection read, on the client, as "the daemon closed
            # or rejected the OIP stream — restart it", which sent people to
            # restart a daemon that was merely full. The docs promise a busy
            # answer; a shed client gets one, without taking a slot.
            task = asyncio.create_task(self._answer_busy(reader, writer))
            self._shed_tasks.add(task)
            task.add_done_callback(self._shed_tasks.discard)
            return
        task = asyncio.create_task(self._handle_posix_client(reader, writer))
        self._track_client(task)

    async def _answer_busy(self, reader, writer) -> None:
        """Read the refused request (briefly) so the reply can name it, then say busy."""
        request_id = ""
        legacy = False
        try:
            prefix = await asyncio.wait_for(reader.readexactly(4), SHED_READ_TIMEOUT)
            if prefix == OIP_MAGIC:
                header = await asyncio.wait_for(reader.readexactly(4), SHED_READ_TIMEOUT)
                size = frame_size_from_header(prefix + header)
                body = await asyncio.wait_for(reader.readexactly(size), SHED_READ_TIMEOUT)
                envelope = decode_frame(prefix + header + body)
                request_id = envelope.request_id
                reserved = self.__dict__.setdefault("_reserved_tasks", set())
                if self._always_answered(envelope) and len(reserved) < RESERVED_SLOTS:
                    # `close` and `status` are how a person gets out of a full
                    # daemon; answering them "busy" left no way out but kill.
                    task = asyncio.current_task()
                    self._shed_tasks.discard(task)
                    reserved.add(task)
                    task.add_done_callback(reserved.discard)
                    await self._handle_posix_client(reader, writer, request=envelope)
                    return
            else:
                legacy = True
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ProtocolError, ValueError):
            pass  # still answer: a client that never finished speaking gets the busy frame
        try:
            if legacy:
                writer.write(self._reply_bytes(1, BUSY_MESSAGE))
            else:
                writer.write(encode_frame(oip_wire.Envelope(
                    protocol_version=OIP_VERSION,
                    request_id=request_id or uuid.uuid4().hex,
                    failure=oip_wire.ProtocolFailure(code="BUSY", message=BUSY_MESSAGE),
                )))
            await asyncio.wait_for(writer.drain(), SHED_READ_TIMEOUT)
        except (asyncio.TimeoutError, OSError):
            pass  # the client left first; there is nobody to tell
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    def _track_client(self, task: asyncio.Task) -> None:
        self._client_tasks.add(task)
        task.add_done_callback(self._client_done)

    def _client_done(self, task: asyncio.Task) -> None:
        self._client_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            print(f"browser client task failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    async def _read_posix_request(self, reader):
        deadline = asyncio.get_running_loop().time() + REQUEST_TIMEOUT
        try:
            prefix = await asyncio.wait_for(
                reader.readexactly(4), timeout=REQUEST_TIMEOUT
            )
        except asyncio.TimeoutError as exc:
            raise TimeoutError("request timed out") from exc
        except asyncio.IncompleteReadError as exc:
            return exc.partial.decode().strip()
        if prefix == OIP_MAGIC:
            try:
                length_bytes = await asyncio.wait_for(
                    reader.readexactly(4), timeout=REQUEST_TIMEOUT
                )
                size = frame_size_from_header(prefix + length_bytes)
                payload = await asyncio.wait_for(
                    reader.readexactly(size), timeout=REQUEST_TIMEOUT
                )
            except asyncio.IncompleteReadError as exc:
                raise ProtocolError("peer closed during an OIP frame") from exc
            except asyncio.TimeoutError as exc:
                raise TimeoutError("request timed out") from exc
            return decode_frame(prefix + length_bytes + payload)

        chunks = [prefix]
        size = len(prefix)
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError("request timed out")
            try:
                chunk = await asyncio.wait_for(reader.read(65536), timeout=remaining)
            except asyncio.TimeoutError as exc:
                raise TimeoutError("request timed out") from exc
            if not chunk:
                return b"".join(chunks).decode().strip()
            size += len(chunk)
            if size > MAX_REQUEST_BYTES:
                raise ValueError(
                    f"request exceeds the {MAX_REQUEST_BYTES}-byte limit"
                )
            chunks.append(chunk)

    async def _handle_posix_client(self, reader, writer, request=None) -> None:
        """Serve one connection; `request` is given when it was already read (reserved slot)."""
        answered = None  # (ok, payload) once a reply went out
        try:
            if request is None:
                request = ""
                request = await self._read_posix_request(reader)
            if isinstance(request, oip_wire.Envelope):
                async def send_frame(frame):
                    writer.write(encode_frame(frame))
                    await asyncio.wait_for(writer.drain(), timeout=REPLY_TIMEOUT)

                async def receive_frame():
                    return await asyncio.wait_for(
                        read_async_frame(reader), timeout=REQUEST_TIMEOUT
                    )

                async def client_gone():
                    # An OIP client sends nothing between its command and the
                    # reply, and never half-closes, so EOF here means it is gone
                    # (killed, or timed out and hung up). The transport keeps
                    # reading while nobody awaits the reader, so this sees it.
                    while not reader.at_eof() and reader.exception() is None:
                        await asyncio.sleep(DISCONNECT_POLL)

                answered = await self._serve_oip_command(
                    request, send_frame, receive_frame, client_gone=client_gone
                )
            else:
                ok, payload = await self._dispatch_boundary(request)
                writer.write(self._reply_bytes(ok, payload))
                await asyncio.wait_for(writer.drain(), timeout=REPLY_TIMEOUT)
                answered = (ok, payload)
        except (
            BrokenPipeError,
            ConnectionResetError,
            TimeoutError,
            asyncio.TimeoutError,
        ):
            preview = request[:80] if isinstance(request, str) else request.request_id
            print(f"client vanished before reply: {preview!r}", file=sys.stderr)
        except ValueError as exc:
            with contextlib.suppress(
                BrokenPipeError,
                ConnectionResetError,
                TimeoutError,
                asyncio.TimeoutError,
            ):
                writer.write(self._reply_bytes(2, str(exc)))
                await asyncio.wait_for(writer.drain(), timeout=REPLY_TIMEOUT)
        finally:
            writer.close()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await writer.wait_closed()
        if answered is not None:
            self._check_health_later(*answered)

    async def _serve_windows(self) -> None:
        slots = asyncio.Semaphore(MAX_IN_FLIGHT)
        while not self._closing:
            await slots.acquire()
            try:
                conn = await self._transport_call(self._accept)
            except OSError:
                slots.release()
                if self._closing:
                    return
                raise
            if conn is None:
                slots.release()
                continue
            # Listener.close() does not interrupt an already-blocked Windows
            # named-pipe accept. Shutdown authenticates one internal connection
            # to wake it; discard that sentinel instead of starting a request
            # reader that would keep the transport pool alive for 120 seconds.
            if self._closing:
                conn.close()
                slots.release()
                return
            task = asyncio.create_task(self._handle_windows_client(conn, slots))
            self._track_client(task)

    async def _transport_call(self, fn):
        return await asyncio.get_running_loop().run_in_executor(
            self._transport_pool, fn
        )

    async def _handle_windows_client(self, conn, slots) -> None:
        request = ""
        answered = None  # (ok, payload) once a reply went out
        try:
            request = await self._transport_call(lambda: self._read_request(conn))
            if request is None:
                return
            if isinstance(request, oip_wire.Envelope):
                async def send_frame(frame):
                    await self._transport_call(
                        lambda: self._send_reply(conn, encode_frame(frame))
                    )

                async def receive_frame():
                    data = await self._transport_call(
                        lambda: transport.bounded_io(
                            conn,
                            lambda: conn.recv_bytes(),
                            REQUEST_TIMEOUT,
                        )
                    )
                    return decode_frame(data)

                answered = await self._serve_oip_command(request, send_frame, receive_frame)
            else:
                if len(request.encode()) > MAX_REQUEST_BYTES:
                    ok, payload = 2, f"request exceeds the {MAX_REQUEST_BYTES}-byte limit"
                else:
                    ok, payload = await self._dispatch_boundary(request)
                await self._transport_call(
                    lambda: self._send_reply(conn, self._reply_bytes(ok, payload))
                )
                answered = (ok, payload)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, EOFError):
            preview = request[:80] if isinstance(request, str) else request.request_id
            print(f"client vanished before reply: {preview!r}", file=sys.stderr)
        except ValueError as exc:
            message = str(exc)
            with contextlib.suppress(
                BrokenPipeError, ConnectionResetError, TimeoutError, EOFError
            ):
                await self._transport_call(
                    lambda: self._send_reply(conn, self._reply_bytes(2, message))
                )
        finally:
            try:
                conn.close()
            finally:
                slots.release()
        if answered is not None:
            self._check_health_later(*answered)

    async def _dispatch_boundary(self, request: str) -> tuple:
        try:
            return await self.dispatch_async(request)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    async def _dispatch_while_connected(self, raw: str, request_id: str, argv, client_gone):
        """dispatch_async, cancelled if the client leaves first. None when it left.

        A killed client used to leave its command running: the request stayed
        on `tab ls --json` under active_requests, its tab stayed locked, and
        the connection's file descriptor stayed open, for as long as the
        command took — forever, when it waited on the Keychain.
        """
        dispatch = asyncio.ensure_future(self.dispatch_async(
            raw, artifact_stager=self._artifact_stager, request_id=request_id,
        ))
        if client_gone is None:
            return await dispatch
        watcher = asyncio.ensure_future(client_gone())
        try:
            await asyncio.wait({dispatch, watcher}, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            dispatch.cancel()
            raise
        finally:
            watcher.cancel()
        if dispatch.done():
            return dispatch.result()
        dispatch.cancel()
        await asyncio.wait({dispatch}, timeout=CANCEL_GRACE + 1)
        dispatch.add_done_callback(lambda task: task.cancelled() or task.exception())
        print(f"client left before its reply; cancelled {shlex.join(argv)!r}",
              file=sys.stderr, flush=True)
        return None

    def _always_answered(self, request) -> bool:
        """status, bare close, tab ls, tab close: served even when the daemon is full."""
        if not isinstance(request, oip_wire.Envelope) or request.WhichOneof("frame") != "command":
            return False
        argv = list(request.command.argv)
        if argv == ["close"] and request.command.has_tab:
            return False  # `-t X close` drives a tab like any other command
        return any(argv[: len(prefix)] == prefix for prefix in _ALWAYS_ANSWERED)

    async def _serve_oip_command(self, request, send_frame, receive_frame, client_gone=None):
        """Serve one typed command and any artifact streams on the same channel.

        Returns (ok, text) once the reply is out, for the caller to run the health
        check after it has closed the connection; None when nothing was answered.
        """
        staged = None
        try:
            if request.WhichOneof("frame") != "command":
                raise ProtocolError("the first browser frame must be BrowserCommand")
            command = request.command
            if not command.argv:
                raise ProtocolError("browser command argv is empty")
            raw = json.dumps(
                {
                    "v": OIP_VERSION,
                    "caller": command.caller,
                    "account": command.account,
                    "tab": command.tab if command.has_tab else None,
                    "line": shlex.join(command.argv),
                    "raw": False,
                    "engine": command.engine or "auto",
                }
            )
            outcome = await self._dispatch_while_connected(
                raw, request.request_id, command.argv, client_gone
            )
            if outcome is None:
                return None  # the client left; there is nobody to answer
            ok, payload = outcome
            staged = payload if isinstance(payload, StagedArtifact) else None
            exit_code = 0 if ok is True else (1 if ok is False else int(ok))
            result_text = "" if staged is not None else str(payload)
            await send_frame(
                oip_wire.Envelope(
                    protocol_version=OIP_VERSION,
                    request_id=request.request_id,
                    sequence=0,
                    result=oip_wire.BrowserResult(
                        exit_code=exit_code,
                        text=result_text,
                        artifact_count=1 if staged is not None else 0,
                    ),
                )
            )
            if staged is not None:
                await send_frame(staged.open_frame())
                for data_frame in staged.data_frames():
                    await send_frame(data_frame)
                finished = staged.fin_frame()
                await send_frame(finished)
                commit = await receive_frame()
                if commit.WhichOneof("frame") != "stream_commit":
                    raise ProtocolError("artifact receiver did not send StreamCommit")
                if (
                    commit.request_id != request.request_id
                    or commit.stream_id != staged.stream_id
                    or commit.stream_commit.actual_size != staged.size
                    or bytes(commit.stream_commit.sha256) != staged.digest
                ):
                    raise ProtocolError(
                        "artifact StreamCommit does not match the stream "
                        f"(request={commit.request_id == request.request_id}, "
                        f"stream={commit.stream_id}/{staged.stream_id}, "
                        f"size={commit.stream_commit.actual_size}/{staged.size}, "
                        f"digest={bytes(commit.stream_commit.sha256) == staged.digest})"
                    )
                # Success is observable only after daemon ownership has ended.
                # Without this confirmation the client can return while the
                # staging file still exists (a real race on Windows named pipes).
                staged.discard()
                await send_frame(
                    oip_wire.Envelope(
                        protocol_version=OIP_VERSION,
                        request_id=request.request_id,
                        stream_id=staged.stream_id,
                        sequence=commit.sequence + 1,
                        offset=staged.size,
                        stream_commit=oip_wire.StreamCommit(
                            actual_size=staged.size,
                            sha256=staged.digest,
                        ),
                    )
                )
                staged = None
            return ok, result_text
        except (ProtocolError, ValueError) as exc:
            await send_frame(
                oip_wire.Envelope(
                    protocol_version=OIP_VERSION,
                    request_id=request.request_id or uuid.uuid4().hex,
                    failure=oip_wire.ProtocolFailure(
                        code="PROTOCOL_ERROR", message=str(exc)
                    ),
                )
            )
        finally:
            if staged is not None:
                staged.discard()

    @staticmethod
    def _reply_bytes(ok, payload: str) -> bytes:
        header = "OK" if ok is True else ("ERR" if ok is False else f"ERR {ok}")
        return (header + "\n" + payload).encode()

    async def _should_stop(self, ok, payload: str) -> bool:
        """Serialize shared runtime health transitions after concurrent replies."""
        _, payload = transport.split_note(payload)  # judge the result, not the note
        async with self._health_lock:
            if ok is False and re.match(r"^(TimeoutError:|\w+ timed out: )", payload):
                self._had_browser = True
                self._defer_context_probe = True
                return False
            closed = payload.startswith(
                ("Browser closed", "Detached from WTF Browser", "No browser is open", "No browser was open")
            ) or (
                ok is False
                and (
                    payload.startswith("TargetClosedError:")
                    or "context or browser has been closed" in payload
                )
            )
            if self._defer_context_probe:
                if self._launch_failed() or closed:
                    return True
                if ok is True and payload.startswith("Navigated to "):
                    self._defer_context_probe = False
                else:
                    return False
            if closed:
                return True
            if getattr(self.browser, "_closing", False):
                # A concurrent bare close owns teardown and will stop the server
                # after its reply. Do not race that teardown with a health probe.
                return False
        # The round trip runs outside the lock: it is shared and bounded, and
        # holding the lock across it queued every later reply behind one
        # unanswered cookie read.
        alive = await self._probe_alive()
        if alive is None:
            return self._launch_failed()  # no answer is not evidence of death
        async with self._health_lock:
            self._had_browser = self._had_browser or alive
            return self._launch_failed() or (self._had_browser and not alive)

    def _check_health_later(self, ok, payload: str) -> None:
        """Run the post-reply health check after the connection is gone.

        The client has its answer and has hung up; nothing about whether the
        daemon should stop is theirs to wait for. Running it inside the client
        task kept that task — and its MAX_IN_FLIGHT slot — alive for as long as
        Chrome took to answer, which was forever.
        """
        async def check():
            if await self._should_stop(ok, payload):
                if not self._launch_failed():
                    # The browser died under its tabs (a deliberate close has
                    # already emptied the board, so nothing is kept for it).
                    self._save_tabs_for_restart()
                self._begin_shutdown()

        task = asyncio.create_task(check())
        self._health_tasks.add(task)
        task.add_done_callback(self._health_done)

    def _health_done(self, task: asyncio.Task) -> None:
        self._health_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            exc = task.exception()
            print(f"browser health check failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    def _begin_shutdown(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        self._closing = True
        if (
            transport.IS_WINDOWS
            and self._srv
            and self._loop is not None
            and self._transport_pool is not None
        ):
            # multiprocessing.connection.Listener.close() does not wake a
            # ConnectNamedPipe already blocked in another thread. Connect with
            # our own key before closing the listener; _serve_windows discards
            # this sentinel and can then enter deterministic shutdown.
            self._loop.run_in_executor(
                self._transport_pool, self._wake_windows_accept
            )
        elif self._srv:
            self._srv.close()

    def _wake_windows_accept(self) -> None:
        """Authenticate one no-payload client so a blocked pipe accept returns."""
        try:
            conn = transport.win_connect(self.sock_path, self._authkey)
        except (
            transport.AuthenticationError,
            EOFError,
            FileNotFoundError,
            ConnectionError,
            OSError,
        ):
            return
        conn.close()

    async def _shutdown_async(self) -> None:
        self._closing = True
        if self._srv:
            self._srv.close()
            wait_closed = getattr(self._srv, "wait_closed", None)
            if wait_closed is not None:
                await wait_closed()
        current = asyncio.current_task()
        pending = [task for task in self._client_tasks if task is not current]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._client_tasks.clear()
        background = [
            task
            for task in (
                *self._health_tasks,
                *self._shed_tasks,
                *self.__dict__.get("_reserved_tasks", ()),
                self._alive_probe,
            )
            if task is not None and task is not current and not task.done()
        ]
        for task in background:
            task.cancel()
        if background:
            await asyncio.gather(*background, return_exceptions=True)
        close = getattr(self.browser, "close", None)
        if callable(close):
            try:
                result = close()
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:
                print(
                    f"browser cleanup failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
        from connectonion.network.host.private_browser_runtime import (
            remove_proxy_auth_file,
        )

        remove_proxy_auth_file(self._proxy_auth_path)
        self._proxy_auth_path = None
        if self._gateway is not None:
            try:
                await self._gateway.stop()
            except Exception as exc:
                print(
                    f"egress gateway cleanup failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
            self._gateway = None
        if self._transport_pool is not None:
            self._transport_pool.shutdown(wait=True, cancel_futures=True)
            self._transport_pool = None
        self._remove_endpoint()

    def _bind(self):
        """Bind the socket, yielding to any daemon that already owns it.

        The whole probe-and-bind sequence runs under an exclusive flock on
        <sock>.lock, held for the daemon's LIFETIME and released by the kernel on
        any exit (SIGKILL included). Two daemons cold-starting together — two
        terminals' first commands — otherwise both pass the stale check and the
        loser unlinks the winner's live socket (reproduced in practice). The lock
        file itself is never unlinked: removing it would let a third daemon lock a
        fresh inode while a second still holds the old one.

        A refused probe is ambiguous: the owner died leaving a stale socket, OR the
        owner is alive with a full bounded backlog (many clients arriving together — the
        exact situation that spawns us). Unlinking a BUSY daemon's socket forks the
        world: two daemons, two Chromes fighting over one profile, and the original
        becomes an unreachable zombie. The pid file the owner wrote at bind time
        tells the two apart.

        The lifetime lock, pid-file location, and (on Windows) the named-pipe wire live
        behind `transport` so POSIX behavior is byte-identical while Windows gets native
        named pipes with an HMAC-authenticated handshake."""
        transport.ensure_endpoint_parent(self.sock_path)
        self._bind_lock = transport.acquire_singleton_lock(transport.lock_path(self.sock_path))
        if self._bind_lock is None:
            sys.exit(0)  # another daemon is binding or already serving
        if transport.IS_WINDOWS:
            self._authkey = transport.load_or_create_authkey(
                self._authkey_path
            )  # the pipe wire's HMAC secret
            self._bind_windows()
        else:
            self._bind_posix()

    def _bind_posix(self):
        """Raw AF_UNIX bind with the original stale-vs-busy probe (unchanged)."""
        if os.path.exists(self.sock_path):
            # The probe is closed on every path, refused included: a refused
            # connect used to leave the socket to the garbage collector, which
            # the test suite reported as `ResourceWarning: unclosed socket`.
            with closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as probe:
                try:
                    probe.connect(self.sock_path)
                except OSError:
                    if _owner_alive(self.sock_path):
                        sys.exit(0)  # owner alive, backlog full — busy, not stale
                    os.unlink(self.sock_path)  # stale socket
                else:
                    sys.exit(0)  # another daemon already serving
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(self.sock_path)
        _publish_pid(transport.pid_path(self.sock_path))
        self._srv.listen(MAX_IN_FLIGHT)

    def _bind_windows(self):
        """Named-pipe bind. A pipe vanishes WITH its owning process, so 'no pipe' is
        definitive death: a leftover pid file (Task-Manager kill skips _cleanup) must
        never block binding — Windows recycles pids aggressively, so a reused pid
        would otherwise read as a live owner forever."""
        try:
            probe = transport.win_connect(self.sock_path, self._authkey)
            probe.close()
            sys.exit(0)  # another daemon already serving
        except transport.AuthenticationError:
            sys.exit(0)  # a daemon is there (key mismatch) — never double-bind
        except FileNotFoundError:
            pass  # no pipe = no daemon; any pid file is a stale leftover — bind over it
        except (ConnectionError, OSError):
            if _owner_alive(self.sock_path):
                sys.exit(0)  # pipe exists and its owner is alive — busy, not stale
        try:
            self._srv = transport.win_listener(self.sock_path)
        except PermissionError:
            # First-instance pipe creation refused: another daemon owns the name after
            # all (probe raced its accept loop). Yield, exactly like the POSIX loser.
            sys.exit(0)
        Path(transport.pid_path(self.sock_path)).write_text(str(os.getpid()), encoding="utf-8")

    # ---- transport seam: POSIX raw AF_UNIX socket vs Windows named-pipe Connection ----

    def _accept(self):
        """Accept one client. Windows hands back only AUTHENTICATED connections — the
        HMAC challenge runs deadline-bounded in transport.accept_authenticated (mpc's
        own accept()-time handshake blocks forever on a stalled client), and a failed
        handshake returns None instead of killing the asyncio accept loop. A dead
        listener still raises out on both platforms so a dying daemon exits."""
        if transport.IS_WINDOWS:
            return transport.accept_authenticated(self._srv, self._authkey)
        conn, _ = self._srv.accept()
        return conn

    def _read_request(self, conn):
        """Read one request with EVERY blocking step bounded at 120s — waiting for the
        request, and (Windows) a partial frame from a stalled client. Returns the
        text, or None when the client stalled or vanished."""
        if transport.IS_WINDOWS:
            try:
                data = transport.bounded_io(
                    conn,
                    lambda: conn.recv_bytes(MAX_REQUEST_BYTES + 1),
                    REQUEST_TIMEOUT,
                )
                if data.startswith(OIP_MAGIC):
                    return decode_frame(data)
                return data.decode().strip()
            except (TimeoutError, EOFError):
                return None  # stalled mid-frame, or died before sending
        conn.settimeout(120)
        try:
            return _recv_all(conn).decode().strip()
        except socket.timeout:
            return None

    def _send_reply(self, conn, data: bytes):
        """Send one reply. POSIX inherits the 120s settimeout; the Windows pipe has no
        native send deadline, so a stalled-but-alive reader (full pipe) is bounded the
        same way — the daemon must never wedge on a client that stopped reading."""
        if transport.IS_WINDOWS:
            transport.bounded_io(
                conn, lambda: conn.send_bytes(data), REPLY_TIMEOUT
            )
        else:
            conn.sendall(data)

    def _cleanup(self):
        """Thread-safe shutdown hook used by signals, tests, and ``atexit``."""
        self._closing = True
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._begin_shutdown)
            return
        if self._srv:
            self._srv.close()
        self._remove_endpoint()

    def _remove_endpoint(self) -> None:
        """Remove only endpoint state still owned by this process."""
        pid_file = Path(transport.pid_path(self.sock_path))
        try:
            owner = pid_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return
        if owner == str(os.getpid()):
            if not transport.IS_WINDOWS and os.path.exists(self.sock_path):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(self.sock_path)  # POSIX: remove our socket file (mpc did it on Win)
            with contextlib.suppress(FileNotFoundError):
                pid_file.unlink()


def _publish_pid(pid_file: str) -> None:
    """Write this daemon's pid so that no reader ever sees the file empty.

    The pid file is how every client tells a live daemon from a stale socket
    (client._owner_pid). write_text creates the file empty and fills it a moment
    later; a client that read it in between found no owner and unlinked the live
    daemon's socket, after which the daemon accepted on a name nobody could reach
    (test_permission_error_never_unlinks_a_live_socket, run 43215710328). A
    rename is atomic on POSIX: the file is absent, then whole.
    """
    partial = f"{pid_file}.{os.getpid()}.tmp"
    Path(partial).write_text(str(os.getpid()), encoding="utf-8")
    os.replace(partial, pid_file)


def _ago(seconds: float) -> str:
    """Render an elapsed duration as a compact 'Xs/Xm/Xh/Xd ago' string."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _quiet_closed_targets(loop, context) -> None:
    """Drop "Future exception was never retrieved" for a closed page; log the rest.

    When a page or the browser closes, the driver fails every future it had
    waiting on that page — including ones only the driver created and nobody
    awaits. Each was logged with a traceback header, so browser.log filled
    with TargetClosedError about pages that were closed on purpose. The
    exception is retrieved here, which is the whole of what asyncio asks.
    """
    exc = context.get("exception")
    if (
        type(exc).__name__ == "TargetClosedError"
        and context.get("message", "").startswith(("Future exception was never retrieved",
                                                   "Task exception was never retrieved"))
    ):
        return
    loop.default_exception_handler(context)


def _recorded_line(line: str, tokens: list[str]) -> str:
    """The command as `status` and `tab ls` show it, without the text it types.

    Every agent reads those, and `--stdin` exists to keep a secret out of sight.
    """
    shown = {"keyboard_type": 1, "type_text_by_selector": 2, "fill_text_by_selector": 2}.get(tokens[0])
    if shown is None:
        return line
    return shlex.join(token for token in tokens[:shown] if not token.startswith("--")) + " (text left out)"


def _short_line(line: str, limit: int = 60) -> str:
    """A command line cut to `limit` characters, marked as cut when it was."""
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _recv_all(conn) -> bytes:
    """Read until the client half-closes (EOF)."""
    chunks = []
    while True:
        chunk = conn.recv(65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _stringify(result) -> str:
    """Methods return str or list[str]; lists print one item per line for piping."""
    if isinstance(result, list):
        return "\n".join(str(x) for x in result)
    return "" if result is None else str(result)


def main():
    # The daemon's stdout/stderr are redirected to ~/.co/browser.log; on Windows
    # they default to a legacy codepage (cp1252), so logging a page title or error
    # containing any non-Latin-1 character would crash the daemon. Same fix as the
    # CLI entry point in cli/main.py.
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("sock_path", nargs="?", default=default_sock_path())
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--profile-dir")
    parser.add_argument("--authkey-file")
    parser.add_argument("--remote-egress", action="store_true")
    parser.add_argument("--shared-proxy-file")
    parser.add_argument("--engine", choices=("auto", "system", "onion"), default="auto")
    args = parser.parse_args()
    BrowserDaemon(
        args.sock_path,
        headless=args.headless,
        engine_mode=args.engine,
        profile_dir=args.profile_dir,
        authkey_path=args.authkey_file,
        remote_egress=args.remote_egress,
        shared_proxy_path=args.shared_proxy_file,
    ).serve()


if __name__ == "__main__":
    main()
