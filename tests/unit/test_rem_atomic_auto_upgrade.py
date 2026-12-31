"""Regression tests for #3363 & #3474: atomic daily auto-upgrade, resilient wrapper, and morning reader scheduler."""

import json
import plistlib
import subprocess
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

from connectonion.rem import auto_upgrade


def test_detect_install_method_classifies_uv_tool_editable_venv_and_system(tmp_path):
    # Editable checkout (not in site-packages).
    checkout = tmp_path / "projects" / "connectonion" / "connectonion" / "__init__.py"
    checkout.parent.mkdir(parents=True)
    checkout.write_text("")
    info = auto_upgrade.detect_install_method(
        executable=str(tmp_path / "projects" / "connectonion" / ".venv" / "bin" / "python"),
        package_file=str(checkout),
    )
    assert info["method"] == "editable" and info["supported"] is False

    # uv tool installation (supported).
    uv_root = tmp_path / "uv" / "tools"
    uv_pkg = uv_root / "connectonion" / "lib" / "python3.12" / "site-packages" / "connectonion" / "__init__.py"
    uv_pkg.parent.mkdir(parents=True)
    uv_pkg.write_text("")
    uv_py = uv_root / "connectonion" / "bin" / "python"
    uv_py.parent.mkdir(parents=True)
    uv_py.write_text("")
    info_uv = auto_upgrade.detect_install_method(
        executable=str(uv_py),
        package_file=str(uv_pkg),
        uv_tool_dir=uv_root,
    )
    assert info_uv["method"] == "uv_tool" and info_uv["supported"] is True

    # Project venv (unsupported — never silently modify a project env).
    venv_pkg = tmp_path / "app" / ".venv" / "lib" / "python3.12" / "site-packages" / "connectonion" / "__init__.py"
    venv_pkg.parent.mkdir(parents=True)
    venv_pkg.write_text("")
    info_venv = auto_upgrade.detect_install_method(
        executable=str(tmp_path / "app" / ".venv" / "bin" / "python"),
        package_file=str(venv_pkg),
        uv_tool_dir=uv_root,
    )
    assert info_venv["method"] == "project_venv" and info_venv["supported"] is False


def test_latest_pypi_version_respects_stable_and_preview_channels():
    fake_pypi = {
        "releases": {
            "1.9.6": [{"yanked": False}],
            "1.9.7rc31": [{"yanked": False}],
            "1.9.7rc32": [{"yanked": False}],
            "1.9.7rc99": [{"yanked": True}],
            "1.9.8": [],  # empty release has no artifacts
        }
    }
    assert auto_upgrade.latest_pypi_version("stable", fetch=lambda url: fake_pypi) == "1.9.6"
    assert auto_upgrade.latest_pypi_version("preview", fetch=lambda url: fake_pypi) == "1.9.7rc32"


def test_failed_staged_upgrade_keeps_live_install_untouched_and_records_failure(tmp_path, monkeypatch):
    home = tmp_path / "home"
    co_dir = home / ".co"
    co_dir.mkdir(parents=True)
    uv_tools = tmp_path / "uv_tools"
    uv_bin = tmp_path / "uv_bin"
    live_tool = uv_tools / "connectonion"
    (live_tool / "bin").mkdir(parents=True)
    live_co = uv_bin / "co"
    uv_bin.mkdir(parents=True)
    live_co.write_text("#!/bin/sh\necho 1.9.7rc31\n")
    live_co.chmod(0o700)

    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda **kw: {
        "method": "uv_tool", "supported": True, "uv_tool_dir": str(uv_tools), "uv_bin_dir": str(uv_bin),
    })
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.7rc31")
    monkeypatch.setattr(auto_upgrade, "find_uv", lambda: "/usr/bin/uv")

    def failing_run(cmd, **kwargs):
        return CompletedProcess(cmd, 1, "", "network timeout downloading wheel")

    result = auto_upgrade.run_atomic_upgrade(
        home=home,
        root=co_dir / "rem",
        run=failing_run,
        fetch=lambda url: {"releases": {"1.9.7rc32": [{"yanked": False}]}},
    )
    assert result["outcome"] == "failed"
    assert "network timeout" in result["error"]
    # Live installation is completely untouched.
    assert live_co.is_file()
    assert live_tool.is_dir()
    state = auto_upgrade.read_upgrade_state(home)
    assert state["outcome"] == "failed"
    assert state["target"] == "1.9.7rc32"


