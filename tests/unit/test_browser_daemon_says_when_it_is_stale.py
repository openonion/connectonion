"""A daemon older than the installed co says so (#3366, #3674).

A running daemon keeps the modules it imported at start. After an upgrade
rebuilt the environment under it, commands failed with "No module named
...private_browser_runtime" and "No package metadata was found for
patchright", and fixes that were installed were not the ones running. Nothing
said the daemon was older than the installed co.
"""

import asyncio

import pytest

from connectonion.cli.browser_agent import daemon as daemon_module
from connectonion.cli.browser_agent.daemon import BrowserDaemon


class BrokenBrowser:
    browser = None
    playwright = None

    def _launch_failed(self):
        return False

    async def go_to(self, url: str):
        raise ModuleNotFoundError("No module named 'connectonion.network.host.private_browser_runtime'")


def test_the_same_version_on_disk_is_not_stale(monkeypatch):
    monkeypatch.setattr(daemon_module, "_installed_co_version", lambda: daemon_module.DAEMON_CO_VERSION)
    assert daemon_module._stale_daemon_note() is None


def test_the_version_is_read_from_disk_not_from_memory():
    assert daemon_module._installed_co_version() == daemon_module.DAEMON_CO_VERSION


@pytest.mark.parametrize("installed, says", [("99.0.0", "co 99.0.0 is installed now"),
                                             (None, "no longer installed where it was")])
def test_a_newer_or_missing_install_is_named_with_the_fix(monkeypatch, installed, says):
    monkeypatch.setattr(daemon_module, "_installed_co_version", lambda: installed)

    note = daemon_module._stale_daemon_note()

    assert f"still runs co {daemon_module.DAEMON_CO_VERSION}" in note and says in note
    assert "co browser close" in note


@pytest.mark.asyncio
async def test_an_import_failure_in_a_stale_daemon_names_the_upgrade(monkeypatch):
    monkeypatch.setattr(daemon_module, "_installed_co_version", lambda: "99.0.0")
    server = BrowserDaemon("/tmp/unused.sock", headless=True)
    server.browser = BrokenBrowser()

    ok, payload = await server._call_verb_async("go_to", ["https://example.com"])

    assert ok is False
    assert payload.startswith("ModuleNotFoundError: ")
    assert "co 99.0.0 is installed now" in payload and "co browser close" in payload


@pytest.mark.asyncio
async def test_status_names_the_daemon_version_and_survives_missing_driver_metadata(monkeypatch):
    monkeypatch.setattr(daemon_module, "_installed_co_version", lambda: "99.0.0")

    def no_metadata():
        import importlib.metadata
        raise importlib.metadata.PackageNotFoundError("No package metadata was found for patchright")

    monkeypatch.setattr(daemon_module, "driver_stealth_status", no_metadata)
    server = BrowserDaemon("/tmp/unused.sock", headless=True)

    ok, payload = await asyncio.wait_for(server._status_async(), 30)

    assert ok is True
    assert "Daemon: pid " in payload and f"co {daemon_module.DAEMON_CO_VERSION}" in payload
    assert "co 99.0.0 is installed now" in payload
    assert "Stealth driver:" in payload and "could not be read" in payload
