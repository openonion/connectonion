"""Several agents on one `co browser`: one slow tab no longer holds the rest (#2884).

Four agents each drove a tab of their own and captured a ~20 MB local page.
What was still wrong after the per-tab locks (#2883):

1. A tab whose page had to be reopened at its address did that navigation,
   up to 30 seconds, inside a lock every tab's commands take first.
2. go_to gave every page exactly 30 seconds; a big page could only fail.
3. run_page_script and set_viewport had no bound of their own, so on a busy
   page they waited for the daemon's 120-second deadline.
4. After the browser died and came back, an agent's tab was gone, and
   nothing said that the page in it had been reopened with its state lost.

The fakes below stand in for Chrome: a page whose navigation waits on a gate,
and a page whose main thread never answers.
"""

import asyncio
import inspect
import json
import os
import time
from types import SimpleNamespace

import pytest

from connectonion.cli.browser_agent import client as browser_client
from connectonion.cli.browser_agent import daemon as daemon_module
from connectonion.cli.browser_agent import transport
from connectonion.cli.browser_agent.daemon import BrowserDaemon
from connectonion.useful_tools.browser_tools import _async_browser as async_mod
from connectonion.useful_tools.browser_tools import engine as engine_mod
from connectonion.useful_tools.browser_tools._async_browser import AsyncBrowserCore


def envelope(line: str, *, caller: str, tab=None) -> str:
    return json.dumps({"v": 1, "caller": caller, "account": "", "tab": tab, "line": line})


class Page:
    def __init__(self, url: str = "about:blank"):
        self.url = url
        self.closed = False
        self.gotos = []
        self.gate = None          # an Event: navigation waits on it
        self.busy = False         # the page's main thread never answers
        self.viewport = None

    def is_closed(self):
        return self.closed

    async def opener(self):
        # Like the driver's Page.opener(): no tab opened this one.
        return None

    def set_default_navigation_timeout(self, _ms):
        return None

    async def set_viewport_size(self, viewport):
        if self.busy:
            await asyncio.Event().wait()
        self.viewport = viewport

    async def goto(self, url, **kwargs):
        self.gotos.append((url, kwargs))
        if self.gate is not None:
            await self.gate.wait()
        self.url = url
        return SimpleNamespace(status=200)

    async def wait_for_timeout(self, _ms):
        return None

    async def evaluate(self, script, arg=None):
        if self.busy:
            await asyncio.Event().wait()
        if "documentURI" in script:
            return self.url
        return {"ok": True}

    async def close(self):
        self.closed = True


class Context:
    """A browser context. New pages come from `make`, so a test can gate one."""

    def __init__(self, make=Page):
        self.make = make
        self.pages = []
        self.dead = False

    async def new_page(self):
        page = self.make()
        self.pages.append(page)
        return page

    async def cookies(self, *_args):
        if self.dead:
            raise RuntimeError("Target page, context or browser has been closed")
        return []

    async def close(self):
        for page in self.pages:
            page.closed = True


class Playwright:
    def __init__(self, context):
        self.chromium = SimpleNamespace(launch_persistent_context=self._launch)
        self.context = context

    async def _launch(self, _profile, **_kwargs):
        return self.context

    async def stop(self):
        return None


def fake_chrome(monkeypatch, tmp_path, context):
    """Launching a browser gives `context`, with no Chrome and no network."""
    playwright = Playwright(context)

    class Manager:
        async def start(self):
            return playwright

    monkeypatch.setattr(async_mod, "ASYNC_BROWSER_AVAILABLE", True)
    monkeypatch.setattr(async_mod, "async_playwright", lambda: Manager())
    monkeypatch.setattr(async_mod, "_profile_dir", lambda: tmp_path / "profile")
    monkeypatch.setattr(async_mod, "find_system_chrome", lambda: "/fake/chrome")


async def as_tab(core, tab, call):
    """Run one call bound to `tab`, the way the daemon binds each request."""
    core._bind_session(tab)
    return await call()


