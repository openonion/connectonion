"""`co birds` (#4309), offline: birdnet and FFmpeg are stood in for. CHICKADEE and the names below it are what the BirdNET
team's own example recording gives (example/predictions.csv in their repository, MIT), cut to its first 30 seconds."""

import io
import json
import re
import sys
import wave
from datetime import date
from types import ModuleType, SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import asr_media
from connectonion.cli.commands.experiments import api, birds
from connectonion.cli.main import app

pytest.importorskip("numpy")
runner = CliRunner()
CHICKADEE, FINCH = "Poecile atricapillus_Black-capped Chickadee", "Haemorhous mexicanus_House Finch"
JAY, JUNCO = "Cyanocitta cristata_Blue Jay", "Junco hyemalis_Dark-eyed Junco"
EXAMPLE = [(0, CHICKADEE, 0.888569), (0, FINCH, 0.423118), (3, CHICKADEE, 0.765182), (6, FINCH, 0.638558), (9, FINCH, 0.814783),
           (12, FINCH, 0.578168), (15, JAY, 0.722240), (18, JAY, 0.890884), (27, JUNCO, 0.715144)]
SOUNDS = ["Engine_Engine", "Siren_Siren", "Canis familiaris_Domestic Dog"]
HERE = ["--lat", "42.5", "--lon", "-76.45"]


@pytest.fixture
def garden(monkeypatch, tmp_path):
    """What is heard, as garden.heard = [(second, name, score)] over garden.seconds of sound, and all that was asked."""
    garden = SimpleNamespace(heard=list(EXAMPLE), seconds=60, sound=b"\x01\x00", expected={CHICKADEE, FINCH}, problem="",
                             loaded=[], weeks=[], names=None, commands=[], file=tmp_path / "morning.m4a")
    garden.file.write_bytes(b"sound")

    class Session:
        start = 0

        def __enter__(self):
            return self

        def __exit__(self, *error):
            return False

        def run_arrays(self, given):
            samples, rate = given
            begin, self.start = self.start, self.start + len(samples) / rate
            rows = [SimpleNamespace(start_time=at - begin, species_name=name, confidence=score) for at, name, score in garden.heard
                    if begin <= at < self.start and name in garden.names]
            return SimpleNamespace(to_dataframe=lambda: SimpleNamespace(itertuples=lambda: rows))

    class Model:
        species_list = [CHICKADEE, FINCH, JAY, JUNCO, birds.PERSON, *SOUNDS]

        def predict(self, lat, lon, week, min_confidence):
            garden.weeks.append(week)

        def species_list_for(self, expected):
            return set(garden.expected)

        def predict_session(self, custom_species_list, **options):
            garden.names = custom_species_list
            return Session()

    def load(*what, **options):
        garden.loaded.append(what)
        return Model()

    class FFmpeg:
        def __init__(self, command, **pipes):
            garden.commands.append(command)
            self.stdout = io.BytesIO(garden.sound * int(garden.seconds * birds.RATE))
            self.stderr, self.returncode = io.BytesIO(garden.problem.encode()), 1 if garden.problem else 0

        def __enter__(self):
            return self

        def __exit__(self, *error):
            return False

    birdnet = ModuleType("birdnet")
    birdnet.load = load
    monkeypatch.setitem(sys.modules, "birdnet", birdnet)
    monkeypatch.setattr(asr_media, "_tool", lambda name: name)
    monkeypatch.setattr(birds.subprocess, "Popen", FFmpeg)
    return garden


