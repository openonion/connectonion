"""co osmo (#4223) with a fake adapter and a camera in memory that follows DJI's protocol document: no radio."""

import asyncio
import json
import struct
from types import SimpleNamespace

import bleak
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, osmo
from connectonion.cli.main import app

DJI = {0x08AA: bytes.fromhex("1200fa00")}


def seen(name, rssi=-50, maker=DJI):
    return SimpleNamespace(local_name=name, rssi=rssi, manufacturer_data=maker, service_uuids=[], service_data={})


class Camera:
    """One client's view of the camera. It sends in pieces of 20 bytes, mixed with the frames DJI says to skip."""

    around, asked, state, known = [], [], {}, set()
    says_no = refuses = silent = stuck = False
    model, services = 0xFF440000, SimpleNamespace(get_characteristic=lambda uuid: uuid)

    def __init__(self, device):
        self.device = device

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def start_notify(self, _, callback):
        self.callback = callback

    def say(self, command, payload, seq, kind):
        self.callback(None, bytearray(b"\x55\x0e\x04"))
        data = osmo._frame(command, payload, seq, kind)
        for at in range(0, len(data), 20):
            self.callback(None, bytearray(data[at:at + 20]))

    def push(self):
        one = {"mode": 1, "status": 1, "seconds": 0, "heat": 0, **self.state}
        self.say(osmo.STATE, struct.pack("<BBBBBHBBHHHIIIBBBBIHB", one["mode"], one["status"], 16, 6, 3, one["seconds"], 0, 0, 0,
                                         0, 0, 58000, 9000, 5400, 0, 0, 1, one["heat"], 0, 0, 77), 900, 0)

    async def write_gatt_char(self, _, data):
        command, is_answer, seq, payload = osmo._parse(bytes(data))
        self.asked.append((command, payload))
        if command == osmo.CONNECT and not is_answer:
            self.known.add(payload[5:11])
            self.say(command, struct.pack("<IB4x", self.model, 0), seq, osmo.IS_ANSWER)
            if not self.stuck:
                self.say(command, struct.pack("<IB16sIBBH4x", self.model, 6, b"", 0, 0, 2, self.says_no), 7, 2)
        elif command == osmo.SUBSCRIBE:
            self.push()
        elif command in (osmo.RECORD, osmo.MODE):
            if not self.silent:
                self.say(command, bytes([2 * self.refuses]) + bytes(4), seq, osmo.IS_ANSWER)
            self.push()  # the old state once more, before the camera has changed
            if not self.refuses:
                self.state.update({"mode": payload[4]} if command == osmo.MODE else {"status": 3 if payload[4] == 0 else 1})
                self.push()


@pytest.fixture
def camera(monkeypatch, tmp_path):
    for name, value in {"around": [("D0:01", seen("OsmoAction5Pro"))], "asked": [], "state": {}, "known": set()}.items():
        monkeypatch.setattr(Camera, name, value)

    class Scanner:
        @staticmethod
        async def discover(timeout, return_adv):
            return {address: (SimpleNamespace(address=address, name=what.local_name), what) for address, what in Camera.around}

        @staticmethod
        async def find_device_by_filter(fits, timeout):
            found = (await Scanner.discover(timeout, True)).values()
            return next((device for device, what in found if fits(device, what)), None)

    monkeypatch.setattr(bleak, "BleakScanner", Scanner)
    monkeypatch.setattr(bleak, "BleakClient", Camera)
    monkeypatch.setattr("connectonion.environment.global_config_dir", lambda: tmp_path / "co")
    return Camera


