"""`co baidupan` and `co quark` (#4308), offline: both makers' programs are stand-ins with invented files."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import baidupan, native, quark
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
CONTRACT = b"a whole contract"
FOLDER = [
    {"path": "/apps/bdpan/contracts", "server_filename": "contracts", "isdir": True, "size": 0},
    {"path": "/apps/bdpan/2026.pdf", "server_filename": "2026.pdf", "isdir": False, "size": len(CONTRACT),
     "server_mtime": "2026-02-25T15:20:00+08:00"},
]
DRIVE = [{"fid": "f1|a", "filename": "Photos", "file_type": "0", "updated_at": 1784035443000},
         {"fid": "f2|b", "filename": "beach.jpg", "file_type": "1", "size": 5}]


@pytest.fixture
def drives(monkeypatch, tmp_path):
    """Both programs. says, when set, is what they print instead; arrives is what a download brings."""
    fake = SimpleNamespace(calls=[], says=None, exits=0, arrives=CONTRACT, installed=True)

    def bdpan(command, rest):
        if command == "download":
            Path(rest[1]).write_bytes(fake.arrives)
        answers = {"ls": FOLDER, "search": {"total": 7, "items": FOLDER}, "download": {"code": 0, "data": {}},
                   "upload": {"code": 0, "data": {"saved_path": "我的应用数据/bdpan/2026_1.pdf", "action": "renamed"}}}
        return json.dumps(answers[command])

    def quark_drive(command, rest, env):
        rows = tmp_path / "rows.jsonl"
        rows.write_text("\n".join(json.dumps(one) for one in DRIVE) + "\n", encoding="utf-8")
        result = {"fids": ["f3|c"], "fullPath": "夸克网盘/Photos", "file_path": str(rows)}
        if command == "read-file":
            target = Path(env["OPENCLAW_RUNTIME_DIR"], ".quarkclouddrive", "beach.jpg")
            target.parent.mkdir(parents=True)
            target.write_bytes(fake.arrives)
            result = {"files": [{"filePath": str(target), "fileSize": len(CONTRACT)}]}
        lines = [{"type": "progress", "data": {"percent": 50}}, {"type": "result", "code": 0, "msg": "成功", "data": result}]
        if command == "search":
            lines.append({"type": "artifact", "code": 0, "data": {"file_path": str(rows)}})
        return "\n".join(json.dumps(line) for line in lines)

    def run(words, **more):
        words = words[1:] if words[0] == "bdpan" else words[2:]
        fake.calls.append(words)
        if fake.says is not None:
            return SimpleNamespace(returncode=fake.exits, stdout=fake.says, stderr="")
        said = bdpan(words[0], words[1:]) if "--no-check-update" in words else quark_drive(words[0], words[1:], more["env"])
        return SimpleNamespace(returncode=0, stdout=said, stderr="")

    monkeypatch.setattr(native.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(native.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    (tmp_path / "quark-drive.cjs").write_text("", encoding="utf-8")
    monkeypatch.setenv("QUARK_DRIVE_CLI", str(tmp_path / "quark-drive.cjs"))
    return fake


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "2026.pdf"
    path.write_bytes(b"new")
    return path


def ask(*words):
    result = runner.invoke(app, list(map(str, words)))
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, list(map(str, words)))
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_no_command_sends_the_users_words_a_session_or_the_agents_name(drives, report, tmp_path):
    ask("baidupan", "list"), ask("baidupan", "find", "2026"), ask("baidupan", "get", "2026.pdf", "--output", tmp_path / "a")
    ask("baidupan", "put", report, "--yes"), ask("quark", "list"), ask("quark", "find", "beach")
    ask("quark", "get", "f2|b", "--output", tmp_path / "b"), ask("quark", "put", report, "--yes")
    options = {word.split("=")[0] for call in drives.calls for word in call if word.startswith("--")}
    assert options == {"--json", "--no-check-update", "--auth-flow", "--page-size", "--parent-fid", "--all", "--task-dir",
                       "--keyword", "--fid"}


@pytest.mark.parametrize("path", ["/photos/a.jpg", "../a.jpg", "contracts/../../a.jpg", "/apps/other/a.jpg"])
def test_a_place_outside_the_folder_is_named_before_baidu_is_asked(drives, path):
    assert "sees only the folder 我的应用数据/bdpan" in refused("baidupan", "get", path) and drives.calls == []


@pytest.mark.parametrize("path", ["contracts", "/apps/bdpan/contracts/", "我的应用数据/bdpan/contracts", "./contracts"])
def test_each_way_to_write_a_folder_is_the_same_folder(drives, path):
    assert ask("baidupan", "list", path)["folder"] == "我的应用数据/bdpan/contracts"
    assert drives.calls[0][1] == "/apps/bdpan/contracts"


def test_a_missing_file_says_that_others_have_to_be_moved_first(drives):
    assert "has to be moved to 我的应用数据/bdpan first" in refused("baidupan", "get", "gone.pdf")


def test_a_baidu_folder_is_listed_and_not_downloaded(drives):
    assert "is a folder" in refused("baidupan", "get", "contracts") and "is a folder" in refused("baidupan", "get", "/apps/bdpan")


def test_find_says_how_many_there_are_in_all(drives):
    assert ask("baidupan", "find", "2026", "--limit", "2")["in_all"] == 7
    found = ask("quark", "find", "beach", "--limit", "1")
    assert len(found["found"]) == 1 and found["in_all"] == 2


@pytest.mark.parametrize("words", [("baidupan", "get", "2026.pdf"), ("quark", "get", "f2|b")])
def test_only_a_whole_file_is_kept(drives, tmp_path, words):
    assert Path(ask(*words, "--output", tmp_path / "new")["file"]).read_bytes() == CONTRACT
    drives.arrives = CONTRACT[:5]
    assert "did not arrive whole" in refused(*words, "--output", tmp_path / "half")
    assert list((tmp_path / "half").iterdir()) == []


@pytest.mark.parametrize("words, name", [(("baidupan", "get", "2026.pdf"), "2026.pdf"), (("quark", "get", "f2|b"), "beach.jpg")])
def test_a_download_replaces_nothing(drives, tmp_path, words, name):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / name).write_bytes(b"mine")
    assert "is already there" in refused(*words, "--output", tmp_path / "mine")
    assert [path.read_bytes() for path in (tmp_path / "mine").iterdir()] == [b"mine"]


def test_uploads_wait_for_yes_and_show_the_file_of_that_name(drives, report):
    assert ask("baidupan", "put", report)["body"]["same_name_there"]["path"] == "我的应用数据/bdpan/2026.pdf"
    assert ask("quark", "put", report, "--to", "f1|a")["target"] == {"folder": "f1|a"}
    assert not [call for call in drives.calls if call[0] == "upload"]


def test_an_upload_prints_where_the_file_went(drives, report):
    assert ask("baidupan", "put", report, "--yes") == {"uploaded": "我的应用数据/bdpan/2026_1.pdf", "action": "renamed", "size": 3}
    assert ask("quark", "put", report, "--to", "f1|a", "--yes")["folder"] == "夸克网盘/Photos"
    assert drives.calls[-1] == ["upload", str(report), "--parent-fid=f1|a"]


@pytest.mark.parametrize("says", [
    '{"code": 1, "data": {"status": "confirmation_required"}, "error": ""}', '{"code": 1, "data": null, "error": "未登录"}'])
def test_signed_out_of_baidu_names_the_makers_sign_in(drives, says):
    drives.says = says
    assert refused("baidupan", "list").endswith("scripts/login.sh")


def test_an_error_that_exits_with_0_is_still_an_error(drives):
    drives.says = '{"code": 1, "data": null, "error": "HTTP 406"}'
    assert refused("baidupan", "list").startswith("bdpan answered: HTTP 406.")


def test_signed_out_of_quark_names_its_sign_in(drives):
    drives.says, drives.exits = '{"code": -1408, "msg": "未完成授权认证", "data": {}, "type": "result"}', 1
    assert refused("quark", "list").endswith("quark-drive.cjs login")


@pytest.mark.parametrize("says", ["", "oops", "[1]", '{"type": "result", "code": 0, "data": {}}', '{"code": 0}'])
def test_an_answer_of_another_shape_is_one_line(drives, says):
    drives.says = says
    assert "Next: " in refused("quark", "list") and "Next: " in refused("baidupan", "list")
    assert "Next: " in refused("quark", "get", "f2|b")


def test_missing_programs_say_how_to_get_them(drives, monkeypatch):
    drives.installed = False
    assert "scripts/install.sh" in refused("baidupan", "list") and "install Node.js" in refused("quark", "list")
    monkeypatch.setenv("QUARK_DRIVE_CLI", "")
    assert "co env set QUARK_DRIVE_CLI" in refused("quark", "list")


def test_bad_input_is_refused_before_either_program_runs(drives, tmp_path):
    refused("baidupan", "find", " "), refused("quark", "find", "x" * 51), refused("quark", "get", "two words")
    refused("quark", "put", tmp_path / "gone.pdf"), refused("baidupan", "put", tmp_path, "--yes")
    assert drives.calls == []


def test_the_folder_name_is_the_one_the_app_shows():
    assert baidupan._shown("/apps/bdpan/a") == "我的应用数据/bdpan/a" and quark._day(None) is None
