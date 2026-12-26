from types import SimpleNamespace

import pytest

from connectonion.useful_tools.browser_tools import _async_browser as async_mod
from connectonion.useful_tools.browser_tools import browser as mod
from connectonion.useful_tools.browser_tools import engine


class FakePage:
    url = "about:blank"

    def is_closed(self):
        return False

    def close(self):
        self.closed = True

    def set_default_navigation_timeout(self, milliseconds):
        pass

    async def set_viewport_size(self, viewport):
        pass

    def wait_for_timeout(self, milliseconds):
        pass


class FakeContext:
    def __init__(self, page=None):
        self.pages = [page] if page else []
        self.closed = 0

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page

    async def cookies(self):
        return []

    async def close(self):
        self.closed += 1


class FakePlaywright:
    def __init__(self, context=None):
        self.context = context
        self.stopped = 0
        self.chromium = SimpleNamespace(
            launch_persistent_context=lambda *args, **kwargs: self.context,
        )

    async def stop(self):
        self.stopped += 1


class FakeManager:
    def __init__(self, playwright):
        self.playwright = playwright

    async def start(self):
        return self.playwright


class FakePaidRun:
    def __init__(self):
        self.page = FakePage()
        self.page.context = FakeContext(self.page)
        self.closable = self.page.context
        self.session = SimpleNamespace(
            session_id="paid-session",
            paid_until=1234,
            licence=SimpleNamespace(license_address="0xaccount"),
        )
        self.terminal_reason = None
        self.close_calls = 0

    async def close(self):
        self.close_calls += 1
        await self.closable.close()


def onion_resolution():
    return engine.Resolution(
        requested=engine.AUTO,
        resolved=engine.ONION,
        reason=engine.Reason.ONION_READY,
        next_action="start",
        client=object(),
        prepared=SimpleNamespace(
            capability=SimpleNamespace(
                artifact=SimpleNamespace(artifact_id="chrome/150/darwin-arm64.tar.zst")
            )
        ),
    )


@pytest.mark.parametrize("attached", [False, True])
def test_real_launch_seam_uses_supervised_paid_handle(monkeypatch, attached):
    paid = FakePaidRun()
    if attached:
        paid.closable = SimpleNamespace(close=paid.page.context.close)
    playwright = FakePlaywright()
    calls = []
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        calls.append((resolution, owner, key, kwargs))
        return paid

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    message = browser.open_browser()
    assert browser.page is paid.page
    assert browser.browser is paid.page.context
    status = browser.engine_status()
    closed = browser.close()

    assert ("Attached to the existing WTF Browser" if attached else "Onion Browser opened") in message
    assert len(calls) == 1
    assert calls[0][1] is playwright
    assert calls[0][2].startswith("connectonion-start:")
    assert calls[0][3]["user_data_dir"] is True
    assert status["resolved_engine"] == engine.ONION
    assert status["artifact_id"] == "chrome/150/darwin-arm64.tar.zst"
    assert status["paid_session_id"] == "paid-session"
    assert paid.close_calls == 1
    assert playwright.stopped == 1
    assert closed == ("Detached from WTF Browser. The app is still open." if attached else "Browser closed")


def test_the_paid_engine_keeps_its_profile_inside_co_browser_profile_dir(monkeypatch, tmp_path):
    # 1.8.8b11 passed user_data_dir=True whatever the setting, so onionwright
    # wrote ~/.onionwright/profiles/<addr> under the real HOME: an isolated run
    # was isolated only on the free engine.
    monkeypatch.setenv("CO_BROWSER_PROFILE_DIR", str(tmp_path / "profile"))
    playwright = FakePlaywright()
    calls = []
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        calls.append(kwargs)
        return FakePaidRun()

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    browser.open_browser()
    browser.close()

    chosen = calls[0]["user_data_dir"]
    assert chosen is not True
    assert (tmp_path / "profile").resolve() in [chosen, *chosen.parents]


def test_paid_launch_failure_never_hot_swaps_to_system(monkeypatch):
    playwright = FakePlaywright()
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def fail(*args, **kwargs):
        raise RuntimeError("paid launch failed")

    monkeypatch.setattr(
        async_mod.browser_engine,
        "launch_async",
        fail,
    )
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    try:
        browser.open_browser()
    except RuntimeError as exc:
        assert str(exc) == "paid launch failed"
    else:
        raise AssertionError("paid launch failure was swallowed")

    assert browser.browser is None
    assert browser.playwright is None
    assert playwright.stopped == 1
    browser.close()


