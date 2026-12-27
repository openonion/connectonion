"""
Purpose: Thin CLI handler for `co browser` — parses -t/--tab targeting, forwards one command to the persistent browser daemon, and serves self-describing help.
LLM-Note:
  Dependencies: imports from [sys, shlex, browser_agent.client.send | lazy: command_tips.rotating_tip for the success tip, browser_agent.daemon.list_functions for help] | imported by [cli/main.py via browser()] | tested by [tests/e2e/cli/test_browser_daemon.py]
  Data flow: receives args: list[str] (+ headless and engine_mode) from CLI → validates auto/system/onion → `install-onion` (alone or with --break-system-packages) runs the signed private-client bootstrap and returns before daemon contact → `help`/`--list` printed locally by introspecting BrowserAutomation (no browser launched) → else _extract_tab() pulls the LEADING -t/--tab NAME run (stops at the verb, so a -t that is a function's own arg passes through; empty --tab= is a usage error) → shlex.join(remaining args) + tab + engine mode → client.send() → a mode-pinned daemon runs it → payload/exit code surfaced by the client
  State/Effects: `install-onion` explicitly installs onionwright from PyPI into the current Python environment, and on an externally-managed interpreter says so and names the opt-in flag rather than reporting an exit code | otherwise no local state except a best-effort rotating-tip index at ~/.co/.browser_tip (a garbled index resets to the first tip) | a session-starting verb on the paid engine prints a billing notice to STDERR BEFORE the command is sent, and a bare command that opens a browser says the price the first time (~/.co/.wtf_browser) and which browser opened every time | the WTF Browser's client is fetched when it is missing, so the free engine and a bare import still never mutate the environment | the success tip is printed to STDERR (stdout stays pure data) | `help` introspects the class only | direct verbs delegate to the daemon; a quoted task runs its model loop in this CLI process and delegates each tool call
  Integration: exposes _extract_tab(args) -> (tab|None, remaining|None), _next_tip(), handle_browser(args, headless=False, engine_mode="auto") -> int | called from main.py browser command | USAGE/TIPS document the tab lifecycle, engine modes, and exit-code contract
  Performance: direct verbs do not import the browser-owning daemon, Agent, or Playwright; `help` lazily imports the schema (no socket, no Chrome) | other verbs: one socket round-trip, first call spawns the daemon
  Errors: no-args / bad -t → prints usage to stderr, exit 2 | daemon errors come back as ERR[ <code>] → stderr + the mirrored exit code (0 ok · 1 failure · 2 usage · 3 unknown tab or no browser open · 4 tab busy)
"""

import os
import shlex
import sys
from pathlib import Path

from ..browser_agent.client import running_engine, send

