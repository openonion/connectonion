"""Bluetooth sensors (#4315): find them nearby and read what they share in an open format. Never writes to a device."""

import asyncio
import json
import struct
from datetime import datetime
from typing import Optional

import typer

from .api import ExperimentError, emit, group

ble_app = group(
    "ble",
    "Bluetooth: find sensors nearby and read them: battery, temperature, humidity, air, heart rate.",
    # \\[ because the help would take [ble] for a style tag and drop it
    "pip install 'connectonion\\[ble]', and Bluetooth on. On a Mac the app that runs co asks for the Bluetooth permission "
    "once. It reads devices with the standard battery, heart rate or environment services, and sensors that broadcast in "
    "the open BTHome format. Most watches, fitness bands and scales use a private format that only their own app reads",
    "scan --seconds 10",
    writes="Read-only: nothing is ever sent to a device but the request for its values, and nothing is saved.",
)

BASE = "0000{}-0000-1000-8000-00805f9b34fb"
BTHOME, HEART_RATE = BASE.format("fcd2"), BASE.format("2a37")
SERVICES = {BASE.format(code): name for code, name in
            (("180f", "battery"), ("180d", "heart rate"), ("181a", "environment"))}
# Standard characteristics: name, struct format, factor, unit. The highest or lowest number of a format means "not known".
VALUES = {BASE.format(code): rest for code, *rest in (
    ("2a19", "battery", "<B", 1, "%"), ("2a6e", "temperature", "<h", 0.01, "°C"), ("2a6f", "humidity", "<H", 0.01, "%"),
    ("2a6d", "pressure", "<I", 0.001, "hPa"), ("2a76", "uv index", "<B", 1, ""), ("2b8c", "co2", "<H", 1, "ppm"))}
UNKNOWN = {"<h": -0x8000, "<H": 0xFFFF}
# BTHome v2, from bthome.io/format: object id, name, bytes (- for signed), factor, unit.
OBJECTS = {int(code, 16): (name, int(size), float(factor), unit) for code, name, size, factor, unit in (
    one.split("|") for one in (
        "00|packet|1|1|, 01|battery|1|1|%, 02|temperature|-2|0.01|°C, 03|humidity|2|0.01|%, 04|pressure|3|0.01|hPa, "
        "05|light|3|0.01|lx, 06|mass|2|0.01|kg, 08|dew point|-2|0.01|°C, 09|count|1|1|, 0A|energy|3|0.001|kWh, "
        "0B|power|3|0.01|W, 0C|voltage|2|0.001|V, 0D|pm2.5|2|1|µg/m³, 0E|pm10|2|1|µg/m³, 10|power on|1|1|, "
        "12|co2|2|1|ppm, 13|tvoc|2|1|µg/m³, 14|moisture|2|0.01|%, 15|battery low|1|1|, 1A|door open|1|1|, 20|wet|1|1|, "
        "21|motion|1|1|, 23|occupied|1|1|, 29|smoke|1|1|, 2D|window open|1|1|, 2E|humidity|1|1|%, 2F|moisture|1|1|%, "
        "3A|button event|1|1|, 3F|rotation|-2|0.1|°, 45|temperature|-2|0.1|°C, 46|uv index|1|0.1|, "
        "57|temperature|-1|1|°C, 58|temperature|-1|0.35|°C").split(", "))}
DEVICE = typer.Argument(..., help="Its address (on a Mac, its ID) or its exact name, from co ble scan")
NO_SERVICE = ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.Spawn.ChildExited")
NOT_RUNNING = "Linux's Bluetooth service, BlueZ, is not running here. Next: sudo systemctl start bluetooth"
PRIVATE = "It shares nothing in an open format, so only its own app can read it."


