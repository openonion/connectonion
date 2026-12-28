"""co osmo (#4223): a DJI Osmo camera over Bluetooth. The numbers come from DJI's github.com/dji-sdk/Osmo-GPS-Controller-Demo."""

import asyncio
import random
import struct
import sys
import uuid
import zlib
from datetime import datetime
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group
from .ble import bluetooth, scan_for

osmo_app = group(
    "osmo",
    "a DJI Osmo camera over Bluetooth: start and stop a video, change the mode, read its state.",
    # \\[ because the help would take [ble] for a style tag and drop it
    "pip install 'connectonion\\[ble]', Bluetooth on, and an Osmo Action 4, 5 Pro, 6 or Osmo 360 that is awake and near. The "
    "first time, the camera asks on its screen whether to allow this computer. DJI's list leaves out the Osmo Pocket and Nano",
    "status",
    writes="Records and changes the mode at once, without a preview. It never deletes.",
)
record_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Starts and stops a video.", epilog="Example: co osmo record start")
osmo_app.add_typer(record_app, name="record")

NOTIFY, WRITE = "0000fff4-0000-1000-8000-00805f9b34fb", "0000fff5-0000-1000-8000-00805f9b34fb"
CONNECT, STATE, RECORD, MODE, SUBSCRIBE = (0x00, 0x19), (0x1D, 0x02), (0x1D, 0x03), (0x1D, 0x04), (0x1D, 0x05)
NO_ANSWER, ANSWER_WANTED, IS_ANSWER = 0x00, 0x01, 0x20
US, CAMERA = 0x12345678, 0xFF330000  # the device IDs in DJI's sample, which sends the same ones to every model
MODELS = {0xFF33: "Osmo Action 4", 0xFF44: "Osmo Action 5 Pro", 0xFF55: "Osmo Action 6", 0xFF66: "Osmo 360"}
MODES = {"slow motion": 0x00, "video": 0x01, "timelapse": 0x02, "photo": 0x05, "hyperlapse": 0x0A, "supernight": 0x28,
         "subject tracking": 0x34, "360 video": 0x38, "360 hyperlapse": 0x3A, "360 selfie": 0x3C, "360 photo": 0x3F,
         "360 boost video": 0x41, "360 vortex": 0x43, "360 supernight": 0x44, "360 single lens supernight": 0x4A}
STILLS = ("photo", "360 photo")
RESOLUTIONS = {10: "1080p", 16: "4K 16:9", 45: "2.7K 16:9", 66: "1080p 9:16", 67: "2.7K 9:16", 95: "2.7K 4:3",
               103: "4K 4:3", 109: "4K 9:16"}
RATES = {1: 24, 2: 25, 3: 30, 4: 48, 5: 50, 6: 60, 10: 100, 7: 120, 19: 200, 8: 240}
HEAT = {0: "normal", 1: "warm", 2: "too hot to record", 3: "too hot, switching off"}
RECORDING, PRE_RECORDING = 0x03, 0x05
NAME = typer.Option(None, "--camera", help="Its name or address from co osmo find. Needed when several are near, and quicker with one")


def _crc16(data: bytes) -> int:
    value = 0x3AA3
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
    return value


def _crc32(data: bytes) -> int:
    return zlib.crc32(data, 0x3AA3 ^ 0xFFFFFFFF) ^ 0xFFFFFFFF


def _frame(command: tuple, payload: bytes, seq: int, kind: int) -> bytes:
    head = struct.pack("<BHBB3xH", 0xAA, 18 + len(payload), kind, 0, seq)
    body = head + struct.pack("<H", _crc16(head)) + bytes(command) + payload
    return body + struct.pack("<I", _crc32(body))


def _parse(frame: bytes) -> Optional[tuple]:
    """(command, is it an answer, sequence number, payload), or None when a checksum is wrong."""
    if struct.unpack_from("<H", frame, 10)[0] != _crc16(frame[:10]) or struct.unpack("<I", frame[-4:])[0] != _crc32(frame[:-4]):
        return None
    return (frame[12], frame[13]), bool(frame[3] & IS_ANSWER), struct.unpack_from("<H", frame, 8)[0], frame[14:-4]


