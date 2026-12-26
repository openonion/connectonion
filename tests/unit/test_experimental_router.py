"""`co router` (#4343), offline: what OpenWrt, ASUS and UniFi answer, read into who is online and which step is slow."""

import json
import ssl
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, router, unifi
from connectonion.cli.main import app

runner = CliRunner()
ROUTE = "Iface Destination Gateway Flags\neth1 00000000 0102A8C0 0003\neth0 0001A8C0 00000000 0001"
ARP = """IP address HW type Flags HW address Mask Device
192.168.1.51 0x1 0x2 f0:18:98:01:02:03 * eth0
192.168.1.52 0x1 0x2 aa:bb:cc:01:02:03 * eth0
192.168.1.53 0x1 0x0 00:00:00:00:00:00 * eth0
192.168.2.1 0x1 0x2 aa:bb:cc:09:09:09 * eth1"""
LEASE = "1798265749 {} 192.168.1.51 {} 01:f0:18:98:01:02:03"


def snapshot(up=1000.0, down=0, moved=0, wifi=True, sshd="", route=ROUTE, leases="/tmp/dhcp.leases", name="tablet"):
    files = {"/proc/uptime": f"{up} 1.0", "/proc/loadavg": "0.42 0.1 0.1 1/99 7", "/proc/sys/kernel/hostname": "OpenWrt",
             "/proc/net/route": route, "/proc/net/arp": ARP, "sshd": sshd, "/tmp/dhcp.leases": "",
             "/proc/net/dev": f"Inter-| Receive\n face |bytes\n  eth0: 5 0 0 0 0 0 0 0 5 0\n  eth1:{down} 0 0 0 0 0 0 0 0 0",
             "/var/lib/misc/dnsmasq.leases": ""}
    files[leases] = LEASE.format("f0:18:98:01:02:03", name)
    if wifi:
        station = {"signal": -61, "bytes": {"rx": 10, "tx": 90 + moved}}
        files["hostapd.phy0-ap0"] = json.dumps({"freq": 5180, "clients": {"f0:18:98:01:02:03": station}}, indent=1)
    return "".join(f"== {name}\n{body}\n" for name, body in files.items())


def pings(times, line="64 bytes from 192.168.1.1: icmp_seq=1 ttl=64 time={} ms\n"):
    return "PING 192.168.1.1\n" + "".join(line.format(one) for one in times) + "\n--- statistics ---\n"


@pytest.fixture
def home(monkeypatch):
    """A router over SSH. home.near and home.far are the delays of the pings from here and from the router."""
    home = SimpleNamespace(settings={"ROUTER_SSH": "root@192.168.1.1"}, near=[1.5] * 20, far=[12.0] * 10, ran=[],
                           before=snapshot(), after=snapshot(up=1010.0), refused=None)

    def run(command, **_kwargs):
        home.ran.append(command)
        if command[0] == "ping":
            return SimpleNamespace(stdout=pings(home.near), returncode=0)
        if home.refused:
            return SimpleNamespace(stdout="", stderr=home.refused, returncode=255)
        out = home.before
        if "####" in command[-1]:
            out = f"{home.before}####\n{pings(home.far)}####\n{home.after}"
        elif "== ping" in command[-1]:
            out += f"== ping\n{pings(home.far[:3])}"
        return SimpleNamespace(stdout=out, stderr="", returncode=0)

    monkeypatch.setattr(router, "subprocess", SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(router.shutil, "which", lambda name: name)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.settings.get(name))
    return home


