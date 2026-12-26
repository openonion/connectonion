"""Circuit boards (#4247): build, flash and read them, with Arduino's own arduino-cli and Espressif's own esptool."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

arduino_app = group(
    "arduino",
    "Arduino and other boards: build a sketch, put it on the board, read what the board prints.",
    "install Arduino's arduino-cli 1.x (brew install arduino-cli, or docs.arduino.cc/arduino-cli/installation), then the "
    "board's package once, such as arduino-cli core install arduino:avr. No account",
    "boards",
    writes="boards is read-only, build writes only build files, and flash previews until --yes.",
)
esp32_app = group(
    "esp32",
    "ESP32 boards: read which chip is plugged in, and put a finished firmware file on it.",
    "install Espressif's esptool 5 or later: pip install esptool. No account. To build a sketch for an ESP32, or to read "
    "what it prints, use co arduino",
    "info --port /dev/ttyUSB0",
    writes="info is read-only and flash previews until --yes.",
)

INSTALL = {"arduino-cli": "brew install arduino-cli, or see https://docs.arduino.cc/arduino-cli/installation",
           "esptool": "pip install esptool"}
OPENING = 2  # seconds arduino-cli takes to find and open a port
ESP32_INDEX = "https://espressif.github.io/arduino-esp32/package_esp32_index.json"
CHIPS = {0: "esp32", 2: "esp32s2", 5: "esp32c3", 9: "esp32s3", 12: "esp32c2", 13: "esp32c6", 16: "esp32h2", 18: "esp32p4",
         20: "esp32c61", 23: "esp32c5"}  # the number in every image header
PORT = typer.Option(..., "--port", "-p", help="The board's port, such as /dev/ttyACM0, /dev/cu.usbserial-0001 or COM3")
SKETCH = typer.Argument(..., help="Sketch folder: blink/ holding blink.ino")
REPLACED = ("The program on the board now is replaced, and co keeps no copy: its source is the way back. The new one starts "
            "at once and drives whatever is wired to the board.")


def _run(program: str, *args: str, seconds: int) -> subprocess.CompletedProcess:
    if not shutil.which(program):
        raise ExperimentError(f"{program} is not installed. Next: {INSTALL[program]}")
    try:
        return subprocess.run([program, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=seconds, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"{program} {args[0]} did not finish in {seconds} seconds and was stopped. Unplug the board, "
                              "plug it in again and repeat the command.") from None


def _arduino(*args: str, seconds: int = 60) -> dict:
    """arduino-cli's JSON answer. A failure is in it too, under "error"."""
    done = _run("arduino-cli", *args, "--json", seconds=seconds)
    try:
        return json.loads(done.stdout or done.stderr)  # a sketch it cannot open is reported on stderr
    except ValueError:
        raise ExperimentError(f"arduino-cli gave no JSON, so it may be older than 1.0: {done.stderr.strip()[-300:]}\n"
                              "Next: arduino-cli version") from None


def _ports() -> list:
    """What is plugged in. A board without its own USB chip does not say what it is, and then board is null. So it is when
    several boards share one USB number, or when the match is a family of chips, which arduino-cli marks as hidden."""
    ports = []
    for one in _arduino("board", "list").get("detected_ports") or []:
        matches, port = one.get("matching_boards") or [], one["port"]
        sure = len(matches) == 1 and not matches[0].get("is_hidden")
        ports.append({"port": port["address"], "board": matches[0].get("fqbn") if sure else None,
                      "name": " or ".join(match.get("name", "") for match in matches) or None, "kind": port.get("protocol_label")})
    return ports


def _existing_port(port: str) -> Optional[dict]:
    ports = _ports()
    known = next((one for one in ports if one["port"] == port), None)
    if not known and not Path(port).exists():  # a link such as /dev/serial/by-id/... works and is not listed
        there = ", ".join(f"{one['port']} ({one['name'] or one['kind']})" for one in ports) or "none, so check the cable"
        raise ExperimentError(f"There is no port {port}. Ports here now: {there}. Next: co arduino boards")
    return known


def _why(answer: dict) -> str:
    """The compiler's errors with file and line, or arduino-cli's own reason."""
    faults = (answer.get("builder_result") or {}).get("diagnostics") or []
    lines = [f"{one.get('file')}:{one.get('line')}: {one['message'].splitlines()[0]}" for one in faults
             if one.get("severity") in ("ERROR", "FATAL")]
    said = answer.get("compiler_err") or (answer.get("output") or {}).get("stderr") or ""
    return "\n".join(lines) or "\n".join([answer.get("error", ""), *said.strip().splitlines()[-4:]]).strip()


