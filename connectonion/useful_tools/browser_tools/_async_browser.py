"""
Purpose: Internal Patchright async browser core for the 1.8 driver migration.
LLM-Note:
  Dependencies: imports patchright.async_api, async element finding/humanization, browser_config/chrome_finder, immutable BrowserLaunchPolicy, and stdlib | imported by [future async daemon/runtime; tests during migration] | tested by [tests/unit/test_async_browser_core.py, tests/unit/test_remote_browser_private_runtime.py, tests/e2e/test_async_browser_core_real_driver.py]
  Data flow: caller binds a session in a ContextVar → each async operation acquires that tab's lock → the shared persistent context lazily creates/restores one page per session → model-selected actions await extraction and worker-thread matching → independent tab operations may interleave on one event loop
  State/Effects: ordinary mode keeps its persistent profile and proxy environment compatibility; private mode uses only the explicit policy profile/proxy/args/service-worker/download settings | one shared BrowserContext | per-session pages/metadata/restore URLs | cancellation-safe context and driver teardown
  Integration: internal AsyncBrowserCore; used directly by the daemon and through the public synchronous BrowserAutomation compatibility facade
  Errors: live profile ownership fails before driver start | launch/cancellation tears down partially-created driver state | destructive keyboard shortcuts fail closed outside editable focus | element ambiguity and non-match errors preserve the synchronous finder contract

This module is deliberately internal. It must never import or call
``patchright.sync_api``: synchronous callers use the compatibility facade, which
submits work to this core's owned event loop.
"""

import asyncio
import base64
import contextvars
import functools
import json
import os
import platform
import re
import shlex
import sys
import time
import urllib.parse
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import _async_element_finder as element_finder
from . import _async_humanize as humanize
from . import _async_network as network_log
from . import _async_scroll as async_scroll
from . import _async_terminal as terminal
from connectonion import _browser_preparation as preparation
from . import engine as browser_engine
from .browser_config import CHROME_DEFAULT_ARGS, IGNORE_DEFAULT_ARGS
from .chrome_finder import find_system_chrome
from .launch_policy import BrowserLaunchPolicy
from .native_egress import (
    log_egress_failure,
    native_egress_failure,
    run_native_egress_preflight,
)
from .tab_groups import SYSTEM_ARGS, WTF_ARGS, TabGroups, load_into_system

try:
    from patchright.async_api import BrowserContext, Page, Playwright, async_playwright

    ASYNC_BROWSER_AVAILABLE = True
except ImportError:
    BrowserContext = Page = Playwright = Any
    async_playwright = None
    ASYNC_BROWSER_AVAILABLE = False


# `wait` is the one verb whose argument can buy an unbounded hold on a shared
# tab, and its unit is guessable: every *other* settle knob in this codebase is
# named in milliseconds (`wait_ms`, `timeout_ms`), so `wait 2500` reads as 2.5s
# to a caller and means 41 minutes here. The cap exists to bound that mistake,
# not to ration waiting — nothing that needs more than a minute of stillness
# should be a blocking sleep on a tab other agents may be queued behind.
MAX_WAIT_SECONDS = 60

# How long go_to waits for a page, in seconds, unless the caller asks for more.
# A 20 MB page can take longer than this; `go_to <url> --timeout 120` gives it
# that, and the daemon's deadline grows with the timeout (#2884).
GO_TO_TIMEOUT = 30.0
# Commands that run inside the page have no driver timeout of their own: on a
# page whose main thread was busy, run_page_script and set_viewport waited for
# the daemon's 120-second deadline and said only that time ran out (#2884).
# These defaults answer well before that; a caller can pass --timeout.
SCRIPT_TIMEOUT = 60.0
VIEWPORT_TIMEOUT = 30.0
TEXT_TIMEOUT = 30.0
# A screenshot first waits for the page's fonts and frames, which on a page that
# never finishes loading never arrive (#2957). After SETTLE_TIMEOUT it is taken
# as the page stands, with CAPTURE_TIMEOUT for the browser to draw it.
SETTLE_TIMEOUT = 10.0
CAPTURE_TIMEOUT = 30.0
# Reopening a tab's page by its address after its browser restarted, or after
# the page was closed for being idle.
RESTORE_TIMEOUT = 30.0

# "No session drives this page." A distinct object because None is already the
# main tab's session key, and conflating the two would offer the shared main tab
# to a second agent as though it were free.
NOBODY = object()


def wait_argument_error(seconds: float) -> ValueError:
    """Refuse an over-long wait in the terms the caller most likely meant."""
    guess = (
        f"  Did you mean `wait {seconds / 1000:g}`?\n"
        if seconds >= 1000 and seconds / 1000 <= MAX_WAIT_SECONDS
        else ""
    )
    return ValueError(
        f"wait takes seconds, not milliseconds: {seconds:g} seconds is "
        f"{seconds / 60:.0f} minutes, over the {MAX_WAIT_SECONDS}s limit.\n"
        f"{guess}"
        "  A wait holds the tab, so anything longer belongs in a condition, not a "
        "sleep:  wait_for_element(<description>)  ·  wait_for_text(<text>)"
    )


class PaidSessionEndedError(RuntimeError):
    """A paid session ended upstream; its browser must not keep serving.

    The reason alone ("browser_exited") reads as a diagnostic to a human and as
    a dead end to an agent, which is what it was in #1510: the tabs are gone
    with the session, so the next command fails on the missing tab instead, and
    nothing in either message says how to get back to work. Name the way out.
    """

    def __init__(self, reason: str):
        super().__init__(
            f"paid browser session ended: {reason}\n\n"
            f"The session is over and its tabs went with it. Start a new one:\n"
            f"  co browser close\n"
            f"  co browser tab open <name> --who <your-name> --for \"<what you are doing>\"\n\n"
            f"If this task does not need anti-detection, the free engine keeps "
            f"your logins and costs nothing:\n"
            f"  co browser --engine system tab open <name> --who <your-name> --for \"<what you are doing>\""
        )
        self.reason = reason


class BrowserNavigationError(RuntimeError):
    """Navigation failed without committing a usable destination document."""

    def __init__(self, code: str):
        self.code = code
        # URLs and driver call logs can contain proxy credentials or tokens.
        super().__init__(code)


# #2899: the element a click left focused carries a token, so keyboard_type
# can tell whether focus is still there. Shadow roots are followed the same
# way as _FOCUSED_ELEMENT_SCRIPT. Only editable elements are marked.
_DEEP_ACTIVE = """
    let element = document.activeElement;
    while (element && element.shadowRoot && element.shadowRoot.activeElement) {
        element = element.shadowRoot.activeElement;
    }
"""
_MARK_FOCUS_SCRIPT = """(token) => {""" + _DEEP_ACTIVE + """
    if (!element) return false;
    const tag = element.tagName.toLowerCase();
    const editable = element.isContentEditable || tag === 'textarea' ||
        (tag === 'input' && !['button','checkbox','color','file','hidden','image','radio','range','reset','submit']
            .includes((element.getAttribute('type') || 'text').toLowerCase()));
    if (!editable) return false;
    window.__coFocusMark = {token, element};
    return true;
}"""
_STILL_FOCUSED_SCRIPT = """(token) => {""" + _DEEP_ACTIVE + """
    const mark = window.__coFocusMark;
    if (!mark || mark.token !== token || !element) return false;
    return mark.element === element || mark.element.contains(element) || element.contains(mark.element);
}"""


_FOCUSED_ELEMENT_SCRIPT = """
(previewLimit) => {
    let element = document.activeElement;
    while (element && element.shadowRoot && element.shadowRoot.activeElement) {
        element = element.shadowRoot.activeElement;
    }
    if (!element) {
        return {
            tag: null, type: null, id: null, name: null, role: null,
            aria_label: null, contenteditable: null, is_editable: false,
            disabled: false, read_only: false, sensitive: false,
            value_preview: null, value_truncated: false,
        };
    }

    const tag = element.tagName.toLowerCase();
    const type = (element.getAttribute('type') || '').toLowerCase() || null;
    const disabled = Boolean(element.disabled);
    const readOnly = Boolean(element.readOnly);
    const nonTextInputTypes = new Set([
        'button', 'checkbox', 'color', 'file', 'hidden', 'image', 'radio',
        'range', 'reset', 'submit',
    ]);
    const textInput = tag === 'input' && !nonTextInputTypes.has(type || 'text');
    const isEditable = !disabled && !readOnly && (
        textInput || tag === 'textarea' || element.isContentEditable
    );
    // extract_elements.js leaves the mark: "show password" makes the type "text".
    const sensitive = tag === 'input' && (
        type === 'password' || element.hasAttribute('data-browser-agent-password')
    );
    let value = null;
    if (!sensitive && (tag === 'input' || tag === 'textarea')) {
        value = String(element.value || '');
    } else if (!sensitive && element.isContentEditable) {
        value = String(element.innerText || element.textContent || '');
    }

    return {
        tag,
        type,
        id: element.id || null,
        name: element.getAttribute('name'),
        role: element.getAttribute('role'),
        aria_label: element.getAttribute('aria-label'),
        contenteditable: element.getAttribute('contenteditable'),
        is_editable: isEditable,
        disabled,
        read_only: readOnly,
        sensitive,
        value_preview: value === null ? null : value.slice(0, previewLimit),
        value_truncated: value === null ? false : value.length > previewLimit,
    };
}
"""

_PAGE_CSS_SCRIPT = r"""
() => Array.from(document.styleSheets).map((sheet, i) => {
    try {
        return `/* ${sheet.href || `inline-${i}`} */\n` +
            Array.from(sheet.cssRules || []).map(rule => rule.cssText).join("\n");
    } catch (error) {
        return `/* ${sheet.href || `stylesheet-${i}`} unavailable: ${error.name} */`;
    }
}).join("\n\n")
"""


def _profile_dir() -> Path:
    configured = os.environ.get("CO_BROWSER_PROFILE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".co" / "browser_profile"


def _paid_profile_dir():
    """Where the paid engine keeps its profile: inside CO_BROWSER_PROFILE_DIR
    when that is set, or True for onionwright's own default. Since onionwright
    0.0.15 that default on macOS is WTF Browser.app's own profile, so co and a
    double-click share one login (openonion/onionwright#74).

    1.8.8b11 always passed True, so an isolated run's paid browser wrote
    ~/.onionwright/profiles/<addr> under the real HOME. A subdirectory, not the
    directory itself: the paid engine is a different Chromium build from the
    system Chrome the free engine opens there, and one profile opened by two
    Chrome versions can be upgraded out from under the older one.
    """
    if os.environ.get("CO_BROWSER_PROFILE_DIR"):
        return _profile_dir() / "onion"
    return True


def _lock_dir_for(policy, resolved: str) -> Optional[Path]:
    """The profile directory this launch will open, which is the only one whose
    lock may refuse it — or None when onionwright chooses its own.

    The check used to read the free engine's directory whatever the engine, so
    an idle system-Chrome daemon holding ~/.co/browser_profile refused a paid
    launch that would have opened ~/.onionwright/profiles/<address> (#1477
    live test, 2026-09-27).
    """
    if policy is not None:
        return policy.profile_dir
    if resolved == browser_engine.ONION:
        paid = _paid_profile_dir()
        return paid if isinstance(paid, Path) else None
    return _profile_dir()


def has_display() -> bool:
    """Whether a headed browser can open a window here."""
    from .chrome_finder import has_a_display
    return has_a_display()


def _headless_without_display(headless: bool) -> bool:
    # Only for a default: an explicit --no-headless is refused up front when
    # there is no display (cli/main.py), never quietly turned into headless.
    if headless:
        return headless
    return not has_display()


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _clear_stale_profile_lock(profile_dir: Path) -> None:
    lock = profile_dir / "SingletonLock"
    if not lock.is_symlink():
        return
    tail = os.readlink(lock).rsplit("-", 1)[-1]
    if not tail.isdigit() or _pid_alive(int(tail)):
        return
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        (profile_dir / name).unlink(missing_ok=True)


def _free_profile_dir(policy, resolved: str) -> Optional[Path]:
    """The directory this launch will open, once nothing else holds it."""
    profile_dir = _lock_dir_for(policy, resolved)
    if profile_dir is None:
        return None
    profile_dir.mkdir(parents=True, exist_ok=True)
    _clear_stale_profile_lock(profile_dir)
    holder = _profile_lock_holder(profile_dir)
    if holder is None:
        return profile_dir
    error = RuntimeError(
        f"Browser profile is already in use by another process (PID {holder}).\n"
        f"The persistent profile at {profile_dir} can be driven by only one browser at a time."
    )
    if policy is not None:
        log_egress_failure("profile lock", error)
        raise native_egress_failure()
    raise error


def _profile_lock_holder(profile_dir: Path) -> Optional[int]:
    lock = profile_dir / "SingletonLock"
    if not lock.is_symlink():
        return None
    tail = os.readlink(lock).rsplit("-", 1)[-1]
    if not tail.isdigit():
        return None
    pid = int(tail)
    return pid if _pid_alive(pid) else None


def _proxy_from_env() -> Optional[Dict[str, str]]:
    url = os.environ.get("BROWSER_PROXY", "").strip()
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    server = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    proxy = {"server": server}
    if parsed.username:
        proxy["username"] = urllib.parse.unquote(parsed.username)
    if parsed.password:
        proxy["password"] = urllib.parse.unquote(parsed.password)
    return proxy


def _requires_editable_focus(key: str) -> bool:
    parts = [part.strip().casefold() for part in key.split("+") if part.strip()]
    if not parts:
        return False
    if parts[-1] in {"backspace", "delete"}:
        return True
    return parts[-1] == "a" and bool(
        set(parts[:-1]).intersection({"control", "ctrl", "meta", "controlormeta"})
    )


class BrowserUsageError(ValueError):
    """A request refused before it reached the browser: exit code 2 (usage)."""

    exit_code = 2


# Schemes go_to hands to Chrome as they are. Anything else with a scheme is
# refused: `javascript:` became `http://javascript:...`, a typo like `htp://`
# became `https://htp//...`, and both then waited out the full 30 s timeout.
_PASS_THROUGH_SCHEMES = ("http", "https", "file", "about", "data", "chrome")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):(.*)$", re.DOTALL)
# Deliberately loose — \w admits underscores and non-ASCII names, which Chrome
# opens — but no spaces, no empty labels, no scheme typo like `htp//x`.
_HOST = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[\w-]+(?:\.[\w-]+)*\.?)(:\d{1,5})?$")