class _Link:
    """Frames to and from one camera."""

    def __init__(self, client):
        self.client, self.heard, self.buffer, self.seq = client, asyncio.Queue(), b"", 0

    def hear(self, _, data: bytearray) -> None:
        if not self.buffer and data[:1] != b"\xaa":  # newer models also send another kind of frame, which DJI says to skip
            return
        self.buffer += bytes(data)
        size = struct.unpack_from("<H", self.buffer, 1)[0] & 0x3FF if len(self.buffer) > 2 else 0
        if size and len(self.buffer) >= size:
            if size >= 18 and (frame := _parse(self.buffer[:size])):
                self.heard.put_nowait(frame)
            self.buffer = b""

    async def send(self, command: tuple, payload: bytes, kind: int = ANSWER_WANTED, seq: int = None) -> None:
        self.seq += 1
        await self.client.write_gatt_char(WRITE, _frame(command, payload, self.seq if seq is None else seq, kind))

    async def wait(self, wanted, seconds: float, problem: str):
        """The first frame for which wanted(command, is answer, seq, payload) gives something."""
        try:
            async with asyncio.timeout(seconds):
                while True:
                    if (result := wanted(*await self.heard.get())) is not None:
                        return result
        except TimeoutError:
            raise ExperimentError(f"{problem} within {seconds:g} seconds. Look at the camera. Next: co osmo status") from None

    async def state(self, wanted=lambda state: True, what: str = "tell its state", seconds: float = 10) -> dict:
        """The first state that is as wanted. A camera may leave a command without an answer, so only a refusal counts here."""
        def fits(command, is_answer, _, payload):
            if is_answer and command in (RECORD, MODE) and payload[:1] not in (b"", b"\x00"):
                raise ExperimentError(f"The camera refused to {what} (code {payload[0]:02x}). Look at its screen. Next: co osmo status")
            state = _state(payload) if command == STATE and len(payload) >= 38 else None
            return state if state and wanted(state) else None

        return await self.wait(fits, seconds, f"The camera did not {what}")


def _state(payload: bytes) -> dict:
    mode, status, size, rate, _, seconds = struct.unpack_from("<BBBBBH", payload)
    free, photos, left = struct.unpack_from("<III", payload, 15)
    name = next((one for one, code in MODES.items() if code == mode), f"mode {mode:#04x}")
    # Photos and the 360 modes use these two numbers for other things.
    video = {"resolution": RESOLUTIONS.get(size), "frames_per_second": RATES.get(rate)} if mode <= 0x34 and name not in STILLS else {}
    return {"mode": name, "recording": status == RECORDING, "pre_recording": status == PRE_RECORDING, "recorded_seconds": seconds,
            **video, "battery_percent": payload[37], "free_gb": round(free / 1000, 1), "video_minutes_left": left // 60,
            "photos_left": photos, "temperature": HEAT.get(payload[30], "unknown"), "asleep": payload[28] == 3}


def _is_dji(seen) -> bool:
    """DJI's sample knows its cameras by these bytes of the maker's data in their broadcast."""
    return seen.manufacturer_data.get(0x08AA, b"")[2:3] == b"\xfa"


async def _find(wanted: Optional[str]):
    """The one camera there is, or the one called so, which is found sooner because the search can end there."""
    from bleak import BleakScanner

    if wanted:
        def called_so(device, seen) -> bool:
            return _is_dji(seen) and wanted.lower() in (device.address.lower(), (seen.local_name or "").lower())

        cameras = list(filter(None, [await BleakScanner.find_device_by_filter(called_so, timeout=10)]))
    else:
        cameras = [device for device, seen in await scan_for(5) if _is_dji(seen)]
    if not cameras:
        raise ExperimentError(f"No {f'camera {wanted}' if wanted else 'DJI camera'} is in reach. It must be awake, with "
                              "Settings > Wireless Connection on, and not connected to the Mimo app or a remote. Next: co osmo find")
    if len(cameras) > 1:
        raise ExperimentError(f"{len(cameras)} cameras are near: {', '.join(f'{one.name} ({one.address})' for one in cameras)}. "
                              "Next: repeat with --camera <name or address>")
    return cameras[0]


def _identity() -> bytes:
    """Six made-up bytes, kept: the camera knows us by them. A computer's own network address can change, and it would ask again."""
    from ....environment import global_config_dir

    path = global_config_dir() / "osmo-remote-id"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(uuid.uuid4().hex[:12], encoding="utf-8")
    return bytes.fromhex(path.read_text(encoding="utf-8"))