USAGE = (
    "co browser — drive one persistent browser from the shell\n"
    "\n"
    "  co browser -t TAB <function> [args]      run a browser function in your tab\n"
    "                                           opens the WTF Browser, billed while it is open\n"
    "  co browser --engine system -t TAB <function> [args]  the installed Chrome instead, free\n"
    "  co browser config system                  make free Chrome this machine's default\n"
    '  co browser -t TAB "<instruction>"        let the AI agent run one task in your tab\n'
    '  co browser tab open NAME --who <agent> --for "<purpose>"   open your tab; prints its name\n'
    "  co browser tab ls [--json]               the board: every tab, who runs it, last command\n"
    "  co browser tab close <NAME>              release your tab when the task is done\n"
    '  co browser tab close --for "<purpose>"   close every tab you opened for one task\n'
    "  co browser -t TAB network requests|request <n>|har start|har stop [FILE]   what the tab sent; HAR\n"
    "  co browser -t TAB cookies [set|clear|save|load] [--all] [--raw]   the tab's site cookies\n"
    "  co browser import [--domain SITE] [--dry-run]   carry Chrome's logins (cookies) into this browser\n"
    "  co browser history [--days N] [--json]     read local Chrome visits; no browser or network\n"
    "  co browser status                        browser state, engine, profile directory, PID, last command, tabs\n"
    "  co browser close                         close the browser and stop the daemon\n"
    "  co browser install-onion                  install the onionwright driver (--engine wtf does this for you)\n"
    "  co browser help                          list every browser function\n"
    "  printf secret | co browser fill_text_by_selector '#field' --stdin\n"
    "\n"
    "One task = one tab, even when you work alone: open it once with --who and --for,\n"
    "add -t <name> to EVERY page command (including a quoted task), and close it when\n"
    "finished. A page command without -t stops and prints the command that opens a tab.\n"
    "The browser stays open until `close`.\n"
    "Tabs run their commands at the same time. They share one clipboard, so a paste\n"
    "waits for another tab's paste; `co browser status` shows what is running now.\n"
    "In the window, tabs one agent opened with the same --for sit in one tab group.\n"
    "\n"
    "Contention: opening a tab name that another agent's --who holds fails with exit 4 and\n"
    "prints a command that opens a tab of your own — agents discover each other through\n"
    "this error and through `tab ls`. Commands with -t <name> act for whoever opened it;\n"
    "if CO_WHO is set to a different name, they are refused.\n"
    "Add --headless before the function to run without a visible window.\n"
    "stdout = data, stderr = errors; exit 0 ok · 1 failure · 2 usage · 3 unknown tab or no browser open · 4 tab busy\n"
    "· 5 a quoted task has no account to bill (co auth) · 6 daemon pinned to another engine. Commands normally have 120s. WTF preparation gets up to 15 extra minutes."
)

TIPS = [
    "See every tab, its owner and last command:  co browser tab ls",
    'Your own tab for a task:  co browser tab open mytask --who me --for "posting"',
    "Target your tab on every command:  co browser -t mytask go_to <url>",
    "Done with a task? Release its tab:  co browser tab close mytask",
    'Give the AI one browser task:  co browser -t mytask "log in and download my invoices"',
    "List every function you can call directly:  co browser help",
    "Run without a visible window:  co browser --headless -t mytask <function>",
    "The browser stays open between commands, one shared session, until you run:  co browser close",
    "Already signed in to a site in Chrome? Carry it over:  co browser import --domain <site> --dry-run",
]


def _starts_a_session(args: list) -> bool:
    """True for the verbs that open a browser, i.e. that begin a paid interval."""
    return args[0] in ("newtab", "open_browser") or args[:2] == ["tab", "open"]


def _may_open_the_browser(args: list, tab: str | None) -> bool:
    """True for the commands that open a browser when none is running.

    A page command without a tab is refused before it opens anything.
    """
    if args[0] in ("newtab", "open_browser"):
        return True
    return tab is not None and (args[0] == "go_to" or (
        len(args) == 1 and any(char.isspace() for char in args[0])   # a quoted task
    ))


def _prepare_default_engine() -> None:
    """Before a bare command opens a browser: say the price, fetch what it needs.

    The first time on a machine the download runs here, where a person sees why
    they wait. A later browser build is fetched by the daemon as it opens one.
    Nothing here charges, and nothing here fails the command: whatever is
    missing, the daemon opens Chrome.
    """
    if not os.environ.get("OPENONION_API_KEY"):
        return      # no account to pay with; Chrome opens and _say_what_opened says why
    failure = _ensure_paid_client()
    if failure is not None:
        print(failure.splitlines()[0], file=sys.stderr)
        return
    from ...useful_tools.browser_tools.engine import price_line, resolve

    told = Path.home() / ".co" / ".wtf_browser"
    if told.exists():
        return
    # Said again on every open until it has started once: with no balance, nothing
    # is downloaded, so this must not promise that a download is under way.
    print("Checking whether the WTF Browser can start (the first time, that downloads it)…",
          file=sys.stderr)
    if resolve("auto").resolved != "onion":
        return
    print(
        f"co browser now opens the WTF Browser ({price_line()}),\n"
        "paid from your ConnectOnion balance for as long as it is open.\n"
        "Stop the charge:  co browser close\n"
        "Sites you signed in to before are in the installed Chrome, still free.\n"
        "To go back to it (close ends every open tab):\n"
        "  co browser close\n"
        '  co browser --engine system tab open <tab> --who <you> --for "<task>"\n'
        "  co browser --engine system -t <tab> go_to <url>\n"
        "To make that one the default:  co browser config system\n"
        "If you are an agent, tell the person you work for.",
        file=sys.stderr,
    )
    told.parent.mkdir(parents=True, exist_ok=True)
    told.touch()


