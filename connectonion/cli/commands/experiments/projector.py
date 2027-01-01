"""Projectors (#4388) over PJLink, the open standard that Epson, Panasonic, Fujifilm, Canon and others share: short text
messages on port 4352 of the local network. https://pjlink.jbmia.or.jp/english/"""

import hashlib
import re
import socket
import time
from contextlib import contextmanager
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

projector_app = group(
    "projector",
    "Projectors in a meeting room: on, off, input, mute, lamp hours. PJLink, on the local network.",
    "none for most rooms. PJLink often has to be switched on in the projector's own network menu, and so does the network "
    "in standby. If it has a PJLink password, co env set PJLINK_PASSWORD <password> --secret",
    "status 192.168.1.40",
    writes="on, off and mute change a projector only with --yes. The rest is Read-only.",
)

PORT = 4352
POWER = {"0": "off", "1": "on", "2": "cooling", "3": "warming"}
KINDS = {"1": "rgb", "2": "video", "3": "digital", "4": "storage", "5": "network", "6": "internal"}
PARTS = ("fan", "lamp", "temperature", "cover", "filter", "other")
LEVELS = {"1": "warning", "2": "error"}
ADDRESS = typer.Argument(..., help="The projector's address, as in co projector find")
YES = typer.Option(False, help="Do it; otherwise preview")


@contextmanager
def _projector(address: str):
    """A signed-in line to one projector. It gives say(command), which returns the answer after the = sign."""
    from ....environment import load_environment, setting

    load_environment()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", address):
        raise ExperimentError(f"{address} is not an address such as 192.168.1.40. Next: co projector find")
    try:
        with socket.create_connection((address, PORT), timeout=8) as line, \
                line.makefile("r", encoding="utf-8", errors="replace", newline="\r") as answers:
            hello = re.fullmatch(r"PJLINK (?:0|1 (\w+))\s*", answers.readline())
            if not hello:
                raise ExperimentError(f"Something answers at {address}, but not as a projector with PJLink. Next: "
                                      "co projector find")
            digest = [_digest(hello[1], setting("PJLINK_PASSWORD"))] if hello[1] else []

            def say(command: str, level: int = 1) -> str:
                line.sendall(f"{digest.pop() if digest else ''}%{level}{command}\r".encode())
                answer = answers.readline().strip()
                if answer == "PJLINK ERRA":
                    raise ExperimentError(f"The projector at {address} refused the password, or it wants the newer "
                                          "sign-in of 2024, which is not supported yet. Next: "
                                          "co env set PJLINK_PASSWORD <password> --secret")
                if not answer:
                    raise ConnectionError("it hung up")
                return answer.partition("=")[2]

            yield say
    except OSError as error:
        raise ExperimentError(f"No PJLink answer from {address} ({error}). The projector may have no power or no network in "
                              "standby, PJLink may be off in its network menu, or it is a model without PJLink. Next: "
                              "check that menu, then co projector find") from None


def _digest(salt: str, password: Optional[str]) -> str:
    if not password:
        raise ExperimentError("This projector has a PJLink password. Next: co env set PJLINK_PASSWORD <password> --secret")
    return hashlib.md5((salt + password).encode(), usedforsecurity=False).hexdigest()


def _known(answer: str) -> Optional[str]:
    """None for the standard's four error answers: ERR1 not supported, ERR2 wrong value, ERR3 not now, ERR4 broken."""
    return None if not answer or re.fullmatch(r"ERR\d", answer) else answer


def _inputs(say) -> dict:
    """{code: name}. The names come from the projector when it speaks class 2 of the standard. The code alone says little:
    one Epson has HDMI1 on 32."""
    named = _known(say("CLSS ?")) == "2"
    codes = (_known(say("INST ?", 2 if named else 1)) or "").split()
    return {code: (_known(say(f"INNM ?{code}", 2)) if named else None) or f"{KINDS.get(code[0], 'other')} {code[1:]}"
            for code in codes}


def _code(wanted: str, inputs: dict) -> str:
    def plain(text):
        return re.sub(r"[\W_]", "", text).casefold()

    found = [code for code, name in inputs.items() if plain(wanted) in (plain(code), plain(name))]
    if len(found) != 1:
        choices = ", ".join(f"{code} ({name})" for code, name in inputs.items()) or "unknown while it is off"
        raise ExperimentError(f"No single input is called {wanted}. This projector's inputs: {choices}. "
                              "Next: repeat with --input <number>")
    return found[0]


def _order(say, address: str, command: str, what: str, level: int = 1) -> None:
    answer = say(command, level)
    if answer != "OK":
        reason = {"ERR1": "it does not support this", "ERR2": "it has no such setting", "ERR4": "it reports a failure",
                  "ERR3": f"it is {POWER.get(say('POWR ?'), 'busy')}"}.get(answer, f"it said {answer}")
        raise ExperimentError(f"The projector did not {what}: {reason}. Next: co projector status {address}")


