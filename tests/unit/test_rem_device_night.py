from pathlib import Path
import plistlib
from types import SimpleNamespace

import pytest

from connectonion.rem import device_night as night
from connectonion.rem.files import RemError

LOCAL = "0x" + "1" * 64
PEER = "0x" + "2" * 64
OTHER = "0x" + "3" * 64


def route(peer, ssh_only=True):
    return {"peer": peer, "ssh": "known-host", "remote_co": "co", "ssh_only": ssh_only}


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    scheduler = night.DeviceNight(agents_dir=tmp_path, platform="darwin",
                                 run=lambda *a, **kw: SimpleNamespace(returncode=0))
    monkeypatch.setattr(night, "DeviceNight", lambda: scheduler)
    monkeypatch.setattr(night, "read_upgrade_config", lambda: {"time": "01:00"})
    return scheduler


def test_daily_after_upgrade_and_wrap_at_midnight(job, monkeypatch):
    assert night.enable(LOCAL, route(PEER)) == "01:15"
    plist = plistlib.loads(job.plist_path().read_bytes())
    assert plist["StartCalendarInterval"] == {"Hour": 1, "Minute": 15}
    assert plist["ProgramArguments"][-4:] == ["devices", "nightly", "run", "--scheduled"]
    monkeypatch.setattr(night, "read_upgrade_config", lambda: {"time": "23:55"})
    assert night.enable(LOCAL) == "00:10"
    assert list(night.settings()["peers"]) == [PEER]
    night.disable()
    assert not job.plist_path().exists()
    assert not night.settings()["peers"]
    with pytest.raises(RemError, match="No nightly"):
        night.run(LOCAL, scheduled=True, check=lambda _: pytest.fail("disabled"))


def test_ssh_only_does_not_open_mail_or_claim_an_account(job):
    night.enable(LOCAL, route(PEER))
    def check(args):
        assert args == ["verify", PEER, "--ssh", "known-host", "--remote-co", "co", "--ssh-only"]
        return {"ok": True, "data": {"sealed_ping": True, "same_google_account": None}}

    result = night.run(LOCAL, check=check, scheduled=True)
    assert result["ok"] and result["gmail"] is None
    assert result["peers"][0]["same_google_account"] is None
    assert night.status()["last"] == result


def test_unapproved_draft_never_dials_and_failed_peer_does_not_stop_others(job):
    night.enable(LOCAL)
    night.enable(LOCAL, route(PEER))
    night.enable(LOCAL, route(OTHER, False))
    calls = []

    def check(args):
        calls.append(args)
        if args == ["scan"]:
            return {"ok": True, "data": {"published": "unchanged", "ignored": 0, "deferred": 0,
                    "devices": [{"question": "new device?", "name": "unknown-host"}]}}
        if args[1] == PEER:
            return {"ok": False, "reason": "check failed"}
        assert args[1] == OTHER and "--ssh-only" not in args
        return {"ok": True, "data": {"sealed_ping": True, "same_google_account": True}}

    result = night.run(LOCAL, check=check)
    assert not result["ok"] and result["peers"][1]["ok"]
    assert result["gmail"]["awaiting_approval"] == 1 and len(calls) == 3
    assert "unknown-host" not in str(night.status())
    assert not night.run(OTHER, check=lambda _: pytest.fail("changed identity"))["ok"]
    with pytest.raises(RemError, match="identity changed"):
        night.enable(OTHER)


def test_report_names_failures_and_does_not_infer_ownership(job):
    from connectonion.cli.commands.rem_devices import _night_report

    night.enable(LOCAL)
    night.enable(LOCAL, route(PEER))

    def check(args):
        if args == ["scan"]:
            return {"ok": False, "reason": "Gmail unavailable"}
        return {"ok": True, "data": {"sealed_ping": True, "same_google_account": None}}

    result = night.run(LOCAL, check=check)
    assert not result["ok"]
    report = _night_report(night.status())
    assert "Google unchecked" in report and "retry with co rem devices scan" in report
    assert "01:15" in report
