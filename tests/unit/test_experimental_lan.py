"""`co lan` (#4316), offline: a made-up home whose devices answer mDNS questions, one packet for each question."""

import errno
import ipaddress
import json
import struct
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, lan, mdns
from connectonion.cli.main import app

runner = CliRunner()
ME = "192.168.1.5"
HOME = {ME: ipaddress.ip_network("192.168.1.0/24")}
PRINTER = ("Study printer (2nd floor, Dr. M)", "_ipp", "_tcp", "local")
SPEAKER = ("1CF29A010203@客厅音箱", "_raop", "_tcp", "local")
CAST = ("Nest-Mini-1a2b", "_googlecast", "_tcp", "local")


def labels(name):
    return b"".join(bytes([len(part.encode())]) + part.encode() for part in name) + b"\0"


def record(name, kind, data, ttl=120):
    return labels(name) + struct.pack("!HHIH", kind, 0x8001, ttl, len(data)) + data


def packet(*records):
    return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def offer(name, port, host, address, *texts, ttl=120):
    """What one device answers about one service: who, its port, its details and its address."""
    text = b"".join(bytes([len(one.encode())]) + one.encode() for one in texts)
    return packet(record(name[1:], mdns.PTR, labels(name), ttl), record(name, mdns.TXT, text, ttl),
                  record(name, mdns.SRV, struct.pack("!3H", 0, 0, port) + labels(host), ttl),
                  record(host, mdns.A, ipaddress.ip_address(address).packed, ttl))


