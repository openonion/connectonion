"""`co blender` (#4199) without Blender: what it is asked, what is refused before it starts, and how a failure reads.

tests/e2e/cli/test_blender_journey.py does the same work in a real Blender.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import blender, blender_side
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.useful_plugins.image_result_formatter import _PATH_PATTERN

runner = CliRunner()


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """A Blender that prints lines of its own and gives `answer`, or crashes when that is None."""
    program = tmp_path / "blender-program"
    program.touch()
    fake = SimpleNamespace(answer={}, asked=[], commands=[], settings={"BLENDER_PATH": str(program)}, code=0)

    def start(command, stdout, **_):
        fake.commands.append(command)
        request = json.loads(command[command.index("--") + 1])
        fake.asked.append(request)
        stdout.write(b"Blender 4.5.1\nno display\nno display\n")
        if fake.answer is not None:
            Path(request["answer"]).write_text(json.dumps(fake.answer), encoding="utf-8")
        return SimpleNamespace(returncode=fake.code)

    monkeypatch.setattr(blender.subprocess, "run", start)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: fake.settings.get(name))
    monkeypatch.chdir(tmp_path)
    for name in ("scene.blend", "chair.py"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    return fake


def run(*args):
    return runner.invoke(app, ["blender", *map(str, args)])


def failure(*args):
    error = run(*args).exception
    assert isinstance(error, ExperimentError), error
    assert "Next: " in str(error)
    return str(error)


# -- co's side ------------------------------------------------------------------------

def test_inspect_prints_only_the_answer_and_keeps_scripts_in_the_file_off(fake, tmp_path):
    fake.answer = {"objects": [{"name": "椅子"}]}
    result = run("inspect", "scene.blend")
    assert json.loads(result.stdout) == fake.answer
    assert "co blender render" in result.stderr and "scene.blend" in result.stderr
    assert "--disable-autoexec" in fake.commands[0] and "--background" in fake.commands[0]
    assert fake.asked[0]["file"] == str(tmp_path / "scene.blend")


def test_run_hands_over_full_paths_and_says_when_nothing_is_kept(fake, tmp_path):
    fake.answer = {"added": ["Chair"], "saved": None}
    result = run("run", "chair.py", "--file", "scene.blend")
    assert "not kept" in result.stderr and "--save" in result.stderr
    assert fake.asked[0] == {"do": "run", "answer": fake.asked[0]["answer"], "script": str(tmp_path / "chair.py"),
                             "file": str(tmp_path / "scene.blend"), "save": None}
    assert "co blender render" in run("run", "chair.py", "--save", "new.blend").stderr
    assert fake.asked[1]["file"] is None and fake.asked[1]["save"] == str(tmp_path / "new.blend")


def test_a_picture_is_named_in_the_words_co_ai_looks_for(fake, tmp_path):
    fake.answer = {"saved": str(tmp_path / "chair.png"), "scripts_not_run": False}
    result = run("render", "scene.blend", "-o", "chair.png", "--frame", "0", "--engine", "cycles", "--samples", "8")
    assert _PATH_PATTERN.match(result.output)  # stdout and stderr together, as an agent's shell returns them
    asked = fake.asked[0]
    assert (asked["frame"], asked["engine"], asked["samples"], asked["percent"]) == (0, "cycles", 8, None)


def test_a_picture_without_the_files_own_scripts_says_so(fake, tmp_path):
    fake.answer = {"saved": str(tmp_path / "chair.png"), "scripts_not_run": True}
    assert "may differ" in run("render", "scene.blend", "-o", "chair.png").stderr


@pytest.mark.parametrize("args", [("run", "chair.py", "--save", "scene.blend"),
                                  ("render", "scene.blend", "--output", "old.png")])
def test_nothing_is_replaced_without_yes(fake, tmp_path, args):
    (tmp_path / "old.png").touch()
    assert "stays as it is" in failure(*args)
    assert not fake.commands  # refused before any work is done
    fake.answer = {"saved": "x", "scripts_not_run": False}
    assert run(*args, "--yes").exit_code == 0 and len(fake.commands) == 1


@pytest.mark.parametrize("args, said", [
    (("inspect", "gone.blend"), "There is no file"),
    (("inspect", "chair.py"), "import it in a script"),
    (("run", "scene.blend"), "not a .py file"),
    (("run", "chair.py", "--save", "new.obj"), "must end in .blend"),
    (("render", "scene.blend", "-o", "x.gif"), "must end in .png or .jpg"),
    (("render", "scene.blend", "-o", "no/x.png"), "there is no folder"),
])
def test_a_wrong_path_is_refused_before_blender_starts(fake, args, said):
    assert said in failure(*args)
    assert not fake.commands


def test_what_blender_refuses_is_the_error(fake):
    fake.answer = {"refused": "chair.py line 3: NameError. Next: correct the script"}
    assert failure("run", "chair.py") == fake.answer["refused"]


def test_a_crash_gives_blenders_last_words_and_a_way_round_it(fake):
    fake.answer, fake.code = None, -6
    said = failure("render", "scene.blend", "-o", "x.png")
    assert "exit code -6" in said and "--engine cycles" in said
    assert said.count("no display") == 1
    assert "--engine" not in failure("inspect", "scene.blend")
    already = failure("render", "scene.blend", "-o", "x.png", "--engine", "cycles")
    assert "--engine cycles" not in already and "use_compositing" in already


# -- Finding Blender ------------------------------------------------------------------

def test_blender_path_may_name_the_mac_app(fake, tmp_path):
    program = tmp_path / "Blender.app/Contents/MacOS/Blender"
    program.parent.mkdir(parents=True)
    program.touch()
    fake.settings["BLENDER_PATH"] = str(tmp_path / "Blender.app")
    assert blender._blender() == str(program)
    fake.settings["BLENDER_PATH"] = str(tmp_path / "gone")
    assert "no such program" in failure("inspect", "scene.blend")


def test_a_mac_app_is_found_and_a_missing_blender_says_where_to_get_it(fake, monkeypatch, tmp_path):
    fake.settings.clear()
    monkeypatch.setattr(blender.shutil, "which", lambda name: None)
    monkeypatch.setattr(blender, "_installed", lambda: [])
    assert "blender.org/download" in failure("inspect", "scene.blend")
    monkeypatch.undo()
    monkeypatch.setattr(blender.sys, "platform", "darwin")
    monkeypatch.setattr(blender.Path, "home", lambda: tmp_path)
    program = tmp_path / "Applications/Blender.app/Contents/MacOS/Blender"
    program.parent.mkdir(parents=True)
    assert program in blender._installed()


def test_the_newest_blender_on_windows(monkeypatch, tmp_path):
    for version in ("4.5", "5.10", "5.2"):
        (tmp_path / f"Blender Foundation/Blender {version}").mkdir(parents=True)
        (tmp_path / f"Blender Foundation/Blender {version}/blender.exe").touch()
    monkeypatch.setattr(blender.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert "5.10" in str(blender._installed()[-1])


# -- Blender's side --------------------------------------------------------------------

class Objects(list):
    def new(self, name):
        self.append(SimpleNamespace(name=name))


@pytest.fixture
def bpy(monkeypatch):
    """As much of bpy as run needs. The script under test finds it as Blender's scripts do, by importing it."""
    saved = []
    module = SimpleNamespace(
        data=SimpleNamespace(objects=Objects([SimpleNamespace(name="Cube")])), saved=saved,
        ops=SimpleNamespace(wm=SimpleNamespace(read_homefile=lambda **_: None,
                                               save_as_mainfile=lambda filepath: saved.append(filepath))))
    monkeypatch.setitem(sys.modules, "bpy", module)
    monkeypatch.setattr(sys, "argv", ["blender"])
    monkeypatch.setattr(sys, "path", list(sys.path))
    return module


