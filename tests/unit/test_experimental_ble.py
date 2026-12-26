"""`co ble` (#4315) with a fake adapter: no radio, invented devices."""

import json
import struct
from types import SimpleNamespace

import bleak
import pytest
from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason, BleakError
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, ble
from connectonion.cli.main import app

runner = CliRunner()
BATTERY, TEMPERATURE, HUMIDITY = (ble.BASE.format(code) for code in ("2a19", "2a6e", "2a6f"))


def seen(name, rssi=-50, services=(), **broadcast):
    return SimpleNamespace(local_name=name, rssi=rssi, service_uuids=[ble.BASE.format(one) for one in services],
                           service_data={ble.BTHOME: bytes.fromhex(broadcast["bthome"])} if broadcast else {})


@pytest.fixture
def room(monkeypatch):
    """A room of devices. heard: address -> what it broadcasts. values: what one shares once connected, as
    uuid -> bytes, or uuid -> [bytes, ...] for one that is listened to."""
    room = SimpleNamespace(heard={}, values={}, connected=[], alive=True, broken=None, later=[])

    class Scanner:
        def __init__(self, hear):
            self.hear = hear

        @staticmethod
        async def discover(timeout, return_adv):
            if room.broken:
                raise room.broken
            return {address: (SimpleNamespace(address=address), what) for address, what in room.heard.items()}

        async def __aenter__(self):
            for address, what in room.later:
                self.hear(SimpleNamespace(address=address), what)

        async def __aexit__(self, *_):
            pass

    class Client:
        def __init__(self, device):
            room.connected.append(device.address)
            self.is_connected = room.alive
            shared = [SimpleNamespace(uuid=uuid, properties=["notify"] if isinstance(value, list) else ["read"])
                      for uuid, value in room.values.items()]
            self.services = [SimpleNamespace(characteristics=shared)]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read_gatt_char(self, one):
            return bytearray(room.values[one.uuid])

        async def start_notify(self, one, callback):
            for value in room.values[one.uuid]:
                callback(one, bytearray(value))

    monkeypatch.setattr(bleak, "BleakScanner", Scanner)
    monkeypatch.setattr(bleak, "BleakClient", Client)
    return room