def run(*args):
    result = CliRunner().invoke(app, ["osmo", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout.splitlines()[0])


def failure(*args):
    error = CliRunner().invoke(app, ["osmo", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def sent(camera, command):
    return [payload for one, payload in camera.asked if one == command]


def test_a_frame_is_byte_for_byte_the_one_in_the_makers_document():
    payload = struct.pack("<IB4s", osmo.CAMERA, osmo.MODES["hyperlapse"], b"\x01\x47\x39\x36")
    expected = "aa1b000100000000050057ee1d04000033ff0a01473936f4fae1d0"
    assert osmo._frame(osmo.MODE, payload, 5, 1).hex() == expected
    assert osmo._parse(bytes.fromhex(expected)) == (osmo.MODE, False, 5, payload)


@pytest.mark.parametrize("at", [5, 20])
def test_a_frame_with_one_wrong_byte_is_dropped(at):
    data = bytearray.fromhex("aa1b000100000000050057ee1d04000033ff0a01473936f4fae1d0")
    data[at] ^= 1
    assert osmo._parse(bytes(data)) is None


def test_find_lists_cameras_and_nothing_else(camera):
    camera.around += [("B1", seen("Robin's phone", maker={76: b"\x10\x05"})), ("B2", seen(None, maker={}))]
    assert run("find") == {"cameras": [{"name": "OsmoAction5Pro", "address": "D0:01", "signal_dbm": -50}]}
    assert camera.asked == []


def test_status_reads_the_state_through_pieces_and_foreign_frames(camera):
    said = run("status")
    assert (said["camera"], said["model"], said["mode"]) == ("OsmoAction5Pro", "Osmo Action 5 Pro", "video")
    assert (said["resolution"], said["frames_per_second"], said["battery_percent"], said["free_gb"]) == ("4K 16:9", 60, 77, 58.0)
    assert said["video_minutes_left"] == 90 and said["recording"] is False


def test_the_camera_meets_the_same_remote_every_time(camera):
    run("status")
    run("status")
    assert len(camera.known) == 1


def test_a_yes_is_confirmed_to_the_camera_with_its_own_number(camera):
    run("status")
    first, answer = sent(camera, osmo.CONNECT)
    assert first[26] == 0 and answer[4] == 0


def test_record_start_returns_the_changed_state_and_not_the_old_one(camera):
    assert run("record", "start")["recording"] is True
    assert sent(camera, osmo.RECORD)[0][4] == 0
    assert "recording already" in failure("record", "start") and len(sent(camera, osmo.RECORD)) == 1


def test_a_camera_that_acts_without_answering_has_succeeded(camera, monkeypatch):
    monkeypatch.setattr(camera, "silent", True)
    assert run("mode", "Slow Motion")["mode"] == "slow motion"


def test_record_stop_tells_how_long_the_video_was(camera):
    camera.state.update(status=3, seconds=83)
    assert run("record", "stop")["recorded_seconds"] == 83
    assert "not recording" in run("record", "stop")["note"]


def test_recording_in_photo_mode_names_the_mode_to_choose(camera):
    camera.state["mode"] = 5
    assert "co osmo mode video" in failure("record", "start") and sent(camera, osmo.RECORD) == []


def test_the_mode_stays_while_it_records(camera):
    camera.state["status"] = 3
    assert "record stop" in failure("mode", "photo") and sent(camera, osmo.MODE) == []


def test_a_refusal_is_an_error_at_once(camera, monkeypatch):
    monkeypatch.setattr(camera, "refuses", True)
    assert "refused to start recording (code 02)" in failure("record", "start")


def test_an_unknown_mode_is_refused_before_the_radio_is_used(camera):
    assert "slow motion" in failure("mode", "fast") and camera.asked == []


def test_a_no_on_the_cameras_screen_is_told(camera, monkeypatch):
    monkeypatch.setattr(camera, "says_no", True)
    assert "declined" in failure("status") and sent(camera, osmo.SUBSCRIBE) == []


def test_nobody_at_the_camera_ends_with_what_to_do(camera, monkeypatch):
    monkeypatch.setattr(camera, "stuck", True)
    real = asyncio.timeout
    monkeypatch.setattr(osmo.asyncio, "timeout", lambda seconds: real(seconds / 1000))
    assert "Nobody allowed the connection" in failure("status")


def test_several_cameras_are_named_and_one_is_chosen(camera):
    camera.around.append(("D0:02", seen("OsmoAction4")))
    assert "OsmoAction5Pro (D0:01), OsmoAction4 (D0:02)" in failure("status")
    assert run("status", "--camera", "osmoaction4")["camera"] == "OsmoAction4"
    assert run("status", "--camera", "d0:01")["camera"] == "OsmoAction5Pro"


def test_no_camera_says_what_may_be_wrong(camera):
    camera.around.clear()
    assert "Wireless Connection" in failure("status") and "camera Mine" in failure("status", "--camera", "Mine")


def test_a_dji_device_without_the_remote_control_service_is_no_traceback(camera, monkeypatch):
    monkeypatch.setattr(camera, "services", SimpleNamespace(get_characteristic=lambda uuid: None))
    assert "does not take DJI's remote control commands" in failure("status")


def test_the_360_modes_do_not_get_a_made_up_resolution(camera):
    camera.state["mode"] = 0x38
    said = run("status")
    assert said["mode"] == "360 video" and "resolution" not in said