def test_successful_atomic_upgrade_stages_verifies_swaps_and_prewarms_html(tmp_path, monkeypatch):
    home = tmp_path / "home"
    co_dir = home / ".co"
    rem_root = co_dir / "rem"
    rem_root.mkdir(parents=True)
    (rem_root / "config.yaml").write_text("version: 1\n")
    uv_tools = tmp_path / "uv_tools"
    uv_bin = tmp_path / "uv_bin"
    (uv_tools / "connectonion" / "bin").mkdir(parents=True)
    uv_bin.mkdir(parents=True)
    (uv_bin / "co").write_text("#!/bin/sh\necho old\n")

    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda **kw: {
        "method": "uv_tool", "supported": True, "uv_tool_dir": str(uv_tools), "uv_bin_dir": str(uv_bin),
    })
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.7rc31")
    monkeypatch.setattr(auto_upgrade, "find_uv", lambda: "/usr/bin/uv")

    monkeypatch.setenv("UV_INDEX", "https://alternate.invalid/simple")
    monkeypatch.setenv("UV_FIND_LINKS", "/alternate/wheels")
    prewarmed = []
    monkeypatch.setattr(auto_upgrade, "prewarm_reader", lambda root, python_bin, **kw: prewarmed.append((root, python_bin)) or "ready")

    commands = []

    def fake_run(cmd, **kwargs):
        commands.append((list(cmd), dict(kwargs.get("env") or {})))
        env = kwargs.get("env") or {}
        if cmd[:3] == ["/usr/bin/uv", "tool", "install"]:
            tdir = Path(env["UV_TOOL_DIR"]) / "connectonion" / "bin"
            bdir = Path(env["UV_TOOL_BIN_DIR"])
            tdir.mkdir(parents=True, exist_ok=True)
            bdir.mkdir(parents=True, exist_ok=True)
            (tdir / "python").write_text("#!/bin/sh\nexit 0\n")
            (bdir / "co").write_text("#!/bin/sh\necho 1.9.7rc32\n")
            return CompletedProcess(cmd, 0, "Installed connectonion==1.9.7rc32", "")
        return CompletedProcess(cmd, 0, "1.9.7rc32\n", "")

    result = auto_upgrade.run_atomic_upgrade(
        home=home,
        root=rem_root,
        run=fake_run,
        fetch=lambda url: {"releases": {"1.9.7rc32": [{"yanked": False}]}},
    )
    assert result["outcome"] == "upgraded"
    assert result["from"] == "1.9.7rc31"
    assert result["to"] == "1.9.7rc32"
    assert result["prewarmed"] is True
    assert len(prewarmed) == 1
    # First uv tool install targeted a staging dir, NOT the live uv_tools dir.
    first_uv_env = next(env for cmd, env in commands if cmd[:3] == ["/usr/bin/uv", "tool", "install"])
    assert Path(first_uv_env["UV_TOOL_DIR"]) != uv_tools
    for cmd, env in commands:
        if cmd[:3] == ["/usr/bin/uv", "tool", "install"]:
            assert "--no-config" in cmd
            assert cmd[cmd.index("--default-index") + 1] == "https://pypi.org/simple"
            assert cmd[-1] == "connectonion==1.9.7rc32"
            assert "UV_INDEX" not in env and "UV_FIND_LINKS" not in env



def test_atomic_upgrade_respects_pin_and_active_rem_lock(tmp_path, monkeypatch):
    home = tmp_path / "home"
    co_dir = home / ".co"
    co_dir.mkdir(parents=True)
    auto_upgrade.write_upgrade_config(
        {**auto_upgrade.default_upgrade_config(), "channel": "pinned", "pinned_version": "1.9.7rc31"},
        home=home,
    )
    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda **kw: {"method": "uv_tool", "supported": True})
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.7rc31")
    res_pin = auto_upgrade.run_atomic_upgrade(home=home, root=co_dir / "rem")
    assert res_pin["outcome"] == "pinned"

    # Unpin and simulate active REM exec-turn.lock -> deferred cleanly.
    auto_upgrade.write_upgrade_config(
        {**auto_upgrade.default_upgrade_config(), "channel": "preview", "pinned_version": None},
        home=home,
    )
    monkeypatch.setattr(auto_upgrade, "rem_turn_active", lambda root: True)
    res_busy = auto_upgrade.run_atomic_upgrade(
        home=home,
        root=co_dir / "rem",
        fetch=lambda url: {"releases": {"1.9.7rc32": [{"yanked": False}]}},
    )
    assert res_busy["outcome"] == "deferred_busy"


