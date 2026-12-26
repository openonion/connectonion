"""`co projector` (#4388), offline: a small PJLink projector on this computer, and what the commands say to it."""

import json
import socketserver
import threading
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, projector
from connectonion.cli.main import app

runner = CliRunner()
HERE = "127.0.0.1"
# What the projector sends, its password, and the MD5 of the two together, worked out with md5sum.
SALT, PASSWORD, ANSWER = "498e4a67", "secret1", "b82ef6f57c28fd3290e2c959cc8210aa"


@pytest.fixture
def room(monkeypatch):
    """A projector whose HDMI1 is number 32, as on one real Epson. room.said lists every order it got."""
    room = SimpleNamespace(power="0", input="32", mute="30", level="2", password=None, saved=None, said=[], greeting=None,
                           warm_after=2, lamps="1234 0", errors="000010")

    def answer(level, command, value):
        if level > room.level:
            return "ERR1"
        if value != "?" and command != "INNM":
            room.said.append(f"{command} {value}")
            if command == "POWR":
                if room.power in "23":
                    return "ERR3"
                room.power = {"1": "3", "0": "2"}[value]
            elif room.power != "1":
                return "ERR3"
            else:
                setattr(room, {"INPT": "input", "AVMT": "mute"}[command], value)
            return "OK"
        if command == "POWR" and room.power == "3":
            room.warm_after -= 1
            room.power = "3" if room.warm_after else "1"
        if command in ("INPT", "AVMT") and room.power != "1":
            return "ERR3"
        names = {"11": "Computer1", "32": "HDMI1", "33": "HDMI2"}
        return {"POWR": room.power, "INPT": room.input, "AVMT": room.mute, "CLSS": room.level, "INST": " ".join(names),
                "INNM": names.get(value[1:], "ERR2"), "LAMP": room.lamps, "ERST": room.errors, "NAME": "Room 3",
                "INF1": "EPSON", "INF2": "994F"}[command]

    class Line(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write((room.greeting or (f"PJLINK 1 {SALT}\r" if room.password else "PJLINK 0\r")).encode())
            signed, line = not room.password, b""
            while letter := self.rfile.read(1):
                line += letter
                if letter != b"\r":
                    continue
                text, line = line.decode().strip(), b""
                if not signed:
                    if text[:32] != ANSWER:
                        return self.wfile.write(b"PJLINK ERRA\r")
                    signed, text = True, text[32:]
                self.wfile.write(f"%{text[1:6]}={answer(text[1], text[2:6], text[7:])}\r".encode())

    server = socketserver.ThreadingTCPServer((HERE, 0), Line)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    monkeypatch.setattr(projector, "PORT", server.server_address[1])
    monkeypatch.setattr(projector.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: room.saved)
    yield room
    server.shutdown()
    server.server_close()


def data(*words):
    result = runner.invoke(app, ["projector", *words])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout.splitlines()[0])


def problem(*words):
    result = runner.invoke(app, ["projector", *words])
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_status_names_the_inputs_and_the_dirty_filter(room):
    room.power = "1"
    said = data("status", HERE)
    assert (said["power"], said["input"], said["muted"]) == ("on", "32 (HDMI1)", False)
    assert said["lamp_hours"] == [1234] and said["problems"] == {"filter": "warning"}
    assert said["model"] == "EPSON 994F"


def test_a_projector_that_is_off_has_no_input_to_report(room):
    said = data("status", HERE)
    assert (said["power"], said["input"], said["muted"]) == ("off", None, None)


def test_a_laser_projector_has_no_lamp_hours(room):
    room.lamps = "ERR1"
    assert data("status", HERE)["lamp_hours"] == []


def test_switching_waits_for_yes(room):
    preview = data("on", HERE, "--input", "HDMI1")
    assert preview["target"]["power_now"] == "off" and preview["body"] == {"input": "32"}
    data("off", HERE)
    data("mute", HERE)
    assert room.said == []


def test_the_input_is_changed_only_once_the_lamp_is_warm(room):
    room.warm_after = 3
    assert data("on", HERE, "--input", "hdmi 2", "--yes") == {"address": HERE, "power": "on", "input": "33"}
    assert room.said == ["POWR 1", "INPT 33"] and room.input == "33"


