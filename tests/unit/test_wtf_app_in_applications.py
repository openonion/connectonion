"""The driver owns installation. Both SDK launch paths use its verified bundle."""
import plistlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from connectonion.useful_tools.browser_tools import engine

NEW, OLD = "160.0.8195.45", "154.0.8037.100"
OURS = "ai.openonion.browser"


def bundle(parent: Path, revision: str, channel: str = "production", bundle_id: str = OURS) -> Path:
    """A fake WTF Browser.app: the two files that identify it and a dummy executable."""
    app = parent / "WTF Browser.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": bundle_id,
        "CFBundleShortVersionString": revision,
    }))
    (app / "Contents" / "Resources" / "openonion-release-channel").write_text(channel + "\n")
    executable = app / "Contents" / "MacOS" / "WTF Browser"
    executable.write_text(f"#!/bin/sh\n# {bundle_id} {revision} {channel}\n")
    executable.chmod(0o755)
    return app


@pytest.fixture
def mac(monkeypatch, tmp_path):
    applications = tmp_path / "Applications"
    applications.mkdir()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(engine, "APPLICATIONS", applications)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    app = bundle(Path.home() / "Applications", NEW)
    return SimpleNamespace(applications=applications, app=app,
                           executable=str(app / "Contents/MacOS/WTF Browser"))


def ready_resolution(executable: str):
    prepared = SimpleNamespace(
        ready=True,
        executable=executable,
        capability=SimpleNamespace(
            reason="ready",
            next_action="start",
            artifact=SimpleNamespace(artifact_id="chrome/160.0.8195.45/darwin-arm64.tar.zst"),
        ),
    )
    client = SimpleNamespace(client_version=engine.MIN_ONIONWRIGHT_VERSION, latest_revision=lambda: NEW, prepare=lambda revision: prepared)
    return engine.resolve(engine.ONION, token_loader=lambda: "token", client_factory=lambda token, home: client)


def test_launch_uses_prepared_app_without_copy(mac, monkeypatch):
    resolution = ready_resolution(mac.executable)
    driver = SimpleNamespace(launch_paid=lambda *args, **kwargs: kwargs["prepared"])
    monkeypatch.setitem(sys.modules, "onionwright", driver)
    assert engine.launch(resolution, "playwright", "key") is resolution.prepared
    assert not list(mac.applications.iterdir())


@pytest.mark.asyncio
async def test_async_launch_never_copies_even_from_legacy_cache(mac, monkeypatch, tmp_path):
    async def launch(*args, **kwargs):
        return kwargs["prepared"]
    app = bundle(tmp_path / "runtimes" / "old", NEW)
    resolution = ready_resolution(str(app / "Contents/MacOS/WTF Browser"))
    monkeypatch.setitem(sys.modules, "onionwright", SimpleNamespace(launch_paid_async=launch))
    assert await engine.launch_async(resolution, "playwright", "key") is resolution.prepared
    assert not list(mac.applications.iterdir())


def status_line(mac, executable=None):
    return engine.applications_app_line(executable, mac.applications, running=True)


def test_status_uses_the_launched_app_not_a_second_copy(mac):
    bundle(mac.applications, OLD)
    line = status_line(mac, mac.executable)
    assert str(mac.app) in line and NEW in line and "running" in line and OLD not in line


def test_status_before_launch_finds_user_install(mac):
    assert str(mac.app) in status_line(mac) and "installed" in status_line(mac)
    system = bundle(mac.applications, NEW)
    assert str(system) in status_line(mac)


def test_status_ignores_foreign_broken_and_unrelated_apps(mac):
    bundle(mac.applications, OLD, bundle_id="other.app")
    (mac.app / "Contents/Info.plist").write_bytes(b"bad plist")
    assert status_line(mac) is None
    assert status_line(mac, "/usr/bin/chrome") is None


def test_no_status_line_on_other_platforms(mac, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert status_line(mac, mac.executable) is None


class _PaidBrowser:
    _headless = False
    _tab_meta = {}

    def __init__(self, executable):
        self._executable = executable

    def _context_is_alive(self):
        return True

    def tab_status(self):
        return "Tabs (1):\n  *[main]"

    def engine_status(self):
        return {
            "requested_engine": "onion",
            "resolved_engine": "onion",
            "reason": "onion_ready",
            "artifact_id": "chrome/160.0.8195.45/darwin-arm64.tar.zst",
            "executable": self._executable,
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("alive, preparing, state", [
    (True, False, "running"), (False, False, "installed"), (True, True, "installed"),
])
async def test_co_browser_status_carries_the_line(mac, monkeypatch, alive, preparing, state):
    from connectonion.cli.browser_agent import daemon as mod

    bundle(mac.applications, OLD, "preview")
    monkeypatch.setattr(engine, "APPLICATIONS", mac.applications)
    monkeypatch.setattr(mod, "driver_stealth_status", lambda: ("ok", "1.61.2", "stealth patches present"))
    instance = mod.BrowserDaemon.__new__(mod.BrowserDaemon)
    instance.browser = _PaidBrowser(mac.executable)
    instance.browser._context_is_alive = lambda: alive
    instance.browser._preparing_engine = preparing
    instance.last_command = None

    ok, text = await instance._status_async()

    assert ok is True
    [line] = [line for line in text.splitlines() if line.startswith("WTF Browser app:")]
    assert str(mac.app) in line and NEW in line and OLD not in line
    assert state in line
    if not preparing:
        assert mac.executable in text


def test_the_suite_never_points_at_the_real_applications():
    assert engine.APPLICATIONS != Path("/Applications")
    assert not engine.APPLICATIONS.exists()
