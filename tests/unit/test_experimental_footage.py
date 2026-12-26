"""`co footage` (#4225), offline. A pretend camera file holds the tags that exiftool would find in it, as JSON.

The GoPro dates are those of GoPro's own sample files (gopro/gpmf-parser); the .SRT lines are the shapes that DJI
drones write, as collected in JuanIrache/DJI_SRT_Parser.
"""

import errno
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import footage
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
BONDI = {"GPSLatitude": -33.8908112, "GPSLongitude": 151.2743205}
GOPRO = {"CompressorName": "GoPro AVC encoder", "Duration": 10}


@pytest.fixture(autouse=True)
def exiftool(monkeypatch):
    def run(command, input, **kwargs):
        paths = [line for line in input.splitlines() if not line.startswith("-")]
        found = [{"SourceFile": path, **json.loads(Path(path).read_text(encoding="utf-8") or "{}")} for path in paths]
        return SimpleNamespace(stdout=json.dumps(found), stderr="")

    monkeypatch.setattr(footage.shutil, "which", lambda name: name)
    monkeypatch.setattr(footage.subprocess, "run", run)


@pytest.fixture
def card(tmp_path):
    """card("DCIM/100MEDIA/DJI_0001.MP4", CreateDate=...) puts one file on the card."""
    folder = tmp_path / "card"

    def put(name, text=None, **tags):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(tags) if text is None else text, encoding="utf-8")
        return path

    put.folder = folder
    return put


