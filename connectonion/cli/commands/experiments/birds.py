"""co birds (#4309): name the birds in a recording or at the microphone, on this computer, with the BirdNET team's model."""

import datetime
import subprocess
import sys
import wave
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group
from .planes import LAT, LON, PLACE, _where

birds_app = group(
    "birds",
    "Birds: name them from a recording or at the microphone. The sound stays on this computer.",
    # \\[ because the help would take [birds] for a style tag and drop it
    "pip install 'connectonion\\[birds]' and FFmpeg. The first use downloads the models, about 300 MB; after that no "
    "internet is needed. Made with BirdNET 3.0 by the BirdNET team, not made or endorsed by them. Its rules forbid any "
    "use that harms wildlife or helps to find rare species in order to harm them: "
    "https://github.com/birdnet-team/birdnet-V3.0-dev/blob/main/ACCEPTABLE_USE.md",
    "name morning.m4a --lat -33.87 --lon 151.21",
    writes="listen writes sound files only with --save, and only clips in which it heard a bird and no person.",
)

# Never the 2.4 models: their licence is for non-commercial use only. These two are Apache 2.0.
ACOUSTIC, GEO = ("acoustic", "3.0", "onnx"), ("geo", "4.0", "onnx")
RATE, SEGMENT = 32_000, 3        # what the model hears: samples a second, and seconds it judges at once
UNSURE = 0.25                    # below this score nothing is told
PERSON = "Homo sapiens_Human"
NO_ANIMAL = {"Aircraft", "Boat", "Chainsaw", "Engine", "Explosion", "Fire", "Fireworks", "Gun", "Hammer", "Motor vehicle",
             "Music", "Power tool", "Sawing", "Siren", "Train", "Vehicle horn", "Homo sapiens", "Canis familiaris"}
CREDIT = "BirdNET 3.0. A score is the model's guess, not a chance of being right."
DATE = typer.Option(None, "--date", formats=["%Y-%m-%d"], help="The day of the recording, with a place. Default: today")
SURE = typer.Option(0.5, "--sure", min=UNSURE, max=0.99, help="The score from which a name counts as sure")


def _load(what: tuple, **options):
    try:
        import birdnet
    except ImportError:
        raise ExperimentError("The bird model's program is not installed. Next: pip install 'connectonion[birds]'") from None
    try:
        return birdnet.load(*what, **options)
    except (OSError, RuntimeError, ValueError) as error:  # what birdnet documents for a failed or refused download
        raise ExperimentError(f"The {what[0]} model could not be loaded: {' '.join(str(error).split())[:300]} Next: check "
                              "the internet connection, which the first use needs, and run it again") from None


