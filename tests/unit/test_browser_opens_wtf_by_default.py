"""`co browser` with no engine named: WTF Browser, a price said first, Chrome when it cannot start.

Everything here fakes Onionwright and the daemon; no session is started.
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from connectonion.cli.browser_agent import client
from connectonion.cli.browser_agent.daemon import BrowserDaemon
from connectonion.cli.commands import browser_commands, onionwright_install
from connectonion.useful_tools.browser_tools import BrowserAutomation
from connectonion.useful_tools.browser_tools import _async_browser as core_module
from connectonion.useful_tools.browser_tools import engine

PAID = {"resolved_engine": "onion", "fallback": False, "price": engine.price_line(), "next_action": ""}
CHROME = {"resolved_engine": "system", "fallback": True, "price": None,
          "next_action": "Add enough balance to prepay one 15-minute interval."}


def test_the_price_a_person_reads_ends_with_the_launch_price():
    before = datetime(2027, 5, 31, 23, 59, tzinfo=timezone.utc)
    after = datetime(2027, 6, 1, tzinfo=timezone.utc)
    assert engine.price_line(before) == "$0.005 per 15 minutes until June 2027, then $0.025"
    assert engine.price_line(after) == "$0.025 per 15 minutes"


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A signed-in machine with Onionwright, no browser open, and no daemon."""
    monkeypatch.setenv("OPENONION_API_KEY", "token")
    monkeypatch.setattr("connectonion.cli.commands.command_tips.success_tips_enabled", lambda: False)
    monkeypatch.delenv("CO_BROWSER_DAEMON_PID", raising=False)
    monkeypatch.setattr(browser_commands.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(onionwright_install, "paid_client_is_ready", lambda: True)
    state = SimpleNamespace(opened=PAID, open_now=None, events=[], ready="onion")

    def send(line, **kwargs):
        state.events.append(("send", line, kwargs["engine_mode"]))
        state.open_now = state.opened
        return 0

    def resolve(mode):
        state.events.append(("prepare", mode))
        return SimpleNamespace(resolved=state.ready)

    monkeypatch.setattr(browser_commands, "send", send)
    monkeypatch.setattr(engine, "resolve", resolve)
    monkeypatch.setattr(browser_commands, "running_engine", lambda: state.open_now)
    return state


def test_the_first_time_says_the_price_before_anything_is_sent(machine, capsys, monkeypatch):
    said_before_send = []
    real = browser_commands.send
    monkeypatch.setattr(browser_commands, "send",
                        lambda *a, **k: said_before_send.append(capsys.readouterr().err) or real(*a, **k))

    assert browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"]) == 0

    notice = said_before_send[0]
    assert engine.price_line() in notice
    assert "co browser --engine system" in notice and "co browser config system" in notice
    assert "co browser close" in notice
    after = capsys.readouterr().err
    assert "Opened the WTF Browser" in after and engine.price_line() in after


@pytest.mark.asyncio
async def test_the_way_back_to_chrome_works_when_typed_as_printed(machine, capsys, tmp_path):
    """The notice is read with the WTF Browser open, which refuses --engine system."""
    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])
    notice = capsys.readouterr().err
    steps = [line.split()[2:] for line in notice.splitlines() if line.startswith("  co browser ")]

    def new_daemon():
        server = BrowserDaemon(str(tmp_path / "browser.sock"), headless=True)
        server.browser = CoreThatOpensNothing(headless=True)
        return server

    server = new_daemon()
    opened_on(server, "onion")
    server.browser._tab_meta["<tab>"] = {}
    for step in steps:
        wire = "auto"
        if step[0] == "--engine":
            wire, step = step[1], step[2:]
        tab = None
        if step[0] == "-t":
            tab, step = step[1], step[2:]
        line = " ".join(step).replace("<url>", "https://example.com")
        code, reply = await server.dispatch_async(
            json.dumps({"v": 1, "caller": "me", "tab": tab, "line": line, "engine": wire}))
        assert code in (True, 0), reply
        if line == "close":
            server = new_daemon()
    assert server.browser.went_to == ["https://example.com"]


def test_the_second_time_is_one_line(machine, capsys):
    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])
    machine.open_now = None
    machine.events.clear()
    capsys.readouterr()

    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])

    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert [event[0] for event in machine.events] == ["send"], "nothing to prepare again"


def test_a_command_on_an_open_browser_says_nothing(machine, capsys):
    machine.open_now = PAID
    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])
    browser_commands.handle_browser(["-t", "mytab", "get_text"])
    assert capsys.readouterr().err == ""


def test_a_command_that_will_be_refused_for_no_tab_prepares_nothing(machine, capsys):
    browser_commands.handle_browser(["go_to", "example.com"])
    browser_commands.handle_browser(["log in and read my messages"])
    assert [event[0] for event in machine.events] == ["send", "send"]