def core_with_tabs(**urls) -> AsyncBrowserCore:
    core = AsyncBrowserCore(headless=True)
    core.browser = Context()
    for name, url in urls.items():
        core._tab_meta[name] = {"who": name, "purpose": "test"}
        page = Page(url)
        core.browser.pages.append(page)
        core._pages[name] = page
    return core


# ---- 1. one tab coming back does not hold the others ------------------------


@pytest.mark.asyncio
async def test_reopening_one_tab_does_not_block_a_command_on_another():
    core = core_with_tabs(b="https://b.example/")
    # Tab a's page was closed for being idle; its next command reopens it.
    core._tab_meta["a"] = {"who": "a", "purpose": "test"}
    core._page_url["a"] = "https://big.example/20mb.html"
    gate = asyncio.Event()

    def gated_page():
        page = Page()
        page.gate = gate
        return page

    core.browser.make = gated_page
    reopening = asyncio.create_task(as_tab(core, "a", core.get_current_url))
    while not core.browser.pages or not core.browser.pages[-1].gotos:
        await asyncio.sleep(0)

    # Tab a is mid-navigation. Tab b answers anyway, and the lock every tab
    # takes first is free.
    assert not core._page_state_lock.locked()
    answer = await asyncio.wait_for(as_tab(core, "b", core.get_current_url), 1)
    assert answer == "https://b.example/"
    assert not reopening.done()

    gate.set()
    assert await asyncio.wait_for(reopening, 1) == "https://big.example/20mb.html"
    note = core._take_reopen_note("a")
    assert "sat unused" in note and "https://big.example/20mb.html" in note
    assert "form" in note and "scroll" in note
    assert core._take_reopen_note("a") is None, "the note is said once"


@pytest.mark.asyncio
async def test_four_tabs_coming_back_together_reopen_side_by_side():
    core = core_with_tabs()
    gate = asyncio.Event()

    def gated_page():
        page = Page()
        page.gate = gate
        return page

    core.browser.make = gated_page
    for name in "abcd":
        core._tab_meta[name] = {"who": name, "purpose": "test"}
        core._page_url[name] = f"https://{name}.example/big.html"
    tasks = [asyncio.create_task(as_tab(core, name, core.get_current_url)) for name in "abcd"]
    deadline = time.monotonic() + 2
    while sum(bool(page.gotos) for page in core.browser.pages) < 4:
        assert time.monotonic() < deadline, "the reopens ran one after another"
        await asyncio.sleep(0.01)
    gate.set()
    assert await asyncio.gather(*tasks) == [f"https://{n}.example/big.html" for n in "abcd"]


# ---- 2. go_to takes a timeout, and the daemon waits that long ---------------


@pytest.mark.asyncio
async def test_go_to_timeout_reaches_the_navigation():
    core = core_with_tabs(work="about:blank")
    page = core._pages["work"]

    await as_tab(core, "work", lambda: core.go_to("https://big.example/", timeout=150))
    await as_tab(core, "work", lambda: core.go_to("https://small.example/"))

    assert page.gotos[0][1]["timeout"] == 150_000
    assert page.gotos[1][1]["timeout"] == 30_000, "the default is unchanged"


@pytest.mark.asyncio
async def test_go_to_timeout_through_the_daemon_extends_its_deadline(tmp_path):
    server = BrowserDaemon(str(tmp_path / "b.sock"), headless=True)
    server.browser = core_with_tabs()
    ok, payload = await server.dispatch_async(
        envelope("tab open work --who agent --for capture", caller="agent")
    )
    assert ok is True, payload
    server.browser._pages["work"] = Page()

    line = "go_to https://big.example/ --timeout 300"
    assert server._deadline_for(envelope(line, caller="agent", tab="work")) == 315
    assert server._deadline_for(
        envelope("go_to https://big.example/", caller="agent", tab="work")
    ) == daemon_module.OPERATION_TIMEOUT

    ok, payload = await server.dispatch_async(envelope(line, caller="agent", tab="work"))
    assert ok is True, payload
    assert server.browser._pages["work"].gotos[0][1]["timeout"] == 300_000


