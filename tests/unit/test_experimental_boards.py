"""`co arduino` and `co esp32` (#4247), offline: the answers below have the shape arduino-cli 1.6 and esptool 5.7 gave."""

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, boards
from connectonion.cli.main import app

runner = CliRunner()
UNO = "arduino:avr:uno"
CHIP = """esptool v5.7.0
Connected to ESP32 on /dev/ttyUSB0:
Chip type:          ESP32-D0WDQ6 (revision v1.0)
NOTE: something about the tool itself
MAC:                00:00:00:00:00:01
Detected flash size: 4MB
"""
REFUSED = "\nA fatal error occurred: This chip is ESP32, not ESP32-C3. Wrong chip argument?\n"


def built(**more):
    return {"success": True, "builder_result": {"build_path": "built-here", "executable_sections_size": [
        {"name": "text", "size": 2320, "max_size": 32256}, {"name": "data", "size": 214, "max_size": 2048}]}, **more}


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """A desk with an Uno and a board that does not say what it is. desk.calls holds the programs that were run."""
    uno, unknown = tmp_path / "ttyACM0", tmp_path / "ttyUSB0"
    for port in (uno, unknown):
        port.touch()
    desk = SimpleNamespace(uno=str(uno), unknown=str(unknown), calls=[], here=True, answers={
        "board": {"detected_ports": [
            {"port": {"address": str(uno), "protocol_label": "Serial Port (USB)"},
             "matching_boards": [{"name": "Arduino Uno", "fqbn": UNO}]},
            {"port": {"address": str(unknown), "protocol_label": "Serial Port (USB)"}}]},
        "compile": built(), "upload": {"stdout": "", "updated_upload_port": {"address": str(uno)}},
        "flash-id": CHIP, "write-flash": CHIP + "Writing at 0x00010000\nHash of data verified.\n"})

    def run(command, **kwargs):
        desk.calls.append(command)
        name = next(word for word in command if word in desk.answers)
        answer = desk.answers[name]
        if isinstance(answer, Exception):
            raise answer
        out = answer if isinstance(answer, str) else json.dumps(answer)
        failed = "error" in out if isinstance(answer, dict) else "fatal error" in out
        return subprocess.CompletedProcess(command, int(failed), out, "")

    monkeypatch.setattr(boards.subprocess, "run", run)
    monkeypatch.setattr(boards.shutil, "which", lambda name: name if desk.here else None)
    return desk


