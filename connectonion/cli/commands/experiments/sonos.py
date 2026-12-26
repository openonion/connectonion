"""Sonos (#4353): say a sentence, or play a short sound, on one speaker at home, through Sonos's own Control API.

The API takes the address of a sound and the speaker fetches it. This computer serves that one file on the home
network, under a name nobody can guess, until the speaker has it.
"""

import ipaddress
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, with_cached_token

sonos_app = group(
    "sonos",
    "Sonos: let the agent speak in one room.",
    "make a control integration with your own key at developer.sonos.com, save SONOS_CLIENT_ID, SONOS_CLIENT_SECRET (--secret) and "
    "SONOS_REDIRECT_URI (the https address you gave there) with co env set, then co sonos connect. To speak, this "
    "computer must be on the same network as the speakers",
    'say "Dinner is at the door." --room Kitchen --yes',
    writes="Writes only with co sonos connect, which saves the sign-in; say makes a sound only with --yes.",
)

API = "https://api.ws.sonos.com/control/api/v1/"
SIGN_IN = "https://api.sonos.com/login/v3/oauth"
FETCH, QUIET = 20, 5  # seconds the speaker has to come for the file, and how long it stays after the last fetch
PLAYING = 600  # seconds one fetch may last: a speaker may take the sound only as fast as it plays it
LONGEST = 1000  # characters
NOTE = ("Everybody near this speaker hears it, and it cannot be taken back. Think of the hour, of who else is at home, "
        "and of what is private.")


# -- Sonos's API ----------------------------------------------------------------------

def _token(**form) -> dict:
    return request(f"{SIGN_IN}/access", method="POST", form=form, auth=(key("SONOS_CLIENT_ID"), key("SONOS_CLIENT_SECRET")))


def _sonos(path: str, **kwargs):
    from ....environment import load_environment, setting

    load_environment()
    refresh = setting("SONOS_REFRESH_TOKEN")
    if not refresh:
        raise ExperimentError("Sonos is not connected. Next: co sonos connect")
    kwargs["headers"] = {"X-Sonos-Api-Key": key("SONOS_CLIENT_ID")}  # Sonos asks for it in version 1 of this API
    return with_cached_token(cache_name("sonos", refresh),
                             lambda: _token(grant_type="refresh_token", refresh_token=refresh),
                             lambda token: request(API + path, token=token, **kwargs), retry=True)


@sonos_app.command("connect", epilog="Example: co sonos connect  |  co sonos connect 'https://example.com/?state=x&code=y'")
def connect(answer: Optional[str] = typer.Argument(None, help="The whole address your browser ends on after you approve, "
                                                              "or only its code; omit to get the link")):
    """Writes a sign-in that renews itself to the encrypted store. Without an answer, only prints Sonos's approval link."""
    from ....environment import global_config_dir
    from ....secret_store import MissingAgentKey, put, read_agent_key

    try:
        read_agent_key(global_config_dir())  # before Sonos's code, which works once, is spent
    except MissingAgentKey as error:
        raise ExperimentError(str(error)) from None
    back = key("SONOS_REDIRECT_URI")
    if not answer:
        query = urlencode({"client_id": key("SONOS_CLIENT_ID"), "response_type": "code", "state": secrets.token_urlsafe(8),
                           "scope": "playback-control-all", "redirect_uri": back})
        print(f"Open this and approve. Your browser then goes to {back}; copy its whole address:\n{SIGN_IN}?{query}\n"
              "Next: co sonos connect '<that address>'")
        return
    code = parse_qs(urlparse(answer).query).get("code", [""])[0] if "://" in answer else answer
    if not code:
        raise ExperimentError("That address holds no code, so Sonos did not approve. Next: co sonos connect")
    signed_in = _token(grant_type="authorization_code", code=code, redirect_uri=back)
    put(global_config_dir(), "SONOS_REFRESH_TOKEN", signed_in["refresh_token"])
    print("Sonos connected; it renews itself from now on. Next: co sonos players")