def test_a_go_to_timeout_says_a_big_page_can_have_longer():
    text = daemon_module._driver_error_text(
        "go_to", TimeoutError("Page.goto: Timeout 30000ms exceeded."), "work"
    )
    assert "--timeout 120" in text and "-t work" in text


@pytest.mark.asyncio
async def test_a_timeout_that_cannot_be_met_is_refused_before_anything_waits():
    core = core_with_tabs(work="about:blank")
    for call in (
        lambda: core.go_to("https://x.example/", timeout=0),
        lambda: core.run_page_script("x.js", timeout=-1),
        lambda: core.set_viewport(800, 600, timeout=0),
    ):
        with pytest.raises(ValueError, match="more than 0"):
            await as_tab(core, "work", call)


# ---- 3. scripts and viewport changes give up before the daemon does ---------


def test_in_page_defaults_answer_well_before_the_daemon_deadline():
    for verb in ("run_page_script", "set_viewport"):
        default = inspect.signature(getattr(AsyncBrowserCore, verb)).parameters["timeout"].default
        assert default <= daemon_module.OPERATION_TIMEOUT / 2, verb


@pytest.mark.asyncio
async def test_a_script_on_a_busy_page_errors_at_its_own_timeout(tmp_path):
    script = tmp_path / "probe.js"
    script.write_text("() => 1", encoding="utf-8")
    server = BrowserDaemon(str(tmp_path / "b.sock"), headless=True)
    server.browser = core_with_tabs()
    await server.dispatch_async(envelope("tab open work --who agent --for capture", caller="agent"))
    page = Page("https://big.example/")
    page.busy = True
    server.browser._pages["work"] = page

    started = time.monotonic()
    ok, payload = await asyncio.wait_for(server.dispatch_async(envelope(
        f"run_page_script {script} --timeout 0.2", caller="agent", tab="work"
    )), 5)
    assert time.monotonic() - started < 2
    assert ok is False
    assert payload.startswith("run_page_script timed out: the page did not answer within 0.2s")
    assert "--timeout" in payload and "Next:" in payload

    ok, payload = await asyncio.wait_for(server.dispatch_async(envelope(
        "set_viewport 1280 4000 --timeout 0.2", caller="agent", tab="work"
    )), 5)
    assert ok is False and payload.startswith("set_viewport timed out")
    # The tab is free again: the next command runs.
    page.busy = False
    ok, payload = await server.dispatch_async(envelope("set_viewport 1280 4000", caller="agent", tab="work"))
    assert (ok, payload) == (True, "Viewport set to 1280x4000")


# ---- 4. after a restart, the first command says what came back --------------


@pytest.mark.asyncio
async def test_a_browser_relaunched_in_place_keeps_every_tab(monkeypatch, tmp_path):
    core = core_with_tabs(a="https://a.example/form", b="https://b.example/list")
    core.browser.dead = True
    fresh = Context()
    fake_chrome(monkeypatch, tmp_path, fresh)

    await as_tab(core, "a", core.open_browser)

    assert set(core._tab_meta) == {"a", "b"}, "the board outlived the browser"
    assert await as_tab(core, "a", core.get_current_url) == "https://a.example/form"
    assert await as_tab(core, "b", core.get_current_url) == "https://b.example/list"
    for name, url in (("a", "https://a.example/form"), ("b", "https://b.example/list")):
        note = core._take_reopen_note(name)
        assert "the browser restarted" in note and f"reopened at {url}" in note
    await core.close()


@pytest.mark.asyncio
async def test_go_to_after_a_restart_does_not_reopen_the_old_page_first(monkeypatch, tmp_path):
    core = core_with_tabs(a="https://a.example/old")
    core.browser.dead = True
    fresh = Context()
    fake_chrome(monkeypatch, tmp_path, fresh)
    await as_tab(core, "b", core.open_browser)

    await as_tab(core, "a", lambda: core.go_to("https://a.example/new"))

    assert [url for url, _ in fresh.pages[-1].gotos] == ["https://a.example/new"]
    note = core._take_reopen_note("a")
    assert "the browser restarted" in note and "not reopened" in note
    await core.close()


