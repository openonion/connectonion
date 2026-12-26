"""co midi (#4262): notes as JSON into a MIDI file and back, and a MIDI file played on a connected instrument."""

import json
import re
import signal
import sys
from collections import Counter
from pathlib import Path

import typer

from .api import ExperimentError, emit, group

midi_app = group(
    "midi",
    "MIDI: write a melody or chords as a file that GarageBand, Logic and any synth can open, read one back as notes, "
    "and play it on a connected instrument or music app.",
    "pip install 'connectonion\\[midi]'. write and read need only mido (pip install mido). On a Mac, play reaches "
    "GarageBand through the IAC Driver, which a person turns on once in Audio MIDI Setup",
    "write verse.json verse.mid",
    writes="write Creates a new file; play Sends notes, which make sound at once; ports and read are Read-only.",
)

TICKS = 480  # per beat; divides evenly into triplets and 32nd notes
DRUMS = 9    # the tenth MIDI channel, where every General MIDI synth keeps its drum kit
NAMES = "C C# D D# E F F# G G# A A# B".split()
FORMAT = "Next: co midi write --help shows the format"
# A file can also hold system messages, and those can overwrite the sounds saved in an instrument.
PLAYED = {"note_on", "note_off", "program_change", "control_change", "pitchwheel", "aftertouch", "polytouch"}


def _mido():
    try:
        import mido
    except ImportError:
        raise ExperimentError("The mido package is missing. Next: pip install 'connectonion[midi]', or only pip "
                              "install mido when you do not need play") from None
    return mido