def run(*args):
    result = runner.invoke(app, ["router", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["router", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_status_says_how_long_it_is_up_and_whether_the_internet_answers(home):
    assert run("status") == {"name": "OpenWrt", "up_seconds": 1000, "load_1min": 0.42, "internet": True}
    home.far = []
    assert run("status")["internet"] is False


def test_an_asus_with_ssh_open_to_the_internet_is_warned_about(home):
    home.before = snapshot(sshd="1")
    assert "LAN only" in run("status")["warning"]
    home.before = snapshot(sshd="2")
    assert "warning" not in run("status")


def test_clients_have_a_name_a_connection_and_their_traffic(home):
    tablet, other = run("clients")["clients"]
    assert (tablet["name"], tablet["connection"], tablet["signal_dbm"]) == ("tablet", "wifi", -61)
    assert (tablet["downloaded_bytes"], tablet["uploaded_bytes"]) == (90, 10)
    assert (other["name"], other["connection"]) == (None, "wired, or another access point")


def test_an_asus_without_wifi_details_says_null_and_not_wired(home):
    home.before = snapshot(wifi=False, leases="/var/lib/misc/dnsmasq.leases", name="*")
    tablet = run("clients", "--provider", "asus")["clients"][0]
    assert (tablet["name"], tablet["connection"], tablet["downloaded_bytes"]) == (None, None, None)


def test_a_weak_wifi_is_named_before_the_line(home):
    home.near, home.far = [2.0] * 13, [400.0] * 10
    answer = run("check")
    assert "this computer to the router" in answer["slow_step"]
    assert answer["this_computer_to_router"]["lost_pct"] == 35


def test_a_slow_line_is_named_when_the_wifi_is_fine(home):
    home.far = [400.0] * 10
    assert "the router to the internet" in run("check")["slow_step"]


def test_a_line_that_is_down_has_no_route_and_no_crash(home):
    home.far, home.before = [], snapshot(route=ROUTE.splitlines()[0])
    home.after = home.before.replace("1000.0", "1010.0")
    answer = run("check")
    assert "the router to the internet" in answer["slow_step"]
    assert (answer["router_to_internet"]["lost_pct"], answer["traffic"]["down_mbps"]) == (100, 0)


def test_a_full_line_with_short_delays_is_found_by_the_speed_paid_for(home):
    home.after = snapshot(up=1010.0, down=6_250_000, moved=5_000_000)
    answer = run("check")
    assert answer["slow_step"] is None and "--line-mbps" in answer["note"]
    assert answer["traffic"] == {"down_mbps": 5.0, "up_mbps": 0.0, "busiest_wifi_device": "tablet"}
    assert run("check", "--line-mbps", "5")["slow_step"] == "the line is full"
    assert run("check", "--line-mbps", "50")["slow_step"] is None


def test_a_router_that_is_off_is_said_before_ssh_is_tried(home):
    home.near = []
    assert "did not answer" in run("check")["note"]
    assert [command[0] for command in home.ran] == ["ping"]


@pytest.mark.parametrize("to", ["1.1.1.1;reboot", "fe80::1%;reboot", "$(reboot)", "example.com"])
def test_only_an_address_reaches_the_routers_shell(home, to):
    assert "is not an address" in failure("check", "--to", to)
    assert home.ran == []


@pytest.mark.parametrize("target", ["root@8.8.8.8", "192.168.1.1", "-oProxyCommand=x@192.168.1.1", "root@999.1.1.1"])
def test_ssh_goes_only_to_a_user_at_an_address_at_home(home, target):
    home.settings["ROUTER_SSH"] = target
    assert "ROUTER_SSH must be" in failure("clients")
    assert home.ran == []


@pytest.mark.parametrize("said, step", [
    ("Host key verification failed.\n", "run ssh root@192.168.1.1 yourself once"),
    ("root@192.168.1.1: Permission denied (publickey).\n", "add your public key"),
    ("ssh: connect to host 192.168.1.1 port 22: Connection refused\n", "LAN only"),
])
def test_each_ssh_refusal_names_its_own_next_step(home, said, step):
    home.refused = said
    assert step in failure("clients").split("Next: ")[1]


def test_something_that_is_no_linux_router_is_said_plainly(home):
    home.before = "Welcome to SwitchOS\n"
    assert "not as a Linux router" in failure("clients")


@pytest.mark.parametrize("line", ["Reply from 1.1.1.1: bytes=32 time={}ms TTL=57\n", "来自 1.1.1.1 的回复: 字节=32 时间={}ms TTL=57\n",
                                  "64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time={} ms\n"])
def test_ping_is_read_the_same_on_every_system(line):
    assert router._delays(pings([10, 20], line), 4) == {"lost_pct": 50, "worst_ms": 20.0, "average_ms": 15.0}


@pytest.fixture
def console(home, monkeypatch):
    """A UniFi console with one site; console.answers can be replaced by a test."""
    gateway = {"id": "g", "name": "Dream Router", "model": "UDR", "state": "ONLINE", "features": ["gateway"]}
    clients = [{"id": str(one), "name": f"client-{one}", "type": "WIRELESS"} for one in range(230)]
    lists = {"sites": [{"id": "s", "name": "Default"}], "sites/s/clients": clients,
             "sites/s/devices": [gateway, {**gateway, "id": "a", "name": "Attic", "state": "OFFLINE", "features": ["accessPoint"]}]}
    console = SimpleNamespace(status=200, calls=[], gateway=gateway)
    home.settings.update(UNIFI_URL="https://192.168.1.1", UNIFI_API_KEY="unifi-secret")

    def respond(_method, url, params=None, headers=None, **_kwargs):
        console.calls.append((url, headers))
        path = url.split("/integration/v1/")[1]
        if console.status != 200:
            return httpx.Response(console.status, json={"message": "no"})
        if path.endswith("statistics/latest"):
            return httpx.Response(200, json={"uptimeSec": 9, "uplink": {"rxRateBps": 91_000_000, "txRateBps": 2_000_000}})
        start = params["offset"]
        return httpx.Response(200, json={"totalCount": len(lists[path]), "data": lists[path][start:start + params["limit"]]})

    monkeypatch.setattr(httpx, "request", respond)
    console.trust = unifi._certificate
    monkeypatch.setattr(unifi, "_certificate", lambda address: True)
    return console


def test_unifi_clients_are_read_page_by_page(console):
    answer = run("clients")
    assert len(answer["clients"]) == 230 and answer["clients"][229]["site"] == "Default"


def test_unifi_status_asks_only_devices_that_are_online(console):
    router_, attic = run("status")["devices"]
    assert (router_["up_seconds"], attic["up_seconds"], attic["state"]) == (9, None, "OFFLINE")


def test_unifi_check_uses_the_gateways_own_traffic(console):
    assert run("check", "--line-mbps", "100")["slow_step"] == "the line is full"
    console.gateway.update(model="UDM Pro", features=["switching"])  # how a Dream Machine can describe itself
    assert run("check", "--line-mbps", "100")["slow_step"] == "the line is full"
    console.gateway.update(model="USW Lite 8", features=["switching"])
    answer = run("check", "--line-mbps", "100")
    assert answer["traffic"] is None and "could not be judged" in answer["note"]


@pytest.mark.parametrize("status, step", [(401, "co env set UNIFI_API_KEY"), (404, "10.1.84 or later")])
def test_a_wrong_key_and_an_old_console_each_get_their_next_step(console, status, step):
    console.status = status
    error = failure("clients")
    assert step in error and "unifi-secret" not in error


def test_the_key_never_goes_to_a_certificate_nobody_confirmed(console, monkeypatch, home):
    console.trust.cache_clear()
    pem = ssl.DER_cert_to_PEM_cert(b"not the console")
    monkeypatch.setattr(unifi, "_certificate", console.trust)
    monkeypatch.setattr(unifi.ssl, "get_server_certificate", lambda *args, **kwargs: pem)
    assert "co env set UNIFI_CERT" in failure("clients")
    home.settings["UNIFI_CERT"] = "ab" * 32
    assert "another machine is answering" in failure("clients")
    assert console.calls == []


def test_the_key_never_travels_over_plain_http(console, home):
    home.settings["UNIFI_URL"] = "http://192.168.1.1"
    assert "https" in failure("clients") and console.calls == []


def test_an_unknown_provider_is_refused(home):
    assert "unifi, asus or openwrt" in failure("clients", "--provider", "netgear")