def run(*args):
    result = runner.invoke(app, ["birds", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines()]


def failure(*args):
    error = runner.invoke(app, ["birds", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_each_bird_is_named_once_with_its_best_score_and_every_time(garden):
    [answer] = run("name", garden.file)
    assert [(bird["name"], bird["score"], bird["sure"]) for bird in answer["heard"]] == [
        ("Black-capped Chickadee", 0.89, True), ("Blue Jay", 0.89, True), ("House Finch", 0.81, True), ("Dark-eyed Junco", 0.72, True)]
    finch = answer["heard"][2]
    assert (finch["scientific"], finch["segments"], finch["at"]) == ("Haemorhous mexicanus", 4, ["0:00", "0:06", "0:09", "0:12"])
    assert answer["seconds"] == 60 and "BirdNET 3.0" in answer["source"]


def test_times_go_on_past_the_first_minute(garden):
    garden.seconds, garden.heard = 130, [(63, JAY, 0.9), (126, JAY, 0.8)]
    assert run("name", garden.file)[0]["heard"][0]["at"] == ["1:03", "2:06"]


def test_a_low_score_is_told_as_not_sure(garden):
    garden.heard = [(0, FINCH, 0.42)]
    assert run("name", garden.file)[0]["heard"][0]["sure"] is False
    assert run("name", garden.file, "--sure", "0.4")[0]["heard"][0]["sure"] is True


def test_a_recording_with_no_bird_says_so(garden):
    garden.heard = []
    [answer] = run("name", garden.file)
    assert answer["heard"] == [] and "No bird was recognised" in answer["note"]


def test_people_dogs_and_engines_are_not_birds(garden):
    garden.heard = [(0, name, 0.99) for name in [birds.PERSON, *SOUNDS]]
    assert run("name", garden.file)[0]["heard"] == []


def test_a_place_leaves_out_the_birds_that_do_not_live_there(garden):
    [answer] = run("name", garden.file, *HERE, "--date", "2026-12-26")
    assert [bird["name"] for bird in answer["heard"]] == ["Black-capped Chickadee", "House Finch"]
    assert answer["place"]["lat"] == 42.5 and answer["species_expected"] == 2
    assert garden.weeks == [48]


@pytest.mark.parametrize("day,week", [("2026-01-01", 1), ("2026-05-15", 19), ("2026-12-31", 48), ("2026-02-28", 8)])
def test_a_date_becomes_a_week_of_a_year_with_48_weeks(day, week):
    assert birds._week(date.fromisoformat(day)) == week


def test_a_place_where_nothing_is_expected_is_refused_because_no_list_would_mean_every_bird(garden):
    garden.expected = set()
    assert "expects no bird" in failure("name", garden.file, *HERE)
    assert garden.names is None


def test_only_the_models_that_may_be_used_commercially_are_ever_loaded(garden):
    run("name", garden.file, *HERE)
    run("listen", "--minutes", "1", "--microphone", "mic", *HERE)
    assert set(garden.loaded) == {("acoustic", "3.0", "onnx"), ("geo", "4.0", "onnx")}


@pytest.mark.parametrize("args", [["--lat", "42.5"], ["--lon", "3"]])
def test_half_a_place_is_refused(garden, args):
    assert "both --lat and --lon" in failure("name", garden.file, *args)


def test_a_missing_file_is_named_before_any_model_is_loaded(garden, tmp_path):
    assert "There is no file" in failure("name", tmp_path / "gone.wav")
    assert not garden.loaded


def test_a_missing_package_says_how_to_install_it(garden, monkeypatch):
    monkeypatch.setitem(sys.modules, "birdnet", None)
    assert "pip install 'connectonion[birds]'" in failure("name", garden.file)


def test_a_failed_download_is_one_line_with_a_next_step(garden, monkeypatch):
    def refuse(*what, **options):
        raise OSError("connection\nlost")

    monkeypatch.setattr(sys.modules["birdnet"], "load", refuse)
    problem = failure("name", garden.file)
    assert "connection lost" in problem and "Next: check the internet connection" in problem


def test_ffmpegs_reason_is_passed_on(garden):
    garden.seconds, garden.problem = 0, "first line\nInvalid data found when processing input"
    assert "Invalid data found when processing input" in failure("name", garden.file)


def test_listening_tells_a_bird_when_it_starts_and_again_after_a_minute_of_silence(garden):
    garden.seconds, garden.heard = 300, [(0, JAY, 0.9), (3, JAY, 0.9), (57, JAY, 0.9), (117, JAY, 0.9), (180, JAY, 0.9), (200, FINCH, 0.3)]
    told = run("listen", "--minutes", "5", "--microphone", "mic")
    assert [one["name"] for one in told] == ["Blue Jay", "Blue Jay"]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", one["time"]) and "clip" not in one for one in told)
    assert garden.commands[0][garden.commands[0].index("-t") + 1] == "300.0"


def test_a_saved_clip_is_three_seconds_and_one_with_a_voice_is_not_kept(garden, tmp_path):
    garden.heard = [(3, JAY, 0.9), (12, FINCH, 0.9), (12, birds.PERSON, 0.4)]
    jay, finch = run("listen", "--minutes", "1", "--microphone", "mic", "--save", tmp_path / "clips")
    with wave.open(jay["clip"]) as clip:
        assert clip.getnframes() == 3 * birds.RATE
    assert "clip" not in finch and len(list((tmp_path / "clips").iterdir())) == 1


def test_a_microphone_that_gives_only_silence_is_a_permission_to_check(garden):
    garden.sound = b"\x00\x00"
    assert "only silence" in failure("listen", "--minutes", "1", "--microphone", "mic")


@pytest.mark.parametrize("system,wanted", [("darwin", "avfoundation"), ("linux", "pulse")])
def test_each_system_has_its_own_default_microphone(monkeypatch, system, wanted):
    monkeypatch.setattr(birds.sys, "platform", system)
    assert wanted in birds._microphone(None)


def test_windows_asks_for_the_microphones_name(monkeypatch):
    monkeypatch.setattr(birds.sys, "platform", "win32")
    with pytest.raises(api.ExperimentError, match="list_devices"):
        birds._microphone(None)
    assert "audio=Desk mic" in birds._microphone("Desk mic")