@pytest.mark.asyncio
async def test_after_the_daemon_restarts_a_tab_comes_back_with_a_note(monkeypatch, tmp_path):
    sock = str(tmp_path / "b.sock")
    old = BrowserDaemon(sock, headless=True)
    old.browser = core_with_tabs()
    for name in ("a", "b"):
        ok, payload = await old.dispatch_async(
            envelope(f"tab open {name} --who agent-{name} --for capture", caller=f"agent-{name}")
        )
        assert ok is True, payload
    # The default engine fell back to system Chrome, and that Chrome died.
    old.browser._engine_resolution = engine_mod.resolve("system")
    old.browser._pages["a"] = Page("https://a.example/report?page=3")
    old.browser._pages["b"] = Page("about:blank")
    old.browser.browser.dead = True

    # The browser died: the health check stops this daemon, keeping the board.
    old._save_tabs_for_restart()
    saved = transport.tabs_path(sock)
    assert oct(os.stat(saved).st_mode & 0o777) == "0o600"

    fresh = Context()
    fake_chrome(monkeypatch, tmp_path, fresh)
    new = BrowserDaemon(sock, headless=True)
    asked_for = []
    new.browser._engine_resolver = lambda mode: asked_for.append(mode) or engine_mod.resolve("system")
    new._adopt_saved_tabs()
    assert not os.path.exists(saved), "the board is taken once"

    ok, payload = await new.dispatch_async(envelope("get_current_url", caller="agent-a", tab="a"))
    assert ok is True, payload
    # Free tabs come back on the free browser: the paid one is not even tried.
    assert asked_for == ["system"]
    note, result = transport.split_note(payload)
    assert result == "https://a.example/report?page=3"
    assert "the browser restarted" in note and "by address only" in note
    assert "form" in note and "scroll" in note and "script state" in note

    ok, payload = await new.dispatch_async(envelope("get_current_url", caller="agent-a", tab="a"))
    assert (ok, payload) == (True, "https://a.example/report?page=3"), "said once"

    ok, payload = await new.dispatch_async(envelope("get_current_url", caller="agent-b", tab="b"))
    note, _ = transport.split_note(payload)
    assert "no page to reopen" in note
    # The board still knows whose tab is whose: the guard keeps working.
    assert new.browser._tab_meta["b"]["opened_by"] == "agent-b"
    await new.browser.close()


@pytest.mark.asyncio
async def test_on_the_default_a_paid_tab_waits_for_a_go_to(monkeypatch, tmp_path):
    """Reading a tab whose WTF Browser died must not start a new paid session."""
    sock = str(tmp_path / "b.sock")
    old = BrowserDaemon(sock, headless=True)
    old.browser = core_with_tabs()
    await old.dispatch_async(envelope("tab open a --who agent --for capture", caller="agent"))
    old.browser._engine_resolution = SimpleNamespace(resolved="onion")
    old.browser._pages["a"] = Page("https://a.example/report")
    old.browser.browser.dead = True
    old._save_tabs_for_restart()

    fake_chrome(monkeypatch, tmp_path, Context())
    new = BrowserDaemon(sock, headless=True)
    asked_for = []
    new.browser._engine_resolver = lambda mode: asked_for.append(mode) or engine_mod.resolve("system")
    new._adopt_saved_tabs()

    ok, payload = await new.dispatch_async(envelope("get_current_url", caller="agent", tab="a"))
    assert ok == 3 and "go_to" in payload, payload
    assert asked_for == [], "a read asked for the paid browser"

    # The tab is still the agent's, and a go_to opens the default browser.
    ok, payload = await new.dispatch_async(
        envelope("go_to https://a.example/report", caller="agent", tab="a")
    )
    assert ok is True, payload
    assert asked_for == ["auto"]
    await new.browser.close()


