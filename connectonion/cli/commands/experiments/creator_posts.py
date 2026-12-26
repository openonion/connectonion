"""Posts made ready for Bilibili and Xiaohongshu (#4233). A person uploads them; co never signs in, fills in a page or posts."""

import json
import os
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

GUIDE = "Their limits, with links, are in docs/cli/bilibili-xiaohongshu.md"
bilibili_app = group(
    "bilibili",
    "Bilibili (B站): get a video ready to upload, within its limits.",
    f"no account; ffprobe, which comes with FFmpeg, must be installed. {GUIDE}",
    'prepare talk.mp4 --title "..." --tags Python,AI --cover cover.png',
    writes="Writes files on this computer only; a person uploads them.",
)
xiaohongshu_app = group(
    "xiaohongshu",
    "Xiaohongshu (小红书): get a note ready to post, within its limits.",
    "no account; for a video, ffprobe, which comes with FFmpeg. Leave the posting to a person: the site bans accounts "
    f"that AI runs alone. {GUIDE}",
    'prepare ./photos --title "..." --text note.md',
    writes="Writes files on this computer only; a person uploads them.",
)

UPLOAD = {"bilibili": "https://member.bilibili.com/platform/upload/video/frame",
          "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish"}
# The kinds that Bilibili's customer service names, December 2025.
VIDEO = set("mp4 flv avi wmv mov webm mpeg4 ts mpg rm rmvb mkv m4v".split())
PICTURE = {"jpg", "jpeg", "png", "webp"}

Title = typer.Option(..., help="Title of the post")
Text = typer.Option(None, help="Text file, UTF-8. In a .md file the Markdown signs are taken out, because the site shows them as they are")
Out = typer.Option(None, help="New folder to write; without it, the name of the video or folder plus the site's, next to it")
Anyway = typer.Option(False, "--anyway", help="Write the folder although a limit is broken, for example because the site's page shows a larger number today")


def _kind(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def _file(name: str) -> Path:
    path = Path(name).expanduser().resolve()
    if not path.is_file():
        raise ExperimentError(f"There is no file {name}. Next: check the path")
    return path


def _probe(path: Path, *show: str) -> dict:
    if not shutil.which("ffprobe"):
        raise ExperimentError("ffprobe is not installed; it comes with FFmpeg. Next: brew install ffmpeg, apt install ffmpeg "
                              "or winget install ffmpeg")
    done = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-of", "json", *show, str(path)],
                          stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise ExperimentError(f"{path.name} cannot be read: it is damaged, unfinished or of another kind. Next: play it, then "
                              "export it again")
    return json.loads(done.stdout)


def _video(path: Path) -> dict:
    found = _probe(path, "-show_format", "-show_streams")
    picture = next((stream for stream in found.get("streams", []) if stream.get("codec_type") == "video"
                    and not stream["disposition"].get("attached_pic")), None)
    seconds = float(found["format"].get("duration", 0))
    if not picture or not seconds:  # a sound file, or a picture under another name
        raise ExperimentError(f"{path.name} holds no video. Next: give the video file")
    # The length stands at the start of the file, so a download or export that broke off still claims all of it.
    last = _probe(path, "-read_intervals", f"{max(0, seconds - 10)}%", "-show_entries", "packet=pts_time,dts_time")
    times = [float(packet.get("pts_time") or packet.get("dts_time") or 0) for packet in last.get("packets", [])]
    if max(times, default=0) < seconds - 10:
        raise ExperimentError(f"{path.name} says it lasts {seconds:.0f} s, but its end is missing. Next: export or copy it again")
    rate = picture["avg_frame_rate"]
    return {"seconds": round(seconds, 1), "megabytes": round(path.stat().st_size / 2**20, 1), "width": picture["width"],
            "height": picture["height"], "fps": 0 if rate.endswith("/0") else round(float(Fraction(rate)), 2),
            "mbps": round(path.stat().st_size * 8 / seconds / 10**6, 2)}


def _picture(path: Path) -> dict:
    """Its real kind and size as a person sees it; a phone stores many photos lying on their side."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as picture:
            sideways = picture.getexif().get(0x0112, 1) >= 5
            size = picture.size[::-1] if sideways else picture.size
            return {"kind": picture.format.lower(), "width": size[0], "height": size[1]}
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ExperimentError(f"{path.name} cannot be read as a picture. Next: save it as jpg or png") from None


def _words(name: Optional[str]) -> str:
    if not name:
        return ""
    path = _file(name)
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ExperimentError(f"{path.name} is not UTF-8 text. Next: save it as UTF-8") from None
    return _plain(text) if _kind(path) == "md" else text


def _plain(text: str) -> str:
    """Markdown without its signs. A line that starts with # would read as a topic on these sites."""
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)
    text = re.sub(r"^#{1,6} +|!\[[^\]]*\]\([^)]*\)", "", text, flags=re.MULTILINE)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 \2", text)
    return re.sub(r"(\*\*|__)(\S.*?)\1", r"\2", text).strip()


