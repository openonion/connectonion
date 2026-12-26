"""co mesh (#4283): text messages over Meshtastic radios, with no phone network and no internet.

The meshtastic package is GPL-3.0, so it is not included here: mesh_side.py runs in the Python where the user
installed it. The radio itself is the inbox. It keeps what arrives while no program is connected.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import typer

from .api import ExperimentError, emit, group, mutation

MOST_BYTES = 200  # the Meshtastic apps' own limit; a radio packet holds little more
SLOW = 90         # seconds a radio may take to connect and hand over what it knows
EVERYONE = "^all"

mesh_app = group(
    "mesh",
    "Meshtastic radios: send and receive text messages with no phone network and no internet.",
    "pip install meshtastic, plug the radio in by USB, and set its region in the Meshtastic app. For a radio on the home "
    "network: co env set MESH_RADIO 192.168.1.20. By Bluetooth: co env set MESH_RADIO ble:<name>. Close the Meshtastic "
    "app first, because a radio serves one program at a time",
    "nodes",
    writes="send previews until --yes. The rest are Read-only.",
)

SECONDS = typer.Option(60, "--seconds", min=1, max=3600, help="How long to wait for a message")


def _python() -> str:
    """The Python that has the meshtastic package: co's own, or the one its program was installed with."""
    if importlib.util.find_spec("meshtastic"):
        return sys.executable
    program = shutil.which("meshtastic")
    found = re.search(rb"/[^\s'\"]*python[\d.]*", Path(program).read_bytes()[:500]) if program else None
    if not found:
        raise ExperimentError("The meshtastic package was not found. Next: pip install meshtastic, in the Python that runs this command")
    return os.fsdecode(found[0])


def _start(ask: dict) -> subprocess.Popen:
    from ....environment import load_environment, setting

    load_environment()
    side = Path(__file__).with_name("mesh_side.py").read_text(encoding="utf-8")
    process = subprocess.Popen(
        [_python(), "-c", side], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", env={**os.environ, "PYTHONSAFEPATH": "1", "PYTHONUTF8": "1"},
        start_new_session=True)  # it must say goodbye to the radio even when this command is killed
    process.stdin.write(json.dumps({"radio": setting("MESH_RADIO") or "usb", **ask}) + "\n")
    process.stdin.flush()
    return process


def _answers(process: subprocess.Popen):
    """The JSON the radio's side prints, line by line. Anything else it printed is the reason when it fails."""
    other = ["it did not answer"]
    for line in process.stdout:
        if line.startswith("{"):
            yield json.loads(line)
        elif line.strip():
            other.append(line.strip())
    if process.wait():
        raise ExperimentError(f"The radio could not be used: {other[-1][:300]} Next: check that it is on, that MESH_RADIO "
                              "names it, and that no other program is connected to it, then co mesh nodes")


def _ask(seconds: float = 0, **ask) -> dict:
    """One request to the radio. Messages that were waiting on it always come along."""
    process = _start({"seconds": seconds, **ask})
    patience = threading.Timer(seconds + SLOW, process.kill)
    patience.start()
    answer = {"messages": []}
    try:
        for line in _answers(process):
            answer["messages"] += [line.pop("message")] if "message" in line else []
            answer.update(line)
    except ExperimentError:
        if "sent" not in answer:  # a message that went out must not look as if it had not
            _hand_over(answer["messages"])
            raise
    finally:
        patience.cancel()
    return answer


def _hand_over(messages: list) -> None:
    """Print the messages that came along before an error does: the radio gives each one only once."""
    if messages:
        emit({"messages": messages})


def _outcome(sent: dict, everyone: bool) -> dict:
    """What a radio's answer means. It repeats a message by itself, and then reports what it heard back."""
    problem = sent["problem"]
    if problem in ("MAX_RETRANSMIT", "TIMEOUT"):
        missing = "No radio was heard passing it on" if everyone else "The other radio did not confirm it"
        return {"confirmed": False, "note": f"{missing}. It may have arrived all the same, so ask before sending it again."}
    if problem != "NONE":
        raise ExperimentError(f"The message was not delivered: {problem}. The two radios may not have exchanged their keys "
                              "or a channel yet. Next: co mesh nodes")
    if sent["by_other_radio"] and not everyone:
        return {"confirmed": True, "note": "The other radio has it. That does not mean a person has read it."}
    return {"confirmed": everyone, "note": "Another radio passed it on. Who has received it is not known."}


@mesh_app.command("nodes", epilog="Example: co mesh nodes")
def nodes():
    """List the radios this one has heard: id, name, how many hops away, signal and battery. Read-only. Prints waiting messages too."""
    emit(_ask(do="nodes"))


@mesh_app.command("send", epilog="Example: co mesh send \"Back by six\" --to '!28979058' --yes  |  "
                                 'co mesh send "Anyone near the hut?" --to everyone --channel 1 --yes')
def send(
    text: str = typer.Argument(..., help=f"The message, at most {MOST_BYTES} bytes"),
    to: str = typer.Option(..., "--to", help="A radio's id from nodes, such as '!28979058', or everyone"),
    channel: int = typer.Option(0, min=0, max=7, help="Which of the radio's channels carries a message to everyone"),
    yes: bool = typer.Option(False, "--yes", help="Send it; without it, only show who could read it"),
):
    """Send a short text to one radio, or to everyone on a channel. Sends with --yes, then says whether it was confirmed."""
    size = len(text.encode())
    if not 0 < size <= MOST_BYTES:
        raise ExperimentError(f"The message has {size} bytes, {max(0, size - MOST_BYTES)} over the limit of {MOST_BYTES}. "
                              "A Chinese character takes 3 bytes, an emoji 4. Next: shorten it, or send two")
    everyone = to.lower() == "everyone"
    if not everyone and not re.fullmatch(r"![0-9a-f]{8}", to.lower()):
        raise ExperimentError(f"{to} is not a radio's id, such as '!28979058'. Next: co mesh nodes")
    note = ("Every radio in reach that has this channel can read it. On the first channel of a new radio that is anybody, "
            "because its key is the same everywhere." if everyone else "Encrypted for this one radio; before firmware 2.5, others on the channel can read it too.")
    if mutation(yes, "send by radio", {"text": text, "bytes": size}, target={"to": to, "channel": channel},
                note=f"{note} It cannot be taken back."):
        answer = _ask(60, do="send", text=text, to=EVERYONE if everyone else to.lower(), channel=channel)
        try:
            outcome = _outcome(answer["sent"], everyone)
        except ExperimentError:
            _hand_over(answer["messages"])
            raise
        emit({"to": to, "id": answer["sent"]["id"], **outcome, "messages": answer["messages"]})


@mesh_app.command("receive", epilog="Example: co mesh receive --seconds 600")
def receive(seconds: float = SECONDS):
    """Take the messages that wait on the radio, or wait for the next one. Read-only for the mesh; the radio hands each message out once."""
    emit(_ask(seconds, do="receive"))


@mesh_app.command("listen", epilog="Example: co mesh listen")
def listen(seconds: float = typer.Option(None, "--seconds", min=1, help="Stop after this long. Without it, until Ctrl-C")):
    """Print each message as it arrives, one line of JSON each. Read-only. While it runs, no other command can use the radio."""
    process = _start({"do": "listen", "seconds": seconds or 10**9})
    try:
        for line in _answers(process):
            emit(line["message"])
            sys.stdout.flush()
    except KeyboardInterrupt:
        process.stdin.close()  # the other side hands over what it still has, and says goodbye to the radio
        for line in _answers(process):
            emit(line["message"])
