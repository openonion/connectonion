"""`co resolve` (#4285): answers as FFmpeg gives them, and the timeline file that comes out."""

import json
import subprocess
from fractions import Fraction
from xml.etree import ElementTree

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import resolve
from connectonion.cli.main import app

runner = CliRunner()


def co(*args):
    result = runner.invoke(app, ["resolve", "cut", *map(str, args)])
    return json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


class FFmpeg:
    """10 seconds at 25 frames, with a pause from 4 to 7, in a room of -47 dB."""

    def __init__(self):
        self.picture = {"codec_type": "video", "width": 1280, "height": 720, "avg_frame_rate": "25/1", "r_frame_rate": "25/1",
                        "disposition": {"attached_pic": 0}, "duration": "10.0"}
        self.sound = {"codec_type": "audio", "channels": 2}
        self.rates, self.floor, self.average, self.pauses, self.code, self.levels = {}, "-46.96", "-17.91", [(4, 7)], 0, []

    def __call__(self, command, **_):
        if command[0] == "ffprobe":
            name = command[-1].replace("\\", "/").split("/")[-1]
            picture = {**self.picture, "avg_frame_rate": self.rates.get(name, self.picture["avg_frame_rate"])}
            answer = json.dumps({"streams": [picture] + ([self.sound] if self.sound else []), "format": {"duration": "10.0"}})
            return subprocess.CompletedProcess(command, self.code, answer, "")
        used = command[command.index("-af") + 1]
        if used.startswith("astats"):
            said = f"[Parsed_astats_0 @ 0x1] RMS level dB: {self.average}\n[Parsed_astats_0 @ 0x1] Noise floor dB: {self.floor}\n"
        else:
            self.levels.append(float(used.split("noise=")[1].split("dB")[0]))
            said = "".join(f"[silencedetect @ 0x1] silence_start: {start}\n" + (
                f"[silencedetect @ 0x1] silence_end: {end} | silence_duration: {end - start}\n" if end else "")
                for start, end in self.pauses)
        return subprocess.CompletedProcess(command, 0, "", said)


@pytest.fixture
def ffmpeg(monkeypatch):
    ffmpeg = FFmpeg()
    monkeypatch.setattr(resolve.shutil, "which", lambda name: name)
    monkeypatch.setattr(resolve.subprocess, "run", ffmpeg)
    return ffmpeg


@pytest.fixture
def talk(tmp_path, ffmpeg):
    (tmp_path / "talk.mp4").write_bytes(b"")
    return tmp_path / "talk.mp4"


def frames(path, rate=25):
    """[(offset, start, duration)] of every clip, in frames."""
    clips = ElementTree.parse(path).getroot().iter("asset-clip")
    return [tuple(Fraction(clip.get(name).rstrip("s")) * rate for name in ("offset", "start", "duration")) for clip in clips]


def test_the_pause_goes_and_a_little_air_stays(talk, tmp_path):
    made = co(talk, "--output", tmp_path / "rough.fcpxml")
    assert frames(tmp_path / "rough.fcpxml") == [(0, 0, 104), (104, 171, 79)]
    assert made["files"][0]["kept_seconds"] == made["seconds"] == 7.3 and made["files"][0]["clips"] == 2


@pytest.mark.parametrize("floor, average, level", [("-46.96", "-17.91", -36.96), ("-32.92", "-17.89", -22.92),
                                                   ("-23.45", "-17.69", -20.69), ("-inf", "-17.91", -50)])
def test_the_level_of_a_pause_follows_the_room(talk, tmp_path, ffmpeg, floor, average, level):
    ffmpeg.floor, ffmpeg.average = floor, average
    co(talk, "--output", tmp_path / "rough.fcpxml")
    assert ffmpeg.levels == [pytest.approx(level)]


def test_a_level_that_is_given_is_used(talk, tmp_path, ffmpeg):
    assert co(talk, "--output", tmp_path / "rough.fcpxml", "--below", "-30")["files"][0]["pause_below_db"] == -30
    assert ffmpeg.levels == [-30]


def test_quiet_at_both_ends_goes_whole(talk, tmp_path, ffmpeg):
    ffmpeg.pauses = [(0.02, 2), (8, None)]
    co(talk, "--output", tmp_path / "rough.fcpxml")
    assert frames(tmp_path / "rough.fcpxml") == [(0, 46, 158)]
    ffmpeg.pauses = [(8, 9.95)]
    co(talk, "--output", tmp_path / "other.fcpxml")
    assert frames(tmp_path / "other.fcpxml") == [(0, 0, 204)]


def test_no_pause_keeps_the_video_and_says_what_to_try(talk, tmp_path, ffmpeg):
    ffmpeg.pauses = []
    made = co(talk, "--output", tmp_path / "rough.fcpxml")
    assert "--below" in made["files"][0]["note"] and frames(tmp_path / "rough.fcpxml") == [(0, 0, 250)]


