"""`co midi` (#4262), offline: real MIDI files in a temporary folder, and an instrument that writes down what it hears."""

import json
import signal

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

mido = pytest.importorskip("mido")
runner = CliRunner()
D_MINOR = {"at": 0, "notes": ["D3", "F3", "A3"], "beats": 4}
SONG = {"tempo": 96, "time": "6/8", "tracks": [
    {"name": "钢琴", "program": 0, "notes": [D_MINOR, {"at": 4.5, "notes": ["Bb3"], "beats": 0.3333, "velocity": 100}]},
    {"name": "Kit", "drums": True, "notes": [{"at": 0, "notes": ["C2"], "beats": 0.5}]}]}


class Instrument:
    """Everything sent to it, in order. break_after plays the part of Ctrl-C in the middle of a song."""

    def __init__(self, break_after=None):
        self.heard, self.break_after, self.was_reset = [], break_after, False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def send(self, message):
        self.heard.append(message)
        if len(self.heard) == self.break_after:
            raise KeyboardInterrupt

    def reset(self):
        self.was_reset = True


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def instrument(monkeypatch):
    made = Instrument()
    monkeypatch.setattr(mido, "get_output_names", lambda: ["Digital Piano", "IAC Driver Bus 1", "IAC Driver Bus 2"])
    monkeypatch.setattr(mido, "open_output", lambda name: made)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    before = signal.getsignal(signal.SIGTERM)
    yield made
    signal.signal(signal.SIGTERM, before)


def midi(*args, stdin=None):
    result = runner.invoke(app, ["midi", *args], input=stdin)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args, stdin=None):
    error = runner.invoke(app, ["midi", *args], input=stdin).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_song_comes_back_with_the_same_notes_tempo_and_names(folder):
    assert midi("write", "-", "a.mid", stdin=json.dumps(SONG))["tracks"] == 2
    song = midi("read", "a.mid")
    assert (song["tempo"], song["time"]) == (96, "6/8") and "left_out" not in song
    piano, kit = song["tracks"]
    assert piano["name"] == "钢琴" and piano["notes"][0] == {**D_MINOR, "velocity": 80}
    assert piano["notes"][1] == {"at": 4.5, "notes": ["A#3"], "beats": 0.3333, "velocity": 100}
    assert kit["drums"] is True and kit["notes"][0]["notes"] == ["C2"]


def test_what_read_prints_can_be_written_again_as_the_same_file(folder):
    midi("write", "-", "a.mid", stdin=json.dumps(SONG))
    midi("write", "-", "b.mid", stdin=json.dumps(midi("read", "a.mid")))
    assert (folder / "a.mid").read_bytes() == (folder / "b.mid").read_bytes()


def test_c4_is_middle_c_and_a_bare_list_is_one_track(folder):
    midi("write", "-", "a.mid", stdin='[{"at": 0, "notes": ["C4", 61], "beats": 1}]')
    assert [one.note for one in mido.MidiFile("a.mid") if one.type == "note_on"] == [60, 61]


def test_a_note_repeated_right_after_itself_sounds_twice(folder):
    midi("write", "-", "a.mid", stdin='[{"at": 1, "notes": ["C4"], "beats": 1}, {"at": 0, "notes": ["C4"], "beats": 1}]')
    assert [one["at"] for one in midi("read", "a.mid")["tracks"][0]["notes"]] == [0, 1]


@pytest.mark.parametrize("song,said", [
    ("verse", "as JSON"),
    ('{"tempo": 96}', "list of notes"),
    ('{"tracks": [{"name": "Piano"}]}', "at, notes and beats"),
    ('[{"at": 0, "notes": ["H3"], "beats": 1}]', "'H3' is not a note"),
    ('[{"at": 0, "notes": ["G#9"], "beats": 1}]', "from C-1 to G9"),
    ('[{"at": 0, "notes": "C3", "beats": 1}]', "list of note names"),
    ('[{"at": 0, "notes": ["C3"], "beat": 1}]', "beats must be a number"),
    ('[{"at": -1, "notes": ["C3"], "beats": 1}]', "at must be a number"),
    ('[{"at": 0, "notes": ["C3"], "beats": 1, "velocity": 0}]', "velocity must be a whole number from 1"),
    ('{"tempo": 0, "tracks": [{"notes": []}]}', "tempo must be"),
    ('{"time": "4/5", "tracks": [{"notes": []}]}', "time must look like"),
    ('[{"at": 0, "notes": ["C3"], "beats": 4}, {"at": 2, "notes": ["C3"], "beats": 1}]', "C3 starts at beat 2"),
])
def test_a_song_that_makes_no_sense_leaves_no_file(folder, song, said):
    assert said in failure("write", "-", "a.mid", stdin=song)
    assert not (folder / "a.mid").exists()