def do(bpy, tmp_path, text, save="new.blend"):
    script = tmp_path / "chair.py"
    script.write_text(text, encoding="utf-8")
    return blender_side.run(bpy, {"script": str(script), "file": None, "save": save})


def test_a_script_reports_what_it_made_and_printed(bpy, tmp_path):
    (tmp_path / "chairparts.py").write_text("LEGS = 4\n", encoding="utf-8")
    found = do(bpy, tmp_path, "import bpy, chairparts, sys\n"
                              "bpy.data.objects.new('Chair'); bpy.data.objects.pop(0)\n"
                              "print(chairparts.LEGS); sys.exit(0)\n")
    assert found == {"added": ["Chair"], "removed": ["Cube"], "object_count": 1, "printed": "4\n", "saved": "new.blend"}
    assert bpy.saved == ["new.blend"]


@pytest.mark.parametrize("text, said", [
    ("def f():\n    raise ValueError('bad size')\nprint('before')\nf()\n", "chair.py line 2: ValueError: bad size."),
    ("import json\n\njson.loads('{')\n", "chair.py line 3: JSONDecodeError"),
    ("x = 1\ny = (\n", "chair.py line 2: SyntaxError"),
    ("import sys; sys.exit('no table')", "chair.py stopped itself: no table."),
])
def test_a_failed_script_names_its_line_and_nothing_is_saved(bpy, tmp_path, text, said):
    with pytest.raises(blender_side.Refused) as refused:
        do(bpy, tmp_path, text)
    assert said in str(refused.value) and "was not saved" in str(refused.value)
    assert ("before" in str(refused.value)) == ("before" in text)  # what it printed on the way is the clue
    assert bpy.saved == []


