"""`co bilibili` and `co xiaohongshu` (#4233): real pictures and texts, and ffprobe's answers for videos."""

import json
import os
import subprocess

import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import creator_posts
from connectonion.cli.main import app

runner = CliRunner()


def co(*args):
    result = runner.invoke(app, [str(arg) for arg in args])
    return json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


class Probe:
    """Answers as ffprobe does: once for the whole video, once for its last seconds, once for subtitles."""

    def __init__(self):
        self.stream = {"codec_type": "video", "width": 1920, "height": 1080, "avg_frame_rate": "30000/1001",
                       "disposition": {"attached_pic": 0}}
        self.seconds, self.last, self.subtitles, self.code = 40, 39.9, [], 0

    def __call__(self, command, **_):
        if "-show_format" in command:
            answer = {"streams": [self.stream], "format": {"duration": str(self.seconds)}}
        elif "-show_packets" in command:
            answer = {"packets": [{"pts_time": str(start), "duration_time": "2.0"} for start in self.subtitles]}
        else:
            answer = {"packets": [{"pts_time": str(self.last)}]}
        return subprocess.CompletedProcess(command, self.code, json.dumps(answer), "")


@pytest.fixture
def probe(monkeypatch):
    probe = Probe()
    monkeypatch.setattr(creator_posts.shutil, "which", lambda name: name)
    monkeypatch.setattr(creator_posts.subprocess, "run", probe)
    return probe


@pytest.fixture
def video(tmp_path, probe):
    (tmp_path / "talk.mp4").write_bytes(b"video")
    return tmp_path / "talk.mp4"


def picture(path, size=(1200, 750), **save):
    Image.new("RGB", size).save(path, **save)
    return path


def bilibili(video, *more):
    return co("bilibili", "prepare", video, "--title", "标题", "--tags", "Python, AI，教程", *more)


def test_a_bilibili_folder_holds_everything_the_page_asks_for(video, tmp_path, probe):
    probe.subtitles = [1, 37]
    (tmp_path / "about.txt").write_text("简介", encoding="utf-8")
    (tmp_path / "talk.srt").write_text("1", encoding="utf-8")
    made = bilibili(video, "--cover", picture(tmp_path / "c.png"), "--text", tmp_path / "about.txt", "--subtitles",
                    tmp_path / "talk.srt")
    folder = tmp_path / "talk-bilibili"
    assert {path.name for path in folder.iterdir()} == set(made["files"]) == {
        "video.mp4", "cover.png", "subtitles.srt", "title.txt", "text.txt", "tags.txt"}
    assert (folder / "tags.txt").read_text(encoding="utf-8") == "Python\nAI\n教程\n"
    assert (folder / "video.mp4").read_bytes() == b"video"
    assert made["found"]["fps"] == 29.97 and made["found"]["cover"]["width"] == 1200
    assert made["steps_for_the_person"][0].startswith("Open https://member.bilibili.com/")


def test_every_broken_limit_is_named_and_nothing_is_written(video, tmp_path, probe):
    probe.seconds, probe.last = 6 * 3600, 6 * 3600
    probe.stream.update(width=5120, avg_frame_rate="240/1")
    said = co("bilibili", "prepare", video, "--title", "字" * 80, "--tags", " , ")
    for line in ("length: at most 18000 seconds", "width: at most 4096 pixels, and this has 5120", "frame rate: at most 120",
                 "title: at most 79", "tags: Bilibili asks for one"):
        assert line in said
    assert not (tmp_path / "talk-bilibili").exists()


def test_anyway_writes_the_folder_and_still_says_what_was_over(video, tmp_path):
    made = co("bilibili", "prepare", video, "--title", "字" * 80, "--tags", "a", "--anyway")
    assert made["over_the_limit"] == ["title: at most 79 characters, and this has 80"]
    assert (tmp_path / "talk-bilibili/title.txt").exists()


def test_a_video_whose_end_is_missing_is_refused_even_with_anyway(video, probe):
    probe.last = 13.2
    assert "says it lasts 40 s, but its end is missing" in bilibili(video, "--anyway")


@pytest.mark.parametrize("change", [{"code": 1}, {"seconds": 0},
                                    {"stream": {"codec_type": "video", "disposition": {"attached_pic": 1}}}])
def test_a_file_that_is_no_video_gets_one_line(video, probe, change):
    for name, value in change.items():
        setattr(probe, name, value)
    said = bilibili(video)
    assert said.startswith("talk.mp4") and "Next:" in said