def test_resilient_wrapper_skips_cleanly_without_traceback_when_connectonion_missing(tmp_path):
    log = tmp_path / "launchd.log"
    cmd = auto_upgrade.resilient_shell_command(
        ["/nonexistent/bin/co", "rem", "sync", "--scheduled"],
        log_path=log,
    )
    done = subprocess.run(cmd, capture_output=True, text=True)
    assert done.returncode == 0
    assert "Traceback" not in done.stderr and "Traceback" not in done.stdout
    assert "skipping" in log.read_text(encoding="utf-8").lower()


def test_daily_upgrade_and_morning_schedulers_are_independent_idempotent_and_respect_no_fake_habit(tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        return CompletedProcess(cmd, 0, "", "")

    up = auto_upgrade.DailyUpgradeScheduler(agents_dir=tmp_path / "agents", uid=501, run=fake_run,
                                            command=["/bin/co"], platform="darwin")
    info = up.install(hour=1, minute=0)
    assert info["installed"] is True
    assert info["time"] == "01:00"
    plist = plistlib.loads(Path(info["plist"]).read_bytes())
    assert plist["StartCalendarInterval"] == {"Hour": 1, "Minute": 0}
    # Idempotent re-install produces zero duplicates.
    up.install(hour=1, minute=0)
    assert len(list((tmp_path / "agents").glob(f"{auto_upgrade.UPGRADE_LABEL}*.plist"))) == 1
    assert up.uninstall() is True
    assert not Path(info["plist"]).exists()

    # Morning scheduler refuses to pretend a default time is a learned habit.
    cfg = auto_upgrade.default_upgrade_config()
    assert cfg["morning_open"]["time"] is None
    assert cfg["morning_open"]["source"] == "none"

    morning = auto_upgrade.MorningReaderScheduler(agents_dir=tmp_path / "agents", uid=501, run=fake_run,
                                                  command=["/bin/co"], platform="darwin")
    minfo = morning.install(hour=8, minute=45)
    assert minfo["installed"] is True
    assert minfo["time"] == "08:45"
    assert morning.uninstall() is True


def test_installed_reader_failure_is_reported_and_retried_without_reinstall(tmp_path, monkeypatch):
    root = tmp_path / ".co" / "rem"
    root.mkdir(parents=True)
    (root / "config.yaml").touch()
    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda: {
        "supported": True, "uv_tool_dir": str(tmp_path / "tools"),
    })
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.7rc33")
    previous = auto_upgrade._upgrade_result("1.9.7rc32", "1.9.7rc33", "preview", root)
    auto_upgrade.write_upgrade_state({**previous, "phase": "reader"}, tmp_path)
    fetch = lambda url: {"releases": {"1.9.7rc33": [{"yanked": False}]}}

    def worker(cmd, **kwargs):
        assert cmd[1:3] == ["-I", "-c"]
        assert cmd[-2:] == [str(root), str(root.parent)]
        return CompletedProcess(cmd, 1, "", "sqlite error: cannot rebuild index")

    failed = auto_upgrade.run_atomic_upgrade(home=tmp_path, run=worker, fetch=fetch)
    assert failed["outcome"] == "failed" and failed["phase"] == "reader"
    assert "cannot rebuild index" in failed["error"]
    assert auto_upgrade.read_upgrade_state(tmp_path) == failed

    ready = auto_upgrade.run_atomic_upgrade(home=tmp_path, fetch=fetch,
        run=lambda cmd, **kw: CompletedProcess(cmd, 0, "restarted\n", ""))
    assert ready["outcome"] == "upgraded" and ready["reader"] == "restarted"


def test_scheduled_upgrade_obeys_opt_out_before_network_or_install(tmp_path, monkeypatch):
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.7rc33")
    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda: pytest.fail("probed installation"))
    auto_upgrade.write_upgrade_config({**auto_upgrade.default_upgrade_config(), "enabled": False}, tmp_path)
    assert auto_upgrade.run_atomic_upgrade(home=tmp_path, scheduled=True)["outcome"] == "disabled"


def test_prewarm_considers_host_only_after_successful_reader_preparation(tmp_path, monkeypatch):
    from connectonion.rem import live_host, reader

    monkeypatch.setattr(live_host, "renew_idle", lambda **kw: pytest.fail("restarted during reader preparation"))
    monkeypatch.setattr(reader, "refresh", lambda root: False)
    assert auto_upgrade._prewarm_installed_reader(tmp_path, tmp_path) == "build_busy"

    def fail_refresh(root):
        raise auto_upgrade.RemError("index migration failed")

    monkeypatch.setattr(reader, "refresh", fail_refresh)
    with pytest.raises(auto_upgrade.RemError, match="index migration failed"):
        auto_upgrade._prewarm_installed_reader(tmp_path, tmp_path)


