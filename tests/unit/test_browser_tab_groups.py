"""One native tab group per task: named by --for, coloured by --who, closed as one."""

import json
import re
import time

import pytest

from connectonion.cli.browser_agent.daemon import BrowserDaemon
from connectonion.useful_tools.browser_tools import tab_groups
from connectonion.useful_tools.browser_tools._async_browser import AsyncBrowserCore
from tests.unit.test_async_browser_core import install_fake_runtime


class Page:
    def __init__(self, context, opener=None):
        self.context, self.openedby, self.url, self.closed = context, opener, "about:blank", False

    async def goto(self, url, **_):
        self.url = url

    async def opener(self):
        return self.openedby

    def is_closed(self):
        return self.closed

    def set_default_navigation_timeout(self, _):
        pass

    async def set_viewport_size(self, _):
        pass

    async def close(self):
        self.closed = True
        self.context.pages.remove(self)


class Worker:
    """The bundled extension's worker: records each tab it is asked to group."""

    def __init__(self, error=None):
        self.url, self.calls, self.error = f"chrome-extension://abc/{tab_groups.WORKER}", [], error

    async def evaluate(self, _script, argument):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(argument)
        return argument["groupId"] if argument["groupId"] is not None else 100 + len(self.calls)


class Context:
    def __init__(self, workers=()):
        self.pages, self.service_workers, self.waited = [], list(workers), 0

    async def new_page(self):
        self.pages.append(Page(self))
        return self.pages[-1]

    async def wait_for_event(self, *_, **__):
        self.waited += 1
        raise TimeoutError("no worker")


def core_on(context, tmp_path):
    core = AsyncBrowserCore(headless=False)
    core._headless = False      # this machine may have no display; the window is what is tested
    core.browser = context
    core.is_alive = lambda: _true()
    return core


async def _true():
    return True


async def open_tab(core, name, who, purpose):
    core._tab_meta[name] = {"who": who, "purpose": purpose}
    await core._ensure_page(name)
    return core._pages[name]


@pytest.mark.asyncio
async def test_one_group_per_agent_and_task_named_by_the_task(tmp_path):
    worker = Worker()
    core = core_on(Context([worker]), tmp_path)

    await open_tab(core, "a1", "alice", "compare  prices")
    await open_tab(core, "a2", "alice", "compare  prices")
    await open_tab(core, "a3", "alice", "write post")
    await open_tab(core, "b1", "bob", "compare  prices")

    first, second, other_task, other_agent = worker.calls
    assert first["groupId"] is None and first["title"] == "compare prices"
    assert second["groupId"] == 101, "the same task goes into the group it already has"
    assert other_task["groupId"] is None and other_task["title"] == "write post"
    assert other_agent["groupId"] is None, "another agent on the same task has its own group"
    assert first["color"] == second["color"] == other_task["color"] != other_agent["color"]
    assert len({call["marker"] for call in worker.calls}) == 4


@pytest.mark.asyncio
async def test_a_tab_nobody_declared_a_task_for_is_not_grouped(tmp_path):
    worker = Worker()
    core = core_on(Context([worker]), tmp_path)
    await open_tab(core, None, "", "shared main tab")
    await open_tab(core, "t", "alice", "")
    assert worker.calls == []


@pytest.mark.asyncio
async def test_no_window_means_no_groups(tmp_path):
    context = Context([Worker()])
    core = core_on(context, tmp_path)
    core._headless = True
    await open_tab(core, "a", "alice", "compare prices")
    assert context.service_workers[0].calls == [] and context.waited == 0


@pytest.mark.asyncio
async def test_a_browser_without_the_extension_still_opens_tabs_and_is_asked_once(tmp_path, capsys):
    context = Context()
    core = core_on(context, tmp_path)
    await open_tab(core, "a", "alice", "compare prices")
    await open_tab(core, "b", "alice", "compare prices")
    assert len(context.pages) == 2 and context.waited == 1
    assert "tab groups are off" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_a_refused_grouping_never_fails_the_command(tmp_path, capsys):
    core = core_on(Context([Worker(error="Tabs cannot be edited right now")]), tmp_path)
    page = await open_tab(core, "a", "alice", "compare prices")
    assert not page.is_closed()
    assert "stayed out of its group" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_closing_a_tab_closes_what_it_opened_but_not_a_page_someone_drives(tmp_path):
    context = Context([Worker()])
    core = core_on(context, tmp_path)
    tab = await open_tab(core, "a", "alice", "compare prices")
    popup = Page(context, opener=tab)
    nested = Page(context, opener=popup)
    taken = Page(context, opener=tab)
    unrelated = Page(context)
    context.pages += [popup, nested, taken, unrelated]
    core._pages["b"] = taken

    await core.close_tab("a")

    assert tab.closed and popup.closed and nested.closed
    assert not taken.closed and not unrelated.closed


