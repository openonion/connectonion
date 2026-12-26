"""co camera (#4345): what it asks gphoto2 for, and what it makes of the answers. gphoto2 itself is a stand-in here."""

import json
import sys

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import camera
from connectonion.cli.commands.experiments.api import ExperimentError

DETECTED = "Model                          Port\n-----------------------------\nNikon DSC D750                 usb:001,001\n"
SETTINGS = "/main/actions/movie\n/main/status/batterylevel\n/main/capturesettings/f-number\n/main/capturesettings/focus\n"
APERTURE = ("Label: F-Number\nReadonly: 0\nType: RADIO\nCurrent: {}\nChoice: 0 f/2.8\nChoice: 1 f/3.5\nChoice: 2 f/4\n"
            "Choice: 3 f/4.5\nChoice: 4 f/5\nChoice: 5 f/5.6\nEND\n")
CARD = ("FILENAME='/store_1/DCIM/100NIKON/DSC_0001.JPG' PERMS=rd FILESIZE=    5 FILETYPE=image/jpeg FILEMTIME=1798263873\n"
        "FILENAME='/store_1/DCIM/100NIKON/DSC_0002.MOV' PERMS=rd FILESIZE=    5 FILETYPE=video/quicktime FILEMTIME=1798263900\n")
REFUSAL = "\n*** Error ***              \nmovie not found in configuration tree.\n\nFor debugging messages, please use --debug\n"


class Gphoto2:
    """Answers like gphoto2. answers: option to output; errors: option to what it complains about while it exits with 0."""

    def __init__(self):
        self.calls, self.value = [], "f/2.8"
        self.answers = {"--auto-detect": DETECTED, "--list-config": SETTINGS, "--list-files": CARD,
                        "--abilities": "Capture choices                  :\n                                 : Image\n",
                        "--storage-info": "free=542792 KB\n"}
        self.errors, self.files, self.returncode = {}, {}, 0

    def __call__(self, command, cwd=None, **how):
        args = command[1:]
        self.calls.append(args)
        for name, body in self.files.items():  # a photo, or one file from the card
            if "--filename" in args:
                target = args[args.index("--filename") + 1].replace("%C", name).replace("%%", "%")
                (cwd / target).write_bytes(body)
        if "--set-config-value" in args:
            self.value = args[args.index("--set-config-value") + 1].partition("=")[2]
        said = "".join(answer for option, answer in self.answers.items() if option in args)
        self.said = said + (APERTURE.format(self.value) if "--get-config" in args else "")
        self.complaint = "".join(text for option, text in self.errors.items() if option in args)
        return self

    def communicate(self):
        return self.said, self.complaint

    def asked(self, option):
        return [call for call in self.calls if option in call]


@pytest.fixture
def gphoto2(monkeypatch, tmp_path):
    stand_in = Gphoto2()
    monkeypatch.setattr(camera.shutil, "which", lambda name: name)
    monkeypatch.setattr(camera.subprocess, "Popen", stand_in)
    monkeypatch.setattr(camera, "_log", lambda: tmp_path / "home" / "camera-recording.log")
    return stand_in


def co(*args):
    result = CliRunner().invoke(camera.camera_app, [str(arg) for arg in args])
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    return json.loads(result.stdout)


def test_devices_says_what_this_camera_can_do_from_here(gphoto2):
    assert co("devices") == [{"model": "Nikon DSC D750", "photo": True, "video": True, "battery": "f/2.8",
                              "free_gb": [0.5]}]


def test_a_mounted_memory_card_is_not_a_camera(gphoto2):
    gphoto2.answers["--auto-detect"] = "Mass Storage Camera            disk:/media/card\n"
    assert co("devices") == []


def test_two_cameras_are_refused_before_anything_is_changed(gphoto2):
    gphoto2.answers["--auto-detect"] = DETECTED + "Canon EOS R6                   usb:001,002\n"
    with pytest.raises(ExperimentError, match="2 cameras found"):
        co("set", "aperture", "4")
    assert not gphoto2.asked("--set-config-value")