def test_nightly_waits_for_the_active_notebook_turn(tmp_path, monkeypatch):
    active = iter((True, True, False))
    sleeps = []
    monkeypatch.setattr(auto_upgrade, "rem_turn_active", lambda root: next(active))
    monkeypatch.setattr(auto_upgrade.time, "sleep", sleeps.append)
    assert auto_upgrade._wait_for_idle_notebook(tmp_path)
    assert sleeps == [5, 5]


@pytest.fixture
def busy_night(tmp_path, monkeypatch):
    """A scheduled 01:00 upgrade while REM turns hold the notebook for `minutes`, on a clock the test moves (#4789)."""
    home = tmp_path / "home"
    (home / ".co").mkdir(parents=True)
    night = SimpleNamespace(home=home, clock=0.0, minutes=0, version="1.9.9a8", installs=[], waiting=None)
    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda **kw: {
        "method": "uv_tool", "supported": True, "uv_tool_dir": str(tmp_path / "tools"), "uv_bin_dir": str(tmp_path / "bin")})
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: night.version)
    monkeypatch.setattr(auto_upgrade, "find_uv", lambda: "/bin/uv")
    monkeypatch.setattr(auto_upgrade, "rem_turn_active", lambda root: night.clock < night.minutes * 60)
    monkeypatch.setattr(auto_upgrade, "_install_upgrade", lambda uv, target, *rest: night.installs.append(target))

    def sleep(seconds):
        night.waiting = auto_upgrade.read_upgrade_state(home)
        night.clock += seconds
        if night.on_sleep:
            night.on_sleep()
    night.on_sleep = None
    monkeypatch.setattr(auto_upgrade, "time", SimpleNamespace(monotonic=lambda: night.clock, time=lambda: night.clock, sleep=sleep))
    auto_upgrade.write_upgrade_config({**auto_upgrade.default_upgrade_config(), "channel": "preview"}, home=home)
    night.run = lambda **kw: auto_upgrade.run_atomic_upgrade(
        home=home, prewarm=False, fetch=lambda url: {"releases": {"1.9.9a12": [{"yanked": False}]}}, **kw)
    return night


def test_a_scheduled_upgrade_installs_when_the_night_of_rem_turns_ends(busy_night):
    busy_night.minutes = 8 * 60 + 15
    assert busy_night.run(scheduled=True)["outcome"] == "upgraded"
    assert busy_night.installs == ["1.9.9a12"]
    assert busy_night.waiting["outcome"] == "waiting_for_rem" and "installs when it ends" in busy_night.waiting["reason"]


def test_an_upgrade_made_by_hand_during_the_wait_is_not_replaced(busy_night):
    busy_night.minutes = 60
    busy_night.on_sleep = lambda: setattr(busy_night, "version", "1.9.9a13")
    assert busy_night.run(scheduled=True)["outcome"] == "up_to_date"
    assert busy_night.installs == []


def test_a_release_pinned_during_the_wait_stays(busy_night):
    busy_night.minutes = 60
    busy_night.on_sleep = lambda: auto_upgrade.write_upgrade_config(
        {**auto_upgrade.default_upgrade_config(), "channel": "pinned", "pinned_version": "1.9.9a8"}, home=busy_night.home)
    assert busy_night.run(scheduled=True)["outcome"] == "pinned"
    assert busy_night.installs == []


def test_a_notebook_busy_past_the_wait_is_left_for_the_next_daily_check(busy_night):
    busy_night.minutes = 13 * 60
    assert busy_night.run(scheduled=True)["outcome"] == "deferred_busy"
    assert busy_night.installs == []


def test_an_upgrade_run_by_hand_does_not_wait_for_rem(busy_night):
    busy_night.minutes = 60
    assert busy_night.run()["outcome"] == "deferred_busy"
    assert busy_night.clock == 0 and busy_night.installs == []


