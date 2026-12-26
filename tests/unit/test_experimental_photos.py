"""`co photos` (#4215), offline: osxphotos below prints what 0.78.3 printed for the test libraries in its repository."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import photos, photos_row
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
BEACH, SWIM, CLOUD = (f"{digit * 8}-0000-4000-8000-000000000000" for digit in "ABC")
ALBUMS = {"albums": {"Trips/Beach": 2, "Empty": 0}, "shared albums": {}}


def picture(uuid, **more):
    return {"id": uuid, "date": "2026-07-31T18:00:00+10:00", "name": "IMG_0001.HEIC", "kind": "photo",
            "favorite": False, "quality": 0.5, "title": None, "description": None, "place": "Bondi Beach, Sydney",
            "people": ["Mia"], "albums": ["Beach"], "labels": ["Beach"], "width": 4032, "height": 3024, "path": None,
            "path_edited": None, **more}


class Osxphotos:
    """mac.asked holds the options of the last call; mac.library is what it holds."""

    def __init__(self, library):
        self.library, self.asked, self.code, self.err, self.folder = library, None, 0, "", None

    def __call__(self, command, cwd, **options):
        self.asked, self.folder = command[1:], Path(cwd)
        self.files = [one.name for one in self.folder.iterdir()]
        ids = [command[at + 1] for at, word in enumerate(command) if word == "--uuid"]
        found = [one for one in self.library if not ids or one["id"] in ids]
        out = json.dumps(ALBUMS) if command[1] == "albums" else "".join(json.dumps(one) + "\n" for one in found)
        return SimpleNamespace(returncode=self.code, stdout="" if self.err else out, stderr=self.err)

    def option(self, name):
        return self.asked[self.asked.index(name) + 1] if name in self.asked else None


@pytest.fixture
def mac(monkeypatch, tmp_path):
    originals = tmp_path / "library"
    originals.mkdir()
    for name in ("a.heic", "a_edited.jpeg", "b.heic"):
        (originals / name).write_text(name, encoding="utf-8")
    mac = Osxphotos([
        picture(BEACH, path=str(originals / "a.heic"), path_edited=str(originals / "a_edited.jpeg")),
        picture(SWIM, path=str(originals / "b.heic"), quality=0.9),
        picture(CLOUD, name="IMG_0002.HEIC", quality=None)])
    monkeypatch.setattr(photos.shutil, "which", lambda name: name)
    monkeypatch.setattr(photos.subprocess, "run", mac)
    monkeypatch.chdir(tmp_path)
    return mac


def co(*args):
    result = runner.invoke(app, ["photos", *args])
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def test_the_last_day_counts_although_osxphotos_leaves_it_out(mac):
    co("search", "--from", "2026-07-01", "--to", "2026-07-31")
    assert (mac.option("--from-date"), mac.option("--to-date")) == ("2026-07-01", "2026-08-01")


def test_search_prints_no_people_places_or_paths(mac):
    answer = co("search", "--person", "Mia", "--place", "bondi", "--album", "Trips/Beach", "--label", "beach")
    assert [mac.option(f"--{name}") for name in ("person", "place", "album", "label")] == [
        "Mia", "bondi", "Trips/Beach", "beach"]
    assert set(answer["photos"][0]) == {"id", "date", "name", "kind", "favorite", "quality", "on_this_mac"}
    assert [one["on_this_mac"] for one in answer["photos"]] == [True, True, False]


def test_best_sorts_by_quality_and_tells_how_many_more(mac):
    answer = co("search", "--best", "-n", "2")
    assert [one["id"] for one in answer["photos"]] == [SWIM, BEACH]
    assert answer["more"] == 1


def test_every_search_leaves_hidden_pictures_out(mac):
    for args in (["search"], ["show", BEACH], ["export", BEACH, "--out", "trip"]):
        co(*args)
        assert "--not-hidden" in mac.asked


def test_the_json_that_changes_a_macos_27_library_is_never_asked_for(mac):
    co("search")
    assert "--json" not in mac.asked
    assert mac.option("--print") == "{function:photos_row.py::row}" and mac.files == ["photos_row.py"]


def test_nothing_found_says_what_a_search_needs(mac):
    mac.library = []
    assert "complete names" in co("search", "--person", "Mi")["note"]


def test_show_gives_people_place_and_albums(mac):
    answer = co("show", BEACH.lower())
    assert (answer["people"], answer["place"], answer["edited"]) == (["Mia"], "Bondi Beach, Sydney", True)
    assert not any(name.startswith("path") for name in answer)


def test_albums(mac):
    assert co("albums")["albums"] == [{"name": "Trips/Beach", "photos": 2}, {"name": "Empty", "photos": 0}]


def test_export_copies_the_edited_picture_and_never_replaces_one(mac, tmp_path):
    answer = co("export", BEACH, SWIM, "--out", "trip")
    assert [Path(one["saved"]).name for one in answer["exported"]] == ["IMG_0001.jpeg", "IMG_0001.heic"]
    assert (tmp_path / "trip" / "IMG_0001.jpeg").read_text(encoding="utf-8") == "a_edited.jpeg"
    [again] = co("export", SWIM, "--out", "trip")["exported"]
    assert Path(again["saved"]).name == "IMG_0001-BBBBBBBB.heic"
    assert "already there" in co("export", SWIM, "--out", "trip")
    assert (tmp_path / "library" / "b.heic").read_text(encoding="utf-8") == "b.heic"


def test_original_is_the_picture_without_the_edits(mac, tmp_path):
    co("export", BEACH, "--original", "--out", "trip")
    assert (tmp_path / "trip" / "IMG_0001.heic").read_text(encoding="utf-8") == "a.heic"


def test_a_picture_that_is_only_in_icloud_is_named(mac):
    answer = co("export", CLOUD, SWIM, "--out", "trip")
    assert answer["not_exported"] == ["IMG_0002.HEIC"] and "iCloud" in answer["note"]
    assert "Nothing was copied" in co("export", CLOUD, "--out", "trip")


def test_a_copy_that_fails_leaves_no_half_picture(mac, monkeypatch, tmp_path):
    def full(source, target):
        Path(target).write_text("half", encoding="utf-8")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(photos.shutil, "copy2", full)
    assert "No space left" in co("export", SWIM, "--out", "trip")
    assert list((tmp_path / "trip").iterdir()) == []


def test_an_id_that_is_wrong_or_unknown(mac):
    assert "not a photo ID" in co("show", "IMG_0001")
    assert mac.asked is None
    assert "Not in the library" in co("show", BEACH.replace("A", "D"))


@pytest.mark.parametrize("said", [
    "Something went wrong and osxphotos encountered an error:\n[Errno 1] Operation not permitted: 'photos.db'\nCrash log",
    "Something went wrong and osxphotos encountered an error:\nError copying Photos.sqlite to x\nCrash log written"])
def test_a_library_macos_does_not_open_names_the_setting(mac, said):
    mac.code, mac.err = 1, said
    answer = co("search")
    assert "Full Disk Access" in answer and "Crash log" not in answer
    assert not mac.folder.exists()  # its crash log went with the folder it ran in


def test_no_library_is_not_told_as_nothing_found(mac):
    mac.err = "Usage: osxphotos query\n\nLocated the following Photos library databases:\n"
    assert "found no Photos library" in co("search")


def test_missing_osxphotos_or_library_folder(mac, monkeypatch, tmp_path):
    assert "no such folder" in co("albums", "--library", str(tmp_path / "gone"))
    monkeypatch.setattr(photos.shutil, "which", lambda name: None)
    assert "uv tool install" in co("albums")


def test_a_time_out(mac, monkeypatch):
    def wait(command, **options):
        raise subprocess.TimeoutExpired(command, 1800)

    monkeypatch.setattr(photos.subprocess, "run", wait)
    assert "30 minutes" in co("albums")


def test_a_row_stays_on_one_line_and_has_every_field_co_reads():
    from datetime import datetime, timezone

    taken = datetime(2026, 7, 31, tzinfo=timezone.utc)
    one = SimpleNamespace(uuid=BEACH, date=taken, original_filename="a.heic", ismovie=True, favorite=True, score=None,
                          title="Two\nlines", description="海", place=None, persons=[], albums=[], labels=[], width=1,
                          height=1, path=None, path_edited=None)
    line = photos_row.row(one)
    assert "\n" not in line
    assert set(json.loads(line)) == set(picture(BEACH))
    assert (json.loads(line)["kind"], json.loads(line)["quality"]) == ("movie", None)