def _name(pitch: int) -> str:
    return NAMES[pitch % 12] + str(pitch // 12 - 1)


def _pitch(name) -> int:
    """The MIDI number of a note. C4 is middle C, number 60."""
    found = re.fullmatch(r"([A-Ga-g])([#b]?)(-?\d)", str(name))
    number = name if type(name) is int else -1
    if found:
        number = NAMES.index(found[1].upper()) + {"#": 1, "b": -1, "": 0}[found[2]] + 12 * (int(found[3]) + 1)
    if not 0 <= number <= 127:
        raise ExperimentError(f"{name!r} is not a note from C-1 to G9, such as D3, F#3 or Bb3 (C4 is middle C). {FORMAT}")
    return number


def _number(holder: dict, field: str, low: float, high: float, default=None, whole: bool = False):
    value = holder.get(field, default)
    if type(value) not in ((int,) if whole else (int, float)) or not low <= value <= high:
        raise ExperimentError(f"{field} must be a {'whole ' if whole else ''}number from {low:g} to {high:g}, "
                              f"got {value!r} in {str(holder)[:120]}. {FORMAT}")
    return value


def _song(path: str) -> dict:
    """The JSON of a song: an object with tracks, or only a list of notes for one track."""
    try:
        text = sys.stdin.read() if path == "-" else Path(path).expanduser().read_text(encoding="utf-8")
        song = json.loads(text)
    except (OSError, ValueError) as error:
        raise ExperimentError(f"Cannot read {path} as JSON: {error}. {FORMAT}") from None
    song = {"tracks": [{"notes": song}]} if isinstance(song, list) else song
    tracks = song.get("tracks") if isinstance(song, dict) else None
    if not isinstance(tracks, list) or not tracks or not all(isinstance(one, dict) for one in tracks):
        raise ExperimentError(f"{path} must hold a list of notes, or an object with tracks. {FORMAT}")
    return song


def _events(notes) -> list:
    """(tick, on or off, pitch, velocity) in playing order. At one moment, notes end before others start."""
    if not isinstance(notes, list) or not notes or not all(isinstance(one, dict) for one in notes):
        raise ExperimentError(f"Every track needs notes, a list of objects with at, notes and beats. {FORMAT}")
    spans = []
    for one in notes:
        start = round(_number(one, "at", 0, 100_000) * TICKS)
        end = start + max(1, round(_number(one, "beats", 0.001, 10_000) * TICKS))
        names = one.get("notes")
        if not isinstance(names, list) or not names:
            raise ExperimentError(f"notes must be a list of note names, got {names!r} at beat {one['at']:g}. {FORMAT}")
        spans += [(_pitch(name), start, end, _number(one, "velocity", 1, 127, 80, whole=True)) for name in names]
    spans.sort()
    for before, after in zip(spans, spans[1:]):
        if before[0] == after[0] and after[1] < before[2]:
            raise ExperimentError(f"{_name(after[0])} starts at beat {after[1] / TICKS:g} while the same note still sounds, "
                                  "which MIDI cannot hold. Next: shorten the first one, or use another track")
    return sorted([(start, True, pitch, velocity) for pitch, start, _, velocity in spans]
                  + [(end, False, pitch, 0) for pitch, _, end, _ in spans])


def _track(mido, one: dict, channel: int):
    """One mido track. In a MIDI file each event says how many ticks after the one before it comes."""
    track = mido.MidiTrack([mido.MetaMessage("track_name", name=str(one.get("name") or f"Track {channel + 1}"))])
    if channel != DRUMS:
        program = _number(one, "program", 0, 127, 0, whole=True)
        track.append(mido.Message("program_change", channel=channel, program=program))
    now = 0
    for tick, starts, pitch, velocity in _events(one.get("notes")):
        kind = "note_on" if starts else "note_off"
        track.append(mido.Message(kind, channel=channel, note=pitch, velocity=velocity, time=tick - now))
        now = tick
    return track


@midi_app.command("write", epilog="Example: co midi write verse.json verse.mid  |  co midi write - verse.mid")
def write(song: str = typer.Argument(..., metavar="SONG.json", help="The song as JSON, or - for stdin"),
          output: Path = typer.Argument(..., metavar="OUT.mid", help="New .mid file; one that exists is never replaced")):
    """Creates a MIDI file from notes in JSON. The format:

    {"tempo": 96, "time": "4/4", "tracks": [{"name": "Piano", "program": 0, "notes": [{"at": 0, "notes": ["D3", "F3", "A3"],
    "beats": 4, "velocity": 80}]}]}. at and beats count quarter notes from 0. C4 is middle C; GarageBand calls that key C3.
    program is the General MIDI sound: 0 piano, 24 guitar, 32 bass, 48 strings; "drums": true makes a drum track
    (C2 kick, D2 snare, F#2 hi-hat). Only at, notes and beats are required, and a bare list of notes is one track.
    """
    mido, output, given = _mido(), output.expanduser(), _song(song)
    if output.suffix.lower() not in (".mid", ".midi") or output.exists() or not output.parent.is_dir():
        raise ExperimentError(f"{output} must be a new .mid file in a folder that exists. Next: give another name")
    time = re.fullmatch(r"(\d{1,2})/(1|2|4|8|16)", str(given.get("time", "4/4")))
    if not time or not int(time[1]):
        raise ExperimentError(f"time must look like 4/4 or 6/8, got {given['time']!r}. {FORMAT}")
    tempo = mido.bpm2tempo(_number(given, "tempo", 10, 400, 120))
    channels = iter([number for number in range(16) if number != DRUMS])
    if sum(not one.get("drums") for one in given["tracks"]) > 15:
        raise ExperimentError("MIDI has room for 15 tracks beside the drums. Next: put some of them together")
    file = mido.MidiFile(ticks_per_beat=TICKS, charset="utf-8")
    file.tracks.append(mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=tempo), mido.MetaMessage(
        "time_signature", numerator=int(time[1]), denominator=int(time[2]))]))
    file.tracks += [_track(mido, one, DRUMS if one.get("drums") else next(channels)) for one in given["tracks"]]
    file.save(output)
    emit({"written": str(output), "tracks": len(given["tracks"]), "seconds": round(file.length, 1)})


def _open(mido, path: Path):
    try:
        try:
            file = mido.MidiFile(path.expanduser(), charset="utf-8")
        except UnicodeDecodeError:  # names in older files are Latin-1, which can hold any byte
            file = mido.MidiFile(path.expanduser())
    except FileNotFoundError:
        raise ExperimentError(f"{path}: no such file. Next: check the path") from None
    except (OSError, EOFError, ValueError, LookupError) as error:
        raise ExperimentError(f"{path} is not a MIDI file, or it is damaged ({str(error) or type(error).__name__}). "
                              "Next: export it again as Standard MIDI") from None
    if file.type == 2 or file.ticks_per_beat <= 0:
        raise ExperimentError(f"{path} is not one song in beats. Next: export it again as Standard MIDI type 1")
    return file


def _parts(file) -> tuple:
    """(what the song says of itself, notes by track and channel, how many messages of each kind are left out)."""
    said, parts, left_out = {}, {}, Counter()
    for number, track in enumerate(file.tracks):
        tick, sounding = 0, {}
        for message in track:
            tick += message.time
            kind, channel = message.type, getattr(message, "channel", None)
            if kind == "note_on" and message.velocity:
                sounding.setdefault((channel, message.note), []).append((tick, message.velocity))
            elif kind in ("note_on", "note_off"):
                if sounding.get((channel, message.note)):
                    start, velocity = sounding[channel, message.note].pop(0)
                    chords = parts.setdefault((number, channel), {})
                    chords.setdefault((start, tick - start, velocity), []).append(message.note)
            elif kind in ("set_tempo", "time_signature") and kind not in said:
                said[kind] = message
            elif kind == "program_change" and (kind, channel) not in said:
                said[kind, channel] = message.program
            elif kind not in ("track_name", "end_of_track"):
                left_out[kind] += 1
        left_out["notes that never end"] += sum(map(len, sounding.values()))
    return said, parts, {kind: count for kind, count in left_out.items() if count}


