"""`co sonos` (#4353), offline: a pretend Sonos cloud, and a speaker that fetches from this computer's own loopback."""

import json
import threading
import time
from types import SimpleNamespace
from urllib.request import ProxyHandler, build_opener

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments import sonos as command
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(32)
SETTINGS = {"SONOS_CLIENT_ID": "id-1", "SONOS_CLIENT_SECRET": "fake-secret", "SONOS_REDIRECT_URI": "https://example.com/",
            "SONOS_REFRESH_TOKEN": "fake-refresh"}


def fetch(address):
    with build_opener(ProxyHandler({})).open(address, timeout=5) as answer:
        return answer.read()


@pytest.fixture
def home(monkeypatch, tmp_path):
    """Two rooms: music in the kitchen, an old speaker in the attic. home.clips holds what each clip request asked."""
    home = SimpleNamespace(settings=dict(SETTINGS), clips=[], tokens=[], heard=[], comes=True, saved={}, folder=tmp_path,
                           players=[{"id": "K1", "name": "Kitchen", "capabilities": ["PLAYBACK", "AUDIO_CLIP"]},
                                    {"id": "A1", "name": "Attic", "capabilities": ["PLAYBACK"]}])

    def respond(method, url, **kwargs):
        path = url.removeprefix(command.API)
        if url.startswith(command.SIGN_IN):
            home.tokens.append(kwargs["data"])
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86400, "refresh_token": "fresh-refresh"})
        assert kwargs["headers"]["Authorization"] == "Bearer t" and kwargs["headers"]["X-Sonos-Api-Key"] == "id-1"
        if path == "households":
            return httpx.Response(200, json={"households": [{"id": "H1"}]})
        if path == "households/H1/groups":
            groups = [{"id": "g", "playbackState": "PLAYBACK_STATE_PLAYING", "playerIds": ["K1"]}]
            return httpx.Response(200, json={"groups": groups, "players": home.players})
        home.clips.append((path, kwargs["json"]))
        if home.comes:
            home.heard.append(fetch(kwargs["json"]["streamUrl"]))
        return httpx.Response(200, json={"id": "clip-1"})

    monkeypatch.setattr(api.httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", home.settings.get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(secret_store, "read_agent_key", lambda folder: b"key")
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: home.saved.update({name: value}))
    monkeypatch.setattr(command, "_home_address", lambda: "127.0.0.1")
    monkeypatch.setattr(command, "_speech", lambda text, voice: WAV)
    monkeypatch.setattr(command, "FETCH", 0.3)
    monkeypatch.setattr(command, "QUIET", 0)
    return home


def co(*words):
    return runner.invoke(app, ["sonos", *words])


def answer(*words):
    result = co(*words)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refusal(*words):
    result = co(*words)
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_players_say_where_music_plays_and_which_can_speak(home):
    assert answer("players") == [{"room": "Kitchen", "id": "K1", "playing": True, "can_speak": True},
                                 {"room": "Attic", "id": "A1", "playing": False, "can_speak": False}]


def test_without_yes_nothing_is_heard_and_the_note_names_who_hears_it(home):
    preview = answer("say", "Dinner.", "--room", "kitchen")
    assert "Everybody" in preview["note"] and preview["target"]["room"] == "Kitchen" and home.clips == []


def test_a_sentence_reaches_one_speaker_and_the_file_is_gone_afterwards(home):
    said = answer("say", "Dinner.", "--room", "Kitchen", "--volume", "30", "--yes")
    (path, body), = home.clips
    assert path == "players/K1/audioClip" and home.heard == [WAV] and said["speaker_fetched_it"] is True
    assert body["volume"] == 30 and body["priority"] == "LOW"
    with pytest.raises(OSError):
        fetch(body["streamUrl"])


def test_only_the_exact_address_gives_the_sound(home):
    with command._served(WAV) as (address, fetches):
        with pytest.raises(OSError):
            fetch(address.rsplit("/", 1)[0] + "/hello.wav")
        assert fetches == []
        assert fetch(address) == WAV
        deadline = time.monotonic() + 5  # the server notes the fetch just after the last byte is out
        while not (fetches and fetches[0]["ended"]) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(fetches) == 1 and fetches[0]["whole"]


@pytest.mark.parametrize("takes_all", [True, False])
def test_a_speaker_that_reads_as_slowly_as_it_plays_is_waited_for(home, monkeypatch, takes_all):
    sound = WAV + bytes(20_000_000)  # more than the network's own buffers take in at once
    monkeypatch.setattr(command, "_speech", lambda text, voice: sound)
    home.comes, got = False, []

    def slowly(address):
        with build_opener(ProxyHandler({})).open(address, timeout=5) as answer:
            got.append(answer.read(1000))
            time.sleep(1)  # longer than FETCH
            if takes_all:
                got.append(answer.read())

    real = command._sonos

    def sonos(path, **kwargs):
        if "body" in kwargs:
            threading.Thread(target=slowly, args=(kwargs["body"]["streamUrl"],)).start()
        return real(path, **kwargs)

    monkeypatch.setattr(command, "_sonos", sonos)
    if takes_all:
        assert answer("say", "Dinner.", "--room", "Kitchen", "--yes")["speaker_fetched_it"] is True
        assert sum(map(len, got)) == len(sound)
    else:
        assert "only a part was heard" in refusal("say", "Dinner.", "--room", "Kitchen", "--yes")