def _tags(given: str) -> list:
    return [tag.strip().lstrip("#") for tag in re.split("[,，]", given) if tag.strip()]


def _over(rows: list) -> list:
    """(what, has, most, unit) rows that are over their limit, in words."""
    return [f"{what}: at most {most:g} {unit}, and this has {has:g}" for what, has, most, unit in rows if has > most]


def _finish(site: str, source: Path, out: Optional[str], files: dict, problems: list, anyway: bool, facts: dict, steps: list):
    """The folder with its files (a path is linked or copied, text is written), or every problem and no folder."""
    if problems and not anyway:
        raise ExperimentError("Nothing was written.\n" + "\n".join(problems) + "\nNext: correct these. Does the site's page "
                              "show a larger number today? Then add --anyway")
    target = Path(out).expanduser() if out else source.with_name(f"{source.stem}-{site}")
    if target.exists():
        raise ExperimentError(f"{target} exists already, and it may hold your changes. Next: --out <a new folder>")
    target.mkdir(parents=True)
    for name, content in files.items():
        if isinstance(content, str):
            (target / name).write_text(content + "\n", encoding="utf-8", newline="\n")
            continue
        try:
            os.link(content, target / name)  # a second name for the same file: no copy of a video of some GB
        except OSError:
            shutil.copyfile(content, target / name)
    emit({"folder": str(target), "files": list(files), **({"over_the_limit": problems} if problems else {}), "found": facts,
          "steps_for_the_person": steps})


@bilibili_app.command("prepare", epilog='Example: co bilibili prepare talk.mp4 --title "用 Python 写一个智能体" --tags Python,AI --cover cover.png')
def bilibili_prepare(
    video: str = typer.Argument(..., help="The video, finished"),
    title: str = Title,
    tags: str = typer.Option(..., help="With commas between; Bilibili asks for at least one"),
    text: Optional[str] = Text,
    cover: Optional[str] = typer.Option(None, help="Cover picture: jpg or png, at least 960x600, best 1146x717 or more"),
    subtitles: Optional[str] = typer.Option(None, help="Subtitle file for this video, such as .srt or .ass"),
    out: Optional[str] = Out, anyway: bool = Anyway,
):
    """Writes one folder with the video, cover, subtitles, title, text and tags, and prints the steps for the person. Names every published limit that is broken and then writes nothing. Nothing leaves this computer."""
    path, title, words, labels = _file(video), title.strip(), _words(text), _tags(tags)
    if _kind(path) not in VIDEO:
        raise ExperimentError(f"Bilibili takes {', '.join(sorted(VIDEO))}; {path.name} is none of them. Next: export it as mp4")
    facts = _video(path)
    problems = _over([
        ("size", facts["megabytes"], 4096, "MB"), ("length", facts["seconds"], 5 * 3600, "seconds"),
        ("width", facts["width"], 4096, "pixels"), ("height", facts["height"], 4096, "pixels"),
        ("frame rate", facts["fps"], 120, "fps"), ("average bitrate", facts["mbps"], 60, "Mbps"),
        ("title", len(title), 79, "characters"), ("text", len(words), 249, "characters"),
        ("tags", len(",".join(labels)), 199, "characters with their commas"),
    ])
    problems += [f"{what}: Bilibili asks for one" for what, given in (("title", title), ("tags", labels)) if not given]
    files = {f"video.{_kind(path)}": path, "title.txt": title, "tags.txt": "\n".join(labels)}
    files.update({"text.txt": words} if words else {})
    steps = [f"Open {UPLOAD['bilibili']}, sign in and choose video.{_kind(path)}", f"Fill in title.txt{', text.txt' * bool(words)} and "
             "each line of tags.txt, and choose the category (分区)"]
    if cover:
        picture = _file(cover)
        facts["cover"] = _picture(picture)
        problems += _cover_problems(picture, facts["cover"])
        files[f"cover.{_kind(picture)}"] = picture
        steps.append(f"Upload cover.{_kind(picture)} as the cover")
    steps += ["If AI made any of it, choose 该视频使用人工智能合成技术 under 创作声明; Chinese rules ask for it", "Read the preview and publish"]
    if subtitles:
        lines = _file(subtitles)
        problems += _subtitle_problems(lines, facts["seconds"])
        files[f"subtitles.{_kind(lines)}"] = lines
        steps.append(f"When the video is up, add subtitles.{_kind(lines)} from the subtitle menu (字幕) of its player")
    _finish("bilibili", path, out, files, problems, anyway, facts, steps)