def test_no_camera_says_what_to_check(gphoto2):
    gphoto2.answers["--auto-detect"] = ""
    with pytest.raises(ExperimentError, match="No cameras found on USB.*PTP"):
        co("files")


def test_a_missing_gphoto2_names_the_install_command(gphoto2, monkeypatch):
    monkeypatch.setattr(camera.shutil, "which", lambda name: None)
    with pytest.raises(ExperimentError, match="brew install gphoto2"):
        co("devices")


def test_aperture_finds_the_name_this_brand_uses(gphoto2):
    answer = co("get", "aperture")["aperture"]
    assert answer["value"] == "f/2.8" and answer["choices"][-1] == "f/5.6"
    assert answer["path"] == "/main/capturesettings/f-number"


def test_get_without_a_name_lists_the_names(gphoto2):
    assert co("get") == ["batterylevel", "f-number", "focus", "movie"]


def test_an_unknown_setting_points_to_the_list(gphoto2):
    with pytest.raises(ExperimentError, match="no setting whitebalance.*co camera get"):
        co("get", "whitebalance")


def test_aperture_5_is_f5_and_not_the_sixth_choice(gphoto2):
    assert co("set", "aperture", "5") == {"setting": "aperture", "was": "f/2.8", "asked": "f/5", "now": "f/5"}


def test_a_value_the_camera_does_not_offer_is_never_sent(gphoto2):
    with pytest.raises(ExperimentError, match="aperture accepts: f/2.8, f/3.5"):
        co("set", "aperture", "3")
    assert not gphoto2.asked("--set-config-value")


@pytest.mark.parametrize("name", ["movie", "movierecordtarget", "opcode"])
def test_raw_commands_and_video_are_not_settings(gphoto2, name):
    with pytest.raises(ExperimentError, match="not for set"):
        co("set", name, "1")
    assert gphoto2.calls == []


def test_an_error_counts_even_when_gphoto2_exits_with_0(gphoto2):
    gphoto2.errors["--get-config"] = REFUSAL
    with pytest.raises(ExperimentError) as caught:
        co("get", "aperture")
    assert "refused: movie not found in configuration tree. Next:" in str(caught.value)
    assert "debugging" not in str(caught.value)


def test_a_camera_held_by_macos_says_how_to_free_it(gphoto2):
    gphoto2.errors["--list-files"] = "\n*** Error ***\nCould not claim interface 0 (Operation not permitted).\n"
    with pytest.raises(ExperimentError, match="killall ptpcamerad"):
        co("files")


def test_a_photo_stays_in_the_camera_and_raw_plus_jpeg_are_both_saved(gphoto2, tmp_path):
    gphoto2.files = {"JPG": b"small", "NEF": b"large"}
    saved = co("photo", "--output", tmp_path / "100%.jpg")["saved"]
    assert saved == [str(tmp_path / "100%.JPG"), str(tmp_path / "100%.NEF")]
    assert "--keep" in gphoto2.asked("--capture-image-and-download")[0]


def test_a_photo_never_replaces_a_file(gphoto2, tmp_path):
    (tmp_path / "test.nef").write_bytes(b"mine")
    with pytest.raises(ExperimentError, match="has a file called test"):
        co("photo", "--output", tmp_path / "test.jpg")
    assert gphoto2.calls == []


def test_files_are_numbered_over_the_whole_card(gphoto2):
    answer = co("files", "-n", "1")
    assert answer["on_card"] == 2
    assert (answer["files"][0]["number"], answer["files"][0]["name"]) == (2, "DSC_0002.MOV")


def test_copy_asks_by_name_and_deletes_nothing(gphoto2, tmp_path):
    gphoto2.files = {"any": b"video"}
    assert co("copy", "2", "--to", tmp_path / "clips") == {"copied": [str(tmp_path / "clips" / "DSC_0002.MOV")]}
    assert gphoto2.asked("--get-file")[0][3] == "/store_1/DCIM/100NIKON/DSC_0002.MOV"
    assert [one.name for one in (tmp_path / "clips").iterdir()] == ["DSC_0002.MOV"]
    assert not any("delete" in word for call in gphoto2.calls for word in call)