def _build(sketch: Path, board: str) -> dict:
    if not re.fullmatch(r"[\w.-]+(:[\w.-]+){2}(:.+)?", board):
        raise ExperimentError(f"{board} is not a full board name such as arduino:avr:uno. Next: arduino-cli board listall uno")
    answer = _arduino("compile", "--fqbn", board, str(sketch), seconds=900)
    if not answer.get("success"):
        why = _why(answer)
        package = ":".join(board.split(":")[:2])
        index = " --additional-urls " + ESP32_INDEX if package == "esp32:esp32" else ""
        next_step = (f"arduino-cli core install {package}{index}" if "not installed" in why else
                     f"arduino-cli board listall {package}" if "Invalid FQBN" in why else "fix the sketch and repeat the command")
        raise ExperimentError(f"The build failed.\n{why}\nNext: {next_step}")
    built = answer["builder_result"]
    sizes = {{"text": "program_bytes", "data": "memory_bytes"}.get(one["name"], one["name"]):
             {"used": one["size"], "of": one["max_size"]} for one in built.get("executable_sections_size") or []}
    return {"sketch": str(sketch), "board": board, **sizes, "files": built["build_path"]}


@arduino_app.command("boards", epilog="Example: co arduino boards")
def arduino_boards():
    """List what is plugged into this computer: port, and the board's full name when it says which one it is. Read-only."""
    ports = _ports()
    emit(ports)
    if any(not one["board"] for one in ports):
        typer.echo("A port without a board does not say what is on it. Read the label on it. "
                   "Next: arduino-cli board listall <word on the label>", err=True)


@arduino_app.command("build", epilog="Example: co arduino build ./blink --board arduino:avr:uno")
def arduino_build(
    sketch: Path = SKETCH,
    board: str = typer.Option(..., "--board", "-b", help="Full board name, such as arduino:avr:uno or esp32:esp32:esp32"),
):
    """Build a sketch and print its size and where the files are, or the compiler's errors with their lines. Writes only build files on this computer."""
    emit(_build(sketch, board))


@arduino_app.command("flash", epilog="Example: co arduino flash ./blink --port /dev/ttyACM0 --yes")
def arduino_flash(
    sketch: Path = SKETCH, port: str = PORT,
    board: Optional[str] = typer.Option(None, "--board", "-b", help="Full board name; needed when the port does not say it"),
    yes: bool = typer.Option(False, help="Replace the program on the board; otherwise build and preview"),
):
    """Build a sketch and put it on a board. Changes the board only with --yes, and replaces the program on it."""
    there = _existing_port(port)
    says = (there or {}).get("board")
    board = board or says
    if not board:
        raise ExperimentError(f"{port} does not say which board it is. Give its full name with --board, such as "
                              "arduino:avr:uno. Next: arduino-cli board listall <word on the board>")
    built = _build(sketch, board)
    other = {"port_says": says} if says and says.split(":")[:3] != board.split(":")[:3] else {}
    if not mutation(yes, "Replace the program on the board", built, {"board": board, "port": port, **other}, REPLACED):
        return
    answer = _arduino("upload", str(sketch), "--fqbn", board, "--port", port, "--input-dir", built["files"], seconds=600)
    if answer.get("error"):
        raise ExperimentError(f"The board did not take the program, and may now hold none.\n{_why(answer)}\nCheck that --board "
                              "is the board on this port and that no other program has the port open. Next: co arduino boards")
    now = (answer.get("updated_upload_port") or {}).get("address") or port  # it can come back as /dev/ttyACM1
    emit({"flashed": str(sketch), "board": board, "port": now, "next": f"co arduino read --port {now}"})


@arduino_app.command("read", epilog="Example: co arduino read --port /dev/ttyACM0 --seconds 10  |  co arduino read -p COM3 --baud 115200")
def arduino_read(
    port: str = PORT,
    seconds: int = typer.Option(10, "--seconds", min=1, max=600, help="Stop after this long"),
    baud: int = typer.Option(9600, "--baud", min=300, help="The speed in the sketch's Serial.begin(); on an ESP32 often 115200"),
):
    """Print what the board says, ESP32 boards too, and stop after --seconds. Starts the program again on most boards, because opening the port resets them."""
    _existing_port(port)
    with tempfile.TemporaryFile() as said, tempfile.TemporaryFile() as trouble:
        monitor = subprocess.Popen(["arduino-cli", "monitor", "--port", port, "--config", f"baudrate={baud}", "--quiet"],
                                   stdin=subprocess.PIPE, stdout=said, stderr=trouble)
        try:
            monitor.wait(timeout=seconds + OPENING)
            if not monitor.returncode:
                typer.echo("The port closed early: the board was unplugged or turned off.", err=True)
        except subprocess.TimeoutExpired:
            monitor.stdin.close()  # the end of its input is how arduino-cli closes the port and leaves
            monitor.wait(timeout=20)
        finally:
            monitor.kill()  # does nothing to one that has ended; one left behind would keep the port
        said.seek(0)
        trouble.seek(0)
        text, reason = (one.read().decode("utf-8", "replace") for one in (said, trouble))
    if monitor.returncode:
        raise ExperimentError(f"Could not read {port}: {(reason.strip().splitlines() or ['no reason given'])[-1]}. Another "
                              "program may have it open. Next: co arduino boards")
    print(text, end="" if text.endswith("\n") else "\n")
    if not text.strip() or text.count("\ufffd") > len(text) / 10:
        typer.echo(f"{'Unreadable text' if text.strip() else 'Nothing'} at {baud} baud: use the number in the sketch's "
                   f"Serial.begin(). Next: co arduino read --port {port} --baud 115200", err=True)