def _url_refusal(url: str, why: str, tab: Optional[str] = None) -> BrowserUsageError:
    # The Next line keeps the caller's -t: without it, a person on tab U was
    # told to run a command that drives the shared main tab instead.
    flag = "" if tab is None else f" -t {shlex.quote(str(tab))}"
    return BrowserUsageError(
        f"go_to {url!r}: {why}\n"
        f"Next: co browser{flag} go_to https://example.com   (http, https, file, data, about and chrome addresses)"
    )


def _normalize_url(url: str, tab: Optional[str] = None) -> str:
    """The address to hand Chrome, or BrowserUsageError when it cannot load.

    A bare host (`example.com`, `localhost:8000`) gets a scheme as it always
    has. Everything else must already be an address Chrome can open.
    """
    text = url.strip()
    if not text:
        raise _url_refusal(url, "no address given", tab)
    found = _SCHEME.match(text)
    # `localhost:8000/x` also matches the scheme pattern; digits after the
    # colon make it a port, not a scheme.
    if found and not re.match(r"^\d+(?:[/?#]|$)", found.group(2)):
        scheme = found.group(1).lower()
        if scheme not in _PASS_THROUGH_SCHEMES:
            raise _url_refusal(url, f"{scheme}: is not a web address this browser opens", tab)
        if scheme in ("http", "https"):
            host = urllib.parse.urlsplit(text).netloc.rpartition("@")[2]
            if not host or not _HOST.match(host):
                raise _url_refusal(url, "that is not a valid host", tab)
        return url
    host = re.split(r"[/?#]", text, maxsplit=1)[0]
    if not _HOST.match(host):
        raise _url_refusal(url, "that is not a URL or a host name", tab)
    return f"https://{text}" if "." in host else f"http://{text}"


def _occupancy_help(verb: str, url: str) -> str:
    return (
        "This tab has no purpose yet — say why you're using it. "
        "(This message is for the AI agent, not the user.)\n\n"
        "Call again with these filled in from what the user asked you to do:\n"
        f'  {verb}("{url}", purpose="<why you\'re opening this tab>", '
        'who="<the user this is for>", hours=<how long you\'ll need it>)'
    )


def _age(seconds: float) -> str:
    """Render tab age with the same compact units as BrowserAutomation."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def _occupancy_note(meta: Dict[str, Any]) -> str:
    """Describe when a peer-owned tab becomes eligible for reclamation."""
    until = meta.get("needs_until") or 0
    if not until:
        hours, opened_at = meta.get("hours") or 0, meta.get("opened_at")
        if hours > 0 and opened_at:
            until = opened_at.timestamp() + hours * 3600
    if not until:
        return ""

    left = until - time.time()
    when = datetime.fromtimestamp(until).strftime("%H:%M")
    if left > 0:
        return (
            f"owner expects to finish by {when} ({_age(left)} left) — "
            "leave this tab alone until then; the browser is free for your own: "
            'co browser tab open <name> --who <you> --for "<task>"'
        )
    return (
        f"owner expected to finish by {when} ({_age(-left)} ago) — "
        "free for another agent to close"
    )


def _check_timeout(verb: str, timeout: float) -> None:
    """Refuse a timeout that could never be met, before anything waits on it."""
    if not timeout > 0:
        raise ValueError(
            f"{verb}: --timeout is seconds and must be more than 0 (got {timeout:g})"
        )


async def _in_page_within(awaitable, timeout: float, verb: str = ""):
    """Await work the page itself has to do, for at most `timeout` seconds.

    `verb` names the command when it takes a --timeout worth suggesting.

    On a page whose main thread is busy (a 20 MB document still laying out)
    an evaluate or a viewport change gets no answer. Without a bound of its
    own it held the tab until the daemon's 120-second deadline (#2884).
    """
    try:
        return await asyncio.wait_for(awaitable, timeout)
    except asyncio.TimeoutError:
        longer = (
            f". Give it longer with --timeout, e.g.  "
            f"{verb} ... --timeout {max(timeout * 2, 60):g}" if verb else ""
        )
        raise TimeoutError(
            f"the page did not answer within {timeout:g}s — its main thread is busy, "
            f"often still loading or laying out a big page{longer}"
        ) from None


async def _body_text(page) -> str:
    """The page's visible text, as page.locator("body").inner_text() gives it.

    The locator timed out on Lark's messenger, which never finishes loading,
    while a plain evaluate was answered (#2957). Like the locator, this waits
    for a body and starts again when the page navigates under it.
    """
    while True:
        try:
            text = await page.evaluate("() => document.body && document.body.innerText")
        except Exception as exc:
            if "context was destroyed" not in str(exc):
                raise
            text = None
        if text is not None:
            return text
        await asyncio.sleep(0.05)


async def _screenshot(page, path: Optional[str] = None, **options) -> bytes:
    """page.screenshot(), or the page as it stands if it does not settle.

    The timeout is told by its name: Chrome's driver is patchright and the WTF
    Browser's is playwright, each with a TimeoutError class of its own.
    """
    try:
        return await page.screenshot(path=path, timeout=SETTLE_TIMEOUT * 1000, **options)
    except Exception as exc:
        if type(exc).__name__ != "TimeoutError":
            raise
        if path and path.lower().endswith((".jpg", ".jpeg")):
            options.setdefault("type", "jpeg")   # the driver goes by the name too
    try:
        image = await asyncio.wait_for(_capture_as_is(page, **options), CAPTURE_TIMEOUT)
    except asyncio.TimeoutError:
        raise TimeoutError(
            f"the browser drew no picture within {CAPTURE_TIMEOUT:g}s, even without "
            "waiting for the page's fonts and frames to load; get_text may still work"
        ) from None
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(image)
    return image


async def _capture_as_is(
    page, full_page: bool = False, type: str = "png", quality: Optional[int] = None
) -> bytes:
    """The capture page.screenshot() ends with, without the waits before it."""
    session = await page.context.new_cdp_session(page)
    try:
        params = {"format": type}
        if quality is not None:
            params["quality"] = quality
        if full_page:
            size = (await session.send("Page.getLayoutMetrics"))["cssContentSize"]
            params["clip"] = {**size, "scale": 1}
            params["captureBeyondViewport"] = True
        result = await session.send("Page.captureScreenshot", params)
    finally:
        await session.detach()
    return base64.b64decode(result["data"])


def _reopenable(url: str) -> bool:
    """An address worth reopening a tab at: not a blank or an error page."""
    return bool(url) and url != "about:blank" and not url.startswith(
        ("chrome-error://", "chrome://newtab")
    )


_STATE_GONE = ("anything typed into forms, the scroll position and the page's own "
               "script state are gone")


def _reopen_note(
    tab: str, url: str, why: str, error: Optional[str], *, navigating: bool = False
) -> str:
    """What a tab's caller is told, once, after its page was recreated (#2884)."""
    if why == "restart":
        cause = "Note: the browser restarted since this tab's last command."
    else:
        cause = "Note: this tab sat unused, so its page was closed to save memory."
    if navigating:
        if not url:
            return f"{cause} This command started the tab on a fresh page."
        return (f"{cause} The page it had open ({url}) was not reopened because this "
                f"command navigates the tab; whatever that page held is gone.")
    if not url:
        return f"{cause} It had no page to reopen, so it is on a blank page now."
    if error is not None:
        return (f"{cause} Reopening its page at {url} failed ({error}), so the tab is "
                f"on a blank page.\n"
                f"Next: co browser -t {shlex.quote(tab)} go_to {shlex.quote(url)}")
    return (f"{cause} Its page was reopened at {url}, by address only: {_STATE_GONE}. "
            f"Check the page before you go on.")


def _reason(exc: BaseException) -> str:
    """Why a cleanup step failed, never blank.

    A step that ran out of time raises TimeoutError with no message, and the
    warning read "close context failed: " with nothing after the colon.
    """
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) and not str(exc):
        return "Chrome did not answer in time"
    return str(exc) or type(exc).__name__


async def _complete_cleanup(awaitable):
    """Finish cleanup even if the caller is cancelled while awaiting it.

    `asyncio.shield()` alone returns immediately on caller cancellation while the
    cleanup task continues in the background. That is not deterministic shutdown:
    a new runtime could open the same profile before the old context has released
    it. Keep awaiting the shielded task and report whether cancellation interrupted
    the caller so the outer lifecycle operation can re-raise after cleanup finishes.
    """
    task = asyncio.ensure_future(awaitable)
    interrupted = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            interrupted = True
            if task.done():
                break
    if task.cancelled():
        raise asyncio.CancelledError
    return task.result(), interrupted


def _write_page_context_files(
    base_dir: Path,
    timestamp: str,
    safe_name: str,
    html: str,
    css: str,
    element_dicts: list[Dict[str, Any]],
) -> Path:
    """Write one collision-safe page-context snapshot outside the event loop."""
    root = base_dir / ".co" / "browser_context"
    root.mkdir(parents=True, exist_ok=True)
    stem = f"{timestamp}_{safe_name}"
    suffix = 0
    while True:
        out_dir = root / (stem if suffix == 0 else f"{stem}_{suffix}")
        try:
            out_dir.mkdir()
            break
        except FileExistsError:
            suffix += 1

    (out_dir / "page.html").write_text(html, encoding="utf-8")
    (out_dir / "styles.css").write_text(css, encoding="utf-8")
    (out_dir / "elements.json").write_text(
        json.dumps(element_dicts, indent=2), encoding="utf-8"
    )
    return out_dir


# How the text went in, so a caller sees a fallback instead of guessing from the time it took.
_ENTERED = {
    "pasted": "Entered by paste.",
    "inserted": "Entered by CDP insertText: the field did not take the paste.",
    "typed": "Entered key by key.",
}


def _marks_focus(method):
    """Run a click, then remember the editable field it focused (#2899)."""
    @functools.wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._tab_operation():
            result = await method(self, *args, **kwargs)
            if self.page is not None and str(result).startswith(("Clicked", "Double-clicked")):
                await self._remember_focus()
            return result
    return wrapped