@midi_app.command("read", epilog="Example: co midi read verse.mid  |  co midi read song.mid --summary")
def read(path: Path = typer.Argument(..., metavar="FILE.mid", help="A .mid file"),
         summary: bool = typer.Option(False, "--summary", help="Tracks and counts without the notes, for a long song")):
    """Show a MIDI file as JSON: tempo, tracks and notes, in the shape that co midi write takes. Read-only.

    Notes that start and end together are one chord. Sharps are written for flats, so Bb3 reads as A#3. left_out counts
    what the shape has no place for, such as pedal, pitch bend and later tempo changes.
    """
    mido = _mido()
    file = _open(mido, path)
    (said, parts, left_out), tracks = _parts(file), []
    for (number, channel), chords in sorted(parts.items()):
        notes = [{"at": round(start / file.ticks_per_beat, 4), "notes": [_name(one) for one in sorted(pitches)],
                  "beats": round(length / file.ticks_per_beat, 4), "velocity": velocity}
                 for (start, length, velocity), pitches in sorted(chords.items())]
        sound = {"drums": True} if channel == DRUMS else {"program": said.get(("program_change", channel), 0)}
        tracks.append({"name": file.tracks[number].name, **sound, "count": sum(len(one["notes"]) for one in notes),
                       **({} if summary else {"notes": notes})})
    time = said.get("time_signature")
    emit({"tempo": round(mido.tempo2bpm(said["set_tempo"].tempo), 2) if "set_tempo" in said else 120,
          "time": f"{time.numerator}/{time.denominator}" if time else "4/4", "seconds": round(file.length, 1),
          "tracks": tracks, **({"left_out": left_out} if left_out else {})})


def _outputs(mido) -> list:
    try:
        return mido.get_output_names()
    except ImportError:
        raise ExperimentError("Instruments need python-rtmidi. From Python 3.13 on, pip builds it with a C++ compiler (macOS: "
                              "xcode-select --install; Linux: also libasound2-dev). Next: pip install python-rtmidi") from None
    except OSError as error:  # rtmidi's own errors are OSErrors
        raise ExperimentError(f"This computer's MIDI system does not answer: {error} Next: run it on the computer the "
                              "instrument is connected to, not in a container or on a server") from None


@midi_app.command("ports", epilog="Example: co midi ports")
def ports():
    """List the instruments, synths and music apps that co midi play can reach now. Read-only."""
    names = _outputs(_mido())
    emit({"ports": names} if names else {"ports": [], "note": "Nothing is connected. Plug in an instrument or start a "
         "synth. On a Mac, a person turns on the IAC Driver in Audio MIDI Setup so that GarageBand can listen."})


@midi_app.command("play", epilog='Example: co midi play verse.mid --port "IAC Driver Bus 1"')
def play(path: Path = typer.Argument(..., metavar="FILE.mid", help="A .mid file"),
         port: str = typer.Option(..., "--port", "-p", help="A name from co midi ports, or words that fit only one")):
    """Sends a MIDI file to an instrument or music app, live, and returns when the song ends. It sounds at once.

    Stop it with Ctrl-C or by ending the process; every note is turned off then. System messages in the file are not sent.
    """
    mido = _mido()
    file, names = _open(mido, path), _outputs(mido)
    found = [name for name in names if name == port] or [name for name in names if port.casefold() in name.casefold()]
    if len(found) != 1:
        raise ExperimentError(f"{len(found)} ports match {port}. Connected now: {', '.join(names) or 'nothing'}. Next: co midi ports")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a caller's timeout ends the song like Ctrl-C does
    with mido.open_output(found[0]) as instrument:
        sounding = set()
        try:
            for message in file.play():
                if message.type == "note_on":  # noted first: the end can come in the middle of send()
                    sounding.add((message.channel, message.note))
                if message.type in PLAYED:
                    instrument.send(message)
        finally:
            for channel, note in sounding:  # some instruments ignore "all notes off", which reset() sends
                instrument.send(mido.Message("note_off", channel=channel, note=note))
            instrument.reset()
    emit({"played": str(path), "port": found[0], "seconds": round(file.length, 1)})