def co(*args):
    result = runner.invoke(app, [str(arg) for arg in args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, [str(arg) for arg in args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def ran(desk, word):
    return [call for call in desk.calls if word in call]


def firmware(path, *, whole=False, chip=0, header=0):
    content = bytearray(b"\xff" * 0x8100)
    content[header:header + 14] = b"\xe9" + bytes(11) + chip.to_bytes(2, "little")
    if whole:
        content[0x8000:0x8002] = b"\xaaP"
    else:
        content[0x20:0x24] = bytes.fromhex("3254cdab")
    path.write_bytes(content)
    return path


def test_a_board_that_does_not_say_what_it_is_has_no_name_and_a_next_step(desk):
    result = co("arduino", "boards")
    known, unknown = json.loads(result.stdout)
    assert (known["port"], known["board"]) == (desk.uno, UNO)
    assert unknown["board"] is None
    assert "arduino-cli board listall" in result.stderr


def test_a_missing_program_says_how_to_install_it(desk):
    desk.here = False
    assert "brew install arduino-cli" in failure("arduino", "boards")
    assert "pip install esptool" in failure("esp32", "info", "--port", desk.uno)


def test_build_prints_how_much_of_the_board_the_sketch_fills(desk):
    answer = json.loads(co("arduino", "build", "blink", "--board", UNO).stdout)
    assert answer["program_bytes"] == {"used": 2320, "of": 32256}
    assert answer["memory_bytes"] == {"used": 214, "of": 2048}


def test_a_compiler_error_comes_back_with_its_file_and_line(desk):
    fault = {"severity": "ERROR", "file": "blink.ino", "line": 3, "message": "'cont' was not declared\n  void loop()"}
    desk.answers["compile"] = {"success": False, "error": "exit status 1", "builder_result": {"diagnostics": [fault]}}
    said = failure("arduino", "build", "blink", "--board", UNO)
    assert "blink.ino:3: 'cont' was not declared" in said and "void loop" not in said


def test_a_board_whose_package_is_missing_names_the_command_that_installs_it(desk):
    desk.answers["compile"] = {"success": False, "error": "Platform 'esp32:esp32' not found: platform not installed"}
    said = failure("arduino", "build", "blink", "--board", "esp32:esp32:esp32")
    assert "arduino-cli core install esp32:esp32 --additional-urls https://" in said


def test_a_short_board_name_is_refused_before_anything_runs(desk):
    assert "arduino-cli board listall uno" in failure("arduino", "build", "blink", "--board", "uno")
    assert desk.calls == []


def test_flash_without_yes_builds_but_does_not_touch_the_board(desk):
    preview = json.loads(co("arduino", "flash", "blink", "--port", desk.uno).stdout)
    assert preview["target"] == {"board": UNO, "port": desk.uno}
    assert "replaced" in preview["note"]
    assert ran(desk, "compile") and not ran(desk, "upload")


def test_the_preview_shows_when_the_port_holds_another_board_than_the_one_named(desk):
    preview = json.loads(co("arduino", "flash", "blink", "--port", desk.uno, "--board", "arduino:avr:mega").stdout)
    assert preview["target"] == {"board": "arduino:avr:mega", "port": desk.uno, "port_says": UNO}
    same = json.loads(co("arduino", "flash", "blink", "--port", desk.uno, "--board", UNO + ":speed=16").stdout)
    assert "port_says" not in same["target"]


@pytest.mark.parametrize("matches, name", [
    ([{"name": "Board A", "fqbn": "x:y:a"}, {"name": "Board B", "fqbn": "x:y:b"}], "Board A or Board B"),
    ([{"name": "ESP32 Family Device", "fqbn": "esp32:esp32:esp32_family", "is_hidden": True}], "ESP32 Family Device")])
def test_a_port_that_fits_several_boards_is_never_flashed_as_the_first_of_them(desk, matches, name):
    desk.answers["board"]["detected_ports"][1]["matching_boards"] = matches
    unknown = json.loads(co("arduino", "boards").stdout)[1]
    assert (unknown["board"], unknown["name"]) == (None, name)
    assert "--board" in failure("arduino", "flash", "blink", "--port", desk.unknown, "--yes")
    assert not ran(desk, "upload")


def test_flash_uploads_what_was_built_and_says_how_to_read_it(desk):
    desk.answers["upload"]["updated_upload_port"]["address"] = "ttyACM1"
    answer = json.loads(co("arduino", "flash", "blink", "--port", desk.uno, "--yes").stdout)
    assert "built-here" in ran(desk, "upload")[0]
    assert answer["next"] == "co arduino read --port ttyACM1"


def test_flash_asks_for_the_board_when_the_port_does_not_say_it(desk):
    assert "--board" in failure("arduino", "flash", "blink", "--port", desk.unknown, "--yes")
    assert not ran(desk, "upload")


def test_a_sketch_that_does_not_build_never_reaches_the_board(desk):
    desk.answers["compile"] = {"success": False, "error": "exit status 1"}
    failure("arduino", "flash", "blink", "--port", desk.uno, "--yes")
    assert not ran(desk, "upload")


def test_a_failed_upload_is_an_error_with_the_uploaders_reason(desk):
    desk.answers["upload"] = {"error": "Failed uploading", "output": {"stderr": "programmer is not responding"}}
    assert "programmer is not responding" in failure("arduino", "flash", "blink", "--port", desk.uno, "--yes")


@pytest.mark.parametrize("command", [["flash", "blink", "--yes"], ["read"]])
def test_a_wrong_port_lists_the_ports_that_exist(desk, command):
    said = failure("arduino", *command, "--port", "ttyACM9")
    assert desk.uno in said and "Arduino Uno" in said and desk.unknown in said


def monitor(monkeypatch, program):
    """Read from a small program in place of arduino-cli monitor."""
    real = subprocess.Popen
    monkeypatch.setattr(boards, "OPENING", 0)
    monkeypatch.setattr(boards.subprocess, "Popen", lambda command, **kwargs: real([sys.executable, "-c", program], **kwargs))


def test_read_stops_at_its_time_limit_and_keeps_what_was_said(desk, monkeypatch):
    monitor(monkeypatch, "import sys; print('count 1', flush=True); sys.stdin.read()")
    monkeypatch.setattr(boards, "OPENING", 2)
    result = co("arduino", "read", "--port", desk.uno, "--seconds", "1")
    assert result.stdout.startswith("count 1\n")
    assert "closed early" not in result.stderr


def test_read_says_when_the_board_went_away(desk, monkeypatch):
    monitor(monkeypatch, "print('count 1')")
    assert "closed early" in co("arduino", "read", "--port", desk.uno, "--seconds", "50").stderr


def test_text_at_the_wrong_speed_points_to_the_baud_rate(desk, monkeypatch):
    monitor(monkeypatch, "import sys; sys.stdout.buffer.write(bytes([255, 254, 129] * 9))")
    assert "--baud 115200" in co("arduino", "read", "--port", desk.uno, "--seconds", "50").stderr


def test_a_port_that_cannot_be_opened_is_an_error(desk, monkeypatch):
    monitor(monkeypatch, "import sys; sys.exit('Port monitor error: Serial port busy')")
    assert "Serial port busy" in failure("arduino", "read", "--port", desk.uno, "--seconds", "50")


def test_info_reads_the_chip_and_leaves_the_tools_notes_out(desk):
    answer = json.loads(co("esp32", "info", "--port", desk.unknown).stdout)
    assert answer["Chip type"] == "ESP32-D0WDQ6 (revision v1.0)"
    assert answer["MAC"] == "00:00:00:00:00:01"
    assert "NOTE" not in answer


@pytest.mark.parametrize("whole, header, at", [(False, 0, "0x10000"), (True, 0, "0x0"), (True, 0x1000, "0x0")])
def test_the_file_decides_its_address_and_its_chip(desk, tmp_path, whole, header, at):
    file = firmware(tmp_path / "firmware.bin", whole=whole, chip=9, header=header)
    preview = json.loads(co("esp32", "flash", file, "--port", desk.unknown).stdout)
    assert (preview["body"]["at"], preview["body"]["chip"]) == (at, "esp32s3")
    assert desk.calls == []


def test_flash_names_the_chip_so_that_another_one_is_refused(desk, tmp_path):
    file = firmware(tmp_path / "firmware.bin", chip=5)
    assert json.loads(co("esp32", "flash", file, "--port", desk.unknown, "--yes").stdout)["verified"] is True
    call = desk.calls[0]
    assert call[call.index("--chip") + 1] == "esp32c3"
    assert call[-2:] == ["0x10000", str(file)]
    desk.answers["write-flash"] = REFUSED
    assert "This chip is ESP32, not ESP32-C3" in failure("esp32", "flash", file, "--port", desk.unknown, "--yes")


def test_a_flash_that_was_cut_short_says_the_board_may_be_empty(desk, tmp_path):
    desk.answers["write-flash"] = "Writing at 0x00010000\nA fatal error occurred: The port is gone"
    file = firmware(tmp_path / "firmware.bin")
    assert "no working program" in failure("esp32", "flash", file, "--port", desk.unknown, "--yes")


def test_a_file_of_an_unknown_kind_needs_an_address(desk, tmp_path):
    file = tmp_path / "notes.txt"
    file.write_text("hello")
    assert "--at" in failure("esp32", "flash", file, "--port", desk.unknown, "--yes")
    assert "0x10000" in failure("esp32", "flash", file, "--port", desk.unknown, "--at", "1000", "--yes")
    assert desk.calls == []
    co("esp32", "flash", file, "--port", desk.unknown, "--at", "0x1000", "--yes")
    assert desk.calls[0][-2:] == ["0x1000", str(file)]


def test_a_tool_that_hangs_is_stopped_with_a_next_step(desk):
    desk.answers["flash-id"] = subprocess.TimeoutExpired("esptool", 90)
    assert "plug it in again" in failure("esp32", "info", "--port", desk.unknown)