def bluetooth(work):
    """Run a coroutine that uses bleak, and explain a radio that is missing, off or not allowed."""
    try:
        from bleak.exc import BleakBluetoothNotAvailableError, BleakError
    except ImportError:
        work.close()
        raise ExperimentError("The Bluetooth library is not installed. Next: pip install 'connectonion[ble]'") from None
    try:
        return asyncio.run(work)
    except BleakBluetoothNotAvailableError as error:
        why = error.reason.name
        if why.startswith("DENIED"):
            raise ExperimentError("This app may not use Bluetooth. Next: allow it in the system's privacy settings (on a Mac: "
                                  "Privacy & Security > Bluetooth), then start the app again") from None
        raise ExperimentError("Bluetooth is off. Next: switch it on and run it again" if why == "POWERED_OFF" else
                              "This computer has no working Bluetooth radio. Next: plug in a Bluetooth adapter") from None
    except FileNotFoundError:  # Linux without D-Bus, so without BlueZ
        raise ExperimentError(NOT_RUNNING) from None
    except (BleakError, TimeoutError, OSError) as error:
        if getattr(error, "dbus_error", "") in NO_SERVICE:
            raise ExperimentError(NOT_RUNNING) from None
        raise ExperimentError(f"The Bluetooth connection failed: {str(error) or type(error).__name__}. The device may be out "
                              "of reach, or connected to its own app. Next: bring it closer, close that app, repeat") from None


async def scan_for(seconds: float) -> list:
    """[(device, what it broadcast)] for everything heard, strongest first."""
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    return sorted(found.values(), key=lambda pair: -pair[1].rssi)


async def find(wanted: str, seconds: float = 8) -> tuple:
    """The one (device, what it broadcast) with this address or name."""
    heard = await scan_for(seconds)
    chosen = [pair for pair in heard if wanted.lower() in (pair[0].address.lower(), (pair[1].local_name or "").lower())]
    if len(chosen) > 1:
        raise ExperimentError(f"{len(chosen)} devices are called {wanted}: {', '.join(one.address for one, _ in chosen)}. "
                              "Next: repeat with the address of one")
    if not chosen:
        raise ExperimentError(f"No device {wanted} was heard in {seconds:g} seconds. It may be asleep, out of reach, or "
                              "connected to its own app. Next: co ble scan --seconds 30")
    return chosen[0]


def _reading(name: str, value: int, factor: float, unit: str) -> dict:
    return {"name": name, "value": value if factor == 1 else round(value * factor, 3), **({"unit": unit} if unit else {})}


def _bthome(data: bytes) -> tuple:
    """(readings, note) of one BTHome broadcast."""
    if not data or data[0] >> 5 != 2:
        return [], "It uses another version of BTHome than 2, the one this command reads."
    if data[0] & 1:
        return [], "Its BTHome readings are encrypted with a key, which this command cannot read yet."
    readings, at = [], 1
    while at < len(data):
        if data[at] not in OBJECTS:  # its length is not known either, so the rest cannot be read
            return readings, f"It also sent something this command does not know (BTHome object {data[at]:#04x})."
        name, size, factor, unit = OBJECTS[data[at]]
        value = int.from_bytes(data[at + 1:at + 1 + abs(size)], "little", signed=size < 0)
        at += 1 + abs(size)
        if name != "packet":
            readings.append(_reading(name, value, factor, unit))
    return readings, None


def _standard(uuid: str, data: bytes) -> list:
    if uuid == HEART_RATE:
        readings = [_reading("heart rate", int.from_bytes(data[1:3] if data[0] & 1 else data[1:2], "little"), 1, "beats/min")]
        no_contact = data[0] & 0b110 == 0b100  # it can feel the skin, and does not
        return readings + ([{"name": "skin contact", "value": False}] if no_contact else [])
    name, form, factor, unit = VALUES[uuid]
    [value] = struct.unpack(form, data[:struct.calcsize(form)])
    return [] if value == UNKNOWN.get(form) else [_reading(name, value, factor, unit)]


def _heard(device, seen) -> dict:
    """One line of a scan, with the kind of device it is."""
    line = {"name": seen.local_name, "address": device.address, "signal_dbm": seen.rssi}
    if BTHOME in seen.service_data:
        readings, note = _bthome(seen.service_data[BTHOME])
        return {**line, "kind": "BTHome", "readings": readings, **({"note": note} if note else {})}
    offers = [SERVICES[one] for one in seen.service_uuids if one in SERVICES]
    return {**line, "kind": "standard", "offers": offers} if offers else {**line, "kind": "nothing open announced"}


async def _connected(device, work):
    from bleak import BleakClient

    async with BleakClient(device) as client:
        known = {one.uuid: one for service in client.services for one in service.characteristics
                 if one.uuid in VALUES or one.uuid == HEART_RATE}
        return await work(client, known)