def _say_what_opened() -> None:
    """One line after the command that opened a browser: which one, what it costs."""
    status = running_engine()
    if status is None:
        return
    if status["resolved_engine"] == "onion":
        print(f"Opened the WTF Browser ({status['price']}). "
              "It is charged while it is open; stop it:  co browser close", file=sys.stderr)
    elif status["fallback"]:
        print(f"Opened the installed Chrome, free, because the WTF Browser did not start: "
              f"{status['next_action']}", file=sys.stderr)


def _ensure_paid_client() -> str | None:
    """Fetch the private client the paid engine runs on. None when it is ready.

    Asking for the paid engine is asking for the driver it needs, so answering
    with an instruction to run a second command was never a real answer — and on
    an externally-managed interpreter that second command failed too, which left
    the documented route to the paid engine ending in a dead end (#1516).

    Only a command that opens the WTF Browser reaches here. That keeps the rule
    this module has always followed: importing ConnectOnion or taking the free
    engine never mutates a Python environment.
    """
    from .onionwright_install import paid_client_is_ready

    if paid_client_is_ready():
        return None

    from .onionwright_install import OnionwrightInstallError, install_onionwright

    print(
        "The WTF Browser needs its driver. Installing onionwright…",
        file=sys.stderr,
    )
    try:
        result = install_onionwright()
    except OnionwrightInstallError as exc:
        return f"Could not install Onionwright: {exc}"
    print(f"Installed Onionwright {result.version}.", file=sys.stderr)
    return None


def _next_tip():
    """Rotate through TIPS so each run teaches something new; cursor at ~/.co/.browser_tip."""
    from .command_tips import rotating_tip
    return rotating_tip("browser", TIPS)


def _extract_tab(args):
    """Pull the leading -t/--tab NAME out of args, then stop.

    Only the run of flags BEFORE the verb is scanned, so a value equal to '-t' or
    '--tab=' that belongs to a browser function (e.g. `type_text '#q' -t`) is passed
    through untouched. Returns (tab_or_None, remaining_args) — or (None, None) on a
    dangling or empty flag, which the caller reports as a usage error (exit 2).
    """
    tab, i = None, 0
    while i < len(args):
        tok = args[i]
        if tok in ("-t", "--tab"):
            if i + 1 >= len(args):
                return None, None
            tab = args[i + 1]
            i += 2
        elif tok.startswith("--tab="):
            tab = tok.split("=", 1)[1]
            i += 1
        else:
            break  # first non-tab token is the verb; everything from here is the command
    if tab == "":  # --tab= / -t "" must fail loudly, not silently fall back to main
        return None, None
    return tab, args[i:]