def _serial_ports() -> str:
    if sys.platform == "win32":
        return "see Ports (COM & LPT) in Device Manager"
    names = ("cu.*",) if sys.platform == "darwin" else ("ttyUSB*", "ttyACM*")
    return ", ".join(sorted(str(one) for name in names for one in Path("/dev").glob(name))) or "none, so check the cable"


def _esptool(port: str, *args: str, seconds: int) -> str:
    done = _run("esptool", "--port", port, *args, seconds=seconds)
    if done.returncode == 0:
        return done.stdout
    said = done.stdout + done.stderr
    reason = said.partition("error occurred:")[2].strip().split("\n")[0] or said.strip()[-300:]
    if "Could not open" in reason:
        raise ExperimentError(f"{reason} Ports here now: {_serial_ports()}. Next: co esp32 info --port <port>")
    more = ("The board may now hold no working program, so repeat the flash." if "Writing at" in said else
            "If it could not connect, hold the board's BOOT button while the command starts.")
    raise ExperimentError(f"esptool failed: {reason}\n{more} Next: co esp32 info --port {port}")


def _look_inside(firmware: Path) -> dict:
    """What the file is, for which chip, and its address. esptool writes an app to the wrong address, or one for another
    chip, reports it as verified, and the board stays dead. So both are read here, from the file itself."""
    with firmware.open("rb") as file:
        start = file.read(0x8002)
    whole = start[0x8000:] == b"\xaaP"  # a partition table where every ESP32 looks for it
    app = start[:1] == b"\xe9" and start[0x20:0x24] == bytes.fromhex("3254cdab")  # ESP-IDF's app description
    if not whole and not app:
        return {"is": "not a whole ESP32 image and not an app", "chip": None, "at": None}
    header = next((at for at in (0, 0x1000, 0x2000) if start[at:at + 1] == b"\xe9"), 0)
    chip = CHIPS.get(int.from_bytes(start[header + 12:header + 14], "little"))
    if whole:
        return {"is": "a whole image: bootloader, partition table and app", "chip": chip, "at": "0x0"}
    return {"is": "an app alone, which needs the bootloader already on the board", "chip": chip, "at": "0x10000"}


@esp32_app.command("info", epilog="Example: co esp32 info --port /dev/ttyUSB0")
def esp32_info(port: str = PORT):
    """Read which ESP32 chip is on a port: type, features, MAC address and flash size. Read-only, but restarts the program on it."""
    said = _esptool(port, "flash-id", seconds=90)
    emit({"port": port, **dict(re.findall(r"^(?!NOTE|WARNING)([A-Z][\w ]+):[ \t]+(.+?)\s*$", said, re.M))})


@esp32_app.command("flash", epilog="Example: co esp32 flash firmware.bin --port /dev/ttyUSB0 --yes")
def esp32_flash(
    firmware: Path = typer.Argument(..., help="A finished .bin file for this chip"), port: str = PORT,
    at: Optional[str] = typer.Option(None, "--at", help="Address on the chip, such as 0x10000; by default read from the file"),
    yes: bool = typer.Option(False, help="Replace the program on the board; otherwise preview"),
):
    """Put a finished firmware file on an ESP32 and check it. Changes the board only with --yes, and replaces the program on it."""
    if not firmware.is_file():
        raise ExperimentError(f"{firmware}: no such file. Next: check the path")
    if at and not re.fullmatch(r"0x[0-9a-fA-F]+", at):
        raise ExperimentError(f"--at {at} is not an address such as 0x10000. Next: co esp32 flash --help")
    found = _look_inside(firmware)
    where = at or found["at"]
    if not where:
        raise ExperimentError(f"{firmware.name} is {found['is']}, so its place on the chip is unknown. If its maker names an "
                              f"address, Next: co esp32 flash {firmware} --port {port} --at <address>")
    body = {"file": str(firmware), **found, "at": where, "bytes": firmware.stat().st_size}
    if not mutation(yes, "Replace the program on the board", body, {"port": port}, REPLACED):
        return
    chip = ["--chip", found["chip"]] if found["chip"] else []  # with it, esptool refuses any other chip
    said = _esptool(port, *chip, "write-flash", where, str(firmware), seconds=900)
    emit({"flashed": str(firmware), "at": where, "port": port, "verified": "Hash of data verified" in said,
          "next": f"co arduino read --port {port} --baud 115200"})
