"""DaVinci Resolve (#4285): a rough cut as a timeline file that Resolve opens. Resolve itself is never touched.

The file is FCPXML 1.10, which Resolve 18 and later import. Studio has its own MCP server for work inside the program, so
co writes no other: docs/cli/resolve.md says how co mcp reaches it.
"""

import json
import math
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

import typer

from .api import ExperimentError, emit, group

resolve_app = group(
    "resolve",
    "DaVinci Resolve: a rough cut without the pauses, as a new timeline.",
    "FFmpeg must be installed. The timeline file opens in Resolve 18 or later, the free version and Studio: File > Import > "
    "Timeline. Work inside Resolve, such as rendering, goes through the server that Studio 21.1 brings; see docs/cli/resolve.md",
    "cut talk.mp4 --output rough.fcpxml",
    writes="Writes one timeline file on this computer; your videos and your projects stay as they are.",
)

RATES = [Fraction(rate, 1001) for rate in (24000, 30000, 48000, 60000, 120000)] + [
    Fraction(rate) for rate in (24, 25, 30, 48, 50, 60, 100, 120)]


def _run(program: str, *arguments: str) -> subprocess.CompletedProcess:
    if not shutil.which(program):
        raise ExperimentError(f"{program} is not installed; it is part of FFmpeg. Next: brew install ffmpeg, apt install ffmpeg "
                              "or winget install ffmpeg")
    done = subprocess.run([program, *arguments], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise ExperimentError(f"{Path(arguments[-1] if program == 'ffprobe' else arguments[2]).name} cannot be read as a video. "
                              "Next: play it, then export it again")
    return done


def _video(name: str) -> dict:
    """What the timeline must say about one file. Resolve finds a file by its path, its length and its first timecode."""
    path = Path(name).expanduser().resolve()
    if not path.is_file():
        raise ExperimentError(f"There is no file {name}. Next: check the path")
    found = json.loads(_run("ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", str(path)).stdout)
    streams = found.get("streams", [])
    picture = next((stream for stream in streams if stream.get("codec_type") == "video"
                    and not stream["disposition"].get("attached_pic")), None)
    sound = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    seconds = float((picture or {}).get("duration") or found["format"].get("duration", 0))
    if not picture or not seconds:
        raise ExperimentError(f"{path.name} holds no video. Next: give a video file")
    rate = _rate(path, picture)
    turned = any(abs(int(side.get("rotation", 0))) % 180 == 90 for side in picture.get("side_data_list", []))
    size = (picture["height"], picture["width"]) if turned else (picture["width"], picture["height"])
    codes = [stream.get("tags", {}).get("timecode") for stream in streams] + [found["format"].get("tags", {}).get("timecode")]
    return {"path": path, "rate": rate, "frames": round(seconds * rate), "size": size, "channels": (sound or {}).get("channels", 0),
            "first": _timecode(next((code for code in codes if code), "00:00:00:00"), rate)}


def _rate(path: Path, picture: dict) -> Fraction:
    average, stated = (Fraction(0) if picture[name].endswith("/0") else Fraction(picture[name])
                       for name in ("avg_frame_rate", "r_frame_rate"))
    for given, allowed in ((average, 0.0005), (stated, 0.01)):  # a phone's 30 is 29.98 on average
        rate = min(RATES, key=lambda known: abs(known - given))
        if abs(rate - average) / rate <= allowed:
            return rate
    raise ExperimentError(f"{path.name} has a changing frame rate, {float(average):.2f} a second on average, as many screen "
                          f"recorders make, and its cuts would drift. Next: ffmpeg -i '{path.name}' -r 30 -crf 18 '{path.stem}-30.mp4'")


def _timecode(code: str, rate: Fraction) -> int:
    """The frame that a camera's timecode names. With ; before the frames, two numbers are left out each minute but the tenth."""
    if not re.fullmatch(r"\d+[:;.]\d+[:;.]\d+[:;.]\d+", code):
        return 0
    hours, minutes, seconds, frames = map(int, re.split("[:;.]", code))
    whole, minutes = round(rate), hours * 60 + minutes
    dropped = whole // 15 * (minutes - minutes // 10) if re.search("[;.]", code) else 0
    return (minutes * 60 + seconds) * whole + frames - dropped


def _heard(video: dict, sound_filter: str) -> str:
    """What an FFmpeg filter reports about the first sound track."""
    return _run("ffmpeg", "-nostdin", "-i", str(video["path"]), "-map", "0:a:0", "-af", sound_filter, "-f", "null", "-").stderr


def _room(video: dict) -> tuple:
    """(how loud the quietest moments are, below which level a pause lies), in dB. Every room and microphone differs."""
    said = _heard(video, "astats=measure_perchannel=none:measure_overall=Noise_floor+RMS_level")
    level = {name: max(float(value), -90) for name, value in re.findall(r"(Noise floor|RMS level) dB: (-?[\d.]+|-inf)", said)}
    floor, average = level.get("Noise floor", -90), level.get("RMS level", -90)
    return floor, max(-50, min(floor + 10, average - 3))


def _pauses(video: dict, below: float, pause: float) -> list:
    """[(start, end) of each quiet stretch, in seconds]."""
    said = _heard(video, f"silencedetect=noise={below}dB:d={pause}")
    starts = [float(value) for value in re.findall(r"silence_start: (-?[\d.]+)", said)]
    ends = [float(value) for value in re.findall(r"silence_end: (-?[\d.]+)", said)]
    return list(zip(starts, ends + [float(video["frames"] / video["rate"])]))  # one that lasts until the end may have no end


def _without(pauses: list, video: dict, margin: float) -> list:
    """[(first, end) in frames] of what stays, with the margin left on both sides of every cut inside the video."""
    keep, at, rate, last = [], 0, video["rate"], video["frames"]
    for start, end in pauses:  # sound and picture rarely start or end on the same frame, hence the 0.1
        until = math.ceil((start + margin) * rate) if start > 0.1 else 0
        after = math.floor((end - margin) * rate) if end < last / rate - 0.1 else last
        if after <= until:
            continue
        if until > at:
            keep.append((at, until))
        at = after
    return keep + [(at, last)] if at < last else keep


def _parts(given: str, video: dict) -> list:
    """'12-40.5,1:05-1:20' as frames."""
    parts = []
    for part in given.split(","):
        found = re.fullmatch(r"\s*([\d:.]+)\s*-\s*([\d:.]+)\s*", part)
        try:
            start, end = (sum(float(piece) * 60 ** place for place, piece in enumerate(reversed(time.split(":"))))
                          for time in found.groups())
        except (AttributeError, ValueError):
            raise ExperimentError(f"--parts: {part.strip() or 'an empty part'} is no part. Next: --parts 12-40.5,1:05-1:20") from None
        first, last = round(start * video["rate"]), round(end * video["rate"])
        if not first < last <= video["frames"] + 1:
            raise ExperimentError(f"--parts: {part.strip()} does not fit; the video is {float(video['frames'] / video['rate']):.1f} "
                                  "seconds long. Next: give start-end inside it")
        parts.append((first, min(last, video["frames"])))
    return parts


def _fcpxml(name: str, cuts: list) -> ElementTree.ElementTree:
    """[(video, its parts)] one after the other. Times are exact fractions of a second, as the format asks."""
    rate = cuts[0][0]["rate"]

    def time(frames: int) -> str:
        return f"{frames * rate.denominator}/{rate.numerator}s"

    root = ElementTree.Element("fcpxml", version="1.10")
    resources = ElementTree.SubElement(root, "resources")
    project = ElementTree.SubElement(ElementTree.SubElement(ElementTree.SubElement(root, "library"), "event", name="co"),
                                     "project", name=name)
    sequence = ElementTree.SubElement(project, "sequence", format="f0", tcStart="0s", tcFormat="NDF", audioLayout="stereo",
                                      audioRate="48k")
    spine, at = ElementTree.SubElement(sequence, "spine"), 0
    for number, (video, parts) in enumerate(cuts):
        width, height = map(str, video["size"])
        ElementTree.SubElement(resources, "format", id=f"f{number}", name="FFVideoFormatRateUndefined", frameDuration=time(1),
                               width=width, height=height)
        sound = {"hasAudio": "1", "audioSources": "1", "audioChannels": str(video["channels"])} if video["channels"] else {}
        asset = ElementTree.SubElement(resources, "asset", id=f"v{number}", name=video["path"].stem, start=time(video["first"]),
                                       duration=time(video["frames"]), hasVideo="1", format=f"f{number}", **sound)
        ElementTree.SubElement(asset, "media-rep", kind="original-media", src=video["path"].as_uri())
        for first, end in parts:
            ElementTree.SubElement(spine, "asset-clip", name=video["path"].stem, ref=f"v{number}", offset=time(at),
                                   start=time(video["first"] + first), duration=time(end - first), tcFormat="NDF")
            at += end - first
    ElementTree.indent(root)
    return ElementTree.ElementTree(root)


@resolve_app.command("cut", epilog='Example: co resolve cut intro.mp4 talk.mp4 --output rough.fcpxml  |  co resolve cut talk.mp4 '
                                   '--parts 0:12-0:40,1:05-1:20 --output best.fcpxml')
def cut(
    videos: list[str] = typer.Argument(..., help="Videos in the order of the timeline; all of one frame rate"),
    output: str = typer.Option(..., "--output", "-o", help="Timeline file to write, ending in .fcpxml"),
    parts: Optional[str] = typer.Option(None, help="Keep these parts of one video, start-end with commas between, and look for no pauses"),
    below: Optional[float] = typer.Option(None, min=-90, max=0, help="A pause is quieter than this, in dB; otherwise 10 above the quietest moments of each video"),
    pause: float = typer.Option(0.6, min=0.1, max=60, help="A pause is at least this long, in seconds"),
    margin: float = typer.Option(0.15, min=0, max=5, help="Seconds of each pause to leave on both sides of a cut"),
):
    """Writes a timeline file of the videos without their pauses, or of the parts you name. Every cut stays open to change in Resolve: the videos themselves are not touched."""
    target = Path(output).expanduser().resolve()
    if target.suffix.lower() != ".fcpxml" or not target.parent.is_dir():
        raise ExperimentError(f"--output {output} must be a file that ends in .fcpxml, in a folder that exists. Next: --output rough.fcpxml")
    if target.exists():
        raise ExperimentError(f"{target} exists already. Next: choose another name")
    if parts and len(videos) > 1:
        raise ExperimentError("--parts is for one video. Next: make one timeline for each video")
    found = [_video(name) for name in videos]
    if len({video["rate"] for video in found}) > 1:
        rates = ", ".join(f"{video['path'].name} {float(video['rate']):.2f}" for video in found)
        raise ExperimentError(f"One timeline has one frame rate, and these differ: {rates}. Next: make one timeline for each rate")
    cuts, files = [], []
    for video in found:
        kept, loud = (_parts(parts, video), {}) if parts else _spoken(video, below, pause, margin)
        cuts.append((video, kept))
        files.append({"file": str(video["path"]), "seconds": round(float(video["frames"] / video["rate"]), 1), "kept_seconds":
                      round(float(sum(end - first for first, end in kept) / video["rate"]), 1), "clips": len(kept), **loud})
    _fcpxml(target.stem, cuts).write(target, encoding="utf-8", xml_declaration=True)
    emit({"timeline": str(target), "files": files, "seconds": round(sum(file["kept_seconds"] for file in files), 1),
          "next": "In DaVinci Resolve: File > Import > Timeline, and choose this file. It makes a new timeline."})


def _spoken(video: dict, below: Optional[float], pause: float, margin: float) -> tuple:
    if not video["channels"]:
        raise ExperimentError(f"{video['path'].name} has no sound, so it has no pauses to find. Next: --parts 0:12-0:40")
    floor, found = _room(video)
    level = found if below is None else below
    pauses = _pauses(video, level, pause)
    kept = _without(pauses, video, margin)
    if not kept:
        raise ExperimentError(f"All of {video['path'].name} is quieter than {level:.0f} dB. Next: a lower --below, or --parts 0:12-0:40")
    facts = {"pauses": len(pauses), "quietest_db": round(floor, 1), "pause_below_db": round(level, 1)}
    return kept, facts if pauses else {**facts, "note": f"No pause of {pause:g} s was found. Try a shorter --pause or a higher --below"}