async def _values(client, known: dict) -> list:
    readings = []
    for uuid, one in known.items():
        if uuid == HEART_RATE:  # it can only be listened to
            beat = asyncio.get_running_loop().create_future()
            await client.start_notify(one, lambda _, data: beat.done() or beat.set_result(bytes(data)))
            try:
                readings += _standard(uuid, await asyncio.wait_for(beat, 15))
            except TimeoutError:  # its battery is still worth telling
                readings.append({"name": "heart rate", "value": None, "note": "Nothing came in 15 seconds. Is it worn?"})
        elif "read" in one.properties:
            readings += _standard(uuid, bytes(await client.read_gatt_char(one)))
    return readings


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _line(device, seen, readings: list, note: Optional[str] = None) -> dict:
    return {"time": _now(), "name": seen.local_name, "address": device.address, "readings": readings,
            **({"note": note} if note else {})}


async def _read(wanted: str) -> dict:
    device, seen = await find(wanted)
    if BTHOME in seen.service_data:
        readings, note = _bthome(seen.service_data[BTHOME])
        return _line(device, seen, readings, note)
    readings = await _connected(device, _values)
    return _line(device, seen, readings, None if readings else PRIVATE)


async def _watch(wanted: str, seconds: float) -> None:
    device, seen = await find(wanted)

    def tell(readings: list, note: Optional[str] = None):
        if readings or note:
            print(json.dumps(_line(device, seen, readings, note), ensure_ascii=False), flush=True)

    async def listen(client, known):
        speaks = [one for one in known.values() if "notify" in one.properties or "indicate" in one.properties]
        if not speaks:
            raise ExperimentError(f"{PRIVATE if not known else 'It does not send values by itself.'} "
                                  f"Next: co ble read {device.address}")
        for one in speaks:
            await client.start_notify(one, lambda sender, data: tell(_standard(sender.uuid, bytes(data))))
        for _ in range(round(seconds)):
            await asyncio.sleep(1)
            if not client.is_connected:
                raise ExperimentError(f"The connection was lost. Next: co ble watch {device.address}")

    if BTHOME in seen.service_data:
        await _broadcasts(device.address, seconds, tell)
    else:
        await _connected(device, listen)


async def _broadcasts(address: str, seconds: float, tell) -> None:
    from bleak import BleakScanner

    last = None

    def hear(device, seen):
        nonlocal last
        data = seen.service_data.get(BTHOME)
        if device.address == address and data and data != last:  # each broadcast is repeated several times
            last = data
            readings, note = _bthome(data)
            tell(readings, note)

    async with BleakScanner(hear):
        await asyncio.sleep(seconds)


@ble_app.command("scan", epilog="Example: co ble scan --seconds 10")
def ble_scan(
    seconds: int = typer.Option(10, min=1, max=120, help="How long to listen; sleepy sensors need longer"),
    everything: bool = typer.Option(False, "--all", help="Also list devices that announce nothing this command can read"),
):
    """List sensors nearby that this command can read, with their signal and what each one offers. Phones, headphones and other people's things are only counted, unless --all is given. Read-only."""
    heard = [_heard(*pair) for pair in bluetooth(scan_for(seconds))]
    open_ones = [one for one in heard if one["kind"] != "nothing open announced"]
    emit({"devices": heard if everything else open_ones, "others_in_reach": len(heard) - len(open_ones),
          "note": "Some devices tell what they offer only once connected: co ble read <address>."})


@ble_app.command("read", epilog="Example: co ble read A4:C1:38:00:11:22")
def ble_read(device: str = DEVICE):
    """Read the values that one device shares now, with their units. Connects for a moment unless it broadcasts them; use it on a device that is your user's. Read-only."""
    emit(bluetooth(_read(device)))


@ble_app.command("watch", epilog="Example: co ble watch A4:C1:38:00:11:22 --seconds 300")
def ble_watch(
    device: str = DEVICE,
    seconds: int = typer.Option(60, min=1, max=86400, help="When to stop; Ctrl-C stops earlier"),
):
    """Print one JSON line for each new reading, until the time is up. Stays connected meanwhile, so the device's own app may not reach it. Read-only."""
    bluetooth(_watch(device, seconds))
