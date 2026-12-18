"""A Keychain dialog on macOS is named when a command times out, not "retry" (#1749).

With the browser stuck behind a "... Safe Storage" Keychain approval, every
verb answered "go_to timed out ... Next: retry", and unattended callers retried
something that could not succeed until a person clicked the dialog. `status`
already knew: the liveness round trip did not answer. The verbs now ask the
same question when they time out.
"""

import asyncio

import pytest

from connectonion.cli.browser_agent import daemon as daemon_module
from connectonion.cli.browser_agent.daemon import BrowserDaemon


class TimeoutError(Exception):  # the name patchright's timeout carries
    pass


class StuckBrowser:
    """An open browser whose liveness round trip never answers."""

    def __init__(self):
        self.browser = object()
        self.playwright = object()

    def _launch_failed(self):
        return False

    async def is_alive(self):
        await asyncio.Event().wait()

    async def go_to(self, url: str):
        raise TimeoutError("Page.goto: Timeout 30000ms exceeded.")


class AnsweringBrowser(StuckBrowser):
    async def is_alive(self):
        return True


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(daemon_module, "LIVENESS_TIMEOUT", 0.05)


def _server(browser):
    server = BrowserDaemon("/tmp/unused.sock", headless=True)
    server.browser = browser
    return server


@pytest.mark.asyncio
async def test_on_macos_an_unanswering_browser_names_the_keychain(quick, monkeypatch):
    monkeypatch.setattr(daemon_module.platform, "system", lambda: "Darwin")

    ok, payload = await _server(StuckBrowser())._call_verb_async("go_to", ["https://example.com"])

    assert ok is False
    assert payload.startswith("go_to timed out: ")  # the health check still reads it as a timeout
    assert "Keychain" in payload and "co browser close" in payload
    assert "Next: retry" not in payload


@pytest.mark.asyncio
async def test_a_browser_that_answers_keeps_the_retry_advice(quick, monkeypatch):
    monkeypatch.setattr(daemon_module.platform, "system", lambda: "Darwin")

    ok, payload = await _server(AnsweringBrowser())._call_verb_async("go_to", ["https://example.com"])

    assert ok is False and "Next: retry" in payload and "Keychain" not in payload


@pytest.mark.asyncio
async def test_other_platforms_are_not_told_about_a_keychain(quick, monkeypatch):
    monkeypatch.setattr(daemon_module.platform, "system", lambda: "Linux")

    ok, payload = await _server(StuckBrowser())._call_verb_async("go_to", ["https://example.com"])

    assert ok is False and "Keychain" not in payload
