"""Transcripts for co podcast (#4401): read SRT, WebVTT and JSON into timed sentences, make one on this computer when a
show has none, and find the pause where a cut should fall."""

import html
import json
import re
import sys
import tempfile
import wave
from array import array
from pathlib import Path

from .api import ExperimentError

CLOCK = r"(?:(\d+):)?(\d+):(\d\d[.,]\d+)"
CUE = re.compile(rf"\s*{CLOCK}\s+-->\s+{CLOCK}")
SENTENCE = re.compile(r".+?(?:[.?!…][\"')\]”’]*(?=\s|$)|[。？！]|$)")
LONGEST = 30  # seconds: a transcript without full stops is still cut into passages


def line(text) -> str:
    return "".join(one for one in " ".join((text or "").split()) if one.isprintable())


def _at(hours, minutes, seconds) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds.replace(",", "."))


def read_cues(text: str) -> list:
    """[{start, end, who, text}] of an SRT, WebVTT or podcast JSON transcript. who stays empty when nobody is named.
    Nothing when it cannot be read."""
    if text.lstrip("\ufeff \r\n").startswith("{"):
        try:
            return [{"start": float(one["startTime"]), "end": float(one.get("endTime") or one["startTime"]), "who": line(
                one.get("speaker")), "text": line(one["body"])} for one in json.loads(text.lstrip("\ufeff"))["segments"]]
        except (ValueError, KeyError, TypeError, AttributeError):
            return []
    cues, current = [], None
    for row in text.splitlines():
        timed = CUE.match(row)
        if timed:
            current = {"start": _at(*timed.groups()[:3]), "end": _at(*timed.groups()[3:]), "who": "", "text": ""}
            cues.append(current)
        elif not row.strip():
            current = None  # whatever follows, a number or a NOTE, belongs to no cue
        elif current:
            named = re.search(r"<v[^ >]* ([^>]+)>", row)
            current["who"] = line(html.unescape(named[1])) if named else current["who"]
            current["text"] = line(f"{current['text']} {html.unescape(re.sub(r'<[^>]+>', '', row))}")
    return [cue for cue in cues if cue["text"]]


def sentences(cues: list) -> list:
    """The same words, one entry for each sentence. Cues break anywhere, so a sentence that starts inside one gets the
    time its place in the cue suggests."""
    done, current = [], None
    for cue in cues:
        length = len(cue["text"])
        for part in SENTENCE.finditer(cue["text"]):
            start, end = (cue["start"] + (cue["end"] - cue["start"]) * at / length for at in part.span())
            if current and (current["who"] != cue["who"] or start - current["start"] > LONGEST):
                done.append(current)
                current = None
            current = current or {"start": start, "who": cue["who"], "text": ""}
            current.update(end=end, text=f"{current['text']} {part[0].strip()}".strip())
            if re.search(r"[.?!…。？！][\"')\]”’]*$", part[0]):
                done.append(current)
                current = None
    return done + ([current] if current else [])


def passages(spoken: list) -> list:
    """Sentences joined into passages of about half a minute by one speaker."""
    joined = []
    for one in spoken:
        last = joined[-1] if joined else None
        if last and last["who"] == one["who"] and one["start"] - last["start"] < LONGEST:
            last.update(end=one["end"], text=f"{last['text']} {one['text']}")
        else:
            joined.append(dict(one))
    return joined


def media(function, *arguments):
    """One of co asr's audio functions, with its errors turned into this command's."""
    from ....audio_asr import ASRError

    try:
        return function(*arguments)
    except ASRError as error:
        raise ExperimentError(str(error)) from None


def pause(audio: Path, near: float, reach: float) -> float:
    """The middle of the quietest 0.4 seconds within reach of a moment. Between sentences people stop for longer than
    between words, so that is where this lands."""
    from ....asr_media import export_window

    first = max(0.0, near - reach)
    with tempfile.TemporaryDirectory() as folder:
        sound = Path(folder) / "near.wav"
        media(export_window, audio, sound, first, near + reach)
        with wave.open(str(sound)) as file:
            samples = array("h", file.readframes(file.getnframes()))
    steps = [sum(map(abs, samples[at:at + 320])) for at in range(0, len(samples) - 319, 320)]  # 20 ms each
    if len(steps) < 20:
        return near
    loud = [sum(steps[at:at + 20]) for at in range(len(steps) - 19)]
    return first + (loud.index(min(loud)) + 10) * 0.02


def between_sentences(audio: Path, cues: list, first: float, last: float) -> tuple:
    """Widen the part to whole sentences, then move each end to the pause that is really in the sound."""
    spoken = [one for one in sentences(cues) if (one["start"] >= first or one["end"] > first + 1) and one["start"] < last]
    if not spoken:
        return pause(audio, first, 5), pause(audio, last, 5)
    return pause(audio, spoken[0]["start"], 1.5), pause(audio, spoken[-1]["end"], 1.5)


def need_model(name: str) -> None:
    from ....asr_models import MODELS, installed

    if name not in MODELS:
        raise ExperimentError(f"--make takes one of {', '.join(MODELS)}. Next: co asr models")
    if not installed(name):
        raise ExperimentError(f"The model {name} is not on this computer yet ({MODELS[name].size / 1e6:.0f} MB). "
                              f"Next: co asr install {name}")


def make_cues(audio: Path, model: str) -> list:
    """Transcribe on this computer with a model of co asr, piece by piece, so that every piece has a time."""
    from ....asr_local import recognize
    from ....asr_media import export_window, probe_duration

    whole, start, cues = media(probe_duration, audio), 0.0, []
    print(f"Making a transcript of {whole / 60:.0f} minutes on this computer.", file=sys.stderr)
    with tempfile.TemporaryDirectory() as folder:
        piece = Path(folder) / "piece.wav"
        while whole - start > 0.5:
            end = whole if whole - start < 15 else pause(audio, start + 12, 2.5)
            media(export_window, audio, piece, start, end)
            text = line(media(recognize, piece, model))
            cues += [{"start": start, "end": end, "who": "", "text": text, "made": True}] if text else []
            start = end
    return cues