def test_a_retried_launch_does_not_buy_a_second_interval(monkeypatch):
    """A failed launch must not charge again on the next attempt.

    The server mints the licence inside launch_async, so a launch that fails
    afterwards — a transient RPC error, a driver that will not start, a
    boundary that cannot be proven — has already been paid for. A fresh
    idempotency key each attempt buys a fresh 15-minute interval each attempt,
    and on a machine where the launch can never succeed that bills forever
    while every command fails.
    """
    playwright = FakePlaywright()
    keys = []
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def fail_after_minting(resolution, owner, key, **kwargs):
        keys.append(key)
        raise RuntimeError("launched, charged, then died")

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", fail_after_minting)
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    for _ in range(3):
        try:
            browser.open_browser()
        except RuntimeError:
            pass

    assert len(keys) == 3
    assert len(set(keys)) == 1, f"each retry bought its own interval: {keys}"
    browser.close()


def test_a_deliberate_close_starts_a_new_billing_interval(monkeypatch):
    """Retries replay one session; a real close ends it."""
    playwright = FakePlaywright()
    keys = []
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        keys.append(key)
        return FakePaidRun()

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    browser.open_browser()
    browser.close()
    browser.open_browser()
    browser.close()

    assert len(keys) == 2
    assert len(set(keys)) == 2, "a closed session replayed its own paid interval"


def test_a_paid_session_says_what_it_costs(monkeypatch):
    """`auto` can start a billable session from an ordinary command.

    Whether auto should resolve to the paid engine is a product question
    (#1327). Spending money without saying so in the output is not.
    """
    playwright = FakePlaywright()
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        return FakePaidRun()

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)

    priced = onion_resolution()
    priced.prepared.capability.interval_usd = 0.025
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: priced)

    message = browser.open_browser()
    status = browser.engine_status()
    browser.close()

    assert "$0.025 per interval" in message
    assert status["interval_usd"] == 0.025


def test_status_names_the_browser_that_actually_runs(monkeypatch):
    """A paid resolution runs the downloaded artifact, not the driver default.

    Measured on a real server: status read `/usr/bin/google-chrome` while every
    page was served by a Chromium under `.onionwright/runtimes`. The line
    exists to answer "which binary is serving my pages"; naming a different one
    is worse than printing nothing.
    """
    playwright = FakePlaywright()
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        return FakePaidRun()

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)

    resolution = onion_resolution()
    resolution.prepared.executable = "/runtimes/7de5a8/chrome"
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: resolution)

    browser.open_browser()
    status = browser.engine_status()
    browser.close()

    assert status["executable"] == "/runtimes/7de5a8/chrome"


def test_a_terminated_paid_session_refuses_page_commands():
    """Once Onionwright reports terminal_reason, the browser must stop serving.

    The context can outlive the paid session — expiry, revocation, non-payment.
    Serving page verbs against it is an unpaid browser treated as paid. The
    reason was only ever shown in status; nothing acted on it.
    """
    core = async_mod.AsyncBrowserCore.__new__(async_mod.AsyncBrowserCore)
    core._paid_run = FakePaidRun()

    # A live session lets the guard pass.
    core._paid_run.terminal_reason = None
    core._require_live_paid_session()

    # A terminated one refuses, carrying the reason.
    core._paid_run.terminal_reason = "revoked"
    with pytest.raises(async_mod.PaidSessionEndedError) as raised:
        core._require_live_paid_session()
    assert raised.value.reason == "revoked"

    # A free/system session (no paid run) is never gated.
    core._paid_run = None
    core._require_live_paid_session()


def test_status_does_not_call_an_ended_paid_session_open():
    """#1457: the context still answered, so status said `Browser: open` right
    before the next page command failed with PaidSessionEndedError."""
    import asyncio

    class AnsweringContext:
        async def cookies(self):
            return []

    core = async_mod.AsyncBrowserCore.__new__(async_mod.AsyncBrowserCore)
    core.browser = AnsweringContext()
    core._paid_run = FakePaidRun()

    core._paid_run.terminal_reason = None
    assert asyncio.run(core.is_alive()) is True

    core._paid_run.terminal_reason = "browser_exited"
    assert asyncio.run(core.is_alive()) is False

    core._paid_run = None                      # the free engine is unaffected
    assert asyncio.run(core.is_alive()) is True


def test_the_guard_is_called_from_the_page_command_entry_point():
    """The check must run where page commands enter, not sit unreferenced.

    _tab_operation is the single gate every page verb passes through. A guard
    defined but never called is exactly the terminal_reason situation this
    fixes, so assert the call is there rather than trusting it.
    """
    import inspect

    source = inspect.getsource(async_mod.AsyncBrowserCore._tab_operation)
    assert "_require_live_paid_session()" in source


def _hold(profile_dir, pid):
    """A live Chrome's SingletonLock: a symlink to <host>-<pid>."""
    import os

    profile_dir.mkdir(parents=True, exist_ok=True)
    os.symlink(f"somehost-{pid}", profile_dir / "SingletonLock")