def _players() -> list:
    found = []
    for home in _sonos("households")["households"]:
        now = _sonos(f"households/{segment(home['id'])}/groups")
        playing = {player for one in now["groups"] if one.get("playbackState") == "PLAYBACK_STATE_PLAYING"
                   for player in one["playerIds"]}
        found += [{"room": one["name"], "id": one["id"], "playing": one["id"] in playing,
                   "can_speak": _speaks(one)} for one in now["players"]]
    return found


def _speaks(player: dict) -> bool:
    """Sonos's pages show the capabilities in two places: on the player, and on each of its devices."""
    return any("AUDIO_CLIP" in one.get("capabilities", []) for one in (player, *player.get("devices", [])))


def _player(room: str) -> dict:
    players = _players()
    found = [one for one in players if room == one["id"] or room.casefold() == one["room"].casefold()]
    if len(found) != 1:
        names = "; ".join(f"{one['room']} ({one['id']})" for one in found or players) or "none"
        raise ExperimentError(f"{len(found) or 'No'} speakers are called {room}. Give one name or id: {names}. "
                              "Next: co sonos players")
    if not found[0]["can_speak"]:
        raise ExperimentError(f"Sonos says that the speaker in {found[0]['room']} cannot play spoken messages, as older "
                              "ones cannot. Next: co sonos players")
    return found[0]


# -- The sound ------------------------------------------------------------------------

def _speech(text: str, voice: Optional[str]) -> bytes:
    """The sentence in this computer's own voice, as a WAV file. The text goes in through stdin."""
    program = shutil.which("say") if sys.platform == "darwin" else shutil.which("espeak-ng") or shutil.which("espeak")
    if not program:
        raise ExperimentError("This computer has no program that reads text aloud. Next: sudo apt install espeak-ng, or "
                              "give a recording with --file hello.mp3")
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "speech.wav"
        words = (["--file-format=WAVE", "--data-format=LEI16@22050", "-f", "-", "-o"] if sys.platform == "darwin"
                 else ["--stdin", "-w"])
        done = subprocess.run([program, *(["-v", voice] if voice else []), *words, str(sound)], input=text,
                              capture_output=True, encoding="utf-8", timeout=120)
        if done.returncode or not sound.exists():
            reason = " ".join(done.stderr.split()).rstrip(".") or "no reason given"
            names = "say -v '?'" if sys.platform == "darwin" else f"{Path(program).name} --voices"
            raise ExperimentError(f"The voice program made no sound: {reason}. Next, for the voices it has: {names}")
        return sound.read_bytes()


def _recording(path: Path) -> bytes:
    if not path.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    sound = path.read_bytes()
    if not _kind(sound):
        raise ExperimentError(f"{path} is not an MP3 or WAV file, and Sonos takes no other. "
                              "Next: ffmpeg -i <file> hello.mp3")
    return sound


def _kind(sound: bytes) -> Optional[str]:
    if sound[:4] == b"RIFF" and sound[8:12] == b"WAVE":
        return "wav"
    frame = len(sound) > 1 and sound[0] == 0xFF and sound[1] & 0xE6 == 0xE2  # an MPEG frame, layer III
    return "mp3" if frame or sound[:3] == b"ID3" else None


