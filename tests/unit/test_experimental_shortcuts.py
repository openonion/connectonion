"""`co shortcuts` (#4214), offline: Mac below answers as Apple's manual page and forum describe macOS's shortcuts."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import shortcuts
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
FOLDERS = {"Work": ["Resize image"], "家": ["午安"]}
SAVED = ["Resize image", "午安", "Shout"]


class Mac:
    """The shortcuts program. mac.runs holds every run it was asked for; mac.does is what a run does."""

    def __init__(self):
        self.runs, self.stdin, self.does = [], None, lambda args: b""

    def __call__(self, command, stdin, capture_output, timeout):
        args = command[1:]
        if args[0] == "list":
            names = FOLDERS if "--folders" in args else FOLDERS[args[2]] if "--folder-name" in args else SAVED
            return SimpleNamespace(returncode=0, stdout="".join(f"{name}\n" for name in names).encode(), stderr=b"")
        self.runs.append(args[1:])
        self.stdin, self.timeout = stdin, timeout
        answer = self.does(args)
        if isinstance(answer, str):
            return SimpleNamespace(returncode=1, stdout=b"", stderr=answer.encode())
        return SimpleNamespace(returncode=0, stdout=answer, stderr=b"")


@pytest.fixture
def mac(monkeypatch, tmp_path):
    mac = Mac()
    monkeypatch.setattr(shortcuts.shutil, "which", lambda name: name)
    monkeypatch.setattr(shortcuts.subprocess, "run", mac)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "photo.png").write_bytes(b"a photo")
    return mac


def co(*args, **kwargs):
    result = runner.invoke(app, ["shortcuts", *args], **kwargs)
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def save(args):
    with open(args[args.index("--output-path") + 1], "wb") as file:
        file.write(b"small")
    return b""


def test_list_gives_each_name_with_its_folder(mac):
    assert co("list") == {"shortcuts": [{"name": "Resize image", "folder": "Work"}, {"name": "午安", "folder": "家"},
                                        {"name": "Shout", "folder": None}]}


def test_without_yes_nothing_runs_and_the_note_says_what_nobody_can_see(mac, tmp_path):
    answer = co("run", "Resize image", "--input", "photo.png", "--output", "small.png")
    assert answer["target"] == {"shortcut": "Resize image"}
    assert answer["body"]["input"] == [str(tmp_path / "photo.png")]
    assert "cannot be undone" in answer["note"]
    assert mac.runs == []


def test_a_file_goes_in_and_a_file_comes_out(mac, tmp_path):
    mac.does = save
    answer = co("run", "Resize image", "--input", "photo.png", "--output", "small.png", "--yes")
    assert answer == {"ran": "Resize image", "saved": str(tmp_path / "small.png"), "bytes": 5}
    assert mac.runs == [["Resize image", "--input-path", str(tmp_path / "photo.png"),
                         "--output-path", str(tmp_path / "small.png")]]


def test_several_files_are_handed_in_together(mac, tmp_path):
    co("run", "Shout", "-i", "photo.png", "-i", str(tmp_path), "--yes")
    assert mac.runs == [["Shout", "--input-path", str(tmp_path / "photo.png"), str(tmp_path)]]


def test_a_text_result_is_printed(mac):
    mac.does = lambda args: "下午好\n".encode()
    assert co("run", "午安", "--yes") == {"ran": "午安", "text": "下午好\n"}


def test_a_result_that_is_not_text_is_told_and_not_dumped(mac):
    mac.does = lambda args: b"\x89PNG\xff"
    answer = co("run", "Shout", "--yes")
    assert answer["text"] is None and "--output" in answer["note"]


def test_only_a_dash_connects_the_shortcut_to_stdin(mac):
    co("run", "Shout", "--yes")
    assert mac.stdin == subprocess.DEVNULL
    co("run", "Shout", "--input", "-", "--yes")
    assert mac.stdin is None and mac.runs[-1] == ["Shout", "--input-path", "-"]


def test_a_missing_shortcut_offers_close_names_and_runs_nothing(mac):
    said = co("run", "Resize images", "--yes")
    assert "Resize image." in said and "co shortcuts list" in said
    assert mac.runs == []


def test_a_wrong_path_stops_it_before_it_runs(mac, tmp_path):
    assert "no such file" in co("run", "Shout", "--input", "gone.png", "--yes")
    assert "already there" in co("run", "Shout", "--output", "photo.png", "--yes")
    assert "no folder" in co("run", "Shout", "--output", str(tmp_path / "gone" / "x.png"), "--yes")
    assert mac.runs == []
    assert (tmp_path / "photo.png").read_bytes() == b"a photo"


def test_a_time_out_names_the_likely_cause(mac):
    def wait(args):
        raise subprocess.TimeoutExpired(args, 5)

    mac.does = wait
    said = co("run", "Shout", "--timeout", "5", "--yes")
    assert "5 seconds" in said and "waits for a person" in said and "Part of its work may be done" in said
    assert mac.timeout == 5


def test_success_without_the_promised_file_is_an_error(mac):
    said = co("run", "Shout", "--output", "x.txt", "--yes")
    assert "there is no" in said and "Stop and Output" in said and "Full Disk Access" in said


def test_the_programs_own_reason_is_told(mac):
    mac.does = lambda args: "Error: The network is down.\n"
    said = co("run", "Shout", "--yes")
    assert "The network is down." in said and "Full Disk Access" not in said
    mac.does = lambda args: "open on Temporary: Operation not permitted"
    assert "Full Disk Access" in co("run", "Shout", "--yes")


def test_a_computer_without_shortcuts_says_what_is_needed(monkeypatch):
    monkeypatch.setattr(shortcuts.shutil, "which", lambda name: None)
    assert "macOS 12" in co("list")
