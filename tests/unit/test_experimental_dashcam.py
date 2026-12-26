"""`co dashcam` (#4379), offline: which file, which second, and that the card is only read. The recordings are invented."""

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, dashcam
from connectonion.cli.main import app

runner = CliRunner()
FIRST, SECOND = "20261225_182612_F.mp4", "20261225_182712_F.mp4"


class Card:
    """A folder of files, and what ffprobe, exiftool and ffmpeg would say about them."""

    def __init__(self, folder: Path):
        self.folder, self.speeds, self.sounds, self.damaged, self.calls, self.programs = folder, {}, {}, set(), [], True

    def add(self, name: str, speeds=(), sound=()) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        self.speeds[path.name], self.sounds[path.name] = speeds, sound
        return path

    def run(self, *command, check=True, given=""):
        self.calls.append((command, given))
        path = next((part for part in command if isinstance(part, Path)), None)
        if command[0] == "ffprobe":
            return "" if path.name in self.damaged else "60.000000\n"
        if command[0] == "exiftool":
            start = datetime(2026, 12, 25, 10, 0)
            return "".join(f"-|{start + timedelta(seconds=second):%Y:%m:%d %H:%M:%S}.00Z|{speed}\n"
                           for second, speed in enumerate(self.speeds[path.name]))
        if "null" in command:
            return "".join(f"lavfi.astats.Overall.RMS_level={level:.6f}\n" for level in self.sounds[path.name])
        Path([part for part in command if isinstance(part, Path)][-1]).write_bytes(b"made")
        return ""


@pytest.fixture
def card(tmp_path, monkeypatch):
    card = Card(tmp_path / "card")
    monkeypatch.setattr(dashcam, "_run", card.run)
    monkeypatch.setattr(dashcam.shutil, "which", lambda name: name if card.programs else None)
    monkeypatch.chdir(tmp_path)
    return card