def _home_address() -> str:
    """This computer's address on its own network. Connecting a UDP socket sends nothing; it only picks the way out."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way_out:
        way_out.connect(("192.0.2.1", 9))
        address = way_out.getsockname()[0]
    if not ipaddress.ip_address(address).is_private:
        raise ExperimentError(f"This computer's address, {address}, is on the internet and not on a home network, so "
                              "the file is not served. Next: run this on a computer at home")
    return address


@contextmanager
def _served(sound: bytes):
    """Serve one sound at an address nobody can guess. Yields that address, and each fetch: when it began, when it ended
    (None while it goes on) and whether it got the whole sound."""
    kind, fetches = _kind(sound), []
    name = f"/{secrets.token_urlsafe(24)}.{kind}"

    class Clip(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != name:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", {"wav": "audio/wav", "mp3": "audio/mpeg"}[kind])
            self.send_header("Content-Length", str(len(sound)))
            self.end_headers()
            if self.command == "GET":
                fetch = {"began": time.monotonic(), "ended": None, "whole": False}
                fetches.append(fetch)
                try:
                    self.wfile.write(sound)
                    fetch["whole"] = True
                except ConnectionError:  # a player may look at the start, hang up and come back
                    pass
                fetch["ended"] = time.monotonic()

        do_HEAD = do_GET

        def log_message(self, *words):
            pass

    address = _home_address()
    server = ThreadingHTTPServer((address, 0), Clip)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://{address}:{server.server_port}{name}", fetches
    finally:
        server.shutdown()
        server.server_close()


def _wait(fetches: list) -> bool:
    """Until the speaker has the file and has not come back for a while. False when it never got the whole sound."""
    started = time.monotonic()
    while True:
        now, seen = time.monotonic(), list(fetches)
        reading = any(one["ended"] is None and now < one["began"] + PLAYING for one in seen)
        last = max((one["ended"] for one in seen if one["ended"]), default=None)
        if not reading and now >= (last + QUIET if last else started + FETCH):
            return any(one["whole"] for one in seen)
        time.sleep(0.2)


# -- Commands -------------------------------------------------------------------------

@sonos_app.command("players", epilog="Example: co sonos players")
def players():
    """List the speakers: room, id, whether music plays there, and whether they can speak messages. Read-only."""
    emit(_players())


@sonos_app.command("say", epilog='Example: co sonos say "Dinner is at the door." --room Kitchen --volume 30 --yes  |  '
                                 "co sonos say --file ./hello.mp3 --room Kitchen --yes")
def say(
    text: Optional[str] = typer.Argument(None, help="What to say, in this computer's own voice"),
    file: Optional[Path] = typer.Option(None, "--file", help="Play this short MP3 or WAV file instead, such as one from "
                                                             "co elevenlabs say"),
    room: str = typer.Option(..., "--room", help="Room name or id from players"),
    volume: Optional[int] = typer.Option(None, min=0, max=100, help="Loudness of the message, 0 to 100; by default as "
                                                                    "loud as the speaker is now"),
    voice: Optional[str] = typer.Option(None, "--voice", help="A voice this computer has, such as cmn for Chinese on "
                                                              "Linux or Tingting on a Mac"),
    urgent: bool = typer.Option(False, "--urgent", help="High priority: also interrupts another message"),
    yes: bool = typer.Option(False, help="Make the sound; otherwise preview"),
):
    """Say a sentence, or play a short sound, on one speaker. Sends it out loud only with --yes; otherwise previews."""
    if bool(text and text.strip()) == bool(file) or (file and voice):
        raise ExperimentError("Give a sentence, with --voice if you like, or a sound with --file. Next: co sonos say --help")
    if text and len(text) > LONGEST:
        raise ExperimentError(f"That is {len(text)} characters, and a spoken message holds {LONGEST}. Say less.")
    sound = _recording(file) if file else None
    player = _player(room)
    body = {"name": "co", "appId": "com.connectonion.co", "clipType": "CUSTOM", "priority": "HIGH" if urgent else "LOW",
            **({} if volume is None else {"volume": volume})}
    said = {"says": text} if text else {"plays": str(file)}
    if not mutation(yes, f"Speak in {player['room']}", {**said, **body}, target=player, note=NOTE):
        return
    with _served(sound or _speech(text, voice)) as (address, fetches):
        clip = _sonos(f"players/{segment(player['id'])}/audioClip", method="POST", body={**body, "streamUrl": address})
        if not _wait(fetches):
            if fetches:
                raise ExperimentError("The speaker began to fetch the sound and did not take all of it, so perhaps only a "
                                      "part was heard. Next: co sonos players")
            raise ExperimentError("Sonos took the message, but the speaker never came for the sound, so nothing was heard. "
                                  "Is this computer on the same network, with no VPN, and does its firewall let Python "
                                  "accept connections? Next: co sonos players")
    emit({"room": player["room"], **said, "clip": clip.get("id"), "speaker_fetched_it": True, "file_removed": True})