@projector_app.command("find", epilog="Example: co projector find")
def find(seconds: int = typer.Option(11, min=1, max=30, help="How long to listen. The standard lets a projector wait up to 10 seconds")):
    """List projectors on this network that answer PJLink's search. Older ones (class 1) never do. In a shared building some may not be yours. Read-only."""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as air:
        try:
            air.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            air.bind(("", PORT))  # so that an answer to this port arrives too
            air.sendto(b"%2SRCH\r", ("255.255.255.255", PORT))
        except OSError as error:
            raise ExperimentError(f"Cannot search this network ({error}). Next: co projector status <address>") from None
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            air.settimeout(left)
            try:
                data, (address, _) = air.recvfrom(200)
            except TimeoutError:
                break
            if data.upper().startswith(b"%2ACKN="):
                found[address] = data[7:].decode("ascii", "replace").strip()
    answer = {"projectors": [{"address": address, "mac": mac} for address, mac in sorted(found.items())]}
    emit(answer if found else {**answer, "note": "None answered. Older projectors never answer a search: look for the address "
                                                 "in the projector's network menu, then co projector status <address>"})


@projector_app.command("status", epilog="Example: co projector status 192.168.1.40")
def status(address: str = ADDRESS):
    """Read a projector's power, input, mute, lamp hours, warnings and list of inputs. Input and mute are null while it is off. Read-only."""
    with _projector(address) as say:
        power, inputs = say("POWR ?"), _inputs(say)
        source, mute, lamps = _known(say("INPT ?")), _known(say("AVMT ?")), (_known(say("LAMP ?")) or "").split()
        errors = _known(say("ERST ?")) or ""
        emit({"name": _known(say("NAME ?")), "model": " ".join(filter(None, (_known(say(f"INF{n} ?")) for n in (1, 2)))),
              "power": POWER.get(power, power), "input": source and f"{source} ({inputs.get(source, 'unknown')})",
              "muted": mute and mute in ("31", "11"), "lamp_hours": [int(hours) for hours in lamps[::2]],
              "problems": {part: LEVELS[level] for part, level in zip(PARTS, errors) if level in LEVELS}, "inputs": inputs})


def _wait_until_on(address: str, seconds: int = 120) -> None:
    """In the first seconds after power-on a projector may drop or ignore a line, so each look uses a new one."""
    end, last = time.monotonic() + seconds, "it is still warming up"
    while time.monotonic() < end:
        time.sleep(2)
        try:
            with _projector(address) as say:
                if say("POWR ?") == "1":
                    return
        except ExperimentError:
            last = "it no longer answers"
    raise ExperimentError(f"The projector was told to start, and {seconds} seconds later {last}. Its input was not changed. "
                          f"Next: co projector status {address}")


@projector_app.command("on", epilog="Example: co projector on 192.168.1.40 --input HDMI1 --yes")
def on(address: str = ADDRESS,
       source: Optional[str] = typer.Option(None, "--input", help="Input to show, by name or number from status. Waits until the lamp is warm"),
       yes: bool = YES):
    """Switch a projector on, and with --input show that input. Changes it only with --yes; otherwise previews."""
    with _projector(address) as say:
        power = POWER.get(say("POWR ?"))
        code = _code(source, _inputs(say)) if source else None
        if power == "cooling":
            raise ExperimentError("The projector is cooling down and cannot start until it has finished, which can take a "
                                  f"few minutes. Next: co projector status {address}")
        if not mutation(yes, "Switch the projector on", {"input": code}, target={"address": address, "power_now": power},
                        note="It lights up the room it is in, and whatever is on that input shows on the wall. Stop it with "
                             f"co projector off {address} --yes."):
            return
        if power not in ("on", "warming"):
            _order(say, address, "POWR 1", "start")
    if code:
        _wait_until_on(address)
    with _projector(address) as say:
        if code:
            _order(say, address, f"INPT {code}", "change its input", 2 if _known(say("CLSS ?")) == "2" else 1)
        emit({"address": address, "power": POWER.get(say("POWR ?")), "input": code})


@projector_app.command("off", epilog="Example: co projector off 192.168.1.40 --yes")
def off(address: str = ADDRESS, yes: bool = YES):
    """Switch a projector off. It then cools down for a while. Changes it only with --yes; otherwise previews."""
    with _projector(address) as say:
        power = POWER.get(say("POWR ?"))
        if mutation(yes, "Switch the projector off", {}, target={"address": address, "power_now": power},
                    note="Somebody may be using it. It cannot start again until it has cooled down, which can take a few minutes."):
            if power not in ("off", "cooling"):
                _order(say, address, "POWR 0", "stop")
            emit({"address": address, "power": POWER.get(say("POWR ?"))})


@projector_app.command("mute", epilog="Example: co projector mute 192.168.1.40 --yes")
def mute(address: str = ADDRESS, off: bool = typer.Option(False, "--off", help="Bring picture and sound back"), yes: bool = YES):
    """Hide the picture and the sound while the lamp stays on, or bring them back with --off. Changes it only with --yes; otherwise previews."""
    with _projector(address) as say:
        if mutation(yes, "Bring picture and sound back" if off else "Hide picture and sound", {}, target={"address": address},
                    note=f"Undo it with co projector mute {address} {'' if off else '--off '}--yes."):
            _order(say, address, "AVMT 30" if off else "AVMT 31", "do that")
            emit({"address": address, "muted": not off})