def co(*args):
    result = runner.invoke(app, ["dashcam", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout if args[0] == "look" else json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["dashcam", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


@pytest.mark.parametrize("name,start,camera", [
    ("20261225_182012_NF.mp4", "2026-12-25T18:20:12", "NF"),
    ("2026_1225_182012_0042R.MP4", "2026-12-25T18:20:12", "R"),
    ("NO20261225-182012-000042F.MP4", "2026-12-25T18:20:12", "F"),
    ("2026-12-25_18-20-12-left_repeater.mp4", "2026-12-25T18:20:12", "left_repeater"),
    ("261225_182012_042_FH.MP4", "2026-12-25T18:20:12", "FH"),
])
def test_the_start_is_read_from_the_names_that_cameras_give(card, name, start, camera):
    card.add(name)
    [one] = co("list", card.folder)
    assert (one["start"], one["camera"], one["time_from"], one["seconds"]) == (start, camera, "name", 60)


def test_a_name_without_a_date_starts_its_length_before_the_file_was_finished(card):
    path = card.add("GRMN0042.MP4")
    ended = datetime(2026, 12, 25, 18, 21).timestamp()
    os.utime(path, (ended, ended))
    [one] = co("list", card.folder)
    assert (one["start"], one["time_from"]) == ("2026-12-25T18:20:00", "file date")


def test_a_time_of_day_means_the_last_day_and_a_file_that_is_still_running_then_counts(card):
    card.add("20261224_182612_F.mp4"), card.add(FIRST), card.add(SECOND)
    assert [Path(one["file"]).name for one in co("list", card.folder, "--from", "18:27", "--to", "18:28")] == [FIRST, SECOND]
    assert len(co("list", card.folder, "--from", "2026-12-24 18:00")) == 3


def test_no_recording_at_that_time_says_which_times_there_are(card):
    card.add(FIRST)
    said = failure("list", card.folder, "--from", "19:30")
    assert "2026-12-25 18:26:12" in said and "camera's own clock" in said
    assert "not a time" in failure("list", card.folder, "--from", "half past six")


def test_an_empty_folder_and_a_card_that_is_not_there_are_said(card, tmp_path):
    assert "is not a folder" in failure("list", tmp_path / "nothing")
    (tmp_path / "empty").mkdir()
    assert "No video in" in failure("find", tmp_path / "empty")


def test_a_braking_that_begins_in_one_file_and_ends_in_the_next_is_found(card):
    card.add(FIRST, speeds=[85.0] * 60)
    card.add(SECOND, speeds=[63.0] + [50.0] * 59)
    [moment] = co("find", card.folder)["moments"]
    assert (Path(moment["file"]).name, moment["at"], moment["time"]) == (SECOND, "00:00", "2026-12-25T18:27:12")
    assert moment["braking_m_s2"] == 4.9


def test_an_ordinary_stop_and_a_lost_satellite_are_no_moments(card):
    card.add(FIRST, speeds=[50.0, 41.0, 32.0, 23.0, 14.0, 5.0, 0.0])     # 2.5 m/s2, a red light
    card.add(SECOND, speeds=[110.0, 110.0, 0.0, 0.0, 110.0, 110.0])     # a tunnel
    assert co("find", card.folder)["moments"] == []


def test_a_bang_is_measured_against_the_usual_sound_of_its_file(card):
    card.add(FIRST, sound=[-30.0] * 24 + [-5.0] + [-30.0] * 95)
    card.add(SECOND, sound=[-10.0] * 120)     # a loud motorway all the way
    [moment] = co("find", card.folder)["moments"]
    assert (moment["at"], moment["louder_by_db"], moment["braking_m_s2"]) == ("00:12", 25, 0)


def test_braking_with_a_horn_in_a_file_the_camera_protected_comes_first(card):
    brake = [80.0] * 20 + [60.0, 40.0, 30.0] + [30.0] * 37
    card.add("DCIM/Normal/" + FIRST, speeds=brake)
    card.add("DCIM/EMR/" + SECOND, speeds=brake, sound=[-30.0] * 41 + [-15.0] + [-30.0] * 78)
    answer = co("find", card.folder)
    assert [Path(one["file"]).name for one in answer["moments"]] == [SECOND, FIRST]
    assert answer["moments"][0]["protected_by_camera"] and not answer["moments"][1]["protected_by_camera"]
    assert [Path(one).name for one in answer["protected_by_camera"]] == [SECOND]


def test_the_front_and_the_rear_camera_make_one_moment(card):
    brake = [80.0] * 20 + [60.0, 40.0, 30.0] + [30.0] * 37
    card.add(FIRST, speeds=brake), card.add(FIRST.replace("_F", "_R"), speeds=brake)
    assert len(co("find", card.folder)["moments"]) == 1


def test_without_exiftool_the_answer_says_that_braking_was_not_looked_for(card):
    card.add(FIRST, speeds=[80.0, 60.0, 40.0], sound=[-30.0] * 9 + [-5.0])
    card.programs = False
    answer = co("find", card.folder)
    assert "braking was not looked for" in answer["note"] and answer["with_speed"] == 0 and len(answer["moments"]) == 1


def test_a_damaged_file_is_listed_and_does_not_stop_the_search(card):
    card.add(FIRST, sound=[-30.0] * 9 + [-5.0]), card.add(SECOND)
    card.damaged.add(SECOND)
    assert "Cannot be opened" in co("list", card.folder)[1]["note"]
    assert co("find", card.folder)["recordings"] == 1


def test_a_copy_is_compared_and_nothing_is_written_on_the_card(card, tmp_path):
    card.add(FIRST), card.add(SECOND)
    answer = co("copy", card.folder, "--from", "18:27", "--out", tmp_path / "drive")
    assert sorted(answer["sha256"]) == [FIRST, SECOND]
    assert (tmp_path / "drive" / FIRST).read_bytes() == (card.folder / FIRST).read_bytes()
    assert "only read" in failure("copy", card.folder, "--out", card.folder / "copy")
    assert not (card.folder / "copy").exists()


def test_a_different_file_of_the_same_name_is_not_replaced(card, tmp_path):
    card.add(FIRST)
    (tmp_path / "drive").mkdir()
    (tmp_path / "drive" / FIRST).write_bytes(b"another drive")
    assert "not the same" in failure("copy", card.folder, "--out", tmp_path / "drive")
    assert (tmp_path / "drive" / FIRST).read_bytes() == b"another drive"


def test_a_clip_goes_on_into_the_next_file_of_the_same_camera(card, tmp_path):
    path = card.add("it's/" + FIRST)
    card.add("it's/" + SECOND), card.add("it's/" + SECOND.replace("_F", "_R"))
    answer = co("clip", path, "--at", "00:55", "--before", "10", "--after", "20", "--out", tmp_path / "cut.mp4")
    assert [Path(one).name for one in answer["from"]] == [FIRST, SECOND]
    [cuts] = [given for command, given in card.calls if given]
    assert re.findall(r"(?:in|out)point (\S+)", cuts) == ["45.0", "60.0", "0", "15.0"]
    assert "it'\\''s" in cuts
    assert "not blurred" in answer["note"]


def test_look_prints_the_line_that_shows_the_picture(card, tmp_path):
    path = card.add(FIRST)
    out = tmp_path / "sheet.jpg"
    assert co("look", path, "--at", "59", "--out", out).splitlines()[0] == f"Screenshot saved to: {out}"
    [command] = [command for command, _ in card.calls if "-ss" in command]
    assert command[command.index("-ss") + 1] == pytest.approx(52.3)     # so that the sixth picture is still in the file


@pytest.mark.parametrize("at", ["01:30", "soon", "-3"])
def test_a_moment_outside_the_file_is_refused_before_anything_is_made(card, tmp_path, at):
    path = card.add(FIRST)
    assert "is no moment of" in failure("clip", path, f"--at={at}", "--out", tmp_path / "cut.mp4")
    assert not (tmp_path / "cut.mp4").exists()


def test_a_file_that_is_there_is_never_replaced(card, tmp_path):
    path, out = card.add(FIRST), tmp_path / "cut.mp4"
    out.write_bytes(b"mine")
    assert "must be a new file" in failure("clip", path, "--at", "10", "--out", out)
    assert out.read_bytes() == b"mine"
