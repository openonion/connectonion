"""A QuickConnect profile uses the NAS directly on its own network, and only that NAS."""
import json
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import synology_commands as commands
from connectonion.cli.main import app
from connectonion.useful_tools import synology_discovery as discovery
from connectonion.useful_tools.synology import Synology
from connectonion.useful_tools.synology_transport import SynologyError

RELAY = "https://mynas.sg4.quickconnect.to"
LAN = "https://192-168-1-20.mynas.direct.quickconnect.to:5001"


@pytest.fixture
def network(monkeypatch):
    """Synology's directory and the addresses that answer; returns every address asked."""
    asked = []

    def setup(names, answering=(), service=None):
        def read(method, url, **options):
            asked.append(url)
            if url == discovery.QUICKCONNECT_GLOBAL:
                return {"errno": 0, "service": service or {"port": 5001}, "smartdns": {"lan": names}}
            if any(url.startswith(address) for address in answering):
                return {"success": True}
            raise SynologyError("No route.", "discovery_failed", "no_route")
        monkeypatch.setattr(discovery, "_read_discovery", read)
        return asked
    return setup


@pytest.mark.parametrize("url,found", [
    (RELAY, "mynas"), ("https://MyNas.SG4.quickconnect.to", "mynas"),
    ("https://mynas.quickconnect.to", None), ("https://nas.example:5001", None), (LAN, None),
    ("https://mynas.sg4.quickconnect.to.evil.example", None)])
def test_only_the_relay_is_replaced(url, found):
    assert discovery.relay_id(url) == found


def test_the_lan_address_that_answers_is_used(network):
    network(["10-0-0-5.mynas.direct.quickconnect.to", "192-168-1-20.mynas.direct.quickconnect.to"], [LAN])
    assert discovery.lan_route(RELAY) == (LAN, "")


def test_the_port_is_the_one_the_nas_reports(network):
    network(["192-168-1-20.mynas.direct.quickconnect.to"], [LAN.replace("5001", "6001")], {"port": 6001})
    assert discovery.lan_route(RELAY)[0].endswith(":6001")


@pytest.mark.parametrize("name", [
    "192-168-1-20.othernas.direct.quickconnect.to",  # someone else's NAS
    "192-168-1-20.mynas.direct.quickconnect.to.evil.example",
    "evil.example/192-168-1-20.mynas.direct.quickconnect.to",
    "192.168.1.20", "203-0-113-7.mynas.direct.quickconnect.to.", "8-8-8-8.mynas.direct.quickconnect.to",
    "syn4-203-0-113-7.mynas.direct.quickconnect.to", None, 5])
def test_a_name_that_is_not_this_nas_on_this_network_is_never_contacted(network, name):
    asked = network([name], ["https://"])
    assert discovery.lan_route(RELAY)[0] is None
    assert asked == [discovery.QUICKCONNECT_GLOBAL]


def test_without_an_answer_it_says_why(network):
    network(["192-168-1-20.mynas.direct.quickconnect.to"])
    assert discovery.lan_route(RELAY) == (None, "No route.")


def _client(url=RELAY):
    return Synology(url, "ann", "secret", sid="old")


def test_it_moves_to_the_lan_and_checks_the_login_there(network, monkeypatch):
    network(["192-168-1-20.mynas.direct.quickconnect.to"], [LAN])
    client = _client()
    client._paths = {"SYNO.FileStation.List": {}}
    seen = []
    monkeypatch.setattr(client, "connectivity", lambda: seen.append((client.url, dict(client._paths))))
    assert client.prefer_lan()["route"] == "lan"
    assert seen == [(LAN, {})] and client.url == LAN


def test_a_login_refused_on_the_lan_goes_back_to_the_relay(network, monkeypatch):
    network(["192-168-1-20.mynas.direct.quickconnect.to"], [LAN])
    client = _client()
    monkeypatch.setattr(client, "connectivity", Mock(side_effect=SynologyError("Needs a one-time password.", "otp_required")))
    assert client.prefer_lan() == {"route": "relay", "reason": "Needs a one-time password."}
    assert client.url == RELAY


def test_your_own_address_is_left_alone(network):
    asked = network([])
    assert _client("https://nas.example:5001").prefer_lan() is None and asked == []


@pytest.mark.parametrize("taken,warned", [({"route": "relay", "reason": "No route."}, True),
                                          ({"route": "lan", "reason": ""}, False), (None, False)])
def test_upload_says_which_way_it_went(monkeypatch, taken, warned):
    nas = Mock()
    nas.prefer_lan.return_value = taken
    nas.upload.return_value = {"status": "complete", "completed": []}
    monkeypatch.setattr(commands, "_syno", lambda *args, **options: nas)
    result = CliRunner().invoke(app, ["syno", "upload", "a.txt", "/home", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"].get("route") == (taken and taken["route"])
    assert ("relay" in result.stderr) is warned