def _cover_problems(path: Path, cover: dict) -> list:
    found = _over([("cover", path.stat().st_size / 2**20, 5, "MB")])
    if cover["kind"] not in ("jpeg", "png"):
        found.append(f"cover: Bilibili takes jpg and png, and this is {cover['kind']}")
    small = cover["width"] < 960 or cover["height"] < 600
    return found + [f"cover: at least 960x600 pixels, and this has {cover['width']}x{cover['height']}"] * small


def _subtitle_problems(path: Path, seconds: float) -> list:
    """Subtitles made for another cut are the mistake that nobody sees before the video is up."""
    packets = _probe(path, "-select_streams", "s", "-show_packets").get("packets", [])
    if not packets:
        return [f"subtitles: {path.name} holds none that FFmpeg can read"]
    end = max(float(packet.get("pts_time", 0)) + float(packet.get("duration_time", 0)) for packet in packets)
    return [f"subtitles: they go on until {end:.0f} s, and the video ends at {seconds:.0f} s"] if end > seconds + 1 else []


@xiaohongshu_app.command("prepare", epilog='Example: co xiaohongshu prepare ./photos --title "周末去哪儿" --text note.md --tags 悉尼,徒步')
def xiaohongshu_prepare(
    media: str = typer.Argument(..., help="A folder of pictures, one picture, or one video"),
    title: str = Title,
    text: Optional[str] = Text,
    tags: str = typer.Option("", help="Topics (话题), with commas between"),
    out: Optional[str] = Out, anyway: bool = Anyway,
):
    """Writes one folder with the numbered pictures or the video, title, text and topics, and prints the steps for the person. Names every published limit that is broken and then writes nothing. Nothing leaves this computer."""
    source = Path(media).expanduser().resolve()
    found = _media(source)
    title, words, labels = title.strip(), _words(text), _tags(tags)
    problems = _over([("title", len(title), 20, "characters"), ("text", len(words), 1000, "characters")])
    if _kind(found[0]) in VIDEO:
        chosen = f"video.{_kind(found[0])}"
        facts, files = _video(found[0]), {chosen: found[0]}
    else:
        problems += _over([("pictures", len(found), 18, "in one note")])
        files = {f"picture-{number:02}.{_kind(path)}": path for number, path in enumerate(found, 1)}
        facts = {name: {"from": path.name, **_picture(path)} for name, path in files.items()}
        chosen = "the pictures in the order of their numbers; the first is the cover"
    files.update({name: content for name, content in (("title.txt", title), ("text.txt", words),
                                                      ("tags.txt", "\n".join(labels))) if content})
    steps = [f"Open {UPLOAD['xiaohongshu']}, sign in and choose {chosen}", "Paste title.txt" + " and text.txt" * bool(words)]
    steps += ["For each line of tags.txt, type # and the word at the end of the text, and choose the topic from the list"] if labels else []
    steps += ["If AI made any of it, choose the page's AI label; Chinese rules ask for it", "Read the preview and publish"]
    _finish("xiaohongshu", source, out, files, problems, anyway, facts, steps)


def _media(source: Path) -> list:
    """The one video, or the pictures in the order a person counts: 2 before 10."""
    if not source.exists():
        raise ExperimentError(f"There is no file or folder {source}. Next: check the path")
    inside = [source] if source.is_file() else [path for path in source.iterdir() if path.is_file() and path.name[0] != "."]
    videos = [path for path in inside if _kind(path) in VIDEO]
    pictures = [path for path in inside if _kind(path) in PICTURE]
    other = [path.name for path in inside if path not in videos + pictures and _kind(path) not in ("md", "txt")]
    if other:
        raise ExperimentError(f"{', '.join(sorted(other)[:5])}: no jpg, png, webp or video. Next: save it as jpg or take it out")
    if len(videos) + bool(pictures) != 1:
        raise ExperimentError(f"A note is one video or a set of pictures; {source.name} holds {len(videos)} videos and "
                              f"{len(pictures)} pictures. Next: give the video itself, or a folder of pictures")
    return videos or sorted(pictures, key=lambda path: [int(part) if part.isdigit() else part for part in
                                                        re.split(r"(\d+)", path.name.lower())])