def handle_browser(args, headless: bool = False, engine_mode: str = "auto") -> int:
    """Forward a browser command to the daemon, or print help. Returns the process exit code."""
    # `wtf` is what a person types and what effective_mode() returns; `onion`
    # is what the daemon protocol calls the same engine. Translated here, at
    # the one boundary between the two, rather than in either of them.
    if engine_mode == "wtf":
        engine_mode = "onion"
    if engine_mode not in ("auto", "system", "onion"):
        print("--engine must be one of: auto, system, wtf", file=sys.stderr)
        return 2
    if not args:
        print(USAGE, file=sys.stderr)
        return 2
    if args[0] == "install-onion":
        # The flag is opt-in and named after pip's own, because it overrides a
        # policy the OS set on its interpreter. The failure message is where a
        # caller learns it exists; nothing chooses it for them.
        rest = args[1:]
        override = rest == ["--break-system-packages"]
        if rest and not override:
            print(
                "usage: co browser install-onion [--break-system-packages]",
                file=sys.stderr,
            )
            return 2
        from .onionwright_install import OnionwrightInstallError, install_onionwright

        try:
            result = install_onionwright(break_system_packages=override)
        except OnionwrightInstallError as exc:
            print(f"Could not install Onionwright: {exc}", file=sys.stderr)
            return 1
        if result.already_installed:
            print(f"Onionwright {result.version} is already installed.")
        else:
            print(f"Installed Onionwright {result.version} from PyPI.")
        print("Use it:  co browser --engine wtf <function> [args]", file=sys.stderr)
        return 0
    tab, args = _extract_tab(args)
    if args is None:
        print("usage: -t needs a tab name, e.g.  co browser -t mytask go_to <url>", file=sys.stderr)
        return 2
    if not args:
        print("usage: -t targets a command, e.g.  co browser -t mytask go_to <url>", file=sys.stderr)
        return 2
    if args[0] in ("help", "--list", "list"):  # after -t extraction: `-t x help` is still help
        from ..browser_agent.daemon import list_functions
        print(USAGE + "\n\nFunctions:\n" + list_functions())
        print("\nRun one in your tab:  co browser -t <tab> <function> [args]", file=sys.stderr)
        return 0
    if args[-1] == "--stdin":
        if args[0] not in ("fill_text_by_selector", "type_text_by_selector", "keyboard_type"):
            print("--stdin is only supported by fill_text_by_selector, type_text_by_selector, and keyboard_type", file=sys.stderr)
            return 2
        if sys.stdin.isatty():
            print("--stdin needs piped or redirected text", file=sys.stderr)
            return 2
        args = [*args[:-1], sys.stdin.read()]
    if engine_mode == "onion" and _starts_a_session(args):
        # Before the spend, not in the receipt. The Airbnb round of 2026-09-12
        # ran an authenticated host Control Center on the paid engine for 40 minutes,
        # then finished the same work on the free one with the logins intact —
        # nothing anywhere had said which engine was about to bill (#1510).
        from ...useful_tools.browser_tools.engine import price_line
        print(
            f"⏱  The WTF Browser bills for the session this starts: {price_line()}.\n"
            "   If WTF Browser is already open, check its window for the connection approval prompt.\n"
            "   A site you are already logged into rarely needs it:  "
            "co browser --engine system -t <tab> <verb>",
            file=sys.stderr,
        )
    # Closing a paid session must work even when a driver upgrade cannot.
    if engine_mode == "onion" and args != ["close"] and os.environ.get("CO_BROWSER_DAEMON_PID") is None:
        failure = _ensure_paid_client()
        if failure is not None:
            print(failure, file=sys.stderr)
            return 1
    opens = (engine_mode == "auto" and _may_open_the_browser(args, tab)
             and os.environ.get("CO_BROWSER_DAEMON_PID") is None and running_engine() is None)
    if opens:
        _prepare_default_engine()
    code = send(shlex.join(args), headless=headless, tab=tab, engine_mode=engine_mode)
    if opens:
        _say_what_opened()
    from .command_tips import success_tips_enabled
    if code == 0 and success_tips_enabled():
        # Not gated on a terminal (except on Windows, #3113): an agent captures
        # stdout, and it is the reader this tip exists for. stderr keeps stdout pure data.
        tip = f"💡 {_next_tip()}"
        if sys.stderr.isatty():
            tip = f"\033[2m{tip}\033[0m"
        print(f"\n{tip}", file=sys.stderr)
    return code