@pytest.fixture
def home(monkeypatch):
    """home.packets are the (sender, answer) pairs heard in each second; home.arp is this computer's own list."""
    home = SimpleNamespace(asked=[], refuse=None, packets=[
        ("192.168.1.20", offer(PRINTER, 631, ("printer", "local"), "192.168.1.20", "ty=Brother HL-L2350DW")),
        ("192.168.1.30", offer(CAST, 8009, ("nest", "local"), "192.168.1.30", "fn=Kitchen", "md=Nest Mini")),
    ], arp={"192.168.1.20": "30:05:5c:01:02:03", "192.168.1.40": "da:a1:19:00:00:01"})

    class Wire:
        def __init__(self, address):
            self.waiting = []

        def sendto(self, data, group):
            if home.refuse:
                raise home.refuse
            home.asked.append(data)
            self.waiting = list(home.packets)

        def recvfrom(self, size):
            sender, data = self.waiting.pop(0)
            return data, (sender, 5353)

        def close(self):
            pass

    clock = SimpleNamespace(now=0.0)

    def wait(sockets, _writing, _errors, left):
        ready = [sock for sock in sockets if sock.waiting]
        clock.now += 0 if ready else left
        return ready, [], []

    monkeypatch.setattr(mdns, "_open", Wire)
    monkeypatch.setattr(mdns, "select", SimpleNamespace(select=wait))
    monkeypatch.setattr(mdns, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(lan, "_networks", lambda: HOME)
    monkeypatch.setattr(lan, "_neighbours", lambda networks: dict(home.arp))
    home.clock = clock
    return home


def run(*args):
    result = runner.invoke(app, ["lan", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def failure(*args):
    error = runner.invoke(app, ["lan", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_devices_joins_what_was_announced_with_the_computers_own_list(home):
    printer, speaker, quiet = json.loads(run("devices"))["devices"]
    assert (printer["address"], printer["name"]) == ("192.168.1.20", "Study printer (2nd floor, Dr. M)")
    assert (printer["maker"], printer["services"]) == ("Brother industries, LTD.", ["printer"])
    assert (speaker["name"], speaker["mac"], speaker["seen"]) == ("Kitchen", None, "now")
    assert (quiet["address"], quiet["name"], quiet["seen"]) == ("192.168.1.40", None, "earlier")
    assert quiet["maker"] == "hidden (private address)"


def test_a_quiet_device_that_answers_to_its_address_gets_its_name(home):
    name = ("40", "1", "168", "192", "in-addr", "arpa")
    home.packets.append(("192.168.1.40", packet(record(name, mdns.PTR, labels(("Phone", "local"))))))
    quiet = json.loads(run("devices"))["devices"][-1]
    assert (quiet["name"], quiet["seen"]) == ("Phone.local", "now")
    assert any(labels(name) in question for question in home.asked)


def test_services_have_an_address_a_port_and_a_model(home):
    cast, printer = json.loads(run("services"))["services"]
    assert (printer["service"], printer["address"], printer["port"]) == ("printer", "192.168.1.20", 631)
    assert (printer["model"], cast["model"]) == ("Brother HL-L2350DW", "Nest Mini")


def test_airplay_sound_is_named_without_its_hardware_address(home):
    home.packets = [("192.168.1.30", offer(SPEAKER, 7000, ("nest", "local"), "192.168.1.30"))]
    assert json.loads(run("services"))["services"][0]["name"] == "客厅音箱"


def test_find_prints_only_the_address_on_stdout(home):
    result = runner.invoke(app, ["lan", "find", "PRINTER"])
    assert result.stdout == "192.168.1.20\n"
    assert "port: 631" in result.stderr


def test_find_works_by_model(home):
    assert run("find", "nest mini") == "192.168.1.30\n"


def test_find_names_every_match_instead_of_choosing_one(home):
    home.packets.append(("192.168.1.21", offer(("Label printer", *PRINTER[1:]), 631, ("l", "local"), "192.168.1.21")))
    error = failure("find", "printer")
    assert "2 devices match" in error and "Label printer (192.168.1.21)" in error


def test_nothing_found_does_not_claim_that_the_device_is_off(home):
    assert "may still be on" in failure("find", "toaster")


def test_an_announced_address_outside_this_network_is_never_handed_on(home):
    home.packets = [("192.168.1.66", offer(PRINTER, 631, ("evil", "local"), "8.8.8.8"))]
    assert json.loads(run("services"))["services"][0]["address"] is None
    assert "No device here" in failure("find", "printer")


def test_a_packet_from_another_network_is_ignored(home):
    home.packets = [("203.0.113.9", home.packets[0][1])]
    assert json.loads(run("services"))["services"] == []


def test_a_device_that_says_goodbye_is_not_listed(home):
    home.packets = [("192.168.1.20", offer(PRINTER, 631, ("printer", "local"), "192.168.1.20", ttl=0))]
    assert json.loads(run("services"))["services"] == []


@pytest.mark.parametrize("broken", [
    b"", b"hello", struct.pack("!6H", 0, 0, 0, 9, 0, 0) + b"\5ab",
    struct.pack("!6H", 0, 0, 0, 1, 0, 0) + b"\1a\xc0\x0c" + b"\0" * 10,  # a name that contains itself
    struct.pack("!6H", 0, 0, 0, 1, 0, 0) + b"\0" + struct.pack("!HHIH", 12, 1, 9, 1) + b"\0",
    # a label longer than DNS allows, which could not be asked about afterwards
    packet(record(mdns.EVERY_TYPE, mdns.PTR, bytes([190]) + b"\xff" * 190 + b"\0")),
])
def test_one_broken_packet_does_not_hide_the_others(home, broken):
    home.packets.insert(0, ("192.168.1.99", broken))
    assert len(json.loads(run("services"))["services"]) == 2


def test_a_shortened_name_is_read_in_full():
    host = labels(("printer", "local"))
    short = struct.pack("!6H", 0, 0, 0, 1, 0, 1) + record(("printer", "local"), mdns.A, bytes([192, 168, 1, 20]))
    short += b"\1x\xc0\x0c" + struct.pack("!HHIH", mdns.A, 1, 9, 4) + bytes([192, 168, 1, 21])
    assert short[12:12 + len(host)] == host
    assert (("x", "printer", "local"), mdns.A, "192.168.1.21") in mdns._records(short)


def test_a_mac_without_permission_is_told_so_and_not_that_the_network_is_empty(home, monkeypatch):
    home.refuse = OSError(errno.EHOSTUNREACH, "No route to host")
    monkeypatch.setattr(mdns, "sys", SimpleNamespace(platform="darwin"))
    error = failure("devices")
    assert "Local Network" in error and "Privacy & Security" in error


def test_a_computer_without_a_connection_is_told_why(home, monkeypatch):
    home.refuse = OSError(errno.ENETUNREACH, "Network is unreachable")
    monkeypatch.setattr(mdns, "sys", SimpleNamespace(platform="linux"))
    assert "Network is unreachable" in failure("devices")


def test_public_addresses_and_vpns_are_not_looked_at(monkeypatch):
    def adapter(name, ip, prefix):
        return SimpleNamespace(nice_name=name, ips=[SimpleNamespace(is_IPv4=True, ip=ip, network_prefix=prefix)])

    adapters = [adapter("en0", "8.8.4.4", 24), adapter("utun3", "10.8.0.2", 24), adapter("lo0", "127.0.0.1", 8)]
    monkeypatch.setattr(lan.ifaddr, "get_adapters", lambda: adapters)
    assert "no private network" in failure("devices")
    adapters.append(adapter("en1", ME, 24))
    assert lan._networks() == HOME


@pytest.mark.parametrize("platform, listed", [
    ("darwin", "? (192.168.1.20) at 30:5:5c:1:2:3 on en0 ifscope [ethernet]\n"
               "? (192.168.1.21) at (incomplete) on en0 ifscope [ethernet]\n"
               "? (192.168.1.255) at ff:ff:ff:ff:ff:ff on en0 ifscope [ethernet]\n"
               "? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]\n"),
    ("win32", "Interface: 192.168.1.5 --- 0x7\n  Internet Address      Physical Address      Type\n"
              "  192.168.1.20          30-05-5c-01-02-03     dynamic\n"
              "  224.0.0.251           01-00-5e-00-00-fb     static\n"),
])
def test_the_computers_own_list_is_read_as_each_system_writes_it(monkeypatch, platform, listed):
    monkeypatch.setattr(lan, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(lan.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=listed))
    assert lan._neighbours(HOME) == {"192.168.1.20": "30:05:5c:01:02:03"}


def test_without_the_list_of_makers_the_note_says_how_to_get_it(home, monkeypatch):
    monkeypatch.setitem(sys.modules, "netaddr", None)
    monkeypatch.setattr(lan, "find_spec", lambda name: None)
    answer = json.loads(run("devices"))
    assert answer["devices"][0]["maker"] is None and "pip install netaddr" in answer["note"]


def watched(home, monkeypatch, *looks):
    """(event, name) of each line that watch prints when these packets are heard, look after look."""
    looks = [list(one) for one in looks]
    home.packets = looks.pop(0)

    def sleep(_seconds):
        home.clock.now += 0 if looks else 600
        home.packets = looks.pop(0) if looks else []

    monkeypatch.setattr(lan, "time", SimpleNamespace(monotonic=lambda: home.clock.now, sleep=sleep))
    return [(one["event"], one.get("name")) for one in map(json.loads, run("watch").splitlines())]


def test_watch_tells_each_change_once_and_a_device_leaves_with_its_name(home, monkeypatch):
    printer, kitchen = home.packets
    home.arp = {"192.168.1.30": "1c:f2:9a:01:02:03"}  # stays in the list after the speaker is unplugged
    told = watched(home, monkeypatch, [kitchen], [kitchen, printer], [printer], [printer], [printer], [printer],
                   [kitchen, printer])
    assert told == [("watching", None), ("appeared", PRINTER[0]), ("left", "Kitchen"), ("appeared", "Kitchen")]


def test_a_device_switched_on_again_appears_although_its_address_was_still_listed(home, monkeypatch):
    printer = home.packets[0]
    assert watched(home, monkeypatch, [], [printer], [printer]) == [("watching", None), ("appeared", PRINTER[0])]


def test_a_first_device_on_an_empty_network_counts_as_appearing(home, monkeypatch):
    printer, home.arp = home.packets[0], {}
    assert watched(home, monkeypatch, [], [printer]) == [("watching", None), ("appeared", PRINTER[0])]
