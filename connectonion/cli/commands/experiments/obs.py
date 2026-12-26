"""co obs (#4198): control the OBS Studio the user already runs, over the WebSocket server built into OBS 28 and later."""

import base64
import hashlib
import json
import os
import socket
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import typer

from ...typer_groups import _OneSuggestion
from .api import CONTACT, ISSUES, ExperimentError, emit, key, mutation, own_server

HERE = "ws://127.0.0.1:4455"  # where OBS listens unless its settings say otherwise
WAIT = 20                     # seconds for a recording or stream to follow the command
MENU = "Tools > WebSocket Server Settings"
REFUSED, NOT_READY, RUNNING, NOT_RUNNING, NOT_FOUND = 4009, 207, 500, 501, 600  # OBS's own codes


def _typer(help: str, short: str, example: str) -> typer.Typer:
    return typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help=help, short_help=short, epilog=f"Example: {example}")


obs_app = _typer(
    "Experimental: control the OBS Studio that is running on your computer: switch scenes, mute, record, stream. "
    f"Problems? Write to {CONTACT} or open {ISSUES}. Going live previews until --yes; everything else runs at once. "
    f"Setup: OBS 28 or later. In OBS, {MENU} > Enable WebSocket server, then copy the password from Show Connect Info "
    "and save it with co env set OBS_WEBSOCKET_PASSWORD <password> --secret. Only if OBS uses another port or "
    "computer: co env set OBS_WEBSOCKET_URL ws://<address>:<port>.",
    "Experimental: control OBS Studio: switch scenes, mute, record, stream.",
    "co obs status  |  co obs scene \"Screen demo\"",
)
record_app = _typer("Starts or stops recording in OBS, at once.", "Start or stop recording in OBS.", "co obs record start")
stream_app = _typer("Starts or stops the live stream in OBS. Starting is public, so it previews until --yes.",
                    "Go live from OBS, or end the stream.", "co obs stream start")
obs_app.add_typer(record_app, name="record")
obs_app.add_typer(stream_app, name="stream")


# -- Talking to OBS -------------------------------------------------------------------

class Refused(ExperimentError):
    """OBS understood a request and said no. status is OBS's own code."""


def _digest(text: str) -> str:
    """The hash OBS's sign-in is built on. OBS fixes it: another algorithm is refused. Nothing hashed here is stored."""
    return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


def _address() -> str:
    from ....environment import load_environment, setting

    load_environment()
    return own_server("OBS_WEBSOCKET_URL", "ws") if setting("OBS_WEBSOCKET_URL") else HERE


def _hello(connection) -> None:
    """Answer OBS's greeting. The password itself is never sent, only a digest made with OBS's one-time challenge."""
    hello = json.loads(connection.recv(timeout=10))["d"]
    identify = {"rpcVersion": 1, "eventSubscriptions": 0}  # 0: answers only, no stream of events
    if asked := hello.get("authentication"):
        try:
            password = key("OBS_WEBSOCKET_PASSWORD")
        except ExperimentError:
            raise ExperimentError(f"OBS asks for its password. In OBS, {MENU} > Show Connect Info has it. "
                                  "Next: co env set OBS_WEBSOCKET_PASSWORD <password> --secret") from None
        identify["authentication"] = _digest(_digest(password + asked["salt"]) + asked["challenge"])
    connection.send(json.dumps({"op": 1, "d": identify}))
    json.loads(connection.recv(timeout=10))


