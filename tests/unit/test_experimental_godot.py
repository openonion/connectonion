"""`co godot` (#4296), offline: a stand-in for the Godot program that says what Godot 4.8 said on 2026-12-26."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, godot
from connectonion.cli.main import app

runner = CliRunner()
BROKEN = '''SCRIPT ERROR: Parse Error: Cannot assign a value of type "String" as "int".
          at: GDScript::reload (res://lamp.gd:3)
          GDScript backtrace (most recent call first):
              [0] _process (/tmp/check.gd:7)
'''
GONE = '''ERROR: Resource file not found: res://gone.png (expected type: Texture2D)
   at: _load (core/io/resource_loader.cpp:325)
'''
PUSHED = '''USER ERROR: low fuel
   at: push_error (core/variant/variant_utility.cpp:1098)
   GDScript backtrace (most recent call first):
       [0] _ready (res://yard.gd:3)
'''
NO_VULKAN = '''ERROR: Required Vulkan instance extension VK_KHR_surface not found.
   at: _initialize_instance_extensions (drivers/vulkan/rendering_context_driver_vulkan.cpp:494)
WARNING: Your video card drivers seem not to support the required Vulkan version, switching to OpenGL 3.
     at: DisplayServerX11 (platform/linuxbsd/x11/display_server_x11.cpp:7186)
'''
MOVIE = "Movie Maker mode enabled, recording movie in 1280x720 @ 30 FPS...\n"


class Program:
    """What Godot was asked, and what it will say. It leaves pictures or a film where the real one does."""

    def __init__(self):
        self.commands, self.said, self.code, self.hangs, self.colours = [], "", 0, False, [(0, 0, 0), (9, 90, 9)]

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        self.importing = "--import" in command
        if "--write-movie" in command:
            movie = Path(command[command.index("--write-movie") + 1])
            if movie.suffix == ".avi":
                movie.write_bytes(b"film")
            for number, colour in enumerate(self.colours if movie.suffix == ".png" else []):
                picture = Image.new("RGB", (4, 3), colour)
                picture.putpixel((0, 0), (200, 0, 0) if colour != (7, 7, 7) else colour)
                picture.save(movie.with_name(f"{movie.stem}{number:08d}.png"))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    @property
    def returncode(self):
        return 0 if self.importing else self.code

    def communicate(self, timeout):
        if self.hangs:
            raise subprocess.TimeoutExpired("godot", timeout)
        return (b"" if self.importing else self.said.encode(), None)

    def poll(self):
        return 0


@pytest.fixture
def program(monkeypatch):
    program = Program()
    monkeypatch.setattr(godot.subprocess, "Popen", program)
    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: None)
    monkeypatch.setenv("DISPLAY", ":0")
    return program


@pytest.fixture
def yard(tmp_path):
    (tmp_path / "yard").mkdir()
    (tmp_path / "yard" / "project.godot").write_text('[application]\nrun/main_scene="res://yard.tscn"\n', encoding="utf-8")
    return tmp_path / "yard"


def co(*args, code=0):
    result = runner.invoke(app, ["godot", *map(str, args)])
    assert result.exit_code == code, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["godot", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_broken_script_is_an_error_although_godot_ends_with_zero(program, yard):
    program.said = "trees: 38\n" + BROKEN
    answer = co("run", yard, code=1)
    assert answer["ok"] is False and answer["printed"] == ["trees: 38"]
    [error] = answer["errors"]
    assert error["at"] == "res://lamp.gd:3" and "Cannot assign" in error["error"]


def test_an_error_the_game_pushed_is_placed_by_its_backtrace(program, yard):
    program.said = PUSHED + "  indented print\n"
    answer = co("run", yard, code=1)
    assert answer["errors"] == [{"error": "low fuel", "at": "res://yard.gd:3"}]
    assert answer["printed"] == ["  indented print"]


def test_a_line_the_game_printed_that_looks_like_an_error_does_not_swallow_the_real_one(program, yard):
    program.said = "ERROR: my own words\nall fine\n" + BROKEN + "ERROR: my own words\n" * 20000
    answer = co("run", yard, code=1)
    assert [error["at"] for error in answer["errors"]] == ["res://lamp.gd:3"]
    assert answer["errors"][0]["error"].startswith("Parse Error") and answer["printed"][-1] == "ERROR: my own words"


def test_a_clean_run_imports_first_and_plays_the_seconds_asked_for(program, yard):
    program.said = "Godot Engine v4.8.stable - https://godotengine.org\n\ntrees: 38\n"
    assert co("run", yard, "--seconds", 2) == {"ok": True, "printed": ["trees: 38"], "errors": []}
    imported, played = program.commands
    assert "--import" in imported and "--headless" in played
    assert played[played.index("--quit-after") + 1] == "120"


def test_an_exit_code_without_a_word_is_still_an_error(program, yard):
    program.code = 3
    assert "exit code 3" in co("run", yard, code=1)["errors"][0]["error"]


def test_check_names_the_file_that_was_loading_when_godot_does_not(program, yard):
    program.said = f"co-file res://lamp.gd\n{BROKEN}co-file res://lamp.tscn\n{GONE}co-file res://tree.tscn\n"
    answer = co("check", yard, code=1)
    assert answer["files"] == 3
    assert [error["at"] for error in answer["errors"]] == ["res://lamp.gd:3", "res://lamp.tscn"]


def test_shot_keeps_the_last_picture(program, yard, tmp_path):
    program.said = NO_VULKAN + MOVIE
    path = tmp_path / "now.png"
    answer = co("shot", yard, "--at", 2, "-o", path)
    assert (answer["width"], answer["height"], answer["errors"]) == (4, 3, [])
    assert Image.open(path).getpixel((3, 2)) == (9, 90, 9)
    assert "--headless" not in program.commands[-1]
    assert program.commands[-1][program.commands[-1].index("--quit-after") + 1] == "60"


def test_a_picture_of_one_colour_says_what_a_scene_needs(program, yard, tmp_path):
    program.said, program.colours = MOVIE, [(7, 7, 7)]
    assert "Camera3D" in co("shot", yard, "-o", tmp_path / "now.png")["note"]


def test_no_picture_shows_what_godot_said(program, yard, tmp_path):
    program.said, program.colours = "No display.\n", []
    assert "No display." in failure("shot", yard, "-o", tmp_path / "now.png")
    assert not (tmp_path / "now.png").exists()


def test_a_server_without_a_screen_is_told_how_to_get_one(program, yard, tmp_path, monkeypatch):
    monkeypatch.delenv("DISPLAY")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(godot.sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "xvfb-run" else name)
    assert "apt-get install -y xvfb" in failure("shot", yard, "-o", tmp_path / "now.png")


def test_film_writes_one_file_and_reports_errors_of_the_game(program, yard, tmp_path):
    program.said = MOVIE + PUSHED
    answer = co("film", yard, "-o", tmp_path / "play.avi", code=1)
    assert (tmp_path / "play.avi").read_bytes() == b"film" and answer["errors"][0]["error"] == "low fuel"


def test_no_file_is_replaced_by_a_picture(program, yard, tmp_path):
    (tmp_path / "now.png").write_bytes(b"mine")
    assert "new .png" in failure("shot", yard, "-o", tmp_path / "now.png")
    assert program.commands == []


def test_a_loop_that_never_ends_is_named(program, yard):
    program.hangs = True
    assert "loop" in failure("run", yard, "--timeout", 5)


@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_a_hanging_godot_is_ended_with_the_screen_it_was_given(program, yard, monkeypatch):
    ended = []
    program.hangs, program.pid, program.poll = True, 4242, lambda: None
    monkeypatch.setattr(godot.os, "killpg", lambda group, signal: ended.append(group))
    failure("run", yard, "--timeout", 5)
    assert ended == [4242]


def test_export_lists_the_presets_there_are(program, yard, tmp_path):
    assert "none" in failure("export", yard, "--preset", "Web", "-o", tmp_path / "index.html")
    (yard / "export_presets.cfg").write_text('[preset.0]\nname="Linux"\nplatform="Linux"\n', encoding="utf-8")
    assert "Linux" in failure("export", yard, "--preset", "Web", "-o", tmp_path / "index.html")
    assert program.commands == []


def test_missing_export_templates_name_the_menu(program, yard, tmp_path):
    (yard / "export_presets.cfg").write_text('name="Linux"\n', encoding="utf-8")
    program.said = 'ERROR: Cannot export project with preset "Linux" due to configuration errors:\n' \
                   "No export template found at the expected path:\n/x\n\n   at: _fs_changed (editor/editor_node.cpp:1471)\n"
    assert "Manage Export Templates" in failure("export", yard, "--preset", "Linux", "-o", tmp_path / "build" / "game")


def test_a_folder_without_a_project_and_a_scene_that_is_not_there(program, yard, tmp_path):
    assert "project.godot" in failure("check", tmp_path)
    assert "no scene two.tscn" in failure("run", yard, "--scene", "res://two.tscn")
    (yard / "project.godot").write_text("", encoding="utf-8")
    assert "no main scene" in failure("run", yard)


def test_no_godot_says_where_to_get_it(program, yard, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(godot, "MAC", str(yard / "nothing"))
    assert "install Godot 4 from" in failure("check", yard)