def test_a_video_that_is_quiet_all_the_way_gets_no_timeline(talk, tmp_path, ffmpeg):
    ffmpeg.pauses = [(0, None)]
    assert "All of talk.mp4 is quieter than" in co(talk, "--output", tmp_path / "rough.fcpxml")
    assert not (tmp_path / "rough.fcpxml").exists()


def test_the_timeline_names_the_file_and_the_first_timecode_of_the_camera(tmp_path, ffmpeg):
    video = tmp_path / "讲 & 话.mov"
    video.write_bytes(b"")
    ffmpeg.picture.update(avg_frame_rate="30000/1001", tags={"timecode": "01:00:00;00"})
    co(video, "--output", tmp_path / "rough.fcpxml")
    asset = next(ElementTree.parse(tmp_path / "rough.fcpxml").getroot().iter("asset"))
    assert asset.find("media-rep").get("src") == video.resolve().as_uri() and asset.get("name") == "讲 & 话"
    assert asset.get("start") == "107999892/30000s"
    assert frames(tmp_path / "rough.fcpxml", Fraction(30000, 1001))[0][:2] == (0, 107892)


@pytest.mark.parametrize("code, rate, frame", [("00:00:10:05", 25, 255), ("00:10:00;00", Fraction(30000, 1001), 17982),
                                               ("00:01:00;02", Fraction(30000, 1001), 1800), ("reel 7", 25, 0)])
def test_timecodes_count_the_numbers_that_are_left_out(code, rate, frame):
    assert resolve._timecode(code, Fraction(rate)) == frame


def test_a_phone_held_upright_makes_an_upright_timeline(talk, tmp_path, ffmpeg):
    ffmpeg.picture["side_data_list"] = [{"rotation": -90}]
    co(talk, "--output", tmp_path / "rough.fcpxml")
    size = next(ElementTree.parse(tmp_path / "rough.fcpxml").getroot().iter("format"))
    assert (size.get("width"), size.get("height")) == ("720", "1280")


def test_named_parts_are_kept_in_their_order_and_nothing_is_listened_to(talk, tmp_path, ffmpeg):
    ffmpeg.sound = None
    co(talk, "--parts", "0:06-0:08, 1-2.6", "--output", tmp_path / "best.fcpxml")
    assert frames(tmp_path / "best.fcpxml") == [(0, 150, 50), (50, 25, 40)] and not ffmpeg.levels


@pytest.mark.parametrize("parts", ["3-2", "a-b", "5", "1-40", "1-2,", "1..2-3"])
def test_parts_that_make_no_sense_are_refused(talk, tmp_path, parts):
    assert "--parts" in co(talk, "--parts", parts, "--output", tmp_path / "best.fcpxml")
    assert not (tmp_path / "best.fcpxml").exists()


def test_videos_follow_each_other_and_must_share_a_frame_rate(talk, tmp_path, ffmpeg):
    (tmp_path / "b.mp4").write_bytes(b"")
    co(talk, tmp_path / "b.mp4", "--output", tmp_path / "rough.fcpxml")
    assert [clip[0] for clip in frames(tmp_path / "rough.fcpxml")] == [0, 104, 183, 287]
    ffmpeg.rates["b.mp4"] = "30000/1001"
    assert "talk.mp4 25.00, b.mp4 29.97" in co(talk, tmp_path / "b.mp4", "--output", tmp_path / "other.fcpxml")


def test_a_changing_frame_rate_is_refused_and_a_phones_30_is_not(talk, tmp_path, ffmpeg):
    ffmpeg.picture.update(avg_frame_rate="1843/100", r_frame_rate="30/1")
    assert "changing frame rate, 18.43" in co(talk, "--output", tmp_path / "rough.fcpxml")
    ffmpeg.picture.update(avg_frame_rate="2990/100")
    assert co(talk, "--output", tmp_path / "rough.fcpxml")["files"][0]["clips"] == 2


def test_what_cannot_be_cut_gets_one_line(talk, tmp_path, ffmpeg):
    out = tmp_path / "rough.fcpxml"
    assert "ends in .fcpxml" in co(talk, "--output", tmp_path / "rough.xml")
    assert "There is no file" in co(tmp_path / "gone.mp4", "--output", out)
    ffmpeg.sound = None
    assert "has no sound" in co(talk, "--output", out)
    ffmpeg.code = 1
    assert "talk.mp4 cannot be read as a video" in co(talk, "--output", out)
    out.write_text("mine", encoding="utf-8")
    assert "exists already" in co(talk, "--output", out) and out.read_text(encoding="utf-8") == "mine"


def test_without_ffmpeg_the_answer_says_how_to_get_it(talk, tmp_path, monkeypatch):
    monkeypatch.setattr(resolve.shutil, "which", lambda name: None)
    assert "part of FFmpeg" in co(talk, "--output", tmp_path / "rough.fcpxml")