def _paid_browser(monkeypatch):
    playwright = FakePlaywright()
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        return FakePaidRun()

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)
    return mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())


def test_an_idle_free_engine_does_not_block_the_paid_one(monkeypatch, tmp_path):
    """Live test, 2026-09-27: a system-Chrome daemon held ~/.co/browser_profile
    and `--engine wtf` was refused for it, though the paid engine opens
    ~/.onionwright/profiles/<address>."""
    import os

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CO_BROWSER_PROFILE_DIR", raising=False)
    _hold(tmp_path / ".co" / "browser_profile", os.getpid())
    browser = _paid_browser(monkeypatch)

    assert "Onion Browser opened" in browser.open_browser()
    browser.close()


def test_the_paid_engine_still_refuses_its_own_locked_profile(monkeypatch, tmp_path):
    import os

    monkeypatch.setenv("CO_BROWSER_PROFILE_DIR", str(tmp_path / "profile"))
    _hold(tmp_path / "profile", os.getpid())            # the free engine's: not ours
    browser = _paid_browser(monkeypatch)
    assert "Onion Browser opened" in browser.open_browser()
    browser.close()

    _hold(tmp_path / "profile" / "onion", os.getpid())  # the paid engine's own
    browser = _paid_browser(monkeypatch)
    with pytest.raises(RuntimeError, match="already in use"):
        browser.open_browser()
    browser.close()


def test_the_paid_browser_keeps_its_native_screen(monkeypatch):
    # set_viewport_size is a device-metrics override: it also rewrites
    # screen.* and devicePixelRatio, which made the paid browser report a
    # 1920x1200 1x screen with no menu bar on a Retina Mac (#1889).
    paid = FakePaidRun()
    viewports = []

    async def record(viewport):
        viewports.append(viewport)

    paid.page.set_viewport_size = record
    playwright = FakePlaywright()
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def launch(resolution, owner, key, **kwargs):
        return paid

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", launch)
    browser = mod.BrowserAutomation(engine_resolver=lambda mode: onion_resolution())

    browser.open_browser()
    browser.close()

    assert viewports == []


def test_status_lists_profile_directories_and_live_owner(monkeypatch, tmp_path):
    import os
    monkeypatch.setenv("CO_BROWSER_PROFILE_DIR", str(tmp_path))
    _hold(tmp_path, os.getpid())
    profile = tmp_path / "Profile 2"
    profile.mkdir()
    (tmp_path / "ShaderCache").mkdir()
    core = async_mod.AsyncBrowserCore()
    core.browser = FakeContext()
    core._engine_resolution = SimpleNamespace(resolved=engine.SYSTEM)
    assert core._profile_status().splitlines() == [
        f"Browser user-data directory: {tmp_path.resolve()} · PID {os.getpid()}",
        f"Profile on disk: {profile.resolve()}",
    ]



@pytest.mark.asyncio
async def test_a_named_tab_never_takes_over_a_desktop_tab_after_attach(monkeypatch):
    # #3689: attached to a WTF Browser that was already open, a named tab
    # adopted the person's other open tab and its first go_to navigated it away.
    paid = FakePaidRun()
    desktop = paid.page
    theirs = FakePage()
    desktop.context.pages.append(theirs)
    paid.closable = SimpleNamespace(close=desktop.context.close)  # browser-level handle
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(FakePlaywright()))

    async def attach(*args, **kwargs):
        return paid

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", attach)
    core = async_mod.AsyncBrowserCore(engine_resolver=lambda mode: onion_resolution())
    await core.open_browser()

    assert core._pages[None] is desktop  # the main tab is the page it attached to
    await core._ensure_page("work")
    named = core._pages["work"]

    assert named is not desktop and named is not theirs
    assert desktop.context.pages == [desktop, theirs, named]


def test_the_default_opens_chrome_when_the_paid_launch_fails(monkeypatch, tmp_path):
    """Nobody named the WTF Browser, so its refusal is not their command's answer."""
    monkeypatch.setenv("CO_BROWSER_PROFILE_DIR", str(tmp_path / "profile"))
    context = FakeContext(FakePage())
    playwright = FakePlaywright(context)

    async def open_system_chrome(profile, **kwargs):
        return context

    playwright.chromium.launch_persistent_context = open_system_chrome
    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: FakeManager(playwright))

    async def fail(*args, **kwargs):
        raise RuntimeError("paid launch failed\nCall log: ...")

    monkeypatch.setattr(async_mod.browser_engine, "launch_async", fail)
    browser = mod.BrowserAutomation(engine_mode="auto", engine_resolver=lambda mode: onion_resolution())

    assert "persistent profile" in browser.open_browser()
    status = browser.engine_status()
    browser.close()

    assert status["resolved_engine"] == engine.SYSTEM
    assert status["fallback"] is True
    assert status["next_action"] == "paid launch failed"