def test_a_file_that_did_not_arrive_whole_gets_no_name(gphoto2, tmp_path):
    gphoto2.files = {"any": b"vid"}
    with pytest.raises(ExperimentError, match="DSC_0002.MOV did not arrive whole"):
        co("copy", "2", "--to", tmp_path)
    assert not (tmp_path / "DSC_0002.MOV").exists()


def test_copy_never_replaces_a_file(gphoto2, tmp_path):
    (tmp_path / "DSC_0001.JPG").write_bytes(b"mine")
    with pytest.raises(ExperimentError, match="Stopped at number 1"):
        co("copy", "1-2", "--to", tmp_path)
    assert (tmp_path / "DSC_0001.JPG").read_bytes() == b"mine"


@pytest.mark.parametrize("numbers", ["0", "3", "2-1", "last", "1,2"])
def test_numbers_that_are_not_on_the_card_copy_nothing(gphoto2, tmp_path, numbers):
    with pytest.raises(ExperimentError, match="files 1 to 2"):
        co("copy", numbers, "--to", tmp_path)
    assert not gphoto2.asked("--get-file")


def test_a_canon_is_told_to_record_on_its_card():
    begin, end = camera._video({"movierecordtarget": "/main/settings/movierecordtarget", "iso": "/main/imgsettings/iso"})
    assert begin[-1] == "movierecordtarget=Card" and end[-1] == "movierecordtarget=None"


def test_a_camera_that_cannot_record_says_so(gphoto2):
    gphoto2.answers["--list-config"] = "/main/capturesettings/f-number\n"
    with pytest.raises(ExperimentError, match="macOS and Linux only|no way to start a video"):
        co("record", "start")


def test_stop_without_a_video_says_what_may_have_happened(gphoto2):
    with pytest.raises(ExperimentError, match="may have reached its --limit"):
        co("record", "stop")


PROGRAM = '''#!{python}
import signal, sys, time
args = sys.argv[1:]
if "--auto-detect" in args: print("Nikon DSC D750                 usb:001,001")
elif "--list-config" in args: print("/main/actions/movie")
else:
    refuses, stopped = {refuses}, []
    signal.signal(signal.SIGUSR2, lambda *_: stopped.append(1))
    if refuses: print("\\n*** Error ***\\nPTP Store Not Available", file=sys.stderr, flush=True)
    print("Waiting for", args[args.index("movie=1") + 1])
    while not stopped: time.sleep(0.02)
'''


@pytest.fixture
def real_process(monkeypatch, tmp_path):
    """A small program in gphoto2's place, so that the terminal, the lock and the signal are the real ones."""
    if sys.platform == "win32":
        pytest.skip("co camera records on macOS and Linux")
    monkeypatch.setattr(camera, "_log", lambda: tmp_path / "home" / "camera-recording.log")

    def write(refuses=False):
        program = tmp_path / "gphoto2"
        program.write_text(PROGRAM.format(python=sys.executable, refuses=refuses))
        program.chmod(0o755)
        monkeypatch.setattr(camera.shutil, "which", lambda name: str(program))
    return write


def test_a_video_runs_until_stop_and_blocks_the_other_commands(real_process):
    real_process()
    assert co("record", "start", "--limit", "60")["ends_by_itself_after_seconds"] == 60
    with pytest.raises(ExperimentError, match="is recording"):
        co("files")
    assert co("record", "stop")["stopped"] is True
    assert not camera._recording()


def test_a_gphoto2_that_does_not_end_is_not_waited_for_forever(real_process, monkeypatch):
    real_process()
    co("record", "start", "--limit", "60")
    with monkeypatch.context() as stuck:
        stuck.setattr(camera.os, "kill", lambda *_: None)
        stuck.setattr(camera.time, "sleep", lambda _: None)
        with pytest.raises(ExperimentError, match="still at it"):
            co("record", "stop")
    assert co("record", "stop")["stopped"] is True


def test_a_refused_video_is_an_error_although_gphoto2_waits_on(real_process):
    real_process(refuses=True)
    with pytest.raises(ExperimentError, match="PTP Store Not Available"):
        co("record", "start")
    assert not camera._recording()