def test_an_upgrade_keeps_the_onionwright_the_previous_environment_had(tmp_path, monkeypatch):
    """#3654: the new uv tool environment is built fresh, so the browser driver installed into the old one
    was gone after every upgrade, and the first `co browser` after it failed."""
    home = tmp_path / "home"
    rem_root = home / ".co" / "rem"
    rem_root.mkdir(parents=True)
    (rem_root / "config.yaml").write_text("version: 1\n")
    uv_tools, uv_bin = tmp_path / "uv_tools", tmp_path / "uv_bin"
    site = uv_tools / "connectonion" / "lib" / "python3.12" / "site-packages"
    (site / "onionwright-0.0.17.dist-info").mkdir(parents=True)
    uv_bin.mkdir()
    monkeypatch.setattr(auto_upgrade, "detect_install_method", lambda **kw: {
        "method": "uv_tool", "supported": True, "uv_tool_dir": str(uv_tools), "uv_bin_dir": str(uv_bin)})
    monkeypatch.setattr(auto_upgrade, "current_version", lambda: "1.9.8a1")
    monkeypatch.setattr(auto_upgrade, "find_uv", lambda: "/usr/bin/uv")
    monkeypatch.setattr(auto_upgrade, "prewarm_reader", lambda root, python_bin, **kw: "ready")
    installs = []

    def fake_run(cmd, **kwargs):
        env = kwargs.get("env") or {}
        if cmd[:3] == ["/usr/bin/uv", "tool", "install"]:
            installs.append(list(cmd))
            (Path(env["UV_TOOL_DIR"]) / "connectonion" / "bin").mkdir(parents=True, exist_ok=True)
            Path(env["UV_TOOL_BIN_DIR"]).mkdir(parents=True, exist_ok=True)
            (Path(env["UV_TOOL_BIN_DIR"]) / "co").write_text("")
        return CompletedProcess(cmd, 0, "1.9.8a2\n", "")

    result = auto_upgrade.run_atomic_upgrade(home=home, root=rem_root, run=fake_run,
                                             fetch=lambda url: {"releases": {"1.9.8a2": [{"yanked": False}]}})

    assert result["outcome"] == "upgraded"
    assert installs and all(cmd[cmd.index("--with") + 1].startswith("onionwright>=") for cmd in installs)
    assert all(cmd[-1] == "connectonion==1.9.8a2" for cmd in installs)


def test_an_upgrade_adds_no_onionwright_nobody_installed(tmp_path):
    assert "--with" not in auto_upgrade._uv_install_args("/usr/bin/uv", "1.9.8a2", carry=auto_upgrade._carried(tmp_path))


def test_an_upgrade_names_again_the_extras_the_previous_environment_had(tmp_path):
    """#3576: `uv tool install --force` rebuilds from the spec alone, so keyring (the `synology` extra) was
    gone after a scheduled upgrade and every saved NAS profile stopped working."""
    site = tmp_path / "connectonion" / "lib" / "python3.12" / "site-packages"
    (site / "keyring-25.6.0.dist-info").mkdir(parents=True)
    (site / "neonize-0.10.0.dist-info").mkdir()
    extras = auto_upgrade._carried_extras(tmp_path)
    assert extras == ["synology", "whatsapp"]
    args = auto_upgrade._uv_install_args("/usr/bin/uv", "1.9.8", carry=[], extras=extras)
    assert args[-1] == "connectonion[synology,whatsapp]==1.9.8"


def test_an_upgrade_finds_extras_in_a_windows_environment(tmp_path):
    site = tmp_path / "connectonion" / "Lib" / "site-packages"
    (site / "openpyxl-3.1.5.dist-info").mkdir(parents=True)
    assert auto_upgrade._carried_extras(tmp_path) == ["rem"]


def test_an_upgrade_adds_no_extra_nobody_installed(tmp_path):
    assert auto_upgrade._carried_extras(tmp_path) == []
    assert auto_upgrade._uv_install_args("/usr/bin/uv", "1.9.8", extras=[])[-1] == "connectonion==1.9.8"


def test_sleeping_through_the_deadline_does_not_install_on_wake(busy_night, monkeypatch):
    night = busy_night
    wall = [1700000000.]
    monkeypatch.setattr(auto_upgrade.time, "time", lambda: wall[0], raising=False)
    night.minutes = 1

    def suspend():
        wall[0] += 86400
        night.minutes = 0

    night.on_sleep = suspend
    assert night.run(scheduled=True)["outcome"] == "deferred_busy"
    assert night.installs == []