def test_long_lists_are_cut_and_say_by_how_much():
    assert blender_side.few(map(str, range(60)))[-1] == "... and 10 more"
    assert blender_side.few(["a"]) == ["a"]


def test_eevee_by_the_name_this_version_knows():
    class Render:
        def __init__(self, known):
            super().__setattr__("known", known)

        def __setattr__(self, name, value):
            if value not in self.known:
                raise TypeError(value)
            super().__setattr__(name, value)

    for known in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        render = Render([known])
        blender_side.set_engine(render, "eevee")
        assert render.engine == known
    with pytest.raises(blender_side.Refused, match="no cycles"):
        blender_side.set_engine(Render([]), "cycles")


def test_pictures_a_file_would_write_by_itself_are_turned_off():
    writes, blurs = (SimpleNamespace(bl_idname=f"CompositorNode{name}", mute=False) for name in ("OutputFile", "Blur"))
    tree = SimpleNamespace(nodes=[writes, blurs])
    for data in (SimpleNamespace(scenes=[SimpleNamespace(node_tree=tree)], node_groups=[]),   # Blender 4
                 SimpleNamespace(scenes=[SimpleNamespace()], node_groups=[tree])):            # Blender 5
        writes.mute = False
        blender_side.silence_file_outputs(SimpleNamespace(data=data))
        assert writes.mute and not blurs.mute


def test_a_refusal_reaches_the_answer_file(monkeypatch, tmp_path):
    def refuse(bpy, job):
        raise blender_side.Refused("no. Next: co blender --help")

    answer = tmp_path / "answer.json"
    monkeypatch.setitem(sys.modules, "bpy", SimpleNamespace())
    monkeypatch.setattr(blender_side, "inspect", refuse)
    monkeypatch.setattr(sys, "argv", ["blender", "--", json.dumps({"do": "inspect", "answer": str(answer)})])
    blender_side.main()
    assert json.loads(answer.read_text()) == {"refused": "no. Next: co blender --help"}


def test_blenders_error_is_one_sentence():
    assert blender_side.reason("Error: Build without X\nError: Build without X.\n") == "Build without X."