def run(*args):
    result = runner.invoke(app, ["ble", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines()]


def failure(*args):
    error = runner.invoke(app, ["ble", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def values(line):
    return {one["name"]: one["value"] for one in line["readings"]}


def test_a_scan_lists_what_can_be_read_strongest_first(room):
    room.heard = {"A1": seen("Strap", -70, ["180d", "180f"]), "A2": seen("Kitchen", -40, bthome="40005c015d025708031713")}
    [answer] = run("scan")
    assert [(one["name"], one["kind"]) for one in answer["devices"]] == [("Kitchen", "BTHome"), ("Strap", "standard")]
    assert values(answer["devices"][0]) == {"battery": 93, "temperature": 21.35, "humidity": 48.87}
    assert answer["devices"][1]["offers"] == ["heart rate", "battery"]
    assert room.connected == []


def test_other_peoples_things_are_counted_and_not_named(room):
    room.heard = {"A1": seen("Strap", services=["180d"]), "B1": seen("Robin's phone"), "B2": seen(None)}
    result = runner.invoke(app, ["ble", "scan"])
    assert "Robin" not in result.stdout and json.loads(result.stdout)["others_in_reach"] == 2
    assert "Robin's phone" in [one["name"] for one in run("scan", "--all")[0]["devices"]]


@pytest.mark.parametrize("data,readings,said", [
    ("41a47266c95f73", [], "encrypted"),
    ("20015d", [], "another version"),
    ("", [], "another version"),
    ("40015ffe0102", [{"name": "battery", "value": 95, "unit": "%"}], "0xfe"),
])
def test_a_broadcast_that_cannot_be_read_says_why(data, readings, said):
    found, note = ble._bthome(bytes.fromhex(data))
    assert found == readings and said in note


def test_a_broadcast_below_zero_and_a_switch(room):
    assert ble._bthome(bytes.fromhex("4002f0d82101"))[0] == [
        {"name": "temperature", "value": -100.0, "unit": "°C"}, {"name": "motion", "value": 1}]


def test_read_takes_a_name_in_any_case_and_prints_units(room):
    room.heard = {"A1": seen("Balcony", services=["181a"])}
    room.values = {BATTERY: b"\x37", TEMPERATURE: struct.pack("<h", -365), HUMIDITY: struct.pack("<H", 8123)}
    [answer] = run("read", "balcony")
    assert values(answer) == {"battery": 55, "temperature": -3.65, "humidity": 81.23}
    assert answer["readings"][1]["unit"] == "°C" and answer["address"] == "A1" and answer["time"]


def test_a_value_the_sensor_does_not_know_is_left_out(room):
    room.heard = {"A1": seen("Cellar", services=["181a"])}
    room.values = {TEMPERATURE: struct.pack("<h", -0x8000), HUMIDITY: struct.pack("<H", 6500)}
    assert values(run("read", "A1")[0]) == {"humidity": 65.0}


def test_a_broadcaster_is_read_without_connecting(room):
    room.heard = {"A2": seen("Kitchen", bthome="40015d")}
    assert values(run("read", "Kitchen")[0]) == {"battery": 93} and room.connected == []


def test_a_private_format_is_named_and_is_no_error(room):
    room.heard = {"A1": seen("FitBand")}
    room.values = {"6e400003-b5a3-f393-e0a9-e50e24dcca9e": [b"x"]}
    [answer] = run("read", "FitBand")
    assert answer["readings"] == [] and "only its own app" in answer["note"]


@pytest.mark.parametrize("data,expected", [
    (b"\x00\x48", {"heart rate": 72}),
    (b"\x01\x2c\x01", {"heart rate": 300}),
    (b"\x06\x48", {"heart rate": 72}),
    (b"\x04\x48", {"heart rate": 72, "skin contact": False}),
])
def test_heart_rate_comes_in_two_sizes_and_knows_about_skin(room, data, expected):
    room.heard, room.values = {"A1": seen("Strap")}, {ble.HEART_RATE: [data]}
    assert values(run("read", "A1")[0]) == expected


def test_a_silent_strap_still_tells_its_battery(room, monkeypatch):
    async def at_once(waiting, seconds):
        raise TimeoutError

    monkeypatch.setattr(ble.asyncio, "wait_for", at_once)
    room.heard, room.values = {"A1": seen("Strap")}, {ble.HEART_RATE: [], BATTERY: b"\x28"}
    assert values(run("read", "A1")[0]) == {"heart rate": None, "battery": 40}


def test_watch_prints_a_line_for_each_value(room):
    room.heard, room.values = {"A1": seen("Strap")}, {ble.HEART_RATE: [b"\x00\x47", b"\x00\x48"], BATTERY: b"\x28"}
    assert [values(line) for line in run("watch", "A1", "--seconds", "1")] == [{"heart rate": 71}, {"heart rate": 72}]


def test_watch_prints_a_repeated_broadcast_once_and_no_other_device(room):
    room.heard = {"A2": seen("Kitchen", bthome="4000010215d8")}
    first, second = seen("Kitchen", bthome="4000010264ff"), seen("Kitchen", bthome="4000020264ff")
    room.later = [("A2", first), ("A2", first), ("Z9", second), ("A2", seen("Kitchen")), ("A2", second)]
    assert [values(line) for line in run("watch", "Kitchen", "--seconds", "1")] == [{"temperature": -1.56}] * 2


def test_watch_ends_when_the_connection_is_lost(room):
    room.heard, room.values, room.alive = {"A1": seen("Strap")}, {ble.HEART_RATE: [b"\x00\x47"]}, False
    assert "connection was lost" in failure("watch", "A1", "--seconds", "3")


@pytest.mark.parametrize("shared,said", [({BATTERY: b"\x28"}, "does not send values by itself"), ({}, "nothing in an open format")])
def test_watch_points_to_read_when_nothing_would_come(room, shared, said):
    room.heard, room.values = {"A1": seen("Thing")}, shared
    told = failure("watch", "A1")
    assert said in told and "co ble read A1" in told


def test_two_devices_of_one_name_are_not_guessed_between(room):
    room.heard = {"A1": seen("Strap"), "A2": seen("Strap")}
    assert "A1, A2" in failure("read", "Strap") and room.connected == []
    assert "No device Nobody" in failure("read", "Nobody")


@pytest.mark.parametrize("error,said", [
    (BleakBluetoothNotAvailableError("x", BleakBluetoothNotAvailableReason.POWERED_OFF), "Bluetooth is off"),
    (BleakBluetoothNotAvailableError("x", BleakBluetoothNotAvailableReason.DENIED_BY_USER), "may not use Bluetooth"),
    (BleakBluetoothNotAvailableError("x", BleakBluetoothNotAvailableReason.NO_BLUETOOTH), "no working Bluetooth radio"),
    (FileNotFoundError(2, "No such file"), "systemctl start bluetooth"),
    (BleakError("Device disconnected"), "Device disconnected"),
])
def test_each_radio_problem_says_what_to_do(room, error, said):
    room.broken = error
    told = failure("scan")
    assert said in told and "Next:" in told


def test_without_the_library_the_install_is_named(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "bleak.exc", None)
    assert "connectonion[ble]" in failure("scan")