def _week(day: datetime.date) -> int:
    """The model's year has 48 weeks, four to a month, so it is not the week in a calendar."""
    return (day.month - 1) * 4 + min((day.day - 1) // 7, 3) + 1


def _expected(model, place: Optional[str], lat: Optional[float], lon: Optional[float], date) -> tuple:
    """(the names to listen for, what to say about the place). Without a place, every animal the model knows."""
    if not (place or lat is not None or lon is not None):
        everything = {name for name in model.species_list if name.split("_")[0] not in NO_ANIMAL}
        return everything, {"note": "Give a place, and birds that do not live there are left out."}
    if not place and (lat is None or lon is None):
        raise ExperimentError("A place is a name, or both --lat and --lon. Next: co birds name --help")
    lat, lon, found = _where(place, lat, lon)
    day = (date or datetime.datetime.now()).date()
    names = model.species_list_for(_load(GEO).predict(lat, lon, week=_week(day), min_confidence=0.1))
    names = {name for name in names if name.split("_")[0] not in NO_ANIMAL}
    if not names:  # an empty list would mean no limit at all to the model
        raise ExperimentError("The model expects no bird that it knows at that place and time. Next: check --lat and --lon")
    return names, {"place": {"name": found, "lat": lat, "lon": lon}, "date": str(day), "species_expected": len(names)}


def _hear(model, names: set, source: list, block: int):
    """Yield (seconds from the start, samples, [(offset, name, score)]) for each block of sound that FFmpeg delivers."""
    import numpy

    from ....asr_media import _tool
    from ....audio_asr import ASRError

    try:
        command = [_tool("ffmpeg"), "-v", "error", "-nostdin", *source, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    except ASRError as error:
        raise ExperimentError(str(error).replace("co asr", "co birds")) from None
    start = 0
    with model.predict_session(custom_species_list=names | {PERSON}, default_confidence_threshold=UNSURE, n_workers=1) as session, \
            subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as sound:
        while data := sound.stdout.read(block * RATE * 2):
            samples = numpy.frombuffer(data, dtype="<i2")
            table = session.run_arrays((samples, RATE)).to_dataframe()
            yield start, samples, [(float(row.start_time), row.species_name, float(row.confidence)) for row in table.itertuples()]
            start += block
        problem = sound.stderr.read().decode("utf-8", "replace").strip()
    if sound.returncode:
        raise ExperimentError(f"FFmpeg could not read the sound: {problem.splitlines()[-1] if problem else 'no reason given'}. "
                              "Next: play the file, or check the microphone's name and permission")


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


@birds_app.command("name", epilog="Example: co birds name morning.m4a --lat -33.87 --lon 151.21 --date 2026-12-26")
def name(
    recording: Path = typer.Argument(..., help="A sound or video file, such as a phone's voice memo"),
    place: Optional[str] = typer.Option(None, "--place", help=PLACE.help), lat: Optional[float] = LAT, lon: Optional[float] = LON,
    date: Optional[datetime.datetime] = DATE, sure: float = SURE,
):
    """Name the birds in a recording, with a score and the times where each is heard. Frogs, insects and mammals it knows are named too. Read-only."""
    if not recording.expanduser().is_file():
        raise ExperimentError(f"There is no file {recording}. Next: check the path")
    model = _load(ACOUSTIC, precision="fp16")
    names, about = _expected(model, place, lat, lon, date)
    heard, seconds = {}, 0.0
    source = ["-protocol_whitelist", "file,pipe", "-i", str(recording.expanduser().absolute()), "-map", "0:a:0"]
    for start, samples, found in _hear(model, names, source, 20 * SEGMENT):
        seconds += len(samples) / RATE
        for offset, species, score in found:
            if species != PERSON:
                heard.setdefault(species, []).append((start + offset, score))
    birds = [{"name": species.split("_")[1], "scientific": species.split("_")[0], "score": round(max(score for _, score in times), 2),
              "sure": max(score for _, score in times) >= sure, "segments": len(times), "at": [_clock(at) for at, _ in sorted(times)[:10]]}
             for species, times in heard.items()]
    birds.sort(key=lambda bird: -bird["score"])
    emit({"seconds": round(seconds), "heard": birds, **about, **({} if birds else {"note": "No bird was recognised. A faint "
          "or far bird is easily missed."}), "source": CREDIT})


def _microphone(device: Optional[str]) -> list:
    if sys.platform == "darwin":
        return ["-f", "avfoundation", "-i", f":{device or 'default'}"]
    if sys.platform == "win32":
        if not device:
            raise ExperimentError("Windows needs the microphone's name in --microphone. This lists them: "
                                  "ffmpeg -list_devices true -f dshow -i dummy")
        return ["-f", "dshow", "-i", f"audio={device}"]
    return ["-f", "pulse", "-i", device or "default"]


def _keep(folder: Path, now: datetime.datetime, species: str, clip) -> str:
    path = folder / f"{now:%Y%m%d-%H%M%S}-{species.split('_')[1].replace(' ', '-').replace('/', '-')}.wav"
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(clip.tobytes())
    return str(path)


@birds_app.command("listen", epilog="Example: co birds listen --minutes 10 --lat -33.87 --lon 151.21 --save clips")
def listen(
    minutes: float = typer.Option(10, "--minutes", "-m", min=0.1, max=1440, help="How long to listen"),
    place: Optional[str] = typer.Option(None, "--place", help=PLACE.help), lat: Optional[float] = LAT, lon: Optional[float] = LON,
    sure: float = SURE,
    save: Optional[Path] = typer.Option(None, "--save", help="Keep each bird's 3-second clip in this folder. Default: keep no sound"),
    microphone: Optional[str] = typer.Option(None, "--microphone", help="Another microphone than the default, by FFmpeg's name for it"),
):
    """Listen at the microphone and print one JSON line when a bird starts to call: time, name, score. A bird that keeps calling is told again after a minute of silence.

    A microphone also hears people. Read-only without --save: no sound is kept, and a clip in which the model recognises a voice is not kept.
    """
    source = ["-t", str(minutes * 60), *_microphone(microphone)]
    model = _load(ACOUSTIC, precision="fp16")
    names, _ = _expected(model, place, lat, lon, None)
    if save:
        save.expanduser().mkdir(parents=True, exist_ok=True)
    last, began = {}, None
    for start, samples, found in _hear(model, names, source, 3 * SEGMENT):
        began = began or datetime.datetime.now().astimezone() - datetime.timedelta(seconds=len(samples) / RATE)
        if not start and not samples.any():
            raise ExperimentError("The microphone gives only silence. Next: allow the app you run this in to use the microphone "
                                  "(on a Mac: System Settings > Privacy & Security > Microphone), or give --microphone")
        voices = {offset for offset, species, _ in found if species == PERSON}
        for offset, species, score in sorted(found):
            at = start + offset
            if species == PERSON or score < sure:
                continue
            if at - last.get(species, -61) > 60:
                now, begin = began + datetime.timedelta(seconds=at), int(offset * RATE)
                clip = samples[begin:begin + SEGMENT * RATE]
                kept = {"clip": _keep(save.expanduser(), now, species, clip)} if save and offset not in voices else {}
                emit({"time": now.isoformat(timespec="seconds"), "name": species.split("_")[1],
                      "scientific": species.split("_")[0], "score": round(score, 2), **kept})
                sys.stdout.flush()
            last[species] = at
    print(f"Listened for {minutes:g} minutes, {len(last)} species. {CREDIT}", file=sys.stderr)