def test_restarted_wait_has_only_the_remainder_of_the_original_window(busy_night, monkeypatch):
    night = busy_night
    wall = [1700000000.]
    monkeypatch.setattr(auto_upgrade.time, "time", lambda: wall[0] + night.clock, raising=False)
    night.minutes = 120

    def stop():
        raise InterruptedError

    night.on_sleep = stop
    with pytest.raises(InterruptedError):
        night.run(scheduled=True)
    assert auto_upgrade.read_upgrade_state(night.home)["outcome"] == "waiting_for_rem"
    wall[0] += 11 * 3600
    night.clock = 0
    night.on_sleep = None
    assert night.run(scheduled=True)["outcome"] == "deferred_busy"
    assert night.clock <= 3600
    assert night.installs == []


def test_a_new_turn_during_recheck_does_not_start_another_wait(busy_night, monkeypatch):
    activity = iter([True, False, True, False, False])
    monkeypatch.setattr(auto_upgrade, "rem_turn_active", lambda root: next(activity))
    assert busy_night.run(scheduled=True)["outcome"] == "deferred_busy"
    assert busy_night.installs == []


@pytest.mark.parametrize("change", ["pin", "disable", "channel", "newer"])
def test_scheduled_install_rechecks_permission_after_lookup(busy_night, monkeypatch, change):
    night = busy_night

    def lookup(channel, *, fetch):
        if change == "newer":
            night.version = "1.9.9a14"
        else:
            settings = auto_upgrade.read_upgrade_config(night.home)
            settings.update({
                "pin": {"channel": "pinned", "pinned_version": night.version},
                "disable": {"enabled": False},
                "channel": {"channel": "stable"},
            }[change])
            auto_upgrade.write_upgrade_config(settings, home=night.home)
        return "1.9.9a12"

    monkeypatch.setattr(auto_upgrade, "latest_pypi_version", lookup)
    result = night.run(scheduled=True)
    assert night.installs == []
    assert result["outcome"] in ("disabled", "pinned", "skipped")


def test_two_scheduled_starts_only_install_once(busy_night, monkeypatch):
    night = busy_night
    competing = []

    def install(uv, target, *args):
        night.installs.append(target)
        if len(night.installs) == 1:
            competing.append(night.run(scheduled=True))

    monkeypatch.setattr(auto_upgrade, "_install_upgrade", install)
    assert night.run(scheduled=True)["outcome"] == "upgraded"
    assert night.installs == ["1.9.9a12"]
    assert competing[0]["outcome"] == "skipped"
    assert auto_upgrade.read_upgrade_state(night.home)["outcome"] == "upgraded"


def test_restarted_idle_check_cannot_install_after_the_saved_deadline(busy_night, monkeypatch):
    night = busy_night
    night.minutes = 60

    def stop():
        raise InterruptedError

    night.on_sleep = stop
    with pytest.raises(InterruptedError):
        night.run(scheduled=True)
    until = auto_upgrade.read_upgrade_state(night.home)["wait_until"]
    night.clock = until - 1
    night.minutes = 0
    night.on_sleep = None

    def lookup(channel, *, fetch):
        night.clock += 2
        return "1.9.9a12"

    monkeypatch.setattr(auto_upgrade, "latest_pypi_version", lookup)
    assert night.run(scheduled=True)["outcome"] == "deferred_busy"
    assert night.installs == []


def _toggle_upgrades(home):
    settings = auto_upgrade.read_upgrade_config(home)
    auto_upgrade.write_upgrade_config({**settings, "enabled": False}, home)
    auto_upgrade.write_upgrade_config(settings, home)


def test_reenabling_during_wait_does_not_revive_the_check(busy_night):
    busy_night.minutes = 1
    busy_night.on_sleep = lambda: _toggle_upgrades(busy_night.home)
    busy_night.run(scheduled=True)
    assert busy_night.installs == []


def test_reenabling_during_lookup_does_not_authorize_install(busy_night, monkeypatch):
    def lookup(channel, *, fetch):
        _toggle_upgrades(busy_night.home)
        return "1.9.9a12"

    monkeypatch.setattr(auto_upgrade, "latest_pypi_version", lookup)
    busy_night.run(scheduled=True)
    assert busy_night.installs == []


def test_reenabling_cancels_interrupted_wait_but_allows_next_daily_check(busy_night):
    def stop():
        raise InterruptedError

    busy_night.minutes = 1
    busy_night.on_sleep = stop
    with pytest.raises(InterruptedError):
        busy_night.run(scheduled=True)
    _toggle_upgrades(busy_night.home)
    assert auto_upgrade.read_upgrade_state(busy_night.home)["outcome"] == "disabled"
    busy_night.minutes = 0
    busy_night.run(scheduled=True)
    assert busy_night.installs == ["1.9.9a12"]
