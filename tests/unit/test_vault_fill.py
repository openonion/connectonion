"""co vault fill inside the browser daemon: who is asked, when, and what comes back. No browser, Keychain or phone."""

import json
import subprocess
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from connectonion import environment
from connectonion.cli.browser_agent import client, vault_fill
from connectonion.cli.browser_agent.daemon import BrowserDaemon
from connectonion.rem import vault
from connectonion.rem.files import RemError
from connectonion.useful_tools.browser_tools._async_network import LEFT_OUT, NetworkLog
from connectonion.vault import ask
from connectonion.vault.entries import Entry

SECRET = "made-up-Secret-42"
ENTRY = Entry("acme-mira", "Acme", "mira", "https://app.acme.example/login")
META = {"who": "billing-agent", "purpose": "invoices"}


class Browser:
    def __init__(self, url="https://app.acme.example/login"):
        self.page = SimpleNamespace(url=url)
        self._network = NetworkLog()
        self.held = False

    def _bound_session_key(self):
        return "billing"

    @asynccontextmanager
    async def _tab_operation(self):
        self.held = True
        yield
        self.held = False


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Everything outside: the entry, the owner, the Keychain and the page. `said` is what happened, in order."""
    browser, said = Browser(), []
    state = SimpleNamespace(browser=browser, said=said, answer=ask.YES, moved=None, co=tmp_path)

    def owner(*question):
        assert not browser.held, "the tab is free while the owner reads"
        said.append(("asked", *question))
        if state.moved:
            browser.page.url = state.moved
        return state.answer

    async def look(page, allowed, account):
        said.append("looked")

    async def sign_in(page, allowed, account, secret):
        assert browser.held and secret == SECRET and account == "mira"
        said.append("filled")
        return "https://app.acme.example/invoices"

    monkeypatch.setattr(vault_fill.entries, "get", lambda name: ENTRY)
    monkeypatch.setattr(ask, "ask", owner)
    monkeypatch.setattr(vault, "get", lambda name: said.append("keychain") or SECRET)
    monkeypatch.setattr(vault_fill.login, "look", look)
    monkeypatch.setattr(vault_fill.login, "sign_in", sign_in)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    return state


async def fill(world):
    return await vault_fill.run(world.browser, ["acme-mira", "get the invoice"], META)


def record(world):
    path = world.co / "approvals.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.mark.asyncio
async def test_a_yes_fills_once_and_is_recorded_without_the_value(world):
    ok, text = await fill(world)
    assert ok is True and "app.acme.example/invoices" in text and SECRET not in text
    assert world.said == ["looked", ("asked", "app.acme.example", "mira", "billing-agent",
                                     "get the invoice"), "keychain", "filled"]
    [line] = record(world)
    assert (line["class"], line["decision"], line["outcome"]) == ("credentials", "done", "submitted")
    assert SECRET not in json.dumps(line)
    await fill(world)
    assert sum(1 for step in world.said if step[0] == "asked") == 2, "the next sign-in is a new question"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, code, next_step", [
    (ask.NO, False, "Don't try another way"), (ask.NO_PHONE, False, "co trust phone --global"),
    (ask.NO_ANSWER, vault_fill.NOT_ANSWERED, "run the same command again"),
    (ask.NOT_SHOWN, vault_fill.NOT_ANSWERED, "open OpenOnion Auth")])
async def test_without_a_yes_the_keychain_is_not_opened(world, answer, code, next_step):
    world.answer = answer
    got, text = await fill(world)
    assert got == code and "Nothing was filled" in text and next_step in text
    assert "keychain" not in world.said and "filled" not in world.said
    assert record(world) == [], "the phone's answer is recorded where it is taken"


def test_nothing_is_asked_on_this_computer():
    from pathlib import Path
    for source in (ask, vault_fill):
        assert "osascript" not in Path(source.__file__).read_text(encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://app.acrne.example/login", "http://app.acme.example/login", "about:blank"])
async def test_the_owner_is_not_asked_about_another_site(world, url):
    world.browser.page.url = url
    ok, text = await fill(world)
    assert ok is False and "the owner was not asked" in text
    assert world.said == []


@pytest.mark.asyncio
async def test_a_page_that_moves_while_the_owner_reads_gets_nothing(world):
    world.moved = "https://evil.example/login"
    ok, _ = await fill(world)
    assert ok is False
    assert "keychain" not in world.said and "filled" not in world.said


@pytest.mark.asyncio
@pytest.mark.parametrize("error, said", [
    (RemError("The Keychain did not give the secret (declined or locked)"), "declined or locked"),
    (subprocess.TimeoutExpired("security", 120), "may be locked")])
async def test_a_keychain_that_refuses_is_said_plainly(world, monkeypatch, error, said):
    def refuse(name):
        raise error
    monkeypatch.setattr(vault, "get", refuse)
    ok, text = await fill(world)
    assert ok is False and said in text and "filled" not in world.said
    assert record(world)[0]["outcome"] == "failed"


@pytest.mark.asyncio
async def test_an_entry_with_no_site_is_refused(world, monkeypatch):
    monkeypatch.setattr(vault_fill.entries, "get", lambda name: Entry("acme-deploy", "Acme", "", ""))
    ok, text = await fill(world)
    assert ok is False and "no https site" in text and world.said == []


@pytest.mark.asyncio
async def test_the_daemon_runs_it_on_a_named_tab_and_never_for_a_remote_browser(world, tmp_path):
    server = BrowserDaemon(str(tmp_path / "b.sock"), headless=True)

    async def send(line, tab="billing"):
        return await server.dispatch_async(json.dumps(
            {"v": 1, "caller": "billing-agent", "account": "", "tab": tab, "line": line}))

    await send("tab open billing --who billing-agent --for invoices", tab=None)
    seen = {}

    async def run(browser, args, meta):
        seen.update(args=args, who=meta["who"], purpose=meta["purpose"])
        return True, "submitted"

    original, vault_fill.run = vault_fill.run, run
    try:
        assert await send("vault-fill acme-mira 'get the invoice'") == (True, "submitted")
        assert seen == {"args": ["acme-mira", "get the invoice"], "who": "billing-agent", "purpose": "invoices"}
        seen.clear()
        assert (await send("vault-fill acme-mira x", tab=None))[0] == 2
        server._remote_egress, server._gateway = True, SimpleNamespace(is_running=True)
        ok, text = await send("vault-fill acme-mira x")
        assert ok is False and text == vault_fill.OWN_BROWSER_ONLY and not seen
    finally:
        vault_fill.run = original


def test_someone_else_s_remote_browser_command_is_refused_before_the_daemon():
    assert client.VAULT_VERB == vault_fill.VERB
    code, text = client.request_as("vault-fill acme-mira x", caller="0xabc", account="0xabc", tab="t")
    assert code == 7 and "owner's own agents" in text


class Request:
    method, resource_type, failure = "POST", "xhr", "aborted"
    headers = {"referer": f"https://app.acme.example/login?p={SECRET}"}

    def __init__(self, began):
        self.url = f"https://app.acme.example/session?p={SECRET}"
        self.post_data = f"password={SECRET}"
        self.timing = {"startTime": began * 1000} if began else {}

    async def response(self):
        async def all_headers():
            return {"location": f"/invoices?p={SECRET}"}
        return SimpleNamespace(status=303, status_text="", ok=False, all_headers=all_headers)


@pytest.mark.asyncio
async def test_the_network_log_leaves_out_what_a_sign_in_sent():
    import time
    log = NetworkLog()
    with log.leaving_out_bodies("billing"):
        during = time.time()
    with log.leaving_out_bodies("billing"):  # a second one doesn't forget the first
        pass
    for request in (Request(during), Request(None)):
        await log._on_failed(request, "billing")
        await log._on_finished(request, "billing")
    assert SECRET not in repr(log._by_tab)
    assert log._by_tab["billing"][0]["req_body"] == LEFT_OUT
    await log._on_failed(Request(during - 100), "billing")
    await log._on_failed(Request(during), "another tab")
    assert log._by_tab["billing"][-1]["req_body"] == f"password={SECRET}"
    assert log._by_tab["another tab"][0]["req_body"] == f"password={SECRET}"


@pytest.mark.asyncio
async def test_sign_in_survives_clock_skew_and_late_redirects():
    import time
    from urllib.parse import quote_plus

    log = NetworkLog()
    handlers = {}
    log.attach(SimpleNamespace(on=handlers.__setitem__), "billing")
    log.har_start("billing", "all")
    post = Request(time.time() + 120)
    post.post_data = "pw=" + quote_plus(SECRET)
    post.redirected_from = None
    with log.leaving_out_bodies("billing"):
        handlers["request"](post)
    redirect = Request(time.time() - 120)
    redirect.redirected_from = post
    redirect.url = redirect.failure = "https://example.org/" + quote_plus(SECRET)
    handlers["request"](redirect)
    await log._on_finished(post, "billing")
    await log._on_failed(redirect, "billing")
    assert len(log._by_tab["billing"]) == 2
    assert len(log._har["billing"]["entries"]) == 2
    for record in log._by_tab["billing"]:
        assert record["req_body"] == record["url"] == LEFT_OUT
    for value in (SECRET, quote_plus(SECRET)):
        assert value not in repr((log._by_tab, log._har))