@contextmanager
def _obs():
    """A signed-in connection to OBS, as a function: ask(request, **fields) returns what OBS answers."""
    from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidMessage
    from websockets.sync.client import connect

    address = _address()
    parsed = urlparse(address)
    try:
        # Our own socket, so that a proxy set for the internet is not asked to reach this computer.
        line = socket.create_connection((parsed.hostname, parsed.port or (443 if parsed.scheme == "wss" else 80)), 5)
    except OSError:
        raise ExperimentError(f"OBS is not answering at {address}. Open OBS Studio 28 or later, and turn on {MENU} > "
                              "Enable WebSocket server. If the port there is not 4455: co env set OBS_WEBSOCKET_URL "
                              "ws://127.0.0.1:<port>. Next: co obs status") from None
    try:
        with connect(address, sock=line, max_size=None) as connection:  # a screenshot is several megabytes
            _hello(connection)

            def ask(request: str, **fields):
                connection.send(json.dumps({"op": 6, "d": {"requestType": request, "requestId": request,
                                                           "requestData": fields}}))
                answer = json.loads(connection.recv(timeout=30))["d"]
                status = answer["requestStatus"]
                if status["result"]:
                    return answer.get("responseData") or {}
                if status["code"] == NOT_READY:
                    raise ExperimentError("OBS is still starting, or is switching scene collections. "
                                          "Next: co obs status")
                raise Refused(f"OBS refused {request}: {status.get('comment') or status['code']}. Next: co obs status",
                              status=status["code"])

            yield ask
    except TimeoutError:
        raise ExperimentError("OBS did not answer in time, and the command may still have worked. OBS may be showing "
                              "a message that waits for a click. Next: co obs status") from None
    except (InvalidHandshake, InvalidMessage, OSError, KeyError, ValueError) as error:
        if isinstance(error, ExperimentError):
            raise
        raise ExperimentError(f"Something answered at {address}, but not as OBS. Check Server Port in OBS, {MENU}. "
                              "Next: co env set OBS_WEBSOCKET_URL ws://127.0.0.1:<port>") from None
    except ConnectionClosed as error:
        if error.rcvd and error.rcvd.code == REFUSED:
            raise ExperimentError(f"OBS refused the password. In OBS, {MENU} > Show Connect Info has the current one. "
                                  "Next: co env set OBS_WEBSOCKET_PASSWORD <password> --secret") from None
        raise ExperimentError("OBS closed the connection; it may be quitting. The command may still have worked. "
                              "Next: co obs status") from None


# -- What OBS is doing now ------------------------------------------------------------

def _audio(ask) -> list:
    """Every input that makes sound, and whether it is muted. OBS refuses the question for the others."""
    found = []
    for one in ask("GetInputList")["inputs"]:
        try:
            found.append({"name": one["inputName"], "muted": ask("GetInputMute", inputName=one["inputName"])["inputMuted"]})
        except Refused:
            pass
    return found


def _state(ask) -> dict:
    scenes, record, stream = ask("GetSceneList"), ask("GetRecordStatus"), ask("GetStreamStatus")
    return {
        "scene": scenes["currentProgramSceneName"],
        "scenes": [one["sceneName"] for one in reversed(scenes["scenes"])],  # OBS counts from the bottom of its list
        "audio": _audio(ask),
        "recording": {"active": record["outputActive"], "paused": record["outputPaused"], "time": record["outputTimecode"]},
        "streaming": {"active": stream["outputActive"], "reconnecting": stream["outputReconnecting"],
                      "time": stream["outputTimecode"]},
    }


def _until(ask, output: str, active: bool, otherwise: str) -> None:
    """OBS says yes before a recording or stream has really started or ended, so look until it has."""
    deadline = time.monotonic() + WAIT
    while ask(f"Get{output}Status")["outputActive"] != active:
        if time.monotonic() > deadline:
            raise ExperimentError(f"{otherwise} Next: co obs status")
        time.sleep(0.25)


@obs_app.command("status", epilog="Example: co obs status")
def status():
    """Print the scene viewers see, every scene, what is muted, and whether OBS is recording or live. Read-only."""
    with _obs() as ask:
        emit(_state(ask))


@obs_app.command("scene", epilog="Example: co obs scene \"Screen demo\"")
def scene(name: str = typer.Argument(..., help="Scene name, exactly as status prints it")):
    """Changes the scene that is recorded and streamed, at once, then prints the new state."""
    with _obs() as ask:
        try:
            ask("SetCurrentProgramScene", sceneName=name)
        except Refused as error:
            if error.status != NOT_FOUND:
                raise
            names = ", ".join(_state(ask)["scenes"])
            raise ExperimentError(f"OBS has no scene {name}. It has: {names}. Next: co obs status") from None
        emit(_state(ask))


def _mute(name: str, muted: bool) -> None:
    with _obs() as ask:
        try:
            ask("SetInputMute", inputName=name, inputMuted=muted)
        except Refused:
            names = ", ".join(one["name"] for one in _audio(ask)) or "none"
            raise ExperimentError(f"OBS has no sound input {name}. It has: {names}. Next: co obs status") from None
        emit(_state(ask))