def test_an_old_or_missing_board_is_not_taken_back(tmp_path):
    sock = str(tmp_path / "b.sock")
    path = transport.tabs_path(sock)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"saved_at": time.time() - daemon_module.KEPT_TABS_FOR - 1,
                   "tabs": [{"name": "a", "url": "https://a.example/"}]}, handle)
    server = BrowserDaemon(sock, headless=True)
    server._adopt_saved_tabs()
    assert server.browser._tab_meta == {}
    server._adopt_saved_tabs()  # nothing there: nothing happens


def test_a_deliberate_close_keeps_no_board(tmp_path):
    sock = str(tmp_path / "b.sock")
    server = BrowserDaemon(sock, headless=True)
    server.browser = core_with_tabs()  # close emptied the board
    server._save_tabs_for_restart()
    assert not os.path.exists(transport.tabs_path(sock))


def test_the_note_goes_to_stderr_and_the_result_stays_alone_on_stdout(monkeypatch, capsys):
    marked = f"{transport.NOTE_MARK}Note: the browser restarted.{transport.NOTE_MARK}" + '{"ok": true}'
    monkeypatch.setattr(browser_client, "_request", lambda line, **kwargs: (0, marked))

    assert browser_client.send("run_page_script probe.js", tab="a") == 0

    out, err = capsys.readouterr()
    assert out.strip() == '{"ok": true}'
    assert "the browser restarted" in err
    # A program reading the reply gets the note after the result.
    assert transport.note_inline(marked) == '{"ok": true}\n\nNote: the browser restarted.'


def test_close_with_no_daemon_also_drops_a_kept_board(tmp_path, monkeypatch):
    sock = str(tmp_path / "b.sock")
    monkeypatch.setenv("CO_BROWSER_SOCK", sock)
    path = transport.tabs_path(sock)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"saved_at": time.time(), "tabs": [{"name": "a", "url": "https://a.example/"}]}, handle)

    code, payload = browser_client._request("close")

    assert code == 0, payload
    assert not os.path.exists(path), "close ends every tab, kept ones too"


def test_a_read_after_a_crash_starts_the_browser_that_has_the_kept_tabs(tmp_path, monkeypatch):
    sock = str(tmp_path / "b.sock")
    monkeypatch.setenv("CO_BROWSER_SOCK", sock)
    monkeypatch.setattr(browser_client, "_ensure_browser_ready", lambda line: None)

    class Started(Exception):
        pass

    def spawn(*args, **kwargs):
        raise Started

    monkeypatch.setattr(browser_client, "_spawn_daemon", spawn)
    code, payload = browser_client._request("get_text", tab="a", engine_mode="system")
    assert code == 3 and "not open" in payload

    with open(transport.tabs_path(sock), "w", encoding="utf-8") as handle:
        json.dump({"saved_at": time.time(), "tabs": [{"name": "a", "url": "https://a.example/"}]}, handle)
    with pytest.raises(Started):
        browser_client._request("get_text", tab="a", engine_mode="system")


@pytest.mark.asyncio
async def test_a_kept_tab_never_starts_a_paid_browser_by_itself(monkeypatch):
    core = AsyncBrowserCore(headless=True, engine_mode="onion")
    core._adopt_tabs_after_restart({"a": ({"who": "a", "purpose": "test"}, "https://a.example/")})

    async def no_launch(*_args, **_kwargs):
        raise AssertionError("a paid browser was started without a go_to")

    monkeypatch.setattr(core, "_open_browser", no_launch)
    assert await as_tab(core, "a", core.get_current_url) == "Browser not open"


def test_a_board_whose_paid_session_ended_is_not_kept(tmp_path):
    sock = str(tmp_path / "b.sock")
    server = BrowserDaemon(sock, headless=True)
    server.browser = core_with_tabs(a="https://a.example/")
    server.browser._paid_run = SimpleNamespace(terminal_reason="expired")
    server._save_tabs_for_restart()
    assert not os.path.exists(transport.tabs_path(sock))