def test_subtitles_of_another_cut_are_caught(video, tmp_path, probe):
    (tmp_path / "old.srt").write_text("1", encoding="utf-8")
    probe.subtitles = [1, 70]
    assert "go on until 72 s, and the video ends at 40 s" in bilibili(video, "--subtitles", tmp_path / "old.srt")
    probe.subtitles = []
    assert "holds none" in bilibili(video, "--subtitles", tmp_path / "old.srt")


def test_a_cover_is_judged_by_what_it_is_and_not_by_its_name(video, tmp_path):
    said = bilibili(video, "--cover", picture(tmp_path / "c.jpg", (800, 450), format="WEBP"))
    assert "this is webp" in said and "this has 800x450" in said
    (tmp_path / "text.png").write_text("hello", encoding="utf-8")
    assert "cannot be read as a picture" in bilibili(video, "--cover", tmp_path / "text.png")


def test_a_kind_that_bilibili_does_not_take_is_refused(tmp_path, probe):
    (tmp_path / "talk.gif").write_bytes(b"")
    assert "talk.gif is none of them" in bilibili(tmp_path / "talk.gif")


def test_without_ffprobe_the_answer_says_how_to_get_it(video, monkeypatch):
    monkeypatch.setattr(creator_posts.shutil, "which", lambda name: None)
    assert "comes with FFmpeg" in bilibili(video)


def test_a_disk_that_cannot_link_gets_a_copy(video, tmp_path, monkeypatch):
    monkeypatch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError()))
    bilibili(video)
    assert (tmp_path / "talk-bilibili/video.mp4").read_bytes() == b"video"


def test_a_folder_that_exists_is_left_alone(video, tmp_path):
    bilibili(video)
    (tmp_path / "talk-bilibili/title.txt").write_text("mine", encoding="utf-8")
    assert "exists already" in bilibili(video)
    assert (tmp_path / "talk-bilibili/title.txt").read_text(encoding="utf-8") == "mine"


@pytest.fixture
def photos(tmp_path):
    folder = tmp_path / "photos"
    folder.mkdir()
    for number in (10, 2, 1):
        picture(folder / f"IMG_{number}.jpg", (400 + number, 300))
    (folder / ".DS_Store").write_bytes(b"")
    return folder


def note(media, *more):
    return co("xiaohongshu", "prepare", media, "--title", "标题", *more)


def test_pictures_are_numbered_the_way_a_person_counts(photos, tmp_path):
    made = note(photos, "--tags", "#悉尼,徒步")
    assert [made["found"][f"picture-0{n}.jpg"]["from"] for n in (1, 2, 3)] == ["IMG_1.jpg", "IMG_2.jpg", "IMG_10.jpg"]
    assert (tmp_path / "photos-xiaohongshu/tags.txt").read_text(encoding="utf-8") == "悉尼\n徒步\n"


def test_a_photo_that_lies_on_its_side_is_measured_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    made = note(picture(tmp_path / "a.jpg", (400, 300), exif=exif))
    assert (made["found"]["picture-01.jpg"]["width"], made["found"]["picture-01.jpg"]["height"]) == (300, 400)


def test_the_limits_of_a_note(photos, tmp_path):
    for number in range(20, 36):
        picture(photos / f"IMG_{number}.jpg")
    (tmp_path / "n.txt").write_text("字" * 1001, encoding="utf-8")
    said = co("xiaohongshu", "prepare", photos, "--title", "字" * 21, "--text", tmp_path / "n.txt")
    assert "title: at most 20" in said and "text: at most 1000" in said and "pictures: at most 18 in one note, and this has 19" in said


def test_markdown_signs_leave_the_text_and_its_words_stay(photos, tmp_path):
    (tmp_path / "n.md").write_text("---\na: 1\n---\n# 标题\n\n这是**第一次**，[代码](https://example.com/a)\n\n![图](a.png)\n- C# 和 a_b\n",
                                   encoding="utf-8")
    note(photos, "--text", tmp_path / "n.md")
    text = (tmp_path / "photos-xiaohongshu/text.txt").read_text(encoding="utf-8")
    assert text == "标题\n\n这是第一次，代码 https://example.com/a\n\n\n- C# 和 a_b\n"


def test_a_note_can_be_one_video(video, tmp_path):
    made = note(video)
    assert made["files"] == ["video.mp4", "title.txt"] and "choose video.mp4" in made["steps_for_the_person"][0]


def test_a_folder_that_leaves_doubt_is_refused(photos, video):
    (photos / "a.heic").write_bytes(b"")
    assert "a.heic" in note(photos)
    (photos / "a.heic").rename(photos / "a.mp4")
    assert "1 videos and 3 pictures" in note(photos)
    assert "There is no file or folder" in note(photos / "gone")