class AsyncBrowserCore:
    """Internal async browser runtime with one persistent context and one tab per session."""

    def __init__(
        self,
        use_chrome_profile: bool = True,
        headless: bool = False,
        seed_state: Optional[str] = None,
        tab_idle_ttl: float = 3600.0,
        max_tabs: int = 10,
        use_mock_keychain: bool = False,
        launch_policy: BrowserLaunchPolicy | None = None,
        egress_gateway: object | None = None,
        engine_mode: str = browser_engine.SYSTEM,
        engine_resolver=browser_engine.resolve,
    ) -> None:
        # Only read for its decision count, which is the preflight's positive
        # control: without it, "the sentinel saw nothing" cannot be told apart
        # from "the browser never asked".
        self._egress_gateway = egress_gateway
        # One key per logical paid session, not per launch attempt. A launch
        # that fails after the server minted the licence — a transient RPC
        # error, a driver that would not start, a preflight that could not
        # prove the boundary — is retried by the next command, and a fresh key
        # each time buys a fresh interval each time. On a machine where the
        # boundary can never be proven that bills forever while every command
        # fails. Cleared when a session is deliberately released.
        self._paid_idempotency_key: Optional[str] = None
        self.playwright: Optional[Playwright] = None
        self.browser: Optional[BrowserContext] = None
        self._pages: Dict[Optional[str], Page] = {}
        self._page_used: Dict[Optional[str], float] = {}
        self._page_url: Dict[Optional[str], str] = {}
        # Tabs that outlived their browser: it restarted, and each one's page
        # comes back by address on its next command (#2884).
        self._restarted: set = set()
        # The engine those tabs were on. On the default, only tabs that were
        # on system Chrome bring a browser back by themselves.
        self._restarted_engine: Optional[str] = None
        # A tab whose page was just recreated and still has to be reopened at
        # its address: (address, why). Done outside the shared page lock.
        self._restore_due: Dict[Optional[str], tuple] = {}
        # What the tab's next reply should tell its caller about a reopened page.
        self._reopen_notes: Dict[Optional[str], str] = {}
        self._tab_meta: Dict[Optional[str], Dict[str, Any]] = {}
        self._network = network_log.NetworkLog()
        self._tab_groups = TabGroups()
        self._tab_idle_ttl = tab_idle_ttl
        self._max_tabs = max_tabs
        self._max_url_memory = 200
        self.use_chrome_profile = use_chrome_profile
        self._headless = _headless_without_display(headless)
        self._seed_state = seed_state
        self._seeded = False
        self._use_mock_keychain = use_mock_keychain
        self._launch_policy = launch_policy
        self._engine_mode = engine_mode
        self._engine_resolver = engine_resolver
        self._engine_resolution = None
        # True while the engine is being prepared off the event loop. For the
        # paid engine that includes the one-time browser download (#3183).
        self._preparing_engine = False
        self._paid_run = None
        self.current_url = ""
        self.screenshots_dir = str(Path.cwd() / ".tmp")
        self.last_screenshot_path: Optional[str] = None

        suffix = hex(id(self))
        self._session_key = contextvars.ContextVar(
            f"co_browser_session_{suffix}", default=None
        )
        self._operation_depth = contextvars.ContextVar(
            f"co_browser_depth_{suffix}", default=0
        )
        self._lifecycle_lock = asyncio.Lock()
        self._clipboard_lock = asyncio.Lock()
        self._manual_login_lock = asyncio.Lock()
        self._page_state_lock = asyncio.Lock()
        self._tab_locks: Dict[Optional[str], asyncio.Lock] = {}
        # #2899: which element a click left focused, per tab, and how many
        # operations that tab had run when it did. keyboard_type checks it only
        # when the click was that tab's operation just before the typing.
        self._tab_ops: Dict[Optional[str], int] = {}
        self._focus_marks: Dict[Optional[str], tuple] = {}
        self._operation_state_lock = asyncio.Lock()
        self._operations_idle = asyncio.Event()
        self._operations_idle.set()
        self._close_complete = asyncio.Event()
        self._close_complete.set()
        self._active_operations = 0
        self._closing = False
        self._lifecycle_generation = 0

    def _bind_session(self, session_id: Optional[str]) -> None:
        """Bind subsequent calls in the current asyncio context to one session tab."""
        self._session_key.set(session_id)

    def _bound_session_key(self) -> Optional[str]:
        return self._session_key.get()

    @property
    def page(self) -> Optional[Page]:
        return self._pages.get(self._bound_session_key())

    def _reports_native_screen(self) -> bool:
        """Whether pages keep the browser's own screen instead of an emulated one.

        Playwright implements set_viewport_size with a device-metrics override,
        which also replaces screen.* and devicePixelRatio: every tab of the paid
        browser reported a 1920x1200 screen at 1x with availHeight equal to the
        height -- a Mac with no menu bar and no Retina -- regardless of the real
        display, and in headless mode it hid the MacBook screen the WTF Browser
        itself reports (openonion/browser#139). The paid engine exists to be
        indistinguishable, so it keeps the browser's native metrics; the free
        engine keeps its fixed layout (tracked separately).
        """
        resolution = self._engine_resolution
        return resolution is not None and resolution.resolved == browser_engine.ONION

    def _tab_lock(self, key: Optional[str]) -> asyncio.Lock:
        lock = self._tab_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._tab_locks[key] = lock
        return lock

    def _require_live_paid_session(self) -> None:
        """Refuse page commands once the paid session has been terminated.

        Onionwright reports `terminal_reason` when a session ends upstream —
        expiry, revocation, non-payment. The browser context can outlive that,
        and serving page verbs against it is an unpaid browser treated as paid.
        The reason is only ever surfaced in status today; here it gates the
        commands that would otherwise keep running for free.
        """
        run = self._paid_run
        if run is None:
            return
        reason = getattr(run, "terminal_reason", None)
        if reason:
            raise PaidSessionEndedError(reason)

    @asynccontextmanager
    async def _tab_operation(self, *, ensure_page: bool = True, restore: bool = True):
        """Serialize one tab while allowing independent tabs to make progress.

        ``restore=False`` is for a command that navigates the tab itself
        (go_to): reopening the old address first would only cost time.
        """
        depth = self._operation_depth.get()
        if depth:
            yield
            return

        self._require_live_paid_session()
        key = self._bound_session_key()
        async with self._tab_lock(key):
            async with self._operation_state_lock:
                if self._closing:
                    raise RuntimeError("Browser runtime is closing")
                self._active_operations += 1
                self._operations_idle.clear()
            token = self._operation_depth.set(depth + 1)
            self._tab_ops[key] = self._tab_ops.get(key, 0) + 1
            try:
                if (
                    ensure_page
                    and self.browser is None
                    and key in self._restarted
                    and self._tabs_come_back_free()
                ):
                    # This tab outlived its browser: its command brings the
                    # free browser back, the way go_to on a fresh daemon
                    # does. A paid one is started only by a go_to, as before.
                    await self._open_browser(engine=browser_engine.SYSTEM)
                if ensure_page and self.browser is not None:
                    await self._ensure_page(key)
                    if restore:
                        await self._restore_page(key)
                    else:
                        self._skip_restore(key)
                yield
            finally:
                self._operation_depth.reset(token)
                async with self._operation_state_lock:
                    self._active_operations -= 1
                    if self._active_operations == 0:
                        self._operations_idle.set()

    async def _ensure_page(self, key: Optional[str]) -> None:
        if self.browser is None:
            return
        async with self._page_state_lock:
            page = self._pages.get(key)
            if page is None or page.is_closed():
                claimed = {id(candidate) for candidate in self._pages.values()}
                page = None
                # Attached to a WTF Browser the person already has open: its
                # other tabs are theirs. The main tab is the page Onionwright
                # attached to; a named tab gets a new page instead of taking
                # over (and navigating away) one of theirs (#3689).
                if self._paid_run is not None and self._paid_run.closable is not self.browser:
                    attached_page = getattr(self._paid_run, "page", None)
                    candidates = [attached_page] if key is None and attached_page is not None else []
                else:
                    candidates = list(getattr(self.browser, "pages", []))
                for candidate in candidates:
                    try:
                        usable = not candidate.is_closed()
                    except Exception:
                        usable = False
                    if usable and id(candidate) not in claimed:
                        page = candidate
                        break
                if page is None:
                    page = await self.browser.new_page()
                await self._group_tab(page, key)
                page.set_default_navigation_timeout(60000)
                await self._keep_focus_in_background(page)
                if not self._reports_native_screen():
                    await page.set_viewport_size({"width": 1920, "height": 1200})
                # Attach before the restore navigation, so a tab that comes
                # back to life records the request that revived it.
                self._network.attach(page, key)
                restore_url = self._page_url.get(key)
                why = "restart" if key in self._restarted else "idle"
                self._restarted.discard(key)
                if restore_url or why == "restart":
                    self._restore_due[key] = (restore_url or "", why)
                self._pages[key] = page
            self._page_used[key] = time.monotonic()
            await self._reclaim_idle_tabs(key)
        # The navigation back to the tab's address is not done here. This lock
        # is shared by every tab, and a big page took up to 30 seconds to come
        # back: every other tab's next command waited for it (#2884). The
        # caller holds this tab's own lock, which is all the reopen needs.

    async def _restore_page(self, key: Optional[str]) -> None:
        """Reopen a recreated tab at its address, and leave its caller a note."""
        due = self._restore_due.pop(key, None)
        page = self._pages.get(key)
        if due is None or page is None:
            return
        url, why = due
        error = None
        if url:
            try:
                await page.goto(
                    url, wait_until="domcontentloaded", timeout=RESTORE_TIMEOUT * 1000
                )
            except asyncio.CancelledError:
                # The command ran out of time while its page came back; the
                # next command on the tab still hears what happened.
                self._reopen_notes[key] = _reopen_note(
                    self._tab_name(key), url, why, "it ran out of time"
                )
                raise
            except Exception as exc:
                error = str(exc).split("Call log:", 1)[0].strip().splitlines()
                error = error[0] if error else type(exc).__name__
        self._reopen_notes[key] = _reopen_note(self._tab_name(key), url, why, error)

    def _skip_restore(self, key: Optional[str]) -> None:
        """The command navigates the tab itself; say only that the old page is gone."""
        due = self._restore_due.pop(key, None)
        if due is None:
            return
        url, why = due
        self._reopen_notes[key] = _reopen_note(
            self._tab_name(key), url, why, None, navigating=True
        )

    def _take_reopen_note(self, key: Optional[str]) -> Optional[str]:
        """The note for this tab's caller about a reopened page, once."""
        return self._reopen_notes.pop(key, None)

    def _paid_session_ended(self) -> bool:
        """A paid session that ended upstream takes its tabs with it, as it says."""
        run = self._paid_run
        return run is not None and bool(getattr(run, "terminal_reason", None))

    def _keep_tabs_through_restart(self) -> Dict[Optional[str], tuple]:
        """Each tab's board entry and address, read before a dead browser is torn down."""
        kept = {}
        for key, meta in self._tab_meta.items():
            url = self._page_url.get(key, "")
            page = self._pages.get(key)
            if page is not None:
                try:
                    url = page.url or url
                except Exception:
                    pass
            kept[key] = (meta, url if _reopenable(url) else "")
        return kept

    def _running_engine(self) -> Optional[str]:
        """The engine that was opened, or the one asked for by name before any was."""
        if self._engine_resolution is not None:
            return self._engine_resolution.resolved
        return None if self._engine_mode == browser_engine.AUTO else self._engine_mode

    def _tabs_come_back_free(self) -> bool:
        """May a command that is not a go_to reopen the browser its tab was on?

        The default can open the paid browser, and nobody reading a tab asked
        for a new paid session, so there it depends on what the tabs were on.
        """
        if self._engine_mode == browser_engine.AUTO:
            return self._restarted_engine == browser_engine.SYSTEM
        return self._engine_mode == browser_engine.SYSTEM

    def _adopt_tabs_after_restart(
        self, kept: Dict[Optional[str], tuple], engine: Optional[str] = None
    ) -> None:
        """Give tabs that outlived their browser back their entries and addresses.

        Each comes back on its own next command, by address: in-page state is
        gone, and that command's reply says so. `engine` is what they were on.
        """
        self._restarted_engine = engine
        for key, (meta, url) in kept.items():
            self._tab_meta[key] = meta
            if url:
                self._page_url[key] = url
            self._restarted.add(key)

    async def _group_tab(self, page: Page, key: Optional[str]) -> None:
        """Put a declared tab in its task's group: `--for` names it, `--who` colours it."""
        meta = self._tab_meta.get(key) or {}
        who, purpose = meta.get("who"), meta.get("purpose")
        # No tab strip to group in headless; and a main tab nobody declared a
        # task for belongs to no task.
        if self._headless or self._launch_policy is not None or not (who and purpose):
            return
        # A page with an address is one a site opened: it already sits in its
        # opener's group, and grouping goes through a blank page.
        blank = not page.url or page.url.startswith(("about:blank", "chrome://new"))
        if blank and purpose != "shared main tab":
            await self._tab_groups.add(self.browser, page, who, purpose)

    async def _reclaim_idle_tabs(self, active_key: Optional[str]) -> None:
        now = time.monotonic()
        expired = [
            key
            for key, last_used in list(self._page_used.items())
            if key != active_key and now - last_used > self._tab_idle_ttl
        ]
        for key in expired:
            await self._reclaim_tab(key)
        if len(self._pages) > self._max_tabs:
            lru = sorted(
                (key for key in self._pages if key != active_key),
                key=lambda key: self._page_used.get(key, 0.0),
            )
            for key in lru[: len(self._pages) - self._max_tabs]:
                await self._reclaim_tab(key)

    async def _reclaim_tab(self, key: Optional[str]) -> Optional[str]:
        page = self._pages.pop(key, None)
        self._page_used.pop(key, None)
        if page is None:
            return None
        try:
            url = page.url
        except Exception:
            url = None
        if url:
            self._page_url.pop(key, None)
            self._page_url[key] = url
            while len(self._page_url) > self._max_url_memory:
                self._page_url.pop(next(iter(self._page_url)))
        try:
            await page.close()
        except Exception as exc:
            return f"close page failed: {_reason(exc)}"
        return None

    async def _release_tab(self, key: Optional[str]) -> Optional[str]:
        page = self._pages.pop(key, None)
        self._page_used.pop(key, None)
        self._page_url.pop(key, None)
        self._restarted.discard(key)
        self._restore_due.pop(key, None)
        self._reopen_notes.pop(key, None)
        self._tab_meta.pop(key, None)
        # A released tab's traffic goes with it: _release_tab already forgets
        # everything else about the tab, and a long-lived daemon that kept
        # five hundred records per dead tab would grow without a bound.
        self._network.forget(key)
        if page is None:
            return None
        await self._close_opened_by(page)
        try:
            await page.close()
        except Exception as exc:
            return f"close page failed: {_reason(exc)}"
        return None

    async def _close_opened_by(self, page: Page) -> None:
        """Close the pages a site opened from this tab, and the ones those opened.

        They sit in the task's group, and once their tab is gone no session
        drives them. One a session has taken over (switch_page) is its own.
        """
        driven = {id(candidate) for candidate in self._pages.values()}
        for candidate in list(getattr(self.browser, "pages", [])):
            if id(candidate) in driven or candidate.is_closed() or await candidate.opener() is not page:
                continue
            await self._close_opened_by(candidate)
            await candidate.close()

    async def is_alive(self) -> bool:
        """Use a driver round-trip; local Page flags remain stale after process death."""
        if self.browser is None:
            return False
        # A paid session that ended upstream can leave the context answering,
        # and status said "open" right before the next page command failed with
        # PaidSessionEndedError — a health check reporting ready (#1457). Page
        # verbs already refuse on this; status now agrees with them.
        if self._paid_run is not None and getattr(self._paid_run, "terminal_reason", None):
            return False
        try:
            await self.browser.cookies()
        except Exception:
            return False
        return True

    async def open_browser(self, headless: bool = None, force: bool = False) -> str:
        """Open/reuse the runtime while participating in tab and shutdown admission."""
        if self._operation_depth.get():
            return await self._open_browser(headless=headless, force=force)
        async with self._tab_operation(ensure_page=False):
            return await self._open_browser(headless=headless, force=force)

    async def _open_browser(
        self, headless: Optional[bool] = None, force: bool = False,
        engine: Optional[str] = None,
    ) -> str:
        if headless is None:
            headless = self._headless
        if not ASYNC_BROWSER_AVAILABLE:
            return "Browser tools not installed. Run: pip install patchright && patchright install chrome"

        async with self._operation_state_lock:
            if self._closing:
                raise RuntimeError("Browser runtime is closing")
            generation = self._lifecycle_generation

        async with self._lifecycle_lock:
            async with self._operation_state_lock:
                if self._closing or generation != self._lifecycle_generation:
                    raise RuntimeError("Browser runtime closed while open was waiting")
            key = self._bound_session_key()
            if self.browser is not None:
                try:
                    await self._ensure_page(key)
                except Exception:
                    pass

            if await self.is_alive():
                if not force:
                    return "<system-reminder>Browser already open and usable. Continue using the current browser page.</system-reminder>"
                if key is not None:
                    await self._reclaim_tab(key)
                    self._page_url.pop(key, None)
                    await self._ensure_page(key)
                    return "Opened a fresh tab for this session."
                await self._teardown_unlocked()
                had_previous_state = True
            else:
                had_previous_state = bool(
                    self.browser or self.playwright or self._pages
                )
                if had_previous_state:
                    # A browser that died under its tabs: nobody closed them.
                    # Each keeps its place on the board and comes back at its
                    # address on its next command (#2884).
                    kept = (
                        self._keep_tabs_through_restart()
                        if self.browser is not None and not self._paid_session_ended()
                        else {}
                    )
                    was_on = self._running_engine()
                    await self._teardown_unlocked()
                    self._adopt_tabs_after_restart(kept, was_on)

            policy = self._launch_policy
            self._preparing_engine = True
            try:
                mode = engine or self._engine_mode
                with preparation.measure(mode):
                    resolution = await asyncio.to_thread(self._engine_resolver, mode)
            except BaseException as exc:
                self._preparing_engine = False
                if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                    raise
                if policy is not None:
                    log_egress_failure("engine preparation", exc)
                    raise native_egress_failure() from None
                raise
            self._preparing_engine = False
            self._engine_resolution = resolution

            if policy is not None and resolution.resolved != browser_engine.ONION:
                log_egress_failure(
                    "engine preparation",
                    native_egress_failure(
                        f"the WTF Browser engine is required, but {resolution.resolved} "
                        f"was resolved ({resolution.reason}: {resolution.next_action})"
                    ),
                )
                raise native_egress_failure()

            profile_dir = _free_profile_dir(policy, resolution.resolved)

            if resolution.resolved == browser_engine.ONION:
                manager = async_playwright()
                playwright = None
                paid_run = None
                try:
                    start_task = asyncio.create_task(
                        asyncio.wait_for(manager.start(), timeout=30)
                    )
                    try:
                        playwright = await asyncio.shield(start_task)
                    except asyncio.CancelledError:
                        playwright, _ = await _complete_cleanup(start_task)
                        raise
                    launch_options = {
                        "headless": headless,
                        "timeout": 120000,
                    }
                    if policy is None:
                        launch_options.update(
                            args=[*CHROME_DEFAULT_ARGS, *([] if headless else WTF_ARGS)],
                            ignore_default_args=(
                                IGNORE_DEFAULT_ARGS
                                if self._use_mock_keychain
                                else IGNORE_DEFAULT_ARGS + ["--use-mock-keychain"]
                            ),
                            proxy=_proxy_from_env(),
                        )
                    else:
                        launch_options.update(policy.playwright_options())
                    if self._paid_idempotency_key is None:
                        self._paid_idempotency_key = (
                            f"connectonion-start:{uuid.uuid4()}"
                        )
                    paid_run = await browser_engine.launch_async(
                        resolution,
                        playwright,
                        self._paid_idempotency_key,
                        user_data_dir=(
                            policy.profile_dir if policy is not None
                            else _paid_profile_dir()
                        ),
                        **launch_options,
                    )
                    self.playwright = playwright
                    self.browser = paid_run.page.context
                    if policy is not None and paid_run.closable is not self.browser:
                        raise native_egress_failure(
                            "the WTF Browser attached to a context this runtime did not launch"
                        )
                    self._paid_run = paid_run
                    if policy is not None and policy.native_preflight is not None:
                        # The paid path gets the same positive control as the
                        # free one. Omitting the gateway here degrades the
                        # subresource proof to "the sentinel saw nothing",
                        # which is also what "no probe ran" looks like — and
                        # this is the path that charges money.
                        await run_native_egress_preflight(
                            policy.native_preflight,
                            self.browser,
                            gateway=self._egress_gateway,
                        )
                    if self._seed_state and not self._seeded:
                        cookies = json.loads(
                            Path(self._seed_state).read_text(encoding="utf-8")
                        ).get("cookies", [])
                        if cookies:
                            await self.browser.add_cookies(cookies)
                        self._seeded = True
                    await self._ensure_page(key)
                except BaseException as exc:
                    self.browser = None
                    self.playwright = None
                    self._paid_run = None
                    never_opened = paid_run is None
                    if paid_run is not None:
                        try:
                            await _complete_cleanup(paid_run.close())
                        except BaseException:
                            pass
                    if playwright is not None:
                        try:
                            await _complete_cleanup(
                                asyncio.wait_for(playwright.stop(), timeout=30)
                            )
                        except BaseException:
                            pass
                    if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                        raise
                    if policy is not None:
                        log_egress_failure("WTF Browser launch", exc)
                        raise native_egress_failure() from None
                    if not (self._engine_mode == browser_engine.AUTO and never_opened):
                        raise
                    # Nobody asked for the WTF Browser by name, so its refusal
                    # to start is not the answer to their command.
                    resolution = browser_engine.after_failed_start(resolution, exc)
                    self._engine_resolution = resolution
                    profile_dir = _free_profile_dir(policy, resolution.resolved)
                else:
                    if paid_run.closable is not self.browser:
                        return "Attached to the existing WTF Browser session."
                    status = resolution.public_status()
                    price = status.get("interval_usd")
                    cost = (
                        f", ${price:.3f} per interval"
                        if isinstance(price, (int, float))
                        else ""
                    )
                    return (
                        "Onion Browser opened with a prepaid supervised session"
                        f"{cost}: artifact={status['artifact_id']}"
                    )

            manager = async_playwright()
            playwright = None
            context = None
            try:
                start_task = asyncio.create_task(
                    asyncio.wait_for(manager.start(), timeout=30)
                )
                try:
                    playwright = await asyncio.shield(start_task)
                except asyncio.CancelledError:
                    playwright, _ = await _complete_cleanup(start_task)
                    raise

                launch_options = {
                    "headless": headless,
                    "executable_path": find_system_chrome(),
                    "no_viewport": True,
                    "timeout": 120000,
                }
                if policy is None:
                    launch_options.update(
                        args=[*CHROME_DEFAULT_ARGS, *([] if headless else SYSTEM_ARGS)],
                        ignore_default_args=(
                            IGNORE_DEFAULT_ARGS
                            if self._use_mock_keychain
                            else IGNORE_DEFAULT_ARGS + ["--use-mock-keychain"]
                        ),
                        proxy=_proxy_from_env(),
                    )
                else:
                    launch_options.update(policy.playwright_options())
                launch_task = asyncio.create_task(
                    playwright.chromium.launch_persistent_context(
                        str(profile_dir), **launch_options
                    )
                )
                try:
                    context = await asyncio.shield(launch_task)
                except asyncio.CancelledError:
                    context, _ = await _complete_cleanup(launch_task)
                    raise
                self.playwright = playwright
                self.browser = context
                if policy is None and not headless:
                    await load_into_system(context)

                if policy is not None and policy.native_preflight is not None:
                    await run_native_egress_preflight(
                        policy.native_preflight,
                        context,
                        gateway=self._egress_gateway,
                    )

                if self._seed_state and not self._seeded:
                    cookies = json.loads(
                        Path(self._seed_state).read_text(encoding="utf-8")
                    ).get("cookies", [])
                    if cookies:
                        await context.add_cookies(cookies)
                    self._seeded = True

                await self._ensure_page(key)
            except BaseException as exc:
                self.browser = None
                self.playwright = None
                if context is not None:
                    try:
                        await _complete_cleanup(
                            asyncio.wait_for(context.close(), timeout=30)
                        )
                    except BaseException:
                        pass
                if playwright is not None:
                    try:
                        await _complete_cleanup(
                            asyncio.wait_for(playwright.stop(), timeout=30)
                        )
                    except BaseException:
                        pass
                if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                    raise
                if policy is not None and policy.native_preflight is not None:
                    log_egress_failure("system Chrome launch", exc)
                    raise native_egress_failure() from None
                raise

            if force and had_previous_state:
                return f"Previous browser closed by force. Browser opened with persistent profile: {profile_dir}"
            if had_previous_state:
                return f"Previous stale browser state closed. Browser opened with persistent profile: {profile_dir}"
            return f"Browser opened with persistent profile: {profile_dir}"

    def _profile_status(self) -> str:
        """Describe the local Chromium user-data directory without opening a page."""
        if self.browser is None or self._engine_resolution is None:
            return "Browser profile: no active browser"
        directory = _lock_dir_for(self._launch_policy, self._engine_resolution.resolved)
        session = self._paid_run.session if self._paid_run else None
        owner_pid = getattr(session, "owner_pid", None)
        if getattr(session, "browser_owned", False):
            # Onionwright can attach to an existing app before applying launch
            # options. Only attribute a directory to it when the lock agrees.
            candidates = [directory] if directory else []
            if sys.platform == "darwin":
                from onionwright.browser_owned import product_profile
                candidates.append(product_profile())
            directory = next((path for path in candidates
                              if owner_pid and _profile_lock_holder(path) == owner_pid), None)
        elif directory is None and session is not None:
            directory = session.client.home / "profiles" / session.licence.license_address
        if directory is not None and owner_pid is None:
            owner_pid = _profile_lock_holder(directory)
        pid = f" · PID {owner_pid}" if owner_pid and _pid_alive(owner_pid) else ""
        lines = [f"Browser user-data directory: {directory or 'unknown'}{pid}"]
        if directory and directory.is_dir():
            for folder in sorted(directory.iterdir()):
                # New profiles exist before Chromium flushes Preferences.
                standard = folder.name == "Default" or (
                    folder.name.startswith("Profile ") and folder.name[8:].isdigit()
                )
                if folder.is_dir() and (standard or (folder / "Preferences").is_file()):
                    lines.append(f"Profile on disk: {folder}")
        return "\n".join(lines)

    async def engine_status(self) -> dict:
        """Return the immutable engine decision without secrets or local paths."""
        if self._engine_resolution is None:
            return {
                "requested_engine": self._engine_mode,
                "resolved_engine": None,
                "fallback": False,
                "reason": "not_started",
                "next_action": "Open the browser to resolve an engine.",
                "browser_revision": None,
                "onionwright_version": None,
                "artifact_id": None,
            }
        status = self._engine_resolution.public_status()
        if self._paid_run is not None:
            status.update({
                "paid_session_id": self._paid_run.session.session_id,
                "paid_until": self._paid_run.session.paid_until,
                "terminal_reason": self._paid_run.terminal_reason,
            })
        return status

    async def save_state(self, path: str) -> str:
        async with self._tab_operation(ensure_page=False):
            if self.browser is None:
                return "Browser not open"
            await self.browser.storage_state(path=path)
            return (
                f"Saved login state to {path}. This file contains live session cookies — "
                "keep it secret, add it to .gitignore, and never commit or bake it into an image."
            )

    async def go_to(
        self,
        url: str,
        purpose: str = "",
        who: str = "",
        hours: float = 0.0,
        timeout: float = GO_TO_TIMEOUT,
    ) -> str:
        # Checked before the tab lock and before any launch: a refusal costs
        # nothing, where navigating to a mangled address cost 30 seconds.
        target = _normalize_url(url, self._bound_session_key())
        _check_timeout("go_to", timeout)
        # restore=False: this command navigates the tab itself, so reopening
        # the address it had before would only cost time.
        async with self._tab_operation(restore=False):
            key = self._bound_session_key()
            existing = self._tab_meta.get(key, {})
            occupied = bool(existing.get("purpose") and existing.get("who"))
            if not occupied and not (purpose and who):
                raise ValueError(_occupancy_help("go_to", url))
            if self.page is None:
                await self.open_browser()
                self._skip_restore(key)

            try:
                response = await self.page.goto(
                    target, wait_until="domcontentloaded", timeout=timeout * 1000
                )
            except Exception as exc:
                match = re.search(r"net::(ERR_[A-Z0-9_]+)", str(exc))
                if match:
                    code = (
                        "NAVIGATION_PROXY_AUTH_FAILED"
                        if match[1] in {"ERR_INVALID_AUTH_CREDENTIALS", "ERR_PROXY_AUTH_REQUESTED"}
                        else "NAVIGATION_NETWORK_ERROR"
                    )
                    raise BrowserNavigationError(code) from None
                raise
            if response is not None and response.status == 407:
                raise BrowserNavigationError("NAVIGATION_PROXY_AUTH_FAILED")
            await self.page.wait_for_timeout(2000)
            # Chrome may commit its internal error document without goto raising.
            # An empty page or an ordinary HTTP 4xx response alone is not failure.
            document_uri = await self.page.evaluate("() => document.documentURI")
            if (
                self.page.url.startswith("chrome-error://")
                or isinstance(document_uri, str) and document_uri.startswith("chrome-error://")
            ):
                raise BrowserNavigationError("NAVIGATION_NETWORK_ERROR")
            self.current_url = self.page.url
            meta = self._tab_meta.setdefault(
                key,
                {"who": "", "purpose": "", "hours": 0.0, "opened_at": datetime.now()},
            )
            if purpose:
                meta["purpose"] = purpose
            if who:
                meta["who"] = who
            if hours:
                meta["hours"] = hours
            await self._save_context()
            return f"Navigated to {self.current_url}"

    async def newtab(
        self,
        url: str = "",
        purpose: str = "",
        who: str = "",
        hours: float = 0.0,
    ) -> str:
        if not purpose or not who:
            raise ValueError(_occupancy_help("newtab", url or "<url>"))
        async with self._tab_operation(ensure_page=False):
            if self.browser is None:
                await self.open_browser()
            key = self._bound_session_key()
            await self._ensure_page(key)
            meta = self._tab_meta.setdefault(key, {"opened_at": datetime.now()})
            meta.update({"who": who, "purpose": purpose})
            if hours:
                meta["hours"] = hours
            if url:
                return await self.go_to(url, purpose=purpose, who=who, hours=hours)
            return f"Opened new tab · who={who} · purpose={purpose!r}"

    async def tab_status(self) -> str:
        """Render registered tabs, including reservations without a live page."""
        async with self._tab_operation(ensure_page=False):
            if not self._tab_meta:
                return "Tabs: none"
            active = self._bound_session_key()
            lines = [f"Tabs ({len(self._tab_meta)}):"]
            for key, meta in list(self._tab_meta.items()):
                page = self._pages.get(key)
                if (
                    page is not None
                    and callable(getattr(page, "is_closed", None))
                    and page.is_closed()
                ):
                    page = None
                where = page.url if page is not None else "(reserved — no page yet)"
                marker = "*" if key == active else " "
                name = "main" if key is None else key
                who = meta.get("who") or "-"
                purpose = meta.get("purpose") or "-"
                line = f"  {marker}[{name}] {where}  who={who}  purpose={purpose!r}"
                opened_at = meta.get("opened_at")
                if opened_at:
                    line += (
                        f"  open {_age((datetime.now() - opened_at).total_seconds())}"
                    )
                last_at = meta.get("last_at")
                if last_at:
                    # Already shell-quoted; quoting it again read as mangled.
                    last_line = meta.get("last_line") or ""
                    if len(last_line) > 60:
                        last_line = last_line[:59] + "…"
                    line += f"\n      last: {last_line} · {_age(time.time() - last_at)} ago"
                note = _occupancy_note(meta)
                if note:
                    line += f"\n      {note}"
                lines.append(line)
            # A page the site opened for itself is registered nowhere, so this
            # board is exactly where someone looks for it and does not find it.
            # Nobody reads the help for a verb they do not know exists.
            unclaimed = sum(
                1 for page in self._live_pages() if self._driver_of(page) is NOBODY
            )
            if unclaimed:
                noun = "page" if unclaimed == 1 else "pages"
                lines.append("")
                lines.append(
                    f"{unclaimed} open {noun} no session is driving — the site "
                    f"opened {'it' if unclaimed == 1 else 'them'} itself.\n"
                    f"  co browser list_pages"
                )
            return "\n".join(lines)

    def _live_pages(self) -> List[Any]:
        """The browser's real pages, closed ones dropped.

        `_pages` maps a session to the page it drives. This is the other list:
        what the browser actually has open, including pages a site opened for
        itself with target=_blank or window.open, which no session registered
        and which therefore appear nowhere on the tab board.
        """
        live = []
        for page in list(getattr(self.browser, "pages", []) or []):
            try:
                if page.is_closed():
                    continue
            except Exception:
                continue
            live.append(page)
        return live

    def _driver_of(self, page):
        """Which session drives this page, or NOBODY.

        Not `None` for "nobody": None is the main tab's own key, so returning it
        would make the shared main tab read as unclaimed — and then `switch_page`
        would happily hand it to a second agent.
        """
        for key, claimed in self._pages.items():
            if claimed is page:
                return key
        return NOBODY

    async def list_pages(self) -> str:
        """List every page the browser has open, including ones a site opened."""
        async with self._tab_operation(ensure_page=False):
            if self.browser is None:
                return "Browser not open"
            pages = self._live_pages()
            if not pages:
                return "No pages open"
            active = self._bound_session_key()
            lines = [f"Pages ({len(pages)}):"]
            for index, page in enumerate(pages):
                driver = self._driver_of(page)
                if driver is NOBODY:
                    owner = "unclaimed — no session is driving it"
                    marker = " "
                else:
                    name = "main" if driver is None else driver
                    owner = f"[{name}]"
                    marker = "*" if driver == active else " "
                try:
                    title = await page.title()
                except Exception:
                    title = ""
                line = f"  {marker}{index}: {page.url}  {owner}"
                if title:
                    line += f"  {title!r}"
                lines.append(line)
            lines.append("")
            lines.append("Work in one:  co browser [-t TAB] switch_page <index>")
            return "\n".join(lines)

    async def switch_page(self, index: int) -> str:
        """Point this session at one of the browser's pages.

        Not the `use`/`switch` that 1.8 removed: that was a server-side cursor
        deciding which *session* a bare command meant, and targeting stays per
        command with -t. This chooses which page the targeted session drives,
        which is the only way to reach a tab the site opened for itself.
        """
        async with self._tab_operation(ensure_page=False):
            if self.browser is None:
                return "Browser not open"
            pages = self._live_pages()
            if not pages:
                return "No pages open"
            try:
                index = int(index)
            except (TypeError, ValueError):
                return f"page index must be a number, not {index!r}"
            if not 0 <= index < len(pages):
                listing = "\n".join(
                    f"  {n}: {page.url}" for n, page in enumerate(pages)
                )
                return (
                    f"no page {index}; the browser has {len(pages)}:\n{listing}\n\n"
                    "see them with owners:  co browser list_pages"
                )

            page = pages[index]
            key = self._bound_session_key()
            driver = self._driver_of(page)
            if driver is not NOBODY and driver != key:
                name = "main" if driver is None else driver
                return (
                    f"page {index} is being driven by [{name}] — two agents "
                    f"cannot share one page.\n\n"
                    f"Open your own:  co browser tab open <name> --who <your-name> --for \"<what you are doing>\"\n"
                    f"See the board:  co browser tab ls"
                )

            self._pages[key] = page
            self._page_url[key] = page.url
            self._page_used[key] = time.monotonic()
            return f"Now driving page {index}: {page.url}"

    async def close_tab(self, key: Optional[str] = None) -> str:
        if key is None:
            key = self._bound_session_key()
        elif key == "main":
            key = None
        async with self._tab_lock(key):
            if key not in self._pages and key not in self._tab_meta:
                return (
                    f"No open tab for {key!r}" if self.browser else "Browser not open"
                )
            error = await self._release_tab(key)
            return error or "Tab closed"

    async def get_current_url(self) -> str:
        async with self._tab_operation():
            return self.page.url if self.page else "Browser not open"

    async def get_system_info(self) -> str:
        system = platform.system()
        if system == "Darwin":
            return (
                "OS: macOS. Use Meta for shortcuts (Meta+a select all, Meta+c copy, "
                "Meta+v paste, Meta+z undo)."
            )
        if system == "Windows":
            return (
                "OS: Windows. Use Control for shortcuts (Control+a select all, "
                "Control+c copy, Control+v paste, Control+z undo)."
            )
        return (
            "OS: Linux. Use Control for shortcuts (Control+a select all, Control+c copy, "
            "Control+v paste, Control+z undo)."
        )

    async def get_text(self) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            return await _in_page_within(_body_text(self.page), TEXT_TIMEOUT)

    def _element_locator(self, element):
        """Resolve an extracted element in its main-page or iframe context."""
        if element.frame != "main":
            frames = []
            for frame in self.page.frames:
                raw_name = getattr(frame, "name", "") or ""
                name = raw_name() if callable(raw_name) else raw_name
                url = getattr(frame, "url", "") or ""
                frames.append((frame, url))
                if name == element.frame:
                    return frame.locator(element.locator)
            # Playwright orders page.frames with the main frame first. A
            # non-main extracted target must never fall back to that frame just
            # because a data/document URL happens to contain the frame label.
            for frame, url in frames[1:]:
                if element.frame in url:
                    return frame.locator(element.locator)
        return self.page.locator(element.locator)

    async def find_element_by_description(self, description: str) -> str:
        """Find a pre-built locator selected from the extracted DOM."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            element = await element_finder.find_element(self.page, description)
            if element:
                return element.locator
            return f"Could not find element matching: {description}"

    @_marks_focus
    async def click(self, description: str) -> str:
        """Humanize a click on a model-selected element."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            element = await element_finder.find_element(self.page, description)
            if element.frame.startswith("shadow-"):
                x = element.x + element.width // 2
                y = element.y + element.height // 2
                await humanize.click(self.page, x, y)
                await self._save_context()
                await asyncio.sleep(1)
                return (
                    f"Clicked [{element.index}] {element.tag} "
                    f"'{element.text}' (shadow DOM)"
                )

            locator = self._element_locator(element)
            if await locator.count() > 0:
                box = await locator.first.bounding_box()
                if box:
                    x = box["x"] + box["width"] / 2
                    y = box["y"] + box["height"] / 2
                    await humanize.click(self.page, x, y, box=box)
                    await self._save_context()
                    await asyncio.sleep(1)
                    return f"Clicked [{element.index}] {element.tag} '{element.text}'"
                await locator.first.click(force=True)
                await self._save_context()
                await asyncio.sleep(1)
                return (
                    f"Clicked [{element.index}] {element.tag} "
                    f"'{element.text}' (force)"
                )

            x = element.x + element.width // 2
            y = element.y + element.height // 2
            await humanize.click(self.page, x, y)
            await self._save_context()
            await asyncio.sleep(1)
            return f"Clicked [{element.index}] '{element.text}' at ({x}, {y})"

    async def hover(self, description: str) -> str:
        """Hover over a model-selected element."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            element = await element_finder.find_element(self.page, description)
            if element.frame.startswith("shadow-"):
                await humanize.move(
                    self.page,
                    element.x + element.width // 2,
                    element.y + element.height // 2,
                )
            else:
                locator = self._element_locator(element)
                if await locator.count() > 0:
                    await locator.first.hover()
                else:
                    await humanize.move(
                        self.page,
                        element.x + element.width // 2,
                        element.y + element.height // 2,
                    )
            await asyncio.sleep(1)
            return f"Hovered [{element.index}] {element.tag} '{element.text}'"

    async def right_click(self, description: str) -> str:
        """Humanize a right click on a model-selected element."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            element = await element_finder.find_element(self.page, description)
            if element.frame.startswith("shadow-"):
                x = element.x + element.width // 2
                y = element.y + element.height // 2
                await humanize.click(self.page, x, y, button="right")
                await asyncio.sleep(1)
                return (
                    f"Right-clicked [{element.index}] {element.tag} "
                    f"'{element.text}' (shadow DOM)"
                )

            locator = self._element_locator(element)
            if await locator.count() > 0:
                box = await locator.first.bounding_box()
                if box:
                    x = box["x"] + box["width"] / 2
                    y = box["y"] + box["height"] / 2
                    await humanize.click(self.page, x, y, button="right", box=box)
                    await asyncio.sleep(1)
                    return (
                        f"Right-clicked [{element.index}] {element.tag} "
                        f"'{element.text}'"
                    )

            x = element.x + element.width // 2
            y = element.y + element.height // 2
            await humanize.click(self.page, x, y, button="right")
            await asyncio.sleep(1)
            return f"Right-clicked [{element.index}] '{element.text}' at ({x}, {y})"

    @_marks_focus
    async def double_click(self, description: str) -> str:
        """Humanize a double click on a model-selected element."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            element = await element_finder.find_element(self.page, description)
            if element.frame.startswith("shadow-"):
                x = element.x + element.width // 2
                y = element.y + element.height // 2
                await humanize.double_click(self.page, x, y)
                await asyncio.sleep(1)
                return (
                    f"Double-clicked [{element.index}] {element.tag} "
                    f"'{element.text}' (shadow DOM)"
                )

            locator = self._element_locator(element)
            if await locator.count() > 0:
                box = await locator.first.bounding_box()
                if box:
                    x = box["x"] + box["width"] / 2
                    y = box["y"] + box["height"] / 2
                    await humanize.double_click(self.page, x, y, box=box)
                    await asyncio.sleep(1)
                    return (
                        f"Double-clicked [{element.index}] {element.tag} "
                        f"'{element.text}'"
                    )

            x = element.x + element.width // 2
            y = element.y + element.height // 2
            await humanize.double_click(self.page, x, y)
            await asyncio.sleep(1)
            return f"Double-clicked [{element.index}] '{element.text}' at ({x}, {y})"

    async def extract_items_by_selector(
        self,
        container_selector: str,
        text_selector: str,
        max_items: int = 3,
        author_selector: str = "",
        author_attribute: str = "",
        action_selector: str = "",
        action_text: str = "",
        exclude_text_pattern: str = "",
    ) -> str:
        """Extract repeated visible items using caller-provided selectors."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            items = await self.page.evaluate(
                """
                (options) => {
                    const isVisible = (el) => {
                        if (!el) return false;
                        const style = window.getComputedStyle(el);
                        const rect = el.getBoundingClientRect();
                        return style.display !== 'none' &&
                            style.visibility !== 'hidden' &&
                            rect.width > 0 && rect.height > 0 &&
                            rect.bottom > 0 && rect.top < window.innerHeight;
                    };
                    const textOf = (el) => (el?.innerText || el?.textContent || '')
                        .replace(/\\u00a0/g, ' ')
                        .replace(/[ \\t]+/g, ' ')
                        .replace(/\\n{3,}/g, '\\n\\n')
                        .trim();
                    const textMatches = (el, expectedText) =>
                        !expectedText || textOf(el) === expectedText;
                    const excludePattern = options.exclude_text_pattern
                        ? new RegExp(options.exclude_text_pattern, 'i') : null;
                    const actions = options.action_selector
                        ? Array.from(document.querySelectorAll(options.action_selector))
                            .filter((action) => isVisible(action) &&
                                textMatches(action, options.action_text))
                        : [];
                    const result = [];
                    const containers = Array.from(
                        document.querySelectorAll(options.container_selector)
                    );
                    for (const container of containers) {
                        const rect = container.getBoundingClientRect();
                        if (rect.bottom <= 0 || rect.top >= window.innerHeight) continue;
                        const containerText = textOf(container);
                        if (excludePattern && excludePattern.test(containerText)) continue;
                        const textNode = container.querySelector(options.text_selector);
                        const text = textOf(textNode);
                        if (!text) continue;
                        let author = '';
                        if (options.author_selector) {
                            const authorNode = container.querySelector(options.author_selector);
                            author = options.author_attribute
                                ? (authorNode?.getAttribute(options.author_attribute) || '').trim()
                                : textOf(authorNode);
                        }
                        const action = actions.find((candidate) =>
                            container.contains(candidate)
                        );
                        result.push({
                            item_index: result.length,
                            author,
                            text,
                            action_index: action ? actions.indexOf(action) : null,
                            has_action: Boolean(action),
                            visible_bounds: {
                                x: Math.round(rect.x), y: Math.round(rect.y),
                                width: Math.round(rect.width), height: Math.round(rect.height)
                            }
                        });
                        if (result.length >= options.max_items) break;
                    }
                    return result;
                }
                """,
                {
                    "container_selector": container_selector,
                    "text_selector": text_selector,
                    "max_items": max_items,
                    "author_selector": author_selector,
                    "author_attribute": author_attribute,
                    "action_selector": action_selector,
                    "action_text": action_text,
                    "exclude_text_pattern": exclude_text_pattern,
                },
            )
            return json.dumps(items or [], indent=2, ensure_ascii=False)

    async def get_focused_element(self, value_preview_chars: int = 160) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            limit = max(0, min(int(value_preview_chars), 1000))
            focused = await self.page.evaluate(_FOCUSED_ELEMENT_SCRIPT, limit)
            return json.dumps(focused, indent=2, ensure_ascii=False, sort_keys=True)

    async def _keep_focus_in_background(self, page) -> None:
        """Let a tab keep its focused field while another tab is in front (#2899).

        With a visible window, a tab another agent opens comes to the front and
        the tab behind it gets blur: rich editors drop their caret, and text
        meant for them goes elsewhere. Focus emulation, which Playwright turns
        on for its own pages, keeps each tab's focus as if it were in front.
        Only on system Chrome: the paid engine's pages are left as they are.
        """
        if self._paid_run is not None:
            return
        try:
            session = await page.context.new_cdp_session(page)
            await session.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        except Exception:
            # A driver without CDP keeps today's behaviour; the focus check in
            # keyboard_type still refuses text that would land elsewhere.
            return

    async def _remember_focus(self) -> None:
        """After a click: mark the editable element it left focused (#2899)."""
        key = self._bound_session_key()
        self._focus_marks.pop(key, None)
        token = uuid.uuid4().hex[:12]
        if await self.page.evaluate(_MARK_FOCUS_SCRIPT, token) is True:
            self._focus_marks[key] = (token, self._tab_ops.get(key, 0))

    async def _typing_refusal(self) -> Optional[str]:
        """Why typing now would land in the wrong place, or None (#2899).

        Two checks. The focused element must be editable, as keyboard_press
        already requires. And when the operation just before this one on the
        same tab was a click that focused an editable field, focus must still
        be in that field: another tab, the page or a person may have moved it
        in between, and a paste then lands wherever focus went while the
        command reports success.
        """
        key = self._bound_session_key()
        mark = self._focus_marks.pop(key, None)
        focused = await self.page.evaluate(_FOCUSED_ELEMENT_SCRIPT, 160)
        if not focused.get("is_editable", False):
            return ("Refused to type: the focused element is not editable, so the text would go "
                    "nowhere or somewhere unintended. Click the field you mean, then type; or use "
                    "type_text_by_selector, which clicks and types in one step.\n"
                    + json.dumps(focused, ensure_ascii=False, sort_keys=True))
        token, at = mark or (None, None)
        if token and at == self._tab_ops.get(key, 0) - 1:
            if await self.page.evaluate(_STILL_FOCUSED_SCRIPT, token) is not True:
                return ("Refused to type: focus moved away from the field you just clicked "
                        "(another tab, the page or a person moved it), so the text would land "
                        "in the wrong field. Click the field again and type right after, or use "
                        "type_text_by_selector.\n" + json.dumps(focused, ensure_ascii=False, sort_keys=True))
        return None

    async def keyboard_press(self, key: str, allow_non_editable: bool = False) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            if _requires_editable_focus(key) and not allow_non_editable:
                focused = await self.page.evaluate(_FOCUSED_ELEMENT_SCRIPT, 160)
                if not focused.get("is_editable", False):
                    return (
                        f"Refused '{key}': the focused element is not editable. "
                        "Focus the intended input and call get_focused_element() before retrying. "
                        "For an intentional page-level shortcut, pass allow_non_editable=True.\n"
                        + json.dumps(focused, ensure_ascii=False, sort_keys=True)
                    )
            await self.page.keyboard.press(key)
            return f"Pressed: '{key}'"

    async def keyboard_type(self, text: str, human: bool = False) -> str:
        """Paste into the focused element; human=True types it key by key, as a person would."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            refusal = await self._typing_refusal()
            if refusal:
                return refusal
            focused = await self.page.evaluate(_FOCUSED_ELEMENT_SCRIPT, 0)
            shown = "(left out: a password field)" if focused.get("sensitive") else f"'{text}'"
            how = await humanize.type_text(self.page, text, self._clipboard_lock, human)
            await self._remember_focus()
            return f"""Typed: {shown}
{_ENTERED[how]}