async def _greet(link: _Link) -> str:
    """DJI's handshake: we ask, the camera answers, asks its user if it does not know us, and says yes or no. Returns the model."""
    code = random.randrange(10000)
    await link.send(CONNECT, struct.pack("<IB16sIBBH4x", US, 6, _identity(), 0, 0, 0, code))
    # A camera that knows us says yes at once, so nothing is asked of anybody then.
    ask = asyncio.get_running_loop().call_later(1.5, lambda: print(
        f"The camera asks on its screen. Allow the connection with the code {code:04}.", file=sys.stderr, flush=True))

    def verdict(command, is_answer, seq, payload):
        if command == CONNECT and is_answer and len(payload) > 4 and payload[4]:
            raise ExperimentError(f"The camera refused to connect (code {payload[4]:02x}). Next: in its Settings > Wireless "
                                  "Connection, reset the connection, then co osmo status")
        return (seq, payload) if command == CONNECT and not is_answer and len(payload) >= 29 and payload[26] == 2 else None

    try:
        seq, payload = await link.wait(verdict, 40, "Nobody allowed the connection on the camera's screen")
    finally:
        ask.cancel()
    if struct.unpack_from("<H", payload, 27)[0]:
        raise ExperimentError("The connection was declined on the camera's screen. Next: co osmo status, and allow it there")
    await link.send(CONNECT, struct.pack("<IB4x", US, 0), IS_ANSWER, seq)
    kind = struct.unpack_from("<I", payload)[0]
    return MODELS.get(kind if kind < 0x10000 else kind >> 16, "unknown DJI camera")


async def _with_camera(wanted: Optional[str], work) -> dict:
    from bleak import BleakClient

    async with BleakClient(device := await _find(wanted)) as client:
        if not client.services.get_characteristic(WRITE):
            raise ExperimentError(f"{device.name} does not take DJI's remote control commands. Next: co osmo --help lists the models")
        link = _Link(client)
        await client.start_notify(NOTIFY, link.hear)
        model = await _greet(link)
        await link.send(SUBSCRIBE, struct.pack("<BB4x", 3, 20), NO_ANSWER)  # its state twice a second, and after each change
        state = await work(link)
        return {"camera": device.name, "model": model, "time": datetime.now().astimezone().isoformat(timespec="seconds"), **state}


async def _record(link: _Link, start: bool) -> dict:
    before = await link.state()
    if start and before["mode"] in STILLS:
        raise ExperimentError(f"The camera is in {before['mode']} mode. Next: co osmo mode video, then co osmo record start")
    if start and before["recording"]:
        raise ExperimentError("The camera is recording already. Next: co osmo record stop")
    await link.send(RECORD, struct.pack("<IB4x", CAMERA, 0 if start else 1))
    after = await link.state(lambda state: state["recording"] == start, "start recording" if start else "stop recording")
    was = {"recorded_seconds": before["recorded_seconds"]} if before["recording"] else {"note": "The camera was not recording."}
    return after if start else {**after, **was}


async def _change_mode(link: _Link, name: str) -> dict:
    if (await link.state())["recording"]:
        raise ExperimentError("The camera is recording. Next: co osmo record stop")
    await link.send(MODE, struct.pack("<IB4s", CAMERA, MODES[name], b"\x01\x47\x39\x36"))  # the last four as in DJI's example
    return await link.state(lambda state: state["mode"] == name, f"change to {name}")


@osmo_app.command("find", epilog="Example: co osmo find")
def find(seconds: int = typer.Option(10, min=1, max=60, help="How long to listen")):
    """List the DJI cameras in reach, with their signal. It connects to none. Read-only."""
    emit({"cameras": [{"name": seen.local_name, "address": device.address, "signal_dbm": seen.rssi}
                      for device, seen in bluetooth(scan_for(seconds)) if _is_dji(seen)]})


@osmo_app.command("status", epilog="Example: co osmo status")
def status(camera: Optional[str] = NAME):
    """Show mode, whether it is recording, battery and space left. The first time, someone must allow this computer on the camera's screen. Read-only."""
    emit(bluetooth(_with_camera(camera, lambda link: link.state())))


@record_app.command("start", epilog="Example: co osmo record start")
def record_start(camera: Optional[str] = NAME):
    """Starts a video at once in the camera's present mode, and returns when the camera says that it records. It goes on after this command ends, until record stop. It records sound too."""
    emit(bluetooth(_with_camera(camera, lambda link: _record(link, True))))


@record_app.command("stop", epilog="Example: co osmo record stop")
def record_stop(camera: Optional[str] = NAME):
    """Stops the video, and returns when the camera says that it stopped."""
    emit(bluetooth(_with_camera(camera, lambda link: _record(link, False))))


@osmo_app.command("mode", epilog='Example: co osmo mode "slow motion"')
def mode(name: str = typer.Argument(..., help=f"One of: {', '.join(MODES)}. The 360 ones are for the Osmo 360"),
         camera: Optional[str] = NAME):
    """Changes the shooting mode at once, and shows the state after it."""
    if name.lower() not in MODES:
        raise ExperimentError(f"There is no mode {name}. Next: co osmo mode \"<one of: {', '.join(MODES)}>\"")
    emit(bluetooth(_with_camera(camera, lambda link: _change_mode(link, name.lower()))))