def test_no_balance_opens_chrome_and_says_why(machine, capsys):
    machine.ready, machine.opened = "system", CHROME
    assert browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"]) == 0
    said = capsys.readouterr().err
    assert "installed Chrome, free" in said
    assert "Add enough balance" in said
    assert engine.price_line() not in said, "nothing was charged, so no price"


def test_without_a_balance_no_download_is_announced_as_under_way(machine, capsys):
    """This line comes back on every open until the WTF Browser can start once."""
    machine.ready, machine.opened = "system", CHROME
    for _ in range(2):
        machine.open_now = None
        browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])
        said = capsys.readouterr().err
        assert "one-time download" not in said
        assert "Checking whether the WTF Browser can start" in said


def test_no_account_neither_installs_nor_prepares(machine, monkeypatch):
    monkeypatch.delenv("OPENONION_API_KEY")
    monkeypatch.setattr(browser_commands, "_ensure_paid_client", lambda: pytest.fail("installed"))
    machine.opened = CHROME
    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"])
    assert [event[0] for event in machine.events] == ["send"]


def test_a_failed_install_does_not_stop_the_command(machine, monkeypatch, capsys):
    monkeypatch.setattr(browser_commands, "_ensure_paid_client",
                        lambda: "Could not install Onionwright: no network\n\npip said: ...")
    machine.opened = CHROME
    assert browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"]) == 0
    assert "pip said" not in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["system", "wtf"])
def test_a_named_engine_is_not_the_default_path(machine, mode, capsys):
    browser_commands.handle_browser(["-t", "mytab", "go_to", "example.com"], engine_mode=mode)
    assert ("prepare", "auto") not in machine.events
    assert "Opened" not in capsys.readouterr().err


def test_asking_what_runs_never_starts_a_daemon(monkeypatch):
    monkeypatch.setattr(client, "_owner_alive", lambda address: False)
    monkeypatch.setattr(client, "_request", lambda *a, **k: pytest.fail("contacted a daemon"))
    assert client.running_engine() is None


@pytest.mark.parametrize("status,expected", [
    ({"resolved_engine": None, "reason": "not_started"}, False),
    ({"resolved_engine": "onion", "terminal_reason": "expired"}, False),
    ({"resolved_engine": "onion", "terminal_reason": None}, True),
])
def test_what_runs_is_read_from_the_daemons_own_words(monkeypatch, status, expected):
    monkeypatch.setattr(client, "_owner_alive", lambda address: True)
    monkeypatch.setattr(client, "_request", lambda line: (0, str(status)))
    assert (client.running_engine() is not None) is expected


def test_code_that_opens_its_own_browser_stays_on_free_chrome():
    """BrowserAutomation() has nowhere to say a price, so it must not start one."""
    import inspect

    assert inspect.signature(BrowserAutomation.__init__).parameters["engine_mode"].default == "system"
    core = inspect.signature(core_module.AsyncBrowserCore.__init__).parameters["engine_mode"].default
    assert core == engine.SYSTEM


# The daemon a bare command starts is on `auto`; what it opened is its pin.

@pytest.fixture
def daemon(tmp_path):
    server = BrowserDaemon(str(tmp_path / "browser.sock"), headless=True)
    server.live = False

    async def alive():
        return server.live

    server.browser.is_alive = alive
    return server


class CoreThatOpensNothing(core_module.AsyncBrowserCore):
    live = False

    async def is_alive(self):
        return self.live

    async def go_to(self, url: str) -> str:
        self.went_to = [url]
        return "ok"


def opened_on(daemon, resolved):
    daemon.live = daemon.browser.live = True
    daemon.browser._engine_resolution = SimpleNamespace(resolved=resolved)


@pytest.mark.asyncio
@pytest.mark.parametrize("resolved", ["onion", "system"])
async def test_naming_the_engine_that_is_running_is_no_conflict(daemon, resolved):
    opened_on(daemon, resolved)
    assert await daemon._engine_conflict("auto") is None
    assert await daemon._engine_conflict(resolved) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("resolved,asked,label", [("onion", "system", "wtf"), ("system", "onion", "system")])
async def test_naming_the_other_engine_is_refused_with_the_running_one(daemon, resolved, asked, label):
    opened_on(daemon, resolved)
    refusal = await daemon._engine_conflict(asked)
    assert f"pinned to engine={label}" in refusal
    assert "engine=auto" not in refusal


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["onion", "system"])
async def test_before_a_browser_opens_the_daemon_becomes_what_is_named(daemon, asked):
    assert await daemon._engine_conflict(asked) is None
    assert daemon.engine_mode == daemon.browser._engine_mode == asked