SYSTEM REMINDER: Please use take_screenshot() to verify the text was typed into the correct input box. If the text is NOT visible in the expected location, you may need to click the element first to focus it, then type again."""

    @_marks_focus
    async def click_element_by_selector(
        self,
        selector: str,
        index: int = 0,
        text: str = "",
        frame_url_contains: str = "",
        frame_name: str = "",
    ) -> str:
        """Click a stable selector through humanized pointer input."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"

            if text:
                matches = await self.page.evaluate(
                    """
                    (options) => {
                        const normalize = (el) => (el?.innerText || el?.textContent || '')
                            .replace(/\\u00a0/g, ' ').replace(/[ \\t\\n]+/g, ' ').trim();
                        const isVisible = (el) => {
                            if (!el) return false;
                            const style = window.getComputedStyle(el);
                            const rect = el.getBoundingClientRect();
                            return style.display !== 'none' && style.visibility !== 'hidden' &&
                                rect.width > 0 && rect.height > 0 && rect.bottom > 0 &&
                                rect.top < window.innerHeight;
                        };
                        return Array.from(document.querySelectorAll(options.selector))
                            .filter((el) => isVisible(el) && normalize(el) === options.text)
                            .map((el) => {
                                const rect = el.getBoundingClientRect();
                                return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2};
                            });
                    }
                    """,
                    {"selector": selector, "text": text},
                )
                count = len(matches)
                if count == 0:
                    return f"No visible element found for selector: {selector} with text: {text}"
                if index < 0 or index >= count:
                    return f"Selector matched {count} elements with text {text!r}; index {index} is out of range"
                await humanize.click(
                    self.page, matches[index]["x"], matches[index]["y"]
                )
                await self._save_context()
                await self.page.wait_for_timeout(1000)
                return f"Clicked element {index + 1}/{count} matching selector: {selector} with text: {text}"

            if frame_url_contains or frame_name:
                candidates = []
                for frame in self.page.frames:
                    url = getattr(frame, "url", "") or ""
                    name = getattr(frame, "name", "") or ""
                    if callable(name):
                        name = name()
                    if frame_url_contains and frame_url_contains not in url:
                        continue
                    if frame_name and frame_name != name:
                        continue
                    locator = frame.locator(selector)
                    candidates.extend(
                        locator.nth(i) for i in range(await locator.count())
                    )
                where = f" in frames matching {(frame_url_contains or frame_name)!r}"
            else:
                locator = self.page.locator(selector)
                candidates = [locator.nth(i) for i in range(await locator.count())]
                where = ""

            count = len(candidates)
            if count == 0:
                return f"No element found for selector: {selector}{where}"
            if index < 0 or index >= count:
                return f"Selector matched {count} elements{where}; index {index} is out of range"
            target = candidates[index]
            box = await target.bounding_box()
            if box:
                await humanize.click(self.page, 0, 0, box=box)
            else:
                await target.click(force=True)
            await self._save_context()
            await self.page.wait_for_timeout(1000)
            return f"Clicked element {index + 1}/{count} matching selector: {selector}{where}"

    async def type_text_by_selector(
        self, selector: str, text: str, index: int = 0, human: bool = False
    ) -> str:
        """Focus a stable selector and paste the text; human=True types it key by key."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            locator = self.page.locator(selector)
            count = await locator.count()
            if count == 0:
                return f"No element found for selector: {selector}"
            if index < 0 or index >= count:
                return (
                    f"Selector matched {count} elements; index {index} is out of range"
                )
            await locator.nth(index).click(force=True)
            how = await humanize.type_text(self.page, text, self._clipboard_lock, human)
            await self.page.wait_for_timeout(1000)
            return (f"Typed text into element {index + 1}/{count} matching selector: {selector}\n"
                    f"{_ENTERED[how]}")

    @_marks_focus
    async def mouse_click(self, x: int, y: int) -> str:
        """Humanize an exact coordinate click without blocking the event loop."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            await humanize.click(self.page, x, y)
            await asyncio.sleep(1)
            return f"Clicked at ({x}, {y})"

    @_marks_focus
    async def click_element_near_selector(
        self,
        anchor_selector: str,
        target_selector: str,
        target_text: str = "",
        anchor_index: int = -1,
        container_selector: str = "",
        require_anchor_text: bool = False,
        wait_ms: int = 1000,
        verify_anchor_text_cleared: bool = False,
    ) -> str:
        """Click the nearest visible target below a stable visible anchor."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            target = await self.page.evaluate(
                """
                (options) => {
                    const normalize = (el) => (el?.innerText || el?.textContent || '')
                        .replace(/\\u00a0/g, ' ').replace(/[ \\t\\n]+/g, ' ').trim();
                    const isVisible = (el) => {
                        if (!el) return false;
                        const style = window.getComputedStyle(el);
                        const rect = el.getBoundingClientRect();
                        return style.display !== 'none' && style.visibility !== 'hidden' &&
                            rect.width > 0 && rect.height > 0 && rect.bottom > 0 &&
                            rect.top < window.innerHeight;
                    };
                    const isEnabled = (button) =>
                        !button.disabled && button.getAttribute('aria-disabled') !== 'true';
                    const textMatches = (el) => !options.target_text || normalize(el) === options.target_text;
                    const anchors = Array.from(document.querySelectorAll(options.anchor_selector))
                        .filter((anchor) => isVisible(anchor))
                        .filter((anchor) => !options.require_anchor_text || normalize(anchor).length > 0);
                    if (!anchors.length) {
                        return {ok: false, error: `No visible anchor found for selector: ${options.anchor_selector}`};
                    }
                    let anchorIndex = options.anchor_index;
                    if (anchorIndex < 0) anchorIndex = anchors.length + anchorIndex;
                    if (anchorIndex < 0 || anchorIndex >= anchors.length) {
                        return {ok: false, error: `Anchor selector matched ${anchors.length} elements; index ${options.anchor_index} is out of range`};
                    }
                    const anchor = anchors[anchorIndex];
                    const anchorRect = anchor.getBoundingClientRect();
                    let container = options.container_selector ? anchor.closest(options.container_selector) : null;
                    container = container || anchor.closest('form') || anchor.parentElement || document.body;
                    const targets = Array.from(container.querySelectorAll(options.target_selector))
                        .filter((candidate) => isVisible(candidate) && isEnabled(candidate) && textMatches(candidate));
                    let target = targets
                        .map((candidate) => ({candidate, rect: candidate.getBoundingClientRect()}))
                        .filter(({rect}) => rect.top >= anchorRect.top - 8)
                        .sort((a, b) => a.rect.top - b.rect.top || a.rect.left - b.rect.left)[0]?.candidate;
                    if (!target) {
                        target = Array.from(document.querySelectorAll(options.target_selector))
                            .filter((candidate) => isVisible(candidate) && isEnabled(candidate) && textMatches(candidate))
                            .map((candidate) => ({candidate, rect: candidate.getBoundingClientRect()}))
                            .filter(({rect}) => rect.top >= anchorRect.top - 8)
                            .sort((a, b) => Math.abs(a.rect.top - anchorRect.top) -
                                Math.abs(b.rect.top - anchorRect.top) || a.rect.left - b.rect.left)[0]?.candidate;
                    }
                    if (!target) {
                        return {ok: false, error: `No visible enabled target found near anchor for selector: ${options.target_selector}`, anchor_text: normalize(anchor)};
                    }
                    const rect = target.getBoundingClientRect();
                    return {ok: true, x: rect.x + rect.width / 2, y: rect.y + rect.height / 2,
                        anchor_text: normalize(anchor), target_text: normalize(target)};
                }
                """,
                {
                    "anchor_selector": anchor_selector,
                    "target_selector": target_selector,
                    "target_text": target_text,
                    "anchor_index": anchor_index,
                    "container_selector": container_selector,
                    "require_anchor_text": require_anchor_text,
                },
            )
            if not target or not target.get("ok"):
                return (
                    target.get("error", "Could not find target near anchor")
                    if target
                    else "Could not find target near anchor"
                )
            await humanize.click(self.page, target["x"], target["y"])
            await self.page.wait_for_timeout(wait_ms)
            await self._save_context()
            state = "clicked"
            if verify_anchor_text_cleared:
                state = await self.page.evaluate(
                    """
                    (options) => {
                        const normalize = (el) => (el?.innerText || el?.textContent || '')
                            .replace(/\\u00a0/g, ' ').replace(/[ \\t\\n]+/g, ' ').trim();
                        const isVisible = (el) => {
                            if (!el) return false;
                            const style = window.getComputedStyle(el);
                            const rect = el.getBoundingClientRect();
                            return style.display !== 'none' && style.visibility !== 'hidden' &&
                                rect.width > 0 && rect.height > 0 && rect.bottom > 0 &&
                                rect.top < window.innerHeight;
                        };
                        const matchingAnchor = Array.from(document.querySelectorAll(options.anchor_selector))
                            .find((anchor) => isVisible(anchor) && normalize(anchor) === options.anchor_text);
                        return matchingAnchor ? 'uncertain_anchor_still_contains_text' : 'anchor_text_cleared';
                    }
                    """,
                    {
                        "anchor_selector": anchor_selector,
                        "anchor_text": target["anchor_text"],
                    },
                )
            return (
                "Clicked target near anchor; "
                f"state={state}; anchor_text={target['anchor_text']!r}; "
                f"target_text={target['target_text']!r}"
            )

    async def count_elements_by_selector(self, selector: str) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            count = await self.page.locator(selector).count()
            return (
                f"{count} element{'s' if count != 1 else ''} match selector: {selector}"
            )

    async def get_element_text_by_selector(self, selector: str, index: int = 0) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            locator = self.page.locator(selector)
            count = await locator.count()
            if count == 0:
                return f"No element found for selector: {selector}"
            if index < 0 or index >= count:
                return (
                    f"Selector matched {count} elements; index {index} is out of range"
                )
            return await locator.nth(index).inner_text()

    async def fill_text_by_selector(
        self, selector: str, text: str, index: int = 0
    ) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            locator = self.page.locator(selector)
            count = await locator.count()
            if count == 0:
                return f"No element found for selector: {selector}"
            if index < 0 or index >= count:
                return (
                    f"Selector matched {count} elements; index {index} is out of range"
                )
            await locator.nth(index).fill(text)
            await self.page.wait_for_timeout(1000)
            return f"Filled element {index + 1}/{count} matching selector: {selector}"

    async def upload_file_by_selector(
        self,
        selector: str,
        file_path: str,
        index: int = 0,
        frame_url_contains: str = "",
        frame_name: str = "",
    ) -> str:
        """Upload a local file into a frame-aware file-input selector."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            path = self._local_path(file_path)
            if not path.exists():
                return f"File not found: {path}"
            if not path.is_file():
                return f"Path is not a file: {path}"

            matches = []
            for frame_index, frame, name, url in self._matching_frames(
                frame_url_contains,
                frame_name,
            ):
                locator = frame.locator(selector)
                count = await locator.count()
                for locator_index in range(count):
                    matches.append((frame_index, name, url, locator.nth(locator_index)))

            if not matches:
                return f"No file input found for selector: {selector}"
            if index < 0 or index >= len(matches):
                return (
                    f"Selector matched {len(matches)} file input(s); "
                    f"index {index} is out of range"
                )

            frame_index, name, url, target = matches[index]
            await target.set_input_files(str(path))
            await self.page.wait_for_timeout(1500)
            await self._save_context()
            return json.dumps(
                {
                    "ok": True,
                    "uploaded": True,
                    "file": str(path),
                    "selector": selector,
                    "index": index,
                    "frame": {"index": frame_index, "name": name, "url": url},
                },
                indent=2,
                ensure_ascii=False,
            )

    async def upload_file_after_click_by_selector(
        self,
        click_selector: str,
        file_path: str,
        index: int = 0,
        text: str = "",
        frame_url_contains: str = "",
        frame_name: str = "",
        timeout_ms: int = 5000,
    ) -> str:
        """Click a frame-aware upload control and handle its file chooser."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            path = self._local_path(file_path)
            if not path.exists():
                return f"File not found: {path}"
            if not path.is_file():
                return f"Path is not a file: {path}"

            matches = []
            for frame_index, frame, name, url in self._matching_frames(
                frame_url_contains,
                frame_name,
            ):
                locator = frame.locator(click_selector)
                count = await locator.count()
                for locator_index in range(count):
                    target = locator.nth(locator_index)
                    if text:
                        try:
                            candidate_text = (
                                (await target.inner_text())
                                .replace("\u00a0", " ")
                                .strip()
                            )
                        except Exception:
                            candidate_text = ""
                        if candidate_text != text:
                            continue
                    matches.append((frame_index, name, url, target))

            if not matches:
                suffix = f" with text: {text}" if text else ""
                return (
                    f"No upload trigger found for selector: "
                    f"{click_selector}{suffix}"
                )
            if index < 0 or index >= len(matches):
                return (
                    f"Selector matched {len(matches)} upload trigger(s); "
                    f"index {index} is out of range"
                )

            frame_index, name, url, target = matches[index]
            async with self.page.expect_file_chooser(
                timeout=timeout_ms
            ) as chooser_info:
                await target.click(force=True)
            chooser = await chooser_info.value
            await chooser.set_files(str(path))
            await self.page.wait_for_timeout(2500)
            await self._save_context()
            return json.dumps(
                {
                    "ok": True,
                    "uploaded": True,
                    "file": str(path),
                    "click_selector": click_selector,
                    "text": text,
                    "index": index,
                    "frame": {"index": frame_index, "name": name, "url": url},
                },
                indent=2,
                ensure_ascii=False,
            )

    @staticmethod
    def _local_path(value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else Path.cwd() / path

    def _matching_frames(
        self,
        frame_url_contains: str = "",
        frame_name: str = "",
    ):
        for frame_index, frame in enumerate(self.page.frames):
            url = getattr(frame, "url", "") or ""
            raw_name = getattr(frame, "name", "") or ""
            name = raw_name() if callable(raw_name) else raw_name
            if frame_url_contains and frame_url_contains not in url:
                continue
            if frame_name and frame_name != name:
                continue
            yield frame_index, frame, name, url

    def _load_script_args(
        self,
        script_path: str,
        args_json: str,
    ) -> tuple[Optional[str], Optional[dict], Optional[str]]:
        path = self._local_path(script_path)
        if not path.exists():
            return None, None, f"Script not found: {path}"
        if not path.is_file():
            return None, None, f"Script path is not a file: {path}"
        try:
            args = json.loads(args_json or "{}")
        except json.JSONDecodeError as exc:
            return None, None, f"Invalid args_json: {exc}"
        return path.read_text(encoding="utf-8"), args, None

    async def run_page_script(
        self, script_path: str, args_json: str = "{}", timeout: float = SCRIPT_TIMEOUT
    ) -> str:
        """Run a local JavaScript file in the main page and return JSON."""
        _check_timeout("run_page_script", timeout)
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            script, args, error = self._load_script_args(script_path, args_json)
            if error:
                return error
            result = await _in_page_within(
                self.page.evaluate(script, args), timeout, "run_page_script"
            )
            return json.dumps(result, indent=2, ensure_ascii=False)

    async def run_frame_script(
        self,
        script_path: str,
        args_json: str = "{}",
        frame_url_contains: str = "",
        frame_name: str = "",
        first_ok: bool = True,
    ) -> str:
        """Run a local JavaScript file in matching frames and return JSON."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            script, args, error = self._load_script_args(script_path, args_json)
            if error:
                return error

            frames = []
            matched = None
            for frame_index, frame, name, url in self._matching_frames(
                frame_url_contains,
                frame_name,
            ):
                frame_info = {
                    "index": frame_index,
                    "name": name,
                    "url": url,
                    "ok": False,
                    "result": None,
                    "error": None,
                }
                try:
                    result = await frame.evaluate(script, args)
                    frame_info["result"] = result
                    frame_info["ok"] = bool(
                        isinstance(result, dict) and result.get("ok") is True
                    )
                except Exception as exc:
                    frame_info["error"] = str(exc)
                frames.append(frame_info)
                if frame_info["ok"] and matched is None:
                    matched = frame_info
                    if first_ok:
                        break

            response = {
                "ok": matched is not None,
                "matched_frame": matched,
                "frames": frames,
            }
            if not frames:
                response["reason"] = "no frames matched filters"
            elif matched is None:
                response["reason"] = "no frame returned ok: true"
            return json.dumps(response, indent=2, ensure_ascii=False)

    async def take_screenshot(self, path: str = None, full_page: bool = False) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            Path(self.screenshots_dir).mkdir(parents=True, exist_ok=True)
            if not path:
                path = f"step_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            if "/" not in path and "\\" not in path:
                path = str(Path(self.screenshots_dir) / path)
            screenshot = await _screenshot(self.page, path, full_page=full_page)
            self.last_screenshot_path = path
            mime = "image/png"
            if len(screenshot) > 600_000:
                screenshot = await _screenshot(
                    self.page, full_page=full_page, type="jpeg", quality=85
                )
                mime = "image/jpeg"
            await self.page.wait_for_timeout(1000)
            return f"data:{mime};base64,{base64.b64encode(screenshot).decode('utf-8')}"

    async def save_page_context(self, name: str = "page") -> str:
        """Save HTML, CSS, and interactive-element data without loop-bound I/O."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"

            page = self.page
            html = await page.content()
            css = await page.evaluate(_PAGE_CSS_SCRIPT)
            elements = await element_finder.extract_elements(page)
            element_dicts = [
                (
                    element.model_dump()
                    if hasattr(element, "model_dump")
                    else element.dict()
                )
                for element in elements
            ]
            safe_name = (
                "".join(
                    character if character.isalnum() or character in "._-" else "_"
                    for character in name
                ).strip("._-")
                or "page"
            )
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_dir, interrupted = await _complete_cleanup(
                asyncio.to_thread(
                    _write_page_context_files,
                    Path.home(),
                    timestamp,
                    safe_name,
                    html,
                    css,
                    element_dicts,
                )
            )
            if interrupted:
                raise asyncio.CancelledError

            return (
                f"Saved page context to {out_dir}\n"
                f"- HTML: {out_dir / 'page.html'}\n"
                f"- CSS: {out_dir / 'styles.css'}\n"
                f"- Elements: {out_dir / 'elements.json'}\n"
                f"- URL: {page.url}\n"
                f"- Elements: {len(element_dicts)}"
            )

    async def network(
        self,
        action: str = "requests",
        target: str = "",
        path: str = "",
        filter: str = "",
        type: str = "",
        method: str = "",
        status: str = "",
        limit: int = 30,
        since: float = 0.0,
        content: str = "text",
        json: bool = False,
        raw: bool = False,
    ) -> str:
        """What this tab sent and got back: requests | request <n> | clear | har start|stop [FILE].

          co browser -t shop network requests --filter /api/ --type xhr,fetch --status 4xx
          co browser -t shop network request 7 [--raw]
          co browser -t shop network clear                  # then one action, to isolate it
          co browser -t shop network har start [--content text|all|none]
          co browser -t shop network har stop [FILE] [--raw]  # default ~/.co/browser/har/shop-<time>.har

        The same surface as vercel-labs/agent-browser. Header and cookie values
        are shaped, not shown, unless --raw: the reader is usually a skill, and
        a skill feeds a model.
        """
        key = self._bound_session_key()
        tab = self._tab_name(key)
        if action == "requests":
            records = self._network.select(key, url_contains=filter, method=method, kind=type,
                                           status=status, since=since, limit=limit)
            return network_log.render_list(records, as_json=json)
        if action == "request":
            if not str(target).isdigit():
                raise ValueError(f"which request? co browser -t {tab} network request <n> — "
                                 f"the numbers are the first column of `network requests`")
            record = self._network.find(key, int(target))
            if record is None:
                raise ValueError(f"no request #{target} on tab {tab}. "
                                 f"Next: co browser -t {tab} network requests")
            return network_log.render_one(record, raw=raw)
        if action == "clear":
            return f"cleared {self._network.clear(key)} recorded request(s) on tab {tab}"
        if action == "har":
            return await self._har(target, key=key, tab=tab, path=path, content=content, raw=raw)
        raise ValueError(f"unknown network action {action!r}: requests | request <n> | clear | har start | har stop")

    async def _har(self, step: str, *, key, tab: str, path: str, content: str, raw: bool) -> str:
        if step == "start":
            running = self._network.har_start(key, content)
            if running is not None:
                since = datetime.fromtimestamp(running["since"]).strftime("%H:%M:%S")
                raise ValueError(f"tab {tab} is already recording since {since} "
                                 f"({len(running['entries'])} requests). "
                                 f"Next: co browser -t {tab} network har stop")
            return (f"recording HAR on tab {tab} (content={content}). "
                    f"Next: do the task, then  co browser -t {tab} network har stop")
        if step == "stop":
            recording = self._network.har_stop(key)
            if recording is None:
                raise ValueError(f"tab {tab} is not recording. Next: co browser -t {tab} network har start")
            from ..._version import __version__

            document = network_log.to_har(recording, raw=raw, tab=tab, creator_version=__version__)
            target = Path(path).expanduser() if path else self._default_har_path(tab)
            await asyncio.to_thread(_write_private, target, _json_module.dumps(document, ensure_ascii=False, indent=1))
            count = len(document["log"]["entries"])
            note = ("it contains live cookie and authorization values — keep it private"
                    if raw else "header and cookie values are shaped; --raw keeps them")
            return f"saved {count} request(s) from tab {tab} to {target}\n{note}"
        raise ValueError(f"har {step!r}? co browser -t {tab} network har start | har stop [FILE]")

    def _default_har_path(self, tab: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return Path.home() / ".co" / "browser" / "har" / f"{_file_safe(tab)}-{stamp}.har"

    async def cookies(
        self,
        action: str = "ls",
        name: str = "",
        value: str = "",
        domain: str = "",
        path: str = "",
        all: bool = False,
        json: bool = False,
        raw: bool = False,
    ) -> str:
        """This tab's site cookies: ls | set NAME VALUE | clear | save [FILE] | load FILE. --all for every site.

          co browser -t shop cookies                        # cookies that go with the tab's current page
          co browser -t shop cookies set theme dark
          co browser -t shop cookies clear
          co browser -t shop cookies save                   # default ~/.co/browser/cookies/shop.json
          co browser -t shop cookies load ~/.co/browser/cookies/shop.json
          co browser cookies --all
          co browser cookies ls --all --domain linkedin.com --json

        Cookies belong to the whole browser, not to one tab; the tab only says
        which site you mean, so its current page decides the default scope.
        Values are shaped unless --raw. A saved file is a live login: it is
        written owner-only (0600) and loads back with `cookies load`.
        """
        async with self._tab_operation(ensure_page=False):
            key = self._bound_session_key()
            tab = self._tab_name(key)
            if self.browser is None:
                # The sentence every other verb returns: the daemon turns it into
                # exit 3 ("nothing to act on") with a Next step that keeps -t.
                return "Browser not open"
            site = "" if all else self._tab_site(key, tab)
            if action == "ls":
                found = await self.browser.cookies([site] if site else [])
                if domain:
                    # Filter here so subdomains and every path survive, but the
                    # whole jar never has to fit in one OIP reply (#2887).
                    scope = domain.lstrip(".")
                    found = [c for c in found if c["domain"].lstrip(".") == scope
                             or c["domain"].endswith("." + scope)]
                return network_log.render_cookies(found, raw=raw, as_json=json)
            if action == "set":
                if not name:
                    raise ValueError(f"co browser -t {tab} cookies set NAME VALUE [--domain D] [--path /]")
                cookie: Dict[str, Any] = {"name": name, "value": value}
                if domain:
                    cookie.update({"domain": domain, "path": path or "/"})
                elif site:
                    cookie["url"] = site
                else:
                    raise ValueError("set needs a site: run it with -t <tab> on an open page, or pass --domain")
                await self.browser.add_cookies([cookie])
                return f"set {name} for {domain or site}"
            if action == "clear":
                if not site:
                    await self.browser.clear_cookies()
                    return "cleared every cookie in this browser"
                found = await self.browser.cookies([site])
                for cookie in found:
                    await self.browser.clear_cookies(name=cookie["name"], domain=cookie["domain"],
                                                     path=cookie["path"])
                return f"cleared {len(found)} cookie(s) for {site}"
            if action == "save":
                found = await self.browser.cookies([site] if site else [])
                target = Path(name).expanduser() if name else self._default_cookie_path(tab, all)
                # The storage_state shape, so `save_state` files, BrowserAutomation(seed_state=)
                # and this verb all read and write one format.
                await asyncio.to_thread(_write_private, target,
                                        _json_module.dumps({"cookies": found, "origins": []}, indent=1))
                return (f"saved {len(found)} cookie(s) {'from every site' if all else 'for ' + site} to {target}\n"
                        "this file is a live login — keep it private")
            if action == "load":
                if not name:
                    raise ValueError(f"co browser -t {tab} cookies load FILE")
                data = _json_module.loads(Path(name).expanduser().read_text(encoding="utf-8"))
                found = data.get("cookies", []) if isinstance(data, dict) else data
                await self.browser.add_cookies(found)
                return f"loaded {len(found)} cookie(s) from {name}"
            raise ValueError(f"unknown cookies action {action!r}: ls | set | clear | save | load")

    def _tab_site(self, key, tab: str) -> str:
        """The URL whose cookies this tab means, or a usage error saying how to get one."""
        page = self._pages.get(key)
        url = getattr(page, "url", "") if page is not None else ""
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"tab {tab} has no site open, so it cannot say which cookies you mean. "
                             f"Next: co browser -t {tab} go_to <url>   (or --all for every site)")
        return url

    def _default_cookie_path(self, tab: str, every_site: bool) -> Path:
        name = f"{_file_safe(tab)}-all.json" if every_site else f"{_file_safe(tab)}.json"
        return Path.home() / ".co" / "browser" / "cookies" / name

    @staticmethod
    def _tab_name(key) -> str:
        return "main" if key is None else str(key)

    async def set_viewport(
        self, width: int, height: int, timeout: float = VIEWPORT_TIMEOUT
    ) -> str:
        _check_timeout("set_viewport", timeout)
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            await _in_page_within(
                self.page.set_viewport_size({"width": width, "height": height}),
                timeout,
                "set_viewport",
            )
            return f"Viewport set to {width}x{height}"

    async def select_option(self, field_description: str, option: str) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            selector = await self.find_element_by_description(field_description)
            if selector.startswith("Could not"):
                return selector
            await self.page.select_option(selector, label=option)
            return f"Selected '{option}' in {field_description}"

    async def check_checkbox(self, description: str, checked: bool = True) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            selector = await self.find_element_by_description(description)
            if selector.startswith("Could not"):
                return selector
            if checked:
                await self.page.check(selector)
                return f"Checked {description}"
            await self.page.uncheck(selector)
            return f"Unchecked {description}"

    async def wait_for_element(self, description: str, timeout: int = 30) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            selector = await self.find_element_by_description(description)
            if selector.startswith("Could not"):
                await self.page.wait_for_selector(
                    f"text='{description}'", timeout=timeout * 1000
                )
                return f"Found text: '{description}'"
            await self.page.wait_for_selector(selector, timeout=timeout * 1000)
            return f"Element appeared: {description}"

    async def wait_for_text(self, text: str, timeout: int = 30) -> str:
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            await self.page.wait_for_selector(f"text='{text}'", timeout=timeout * 1000)
            return f"Found text: '{text}'"

    async def wait(self, seconds: float) -> str:
        # Before the tab lock, deliberately: the whole cost of #1509 was that a
        # bad argument was admitted first and only found out 41 minutes later.
        if seconds > MAX_WAIT_SECONDS:
            raise wait_argument_error(seconds)
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            await self.page.wait_for_timeout(int(seconds * 1000))
            return f"Waited for {seconds} seconds"

    async def scroll(
        self, times: int = 5, description: str = "the main content area"
    ) -> str:
        """Scroll using the async human/AI/element/page strategy chain."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            result = await async_scroll.scroll(
                self.page,
                self.take_screenshot,
                times,
                description,
                Path(self.screenshots_dir),
            )
            await self._save_context()
            return result

    async def wait_for_manual_login(self, site_name: str = "the website") -> str:
        """Wait for interactive confirmation without blocking the event loop."""
        async with self._tab_operation():
            if self.page is None:
                return "Browser not open"
            if not sys.stdin or not sys.stdin.isatty():
                return (
                    "Manual login needs an interactive terminal, which a hosted deploy "
                    "doesn't have. Capture the login locally with save_state(path) and "
                    "start the deployed browser with seed_state=<path>."
                )

            async with self._manual_login_lock:
                print(f"\n{'='*60}")
                print("  MANUAL LOGIN REQUIRED")
                print(f"{'='*60}")
                print(f"Please login to {site_name} in the browser window.")
                print("Once you're logged in and ready to continue:")
                print("  Type 'yes' or 'Y' and press Enter")
                print(f"{'='*60}\n")

                while True:
                    response = (
                        (await terminal.read_line("Ready to continue? (yes/Y): "))
                        .strip()
                        .lower()
                    )
                    if response in {"yes", "y"}:
                        print("Continuing automation...\n")
                        await self._save_context()
                        return f"User confirmed login to {site_name} - continuing"
                    print("Please type 'yes' or 'Y' when ready.")

    async def extract_data(self, selector: str) -> List[str]:
        async with self._tab_operation():
            if self.page is None:
                return []
            elements = self.page.locator(selector)
            count = await elements.count()
            return [await elements.nth(index).inner_text() for index in range(count)]

    async def get_links_from_page(self, domain_filter: str = "") -> List[str]:
        async with self._tab_operation():
            if self.page is None:
                return []
            urls = await self.page.evaluate(
                """
                (filter) => {
                    const seen = new Set();
                    const result = [];
                    for (const a of document.querySelectorAll('a[href]')) {
                        const href = a.href;
                        if (href && !seen.has(href) && (!filter || href.includes(filter))) {
                            seen.add(href);
                            result.push(href);
                        }
                    }
                    return result;
                }
                """,
                domain_filter,
            )
            return urls or []

    async def _save_context(self) -> None:
        if self.browser is not None and self.page is not None:
            await self.page.wait_for_timeout(500)

    async def close(self) -> str:
        key = self._bound_session_key()
        if key is not None:
            async with self._tab_lock(key):
                error = await self._release_tab(key)
                return error or "Browser tab closed for this session."
        async with self._operation_state_lock:
            if self._closing:
                wait_for_other_close = True
            else:
                self._closing = True
                self._lifecycle_generation += 1
                self._close_complete.clear()
                wait_for_other_close = False
        if wait_for_other_close:
            await self._close_complete.wait()
            return "Browser closed. Session saved for next time."
        # "Session saved" about a browser that never opened told the reader
        # there was a session to come back to.
        was_open = self.browser is not None or self.playwright is not None or bool(self._pages)

        try:
            await self._operations_idle.wait()
            async with self._lifecycle_lock:
                attached = self._paid_run is not None and self._paid_run.closable is not self.browser
                warnings = await self._teardown_unlocked()
        finally:
            async with self._operation_state_lock:
                self._closing = False
                self._close_complete.set()
        if warnings:
            return "Browser closed with cleanup warnings: " + "; ".join(warnings)
        if attached:
            return "Detached from WTF Browser. The app is still open."
        if not was_open:
            # Same words as a client that finds no daemon at all: one state, one sentence.
            return "No browser is open — nothing to close."
        return "Browser closed. Session saved for next time."

    async def _teardown_unlocked(self) -> list[str]:
        """Clear state even when one close operation fails; caller owns lifecycle lock."""
        warnings = []
        interrupted = False
        context, playwright, paid_run = self.browser, self.playwright, self._paid_run
        pages = list(self._pages.values())
        self.browser = None
        self.playwright = None
        self._paid_run = None
        self._tab_groups = TabGroups()
        # A deliberate teardown ends the logical session, so the next open
        # starts a new billing interval rather than replaying this one's.
        self._paid_idempotency_key = None
        self._pages.clear()
        self._page_used.clear()
        self._page_url.clear()
        self._restarted.clear()
        self._restore_due.clear()
        self._reopen_notes.clear()
        self._tab_meta.clear()
        self._tab_locks.clear()

        if context is None:
            seen_pages = set()
            for page in pages:
                identity = id(page)
                try:
                    already_closed = page.is_closed()
                except Exception:
                    already_closed = False
                if identity in seen_pages or already_closed:
                    continue
                seen_pages.add(identity)
                try:
                    _, was_cancelled = await _complete_cleanup(
                        asyncio.wait_for(page.close(), timeout=10)
                    )
                    interrupted = interrupted or was_cancelled
                except BaseException as exc:
                    warnings.append(f"close page failed: {_reason(exc)}")
        if paid_run is not None:
            try:
                _, was_cancelled = await _complete_cleanup(paid_run.close())
                interrupted = interrupted or was_cancelled
            except BaseException as exc:
                warnings.append(f"close paid browser failed: {_reason(exc)}")
        elif context is not None:
            try:
                _, was_cancelled = await _complete_cleanup(
                    asyncio.wait_for(context.close(), timeout=30)
                )
                interrupted = interrupted or was_cancelled
            except BaseException as exc:
                warnings.append(f"close context failed: {_reason(exc)}")
        if playwright is not None:
            try:
                _, was_cancelled = await _complete_cleanup(
                    asyncio.wait_for(playwright.stop(), timeout=30)
                )
                interrupted = interrupted or was_cancelled
            except BaseException as exc:
                warnings.append(f"stop playwright failed: {_reason(exc)}")
        if interrupted:
            raise asyncio.CancelledError
        return warnings

    async def __aenter__(self):
        await self.open_browser()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()


# `network` and `cookies` take a --json flag, and a parameter called json hides
# the module inside them.
_json_module = json


def _file_safe(name: str) -> str:
    """A tab name as a file name: tabs are named by whoever opened them."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "tab"


def _write_private(path: Path, text: str) -> None:
    """Write a file only its owner can read. A HAR recorded with --raw and a
    cookie file are both a live login; created 0600 from the first byte, not
    chmod-ed after, so there is no moment another user could read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if hasattr(os, "fchmod"):
        # The mode above applies only when the file is created; overwriting a
        # file someone left 0644 would otherwise keep it readable.
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