@pytest.mark.parametrize("greeting, last", [(None, "still warming up"), ("gone\r", "no longer answers")])
def test_a_projector_that_never_gets_warm_is_an_error_that_says_it_was_started(room, monkeypatch, greeting, last):
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(projector.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(projector.time, "sleep", lambda seconds: setattr(room, "greeting", greeting))
    room.warm_after = 99
    said = problem("on", HERE, "--input", "HDMI1", "--yes")
    assert "was told to start" in said and last in said
    assert room.said == ["POWR 1"]


def test_on_without_an_input_does_not_wait(room):
    room.warm_after = 9
    assert data("on", HERE, "--yes")["power"] == "warming"


def test_an_input_it_does_not_have_is_refused_before_anything_is_switched(room):
    assert "32 (HDMI1)" in problem("on", HERE, "--input", "VGA", "--yes")
    assert room.said == []


def test_an_older_projector_has_numbers_and_no_names(room):
    room.level = "1"
    assert "32 (digital 2)" in problem("on", HERE, "--input", "HDMI1", "--yes")
    assert data("on", HERE, "--input", "32", "--yes")["input"] == "32"


def test_a_cooling_projector_is_left_alone(room):
    room.power = "2"
    assert "cooling down" in problem("on", HERE, "--yes")
    assert data("off", HERE, "--yes")["power"] == "cooling"
    assert room.said == []


def test_a_projector_that_is_already_warming_up_is_not_told_twice(room):
    room.power = "3"
    assert data("on", HERE, "--input", "HDMI2", "--yes")["input"] == "33"
    assert room.said == ["INPT 33"]


def test_a_refused_order_says_why(room):
    room.power, room.warm_after = "3", 9
    assert "it is warming" in problem("off", HERE, "--yes")


def test_mute_hides_picture_and_sound_and_brings_them_back(room):
    room.power = "1"
    assert data("mute", HERE, "--yes")["muted"] is True and room.mute == "31"
    assert data("mute", HERE, "--off", "--yes")["muted"] is False and room.mute == "30"


def test_a_password_is_sent_as_a_digest_once(room):
    room.password = room.saved = PASSWORD
    assert data("status", HERE)["name"] == "Room 3"


def test_a_missing_and_a_wrong_password_say_so(room):
    room.password = PASSWORD
    assert "has a PJLink password" in problem("status", HERE)
    room.saved = "wrong-one"
    said = problem("status", HERE)
    assert "refused the password" in said and "wrong-one" not in said


def test_no_pjlink_and_a_wrong_password_read_differently(room, monkeypatch):
    room.greeting = "SSH-2.0-printer\r"
    assert "not as a projector with PJLink" in problem("status", HERE)
    monkeypatch.setattr(projector.socket, "create_connection", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError("refused")))
    assert "network menu" in problem("status", HERE)


@pytest.mark.parametrize("address", ["192.168.1.40:80", "http://192.168.1.40", "-h", ""])
def test_what_is_not_an_address_is_refused(address):
    assert "is not an address" in problem("status", "--", address)


@pytest.mark.parametrize("heard", [[], [(b"%2ACKN=e0:da:dc:00:00:01\r", ("192.168.1.40", 4352)), (b"%2SRCH\r", ("192.168.1.5", 4352))]])
def test_find_lists_who_answered_and_explains_silence(monkeypatch, heard):
    class Air:
        def __init__(self, *args): self.heard = list(heard)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def setsockopt(self, *args): pass
        def bind(self, address): pass
        def sendto(self, data, address): assert data == b"%2SRCH\r"
        def settimeout(self, seconds): pass

        def recvfrom(self, size):
            if self.heard:
                return self.heard.pop(0)
            raise TimeoutError

    monkeypatch.setattr(projector.socket, "socket", Air)
    said = data("find")
    assert [one["address"] for one in said["projectors"]] == (["192.168.1.40"] if heard else [])
    assert ("network menu" in said.get("note", "")) is not bool(heard)