def test_a_speaker_whose_devices_list_the_capability_can_speak(home):
    home.players[:] = [{"id": "L1", "name": "Living Room", "devices": [{"id": "L1", "capabilities": ["AUDIO_CLIP"]}]},
                       {"id": "B1", "name": "Bedroom", "devices": [{"id": "B1", "capabilities": ["PLAYBACK"]}]}]
    assert [one["can_speak"] for one in answer("players")] == [True, False]


def test_without_a_volume_the_speaker_keeps_its_own(home):
    answer("say", "Dinner.", "--room", "Kitchen", "--urgent", "--yes")
    assert "volume" not in home.clips[0][1] and home.clips[0][1]["priority"] == "HIGH"


def test_a_speaker_that_never_comes_for_the_sound_is_a_failure(home):
    home.comes = False
    assert "nothing was heard" in refusal("say", "Dinner.", "--room", "Kitchen", "--yes")


def test_a_recording_goes_out_byte_for_byte(home):
    mp3 = b"ID3" + bytes(range(200))
    (home.folder / "hello.mp3").write_bytes(mp3)
    answer("say", "--file", str(home.folder / "hello.mp3"), "--room", "Kitchen", "--yes")
    assert home.heard == [mp3]


@pytest.mark.parametrize("sound", [b"OggS" + bytes(20), b"", b"\xff\xf1" + bytes(20), b"RIFF" + bytes(20)])
def test_what_is_not_mp3_or_wav_is_refused_before_sonos_is_asked(home, sound):
    (home.folder / "hello.mp3").write_bytes(sound)
    assert "not an MP3 or WAV" in refusal("say", "--file", str(home.folder / "hello.mp3"), "--room", "Kitchen", "--yes")
    assert home.tokens == []


@pytest.mark.parametrize("words", [(), ("Hi", "--file", "x.mp3"), (" ",), ("x" * 1001,)])
def test_one_short_message_is_needed(home, words):
    refusal("say", *words, "--room", "Kitchen", "--yes")
    assert home.tokens == []


def test_a_room_that_is_not_there_lists_the_ones_that_are(home):
    assert "Kitchen (K1); Attic (A1)" in refusal("say", "Hi", "--room", "Garage")


def test_two_rooms_of_one_name_are_told_apart_by_id(home):
    home.players.append({"id": "K2", "name": "Kitchen", "capabilities": ["AUDIO_CLIP"]})
    assert "2 speakers are called Kitchen" in refusal("say", "Hi", "--room", "Kitchen")
    assert answer("say", "Hi", "--room", "K2")["target"]["id"] == "K2"


def test_an_old_speaker_says_so_before_anything_is_sent(home):
    assert "cannot play" in refusal("say", "Hi", "--room", "Attic", "--yes")
    assert home.clips == []


def test_connect_prints_a_link_without_the_secret(home):
    shown = co("connect").output
    assert "client_id=id-1" in shown and "playback-control-all" in shown and "fake-secret" not in shown
    assert home.tokens == []


def test_connect_takes_the_whole_address_the_browser_ended_on(home):
    result = co("connect", "https://example.com/?state=x&code=abc")
    assert home.tokens == [{"grant_type": "authorization_code", "code": "abc", "redirect_uri": "https://example.com/"}]
    assert home.saved == {"SONOS_REFRESH_TOKEN": "fresh-refresh"} and "fresh-refresh" not in result.output


def test_a_refused_approval_is_not_sent_on(home):
    assert "did not approve" in refusal("connect", "https://example.com/?state=x&error=access_denied")
    assert home.tokens == []


def test_a_code_is_not_spent_when_it_could_not_be_saved(home, monkeypatch):
    def missing(folder):
        raise secret_store.MissingAgentKey("no agent key. Next: co init")

    monkeypatch.setattr(secret_store, "read_agent_key", missing)
    assert "co init" in refusal("connect", "abc")
    assert home.tokens == []


def test_not_connected_says_how(home):
    home.settings["SONOS_REFRESH_TOKEN"] = None
    assert "co sonos connect" in refusal("players")


def test_a_computer_on_the_open_internet_serves_nothing(monkeypatch):
    class WayOut:
        __enter__ = lambda self: self
        __exit__ = connect = lambda self, *words: None
        getsockname = lambda self: ("8.8.4.4", 1)

    monkeypatch.setattr(command.socket, "socket", lambda *kind: WayOut())
    with pytest.raises(ExperimentError, match="not on a home network"):
        command._home_address()


def test_the_text_reaches_the_voice_program_through_stdin(monkeypatch, tmp_path):
    asked = {}

    def run(words, input, **kwargs):
        asked.update(words=words, text=input)
        open(words[-1], "wb").write(WAV)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(command.shutil, "which", lambda name: name)
    monkeypatch.setattr(command.subprocess, "run", run)
    assert command._speech("--help", None) == WAV
    assert asked["text"] == "--help" and "--help" not in asked["words"]