@pytest.mark.asyncio
async def test_a_page_a_site_opened_is_picked_up_without_losing_it(tmp_path):
    worker = Worker()
    context = Context([worker])
    core = core_on(context, tmp_path)
    invoice = Page(context)
    invoice.url = "https://shop.example/invoice/7"
    context.pages.append(invoice)
    assert await open_tab(core, "a", "alice", "download invoice") is invoice
    assert invoice.url == "https://shop.example/invoice/7" and worker.calls == []


@pytest.mark.asyncio
async def test_system_chrome_is_started_so_that_its_driver_can_load_the_extension(monkeypatch, tmp_path):
    _, playwright = install_fake_runtime(monkeypatch, tmp_path)
    core = AsyncBrowserCore(headless=False, engine_mode="system")
    core._headless = False
    await core.open_browser()
    args = playwright.chromium.launch_kwargs["args"]
    assert "--enable-unsafe-extension-debugging" in args
    assert not [arg for arg in args if arg.startswith("--load-extension")]


@pytest.mark.asyncio
async def test_headless_chrome_is_started_as_before(monkeypatch, tmp_path):
    _, playwright = install_fake_runtime(monkeypatch, tmp_path)
    core = AsyncBrowserCore(headless=True, engine_mode="system")
    await core.open_browser()
    assert "--enable-unsafe-extension-debugging" not in playwright.chromium.launch_kwargs["args"]


def test_the_extension_has_no_reach_into_web_pages():
    manifest = json.loads((tab_groups.EXTENSION_DIR / "manifest.json").read_text())
    assert manifest["permissions"] == ["tabs", "tabGroups"]
    for reach in ("host_permissions", "optional_host_permissions", "content_scripts",
                  "web_accessible_resources", "externally_connectable"):
        assert reach not in manifest
    assert (tab_groups.EXTENSION_DIR / manifest["background"]["service_worker"]).name == tab_groups.WORKER


# ── tab close --for ─────────────────────────────────────────────────────────


class Board:
    """Only what `tab close` reads and calls on the browser."""

    def __init__(self, **tabs):
        self._pages = {}
        self._tab_meta = {
            name: {"who": who, "purpose": purpose, "opened_by": who, "caller": who, "claim_at": 0}
            for name, (who, purpose) in tabs.items()
        }

    def close_tab(self, name):
        del self._tab_meta[name]
        return "Tab closed"


@pytest.fixture
def daemon(tmp_path):
    server = BrowserDaemon(str(tmp_path / "browser.sock"), headless=True)
    server.browser = Board(a1=("alice", "compare prices"), a2=("alice", "compare prices"),
                           a3=("alice", "write post"), b1=("bob", "read issues"))
    return server


@pytest.mark.asyncio
@pytest.mark.parametrize("args, caller", [
    (["--for", "compare prices"], "alice"),
    (["--for=compare prices"], "alice"),
    (["--for", "compare prices", "--who", "alice"], ""),
    (["--who=alice", "--for=compare prices"], ""),
    (["--for", "compare prices"], ""),     # one agent has this task: no name needed
])
async def test_one_command_closes_every_tab_of_a_task(daemon, args, caller):
    assert await daemon._closetab_async(args, caller) == (
        True, "Closed 2 tab(s) for 'compare prices': a1, a2")
    assert set(daemon.browser._tab_meta) == {"a3", "b1"}


@pytest.mark.asyncio
async def test_who_closes_tabs_opened_under_co_who_and_still_in_use(daemon):
    """Seen in a real run: opened with CO_WHO, closed with --who, refused as busy."""
    for name in ("a1", "a2"):
        daemon.browser._tab_meta[name]["needs_until"] = time.time() + 600
    ok, _ = await daemon._closetab_async(["--for", "compare prices", "--who", "alice"], "")
    assert ok is True and set(daemon.browser._tab_meta) == {"a3", "b1"}


@pytest.mark.asyncio
async def test_who_does_not_close_a_tab_another_agent_has_taken_over(daemon):
    daemon.browser._tab_meta["a1"].update(caller="bob", claim_at=time.time())
    code, _ = await daemon._closetab_async(["--for", "compare prices", "--who", "alice"], "")
    assert code == 4 and "a1" in daemon.browser._tab_meta


@pytest.mark.asyncio
async def test_another_agents_task_is_not_closed(daemon):
    code, message = await daemon._closetab_async(["--for", "read issues"], "alice")
    assert code == 3 and "co browser tab ls" in message
    assert "b1" in daemon.browser._tab_meta


@pytest.mark.asyncio
async def test_two_agents_on_one_task_are_asked_whose_to_close(daemon):
    daemon.browser._tab_meta["b2"] = {"who": "bob", "purpose": "compare prices"}
    code, message = await daemon._closetab_async(["--for", "compare prices"], "")
    assert code == 2 and "co browser tab close --for 'compare prices' --who alice" in message
    assert len(daemon.browser._tab_meta) == 5


@pytest.mark.asyncio
async def test_an_unknown_flag_teaches_both_forms(daemon):
    code, message = await daemon._closetab_async(["--all"], "alice")
    assert code == 2 and re.search(r'tab close <tab>.*tab close --for "<purpose>"', message, re.S)