@obs_app.command("mute", epilog="Example: co obs mute \"Mic/Aux\"")
def mute(name: str = typer.Argument(..., help="Input name, exactly as status prints it under audio")):
    """Stops the sound of one input, at once, in the recording and the stream. Undo: co obs unmute."""
    _mute(name, True)


@obs_app.command("unmute", epilog="Example: co obs unmute \"Mic/Aux\"")
def unmute(name: str = typer.Argument(..., help="Input name, exactly as status prints it under audio")):
    """Starts the sound of one input again, at once. If OBS is live, viewers hear it."""
    _mute(name, False)


@obs_app.command("screenshot", epilog="Example: co obs screenshot now.png")
def screenshot(file: Path = typer.Argument(..., help="New .png or .jpg file")):
    """Take a picture of the current scene, as viewers see it. Writes a new file and prints its path."""
    path = file.expanduser().absolute()
    kind = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg"}.get(path.suffix.lower())
    if not kind:
        raise ExperimentError("The file must end in .png or .jpg. Next: co obs screenshot now.png")
    if path.exists():
        raise ExperimentError(f"{path} is already there, and no file is ever replaced. Next: give another file name")
    if not os.access(path.parent, os.W_OK):
        raise ExperimentError(f"Cannot write in {path.parent}. Next: give a file in another folder")
    with _obs() as ask:
        now = ask("GetSceneList")["currentProgramSceneName"]
        picture = ask("GetSourceScreenshot", sourceName=now, imageFormat=kind)["imageData"]
    path.write_bytes(base64.b64decode(picture.split(",", 1)[1]))
    # These exact words, alone, are how co ai knows to look at the picture, as it does for co screen.
    print(f"Screenshot saved to: {path}")


# -- Recording and streaming ----------------------------------------------------------

def _switch(ask, output: str, start: bool, already: str) -> dict:
    try:
        return ask(f"{'Start' if start else 'Stop'}{output}")
    except Refused as error:
        if error.status != (RUNNING if start else NOT_RUNNING):
            raise
        raise ExperimentError(f"{already} Next: co obs status") from None


@record_app.command("start", epilog="Example: co obs record start")
def record_start():
    """Starts recording the current scene, at once, and checks that it really started. End it with co obs record stop."""
    with _obs() as ask:
        _switch(ask, "Record", True, "OBS is already recording.")
        _until(ask, "Record", True, "OBS was asked to record and has not started. Its window may say why, such as a "
                                    "full disk or a recording folder that is gone.")
        emit(_state(ask))


@record_app.command("stop", epilog="Example: co obs record stop")
def record_stop():
    """Stops the recording, at once, and prints the path of the finished file on the computer that runs OBS."""
    with _obs() as ask:
        file = _switch(ask, "Record", False, "OBS is not recording.")["outputPath"]
        _until(ask, "Record", False, f"OBS is still finishing {file}.")
        emit({"file": file, **_state(ask)})


@stream_app.command("start", epilog="Example: co obs stream start --yes")
def stream_start(yes: bool = typer.Option(False, help="Go live; otherwise preview")):
    """Starts the live stream, only with --yes, and checks that OBS is really sending; otherwise previews.

    It goes to the service and channel set in OBS under Settings > Stream.
    """
    if not mutation(yes, "Go live from OBS", {"requestType": "StartStream"},
                    note="Anyone can then watch and hear the current scene, on the channel set in OBS. Look first: co obs "
                         "status, co obs screenshot now.png. co obs stream stop ends it."):
        return
    with _obs() as ask:
        _switch(ask, "Stream", True, "OBS is already live.")
        _until(ask, "Stream", True, "OBS was asked to go live and is not. Its window may say why; often the service or "
                                    "stream key in Settings > Stream is wrong. If it is still trying, co obs stream "
                                    "stop ends that.")
        emit(_state(ask))


@stream_app.command("stop", epilog="Example: co obs stream stop")
def stream_stop():
    """Stops the live stream, at once, for every viewer. Recording, if on, goes on."""
    with _obs() as ask:
        _switch(ask, "Stream", False, "OBS is not live.")
        _until(ask, "Stream", False, "OBS is still ending the stream; a stream delay makes this slow.")
        emit(_state(ask))