def test_a_file_that_is_there_is_not_replaced(folder):
    (folder / "a.mid").write_bytes(b"mine")
    assert "new .mid file" in failure("write", "-", "a.mid", stdin=json.dumps(SONG))
    assert (folder / "a.mid").read_bytes() == b"mine"


def test_what_the_shape_cannot_hold_is_counted(folder):
    file = mido.MidiFile(tracks=[mido.MidiTrack([
        mido.MetaMessage("set_tempo", tempo=500000), mido.Message("control_change", control=64, value=127),
        mido.Message("note_on", note=60, velocity=90), mido.MetaMessage("set_tempo", tempo=400000),
        mido.Message("note_on", note=60, velocity=0, time=480), mido.Message("note_on", note=72, velocity=90)])])
    file.save("a.mid")
    song = midi("read", "a.mid", "--summary")
    assert song["tempo"] == 120 and song["tracks"] == [{"name": "", "program": 0, "count": 1}]
    assert song["left_out"] == {"control_change": 1, "set_tempo": 1, "notes that never end": 1}


@pytest.mark.parametrize("data", [b"", b"not music at all", b"MThd\x00\x00\x00\x06\x00\x01\x00\x01\x01\xe0MTrk\x00\x00"])
def test_a_damaged_file_is_named_without_a_traceback(folder, data):
    (folder / "a.mid").write_bytes(data)
    assert "a.mid is not a MIDI file, or it is damaged" in failure("read", "a.mid")


def test_a_missing_file_says_so(folder):
    assert "no such file" in failure("read", "a.mid")


def test_a_song_is_played_on_the_port_its_words_fit(folder, instrument):
    midi("write", "-", "a.mid", stdin=json.dumps(SONG))
    assert midi("play", "a.mid", "--port", "piano")["port"] == "Digital Piano"
    assert [one.note for one in instrument.heard if one.type == "note_on"] == [50, 53, 57, 36, 58]
    assert instrument.was_reset


@pytest.mark.parametrize("port,said", [("organ", "0 ports match organ"), ("iac", "2 ports match iac")])
def test_a_port_that_is_not_one_port_names_the_ports_that_exist(folder, instrument, port, said):
    midi("write", "-", "a.mid", stdin=json.dumps(SONG))
    error = failure("play", "a.mid", "--port", port)
    assert said in error and "Digital Piano, IAC Driver Bus 1" in error
    assert not instrument.heard


def test_a_song_stopped_in_the_middle_leaves_no_key_down(folder, instrument):
    midi("write", "-", "a.mid", stdin=json.dumps({"tracks": [{"notes": [D_MINOR]}]}))
    instrument.break_after = 3     # the program change and two of the three notes
    assert runner.invoke(app, ["midi", "play", "a.mid", "--port", "piano"]).exit_code != 0
    pressed = {one.note for one in instrument.heard if one.type == "note_on"}
    assert pressed and pressed <= {one.note for one in instrument.heard if one.type == "note_off"}
    assert instrument.was_reset and signal.getsignal(signal.SIGTERM) is signal.default_int_handler


def test_system_messages_never_reach_the_instrument(folder, instrument):
    mido.MidiFile(tracks=[mido.MidiTrack([mido.Message("sysex", data=[1, 2, 3]),
                                          mido.Message("note_on", note=60)])]).save("a.mid")
    midi("play", "a.mid", "--port", "piano")
    assert {one.type for one in instrument.heard} == {"note_on", "note_off"}


def test_no_ports_says_what_to_connect(monkeypatch):
    monkeypatch.setattr(mido, "get_output_names", lambda: [])
    assert "IAC Driver" in midi("ports")["note"]


def test_a_computer_without_a_midi_system_says_so(monkeypatch):
    def refuse():
        raise OSError("no sequencer here.")

    monkeypatch.setattr(mido, "get_output_names", refuse)
    assert "does not answer: no sequencer here." in failure("ports")