def co(*args):
    result = runner.invoke(app, ["footage", *map(str, args)])
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def files_in(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


# -- Which clock --------------------------------------------------------------------

def test_a_gopro_set_to_local_time_gets_its_zone_from_the_satellites(card):
    shown = co("show", card("GX010001.MP4", **GOPRO, CreateDate="2018:01:24 11:27:32", GPSMeasureMode=3,
                            GPSDateTime="2018:01:24 19:27:58.674"))
    assert (shown["time"], shown["clock"], shown["time_from"]) == ("2018-01-24T11:27:32-08:00", "local", "camera")


def test_a_gopro_whose_clock_was_never_set_takes_satellite_time_and_says_so(card):
    shown = co("show", card("GX010001.MP4", **GOPRO, CreateDate="2016:01:01 02:27:42", GPSMeasureMode=0,
                            GPSDateTime="2019:11:18 23:42:08.755"))
    assert (shown["time"], shown["clock"], shown["time_from"]) == ("2019-11-18T23:42:08", "utc", "gps")
    assert "it said 2016-01-01T02:27:42" in shown["note"] and "utc" in shown["clocks"]


def test_an_old_satellite_time_without_a_fix_does_not_replace_the_cameras(card):
    shown = co("show", card("GX010001.MP4", **GOPRO, CreateDate="2024:05:02 10:00:00", GPSMeasureMode=0,
                            GPSDateTime="2015:01:01 00:00:05"))
    assert shown["time"] == "2024-05-02T10:00:00" and "without a fix" in shown["note"]


def test_a_photo_that_knows_its_time_zone_keeps_it(card):
    shown = co("show", card("GOPR0001.JPG", DateTimeOriginal="2026:07:01 08:00:00", OffsetTimeOriginal="+09:30"))
    assert (shown["time"], shown["clock"]) == ("2026-07-01T08:00:00+09:30", "local")


def test_a_dji_video_takes_local_time_from_its_srt_or_its_name(card):
    video = card("DJI_0001.MP4", CreateDate="2021:12:25 01:27:52", Duration=5)
    assert co("show", video)["clock"] == "utc-or-local"
    card("DJI_0001.SRT", "1\n00:00:00,000 --> 00:00:00,020\n2021-12-25 12:27:52.373\n[iso: 220]\n")
    assert (co("show", video)["time"], co("show", video)["time_from"]) == ("2021-12-25T12:27:52", "srt")
    named = co("show", card("DJI_20240112072750_0360_D.MP4", CreateDate="2024:01:12 06:27:50", Duration=5))
    assert (named["time"], named["time_from"]) == ("2024-01-12T07:27:50", "file name")


def test_utc_offset_moves_an_unclear_time_to_the_right_day_and_leaves_local_times_alone(card):
    card("DJI_0001.MP4", CreateDate="2026:12:19 22:43:00", Duration=5)
    card("DJI_0002.JPG", DateTimeOriginal="2026:12:20 09:50:00")
    assert [day["day"] for day in co("scan", card.folder)["days"]] == ["2026-12-19", "2026-12-20"]
    [day] = co("scan", card.folder, "--utc-offset", "+11:00")["days"]
    assert (day["day"], day["videos"], day["photos"], day["clocks"]) == ("2026-12-20", 1, 1, {"local": 2})
    assert "is not a time zone" in co("scan", card.folder, "--utc-offset", "11")


# -- Places -------------------------------------------------------------------------

@pytest.mark.parametrize("line, place, height", [
    ("[latitude: 59.302335] [longitude: 18.203059] [rel_alt: 1.300 abs_alt: 132.860]", [59.302335, 18.203059], 1.3),
    ("[latitude : -20.2533] [longtitude : 149.0251] [iso : 100]", [-20.2533, 149.0251], None),
    ("GPS(149.0251,-20.2533,16) BAROMETER:1.9", [-20.2533, 149.0251], 1.9),
    ("F/5.6, GPS (-58.851745, -34.237922, 15), HOME (-58.847509, -34.232707, -57.98m), H 85.80m",
     [-34.237922, -58.851745], 85.8),
    ("GPS(36.6146,-6.1120,0.0M) BAROMETER:0.3M", [36.6146, -6.112], 0.3),  # the Matrice 300 puts latitude first
    ("[latitude: 0.000000] [longitude: 0.000000] [rel_alt: 0.000 abs_alt: 0.000]", None, 0.0),
])
def test_every_kind_of_srt_gives_the_right_place(card, line, place, height):
    video = card("DJI_0001.MP4", Duration=5)
    card("DJI_0001.SRT", f"1\n00:00:00,000 --> 00:00:01,000\n{line}\n")
    shown = co("show", video, "--exact")
    assert (shown["place"], shown.get("height_m")) == (place, height)


def test_a_place_is_rounded_unless_exact(card):
    photo = card("DJI_0001.JPG", **BONDI, RelativeAltitude="+121.50", Model="FC330", ISO=100)
    shown = co("show", photo)
    assert shown["place"] == [-33.891, 151.274] and shown["height_m"] == 121.5 and shown["iso"] == 100
    assert co("show", photo, "--exact")["place"] == [-33.8908112, 151.2743205]


# -- Scan ---------------------------------------------------------------------------

def test_scan_counts_days_and_places_and_names_what_has_no_date(card):
    card("DCIM/DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00", **BONDI)
    card("DCIM/DJI_0002.JPG", DateTimeOriginal="2026:12:25 09:01:00", GPSLatitude=-33.8925, GPSLongitude=151.2760)
    card("DCIM/DJI_0003.MP4", DateTimeOriginal="2026:12:25 09:02:00", Duration=90)
    card("DCIM/DJI_0003.LRF", "small copy")
    card("DCIM/DJI_0004.JPG", DateTimeOriginal="2026:13:45 09:00:00", CreateDate="0000:00:00 00:00:00")
    card("DCIM/._DJI_0001.JPG", "left by macOS")
    card("MISC/LOG.DAT", "log")
    said = co("scan", card.folder, "--files")
    first, last = said["days"]
    assert (first["day"], first["videos"], first["photos"], first["video_minutes"]) == ("2026-12-25", 1, 2, 1.5)
    assert first["places"] == [{"place": [-33.891, 151.274], "files": 2}] and first["without_place"] == 1
    assert last["day"] == "no-date" and [Path(name).name for name in said["without_date"]] == ["DJI_0004.JPG"]
    assert (said["side_files"], said["other_files"], len(said["each"])) == (1, {".dat": 1}, 4)


def test_a_video_without_a_length_is_called_out(card):
    assert "may be damaged" in co("show", card("DJI_0001.MP4", ""))["note"]


# -- Copy ---------------------------------------------------------------------------

def test_copy_only_prints_the_plan_until_yes(card, tmp_path):
    card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00")
    said = co("copy", card.folder, "--to", tmp_path / "trip")
    assert said["preview"] and said["body"]["folders"] == {"2026-12-25": 1}
    assert not (tmp_path / "trip").exists()


def test_side_files_go_with_their_video_and_the_card_stays_as_it_was(card, tmp_path):
    os.utime(card("DJI_0001.MP4", DateTimeOriginal="2026:12:25 09:00:00", Duration=5), (1_700_000_000, 1_700_000_000))
    card("DJI_0001.SRT", "1\n")
    card("GX010042.MP4", **GOPRO, CreateDate="2026:12:26 09:00:00")
    card("GL010042.LRV", "small copy")
    card("GX010042.THM", "picture")
    card("LOG.DAT", "log")
    before = files_in(card.folder)
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert files_in(tmp_path / "trip") == ["2026-12-25/DJI_0001.MP4", "2026-12-25/DJI_0001.SRT",
                                           "2026-12-26/GL010042.LRV", "2026-12-26/GX010042.MP4",
                                           "2026-12-26/GX010042.THM"]
    assert said["copied"] == 5 and said["not_copied"] == {".dat": 1}
    assert (tmp_path / "trip/2026-12-25/DJI_0001.MP4").stat().st_mtime == 1_700_000_000
    assert files_in(card.folder) == before


def test_the_same_name_in_two_folders_keeps_both_with_their_side_files(card, tmp_path):
    for folder in ("100MEDIA", "101MEDIA"):
        card(f"{folder}/DJI_0001.MP4", DateTimeOriginal="2026:12:25 09:00:00", Duration=5, Model=folder)
        card(f"{folder}/DJI_0001.SRT", folder)
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    day = tmp_path / "trip" / "2026-12-25"
    assert files_in(day) == ["DJI_0001-101MEDIA.MP4", "DJI_0001-101MEDIA.SRT", "DJI_0001.MP4", "DJI_0001.SRT"]
    assert (day / "DJI_0001-101MEDIA.SRT").read_text(encoding="utf-8") == "101MEDIA" and said["renamed"]["files"] == 2


def test_two_folders_of_the_same_name_lose_nothing(card, tmp_path):
    for number, folder in enumerate(("one/100MEDIA", "two/100MEDIA", "three/100MEDIA")):
        card(f"{folder}/DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00", ISO=number)
    co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    day = tmp_path / "trip" / "2026-12-25"
    assert files_in(day) == ["DJI_0001-100MEDIA-2.JPG", "DJI_0001-100MEDIA.JPG", "DJI_0001.JPG"]
    assert len({path.read_text(encoding="utf-8") for path in day.iterdir()}) == 3


def test_a_different_file_with_the_name_is_never_replaced(card, tmp_path):
    card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00")
    mine = tmp_path / "trip" / "2026-12-25" / "DJI_0001.JPG"
    mine.parent.mkdir(parents=True)
    mine.write_text("mine", encoding="utf-8")
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert said["copied"] == 0 and said["different_file_there"] == [str(mine.resolve())]
    assert mine.read_text(encoding="utf-8") == "mine"


def test_a_copy_made_by_another_program_is_recognised_by_its_contents(card, tmp_path):
    os.utime(card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00"), (1_700_000_000, 1_700_000_000))
    co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    os.utime(tmp_path / "trip" / "2026-12-25" / "DJI_0001.JPG", (1, 1))
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert (said["copied"], said["already_there"], said["different_file_there"]) == (0, 1, [])


def test_a_full_disk_stops_cleanly_and_the_same_command_goes_on(card, tmp_path, monkeypatch):
    for number in (1, 2, 3):
        card(f"DJI_000{number}.JPG", DateTimeOriginal="2026:12:25 09:00:00", ISO=number)
    sync, calls = os.fsync, []

    def full_at_the_second(descriptor):
        calls.append(descriptor)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        sync(descriptor)

    monkeypatch.setattr(footage.os, "fsync", full_at_the_second)
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert said.startswith("Stopped at DJI_0002.JPG: No space left on device. 1 files are copied")
    assert files_in(tmp_path / "trip") == ["2026-12-25/DJI_0001.JPG"]
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert (said["copied"], said["already_there"]) == (2, 1)


def test_a_disk_that_is_too_small_is_refused_before_the_first_file(card, tmp_path, monkeypatch):
    card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00")
    monkeypatch.setattr(footage.shutil, "disk_usage", lambda path: SimpleNamespace(free=3))
    assert "has room for 3 bytes" in co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert not (tmp_path / "trip").exists()


def test_a_copy_that_reads_back_differently_is_thrown_away(card, tmp_path, monkeypatch):
    card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00")
    monkeypatch.setattr(footage, "_sha256", lambda path: "something else")
    assert "was thrown away" in co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert files_in(tmp_path / "trip") == []


# -- What is refused ----------------------------------------------------------------

def test_nothing_is_written_on_the_card(card):
    card("DJI_0001.JPG")
    assert "is inside the folder that is read" in co("copy", card.folder, "--to", card.folder / "trip", "--yes")
    assert files_in(card.folder) == ["DJI_0001.JPG"]


def test_wrong_folders_files_and_choices_name_the_next_step(card, tmp_path):
    card("notes.txt", "hello")
    assert "is not a folder. Next: check that the card is in" in co("scan", tmp_path / "nope")
    assert "No video or photo in" in co("scan", card.folder)
    assert "no such file. Next: co footage scan" in co("show", card.folder / "DJI_0001.MP4")
    assert "is not a video or photo" in co("show", card.folder / "notes.txt")
    assert "--by must be day or month" in co("copy", card.folder, "--to", tmp_path / "trip", "--by", "week")


def test_a_card_that_macos_keeps_from_this_app_names_the_setting(card, monkeypatch):
    card("DJI_0001.JPG")

    def refused(folder):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(footage.os, "listdir", refused)
    assert "turn on Removable Volumes" in co("scan", card.folder)


def test_a_folder_that_cannot_be_read_stops_the_copy_so_its_files_are_not_forgotten(card, tmp_path, monkeypatch):
    card("DCIM/100MEDIA/DJI_0001.JPG")
    card("DCIM/101MEDIA/DJI_0002.JPG")
    card("System Volume Information/x", "")
    scandir = os.scandir

    def broken(place):
        if Path(place).name in ("101MEDIA", "System Volume Information"):
            raise OSError(errno.EIO, "Input/output error", str(place))
        return scandir(place)

    monkeypatch.setattr(footage.os, "scandir", broken)
    said = co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert "101MEDIA cannot be read (Input/output error)" in said and "Next:" in said
    assert not (tmp_path / "trip").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows allows no line break in a name")
def test_a_name_with_a_line_break_never_reaches_exiftool_as_an_option(card):
    odd = card("a\n-if\n1.jpg")
    assert "line break" in co("show", odd) and "line break" in co("scan", card.folder)


def test_a_card_that_ends_a_file_early_leaves_no_short_copy(card, tmp_path, monkeypatch):
    photo = card("DJI_0001.JPG", DateTimeOriginal="2026:12:25 09:00:00")
    whole, sync = photo.read_bytes(), os.fsync

    def grown(descriptor):  # the card says the file is longer than what could be read
        photo.write_bytes(whole + b"rest")
        sync(descriptor)

    monkeypatch.setattr(footage.os, "fsync", grown)
    assert "was thrown away" in co("copy", card.folder, "--to", tmp_path / "trip", "--yes")
    assert files_in(tmp_path / "trip") == []


def test_a_missing_exiftool_says_how_to_get_it(card, monkeypatch):
    monkeypatch.setattr(footage.shutil, "which", lambda name: None)
    assert "Next: brew install exiftool" in co("show", card("DJI_0001.JPG"))
