"""co doctor says when macOS keeps co off the local network, before a NAS command fails."""
import errno
import subprocess
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import doctor_commands
from connectonion.cli.main import app

WIFI = "   route to: default\n    gateway: 192.0.2.1\n  interface: en0\n"


@pytest.fixture
def mac(monkeypatch):
    """A Mac whose router answers a connection with the given errno."""
    def setup(answer, route=WIFI):
        probe = MagicMock()
        probe.__enter__.return_value = probe
        probe.connect_ex.return_value = answer
        monkeypatch.setattr(doctor_commands.sys, "platform", "darwin")
        monkeypatch.setattr(doctor_commands.subprocess, "run",
                            lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=route))
        monkeypatch.setattr(doctor_commands.socket, "socket", lambda: probe)
        return probe
    return setup


@pytest.mark.parametrize("answer", [0, errno.ECONNREFUSED, errno.EAGAIN])
def test_any_answer_from_the_router_means_allowed(mac, answer):
    probe = mac(answer)
    assert doctor_commands.local_network_allowed() is True
    assert probe.connect_ex.call_args.args[0][0] == "192.0.2.1"


def test_no_route_to_the_router_means_blocked(mac):
    mac(errno.EHOSTUNREACH)
    assert doctor_commands.local_network_allowed() is False


@pytest.mark.parametrize("route", ["", "  interface: utun4\n", "    gateway: 192.0.2.1\n  interface: utun4\n"])
def test_without_an_ordinary_router_it_makes_no_claim(mac, route):
    probe = mac(errno.EHOSTUNREACH, route)
    assert doctor_commands.local_network_allowed() is None
    probe.connect_ex.assert_not_called()


def test_other_systems_are_not_checked(monkeypatch):
    monkeypatch.setattr(doctor_commands.sys, "platform", "linux")
    assert doctor_commands.local_network_allowed() is None


@pytest.mark.parametrize("allowed,said", [(False, True), (True, False), (None, False)])
def test_doctor_names_the_setting_only_when_blocked(monkeypatch, allowed, said):
    monkeypatch.setattr(doctor_commands, "local_network_allowed", lambda: allowed)
    output = CliRunner().invoke(app, ["doctor"]).output
    output = " ".join(output.replace("│", " ").split())  # the table wraps at the terminal's width
    assert ("Privacy & Security > Local Network" in output) is said
    assert ("Local network" in output) is (allowed is not None)
