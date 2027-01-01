"""`co gamepad` (#4357), offline: buttons pressed at given seconds on a stand-in controller with its own clock, and one
question answered through SDL itself with the virtual controller that SDL has for tests."""

import ctypes
import json
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, gamepad
from connectonion.cli.main import app

runner = CliRunner()
DOWN, REMOVED = "down", "removed"
A, B, X, START = 0, 1, 2, 6
ANSWERS_AFTER = 1.5   # past the quiet second


class Pad:
    """A controller that follows a script of (second, kind, what). It is its own clock, so no test waits."""

    def __init__(self):
        self.now, self.script, self.axes, self.buzzed, self.connected = 0.0, [], {}, [], True
        self.known = True

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def get(self):
        due = [one for one in self.script if one[0] <= self.now]
        self.script = [one for one in self.script if one[0] > self.now]
        for _, kind, what in due:
            if kind == "axis":
                self.axes.update(what)
        return [SimpleNamespace(type=kind, button=what) for _, kind, what in due]

    def attached(self):
        return self.connected

    def get_axis(self, axis):
        return self.axes.get(axis, 0)

    def rumble(self, low, high, milliseconds):
        self.buzzed.append(self.now)

    def get_name(self):
        return "Test controller"

    def get_power_level(self):
        return "full"


@pytest.fixture
def pad(monkeypatch):
    pad = Pad()
    count = lambda: 1 if pad.connected else 0  # noqa: E731
    pygame = SimpleNamespace(event=pad, CONTROLLERBUTTONDOWN=DOWN, CONTROLLERDEVICEREMOVED=REMOVED,
                             joystick=SimpleNamespace(get_count=count, Joystick=lambda number: pad))
    controller = SimpleNamespace(get_count=count, is_controller=lambda number: pad.known, Controller=lambda number: pad)
    monkeypatch.setattr(gamepad, "_pygame", lambda: (pygame, controller))
    monkeypatch.setattr(gamepad, "time", pad)
    return pad


def run(*args):
    result = runner.invoke(app, ["gamepad", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def ask(*args):
    result = run("ask", "Merge the notes?", *args)
    return result.stdout.strip(), result.stderr


def failure(*args):
    error = runner.invoke(app, ["gamepad", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


@pytest.mark.parametrize("button,word", [(A, "yes"), (B, "no")])
def test_a_is_yes_and_b_is_no_and_nothing_else_is_on_stdout(pad, button, word):
    pad.script = [(ANSWERS_AFTER, DOWN, button)]
    answer, shown = ask()
    assert answer == word
    assert "Merge the notes?" in shown and "A (cross) = yes, B (circle) = no" in shown
    assert len(pad.buzzed) == 1


def test_other_words_and_buttons_can_be_given(pad):
    pad.script = [(ANSWERS_AFTER, DOWN, X)]
    assert ask("--map", "a=red", "--map", "X=neither one")[0] == "neither one"


def test_nobody_pressing_is_unclear_after_the_time_given(pad):
    answer, why = ask("--seconds", "5")
    assert answer == "unclear" and "No button was pressed in 5 seconds" in why
    assert 6 <= pad.now < 6.1


@pytest.mark.parametrize("script", [
    [(0.5, DOWN, A)],
    [(0.5, DOWN, START)],
    [(0.2, "axis", {0: -32000}), (0.4, "axis", {0: 0})],
    [(0, "axis", {5: 32767})],                             # a trigger held down since before the question
])
def test_a_controller_in_use_is_not_asked_and_does_not_buzz(pad, script):
    pad.script = [*script, (ANSWERS_AFTER, DOWN, A)]
    answer, why = ask()
    assert answer == "unclear" and "was not asked" in why and "Merge the notes?" not in why
    assert not pad.buzzed


def test_a_worn_stick_that_drifts_does_not_count_as_use(pad):
    pad.script = [(0.1, "axis", {0: 4000}), (ANSWERS_AFTER, DOWN, A)]
    assert ask()[0] == "yes"


@pytest.mark.parametrize("script,said", [
    ([(2.0, DOWN, A), (2.2, DOWN, B)], "at once"),
    ([(2.0, DOWN, A), (2.0, DOWN, B)], "at once"),
    ([(2.0, "axis", {0: 30000}), (2.1, DOWN, A)], "at once"),
    ([(2.0, DOWN, X)], "X was pressed"),
    ([(2.0, DOWN, START)], "Another button was pressed"),
    ([(2.0, REMOVED, None)], "disconnected"),
])
def test_anything_but_one_clear_press_is_unclear(pad, script, said):
    pad.script = script
    answer, why = ask()
    assert answer == "unclear" and said in why


@pytest.mark.parametrize("given", ["C=1", "A", "A= ", "=yes"])
def test_a_map_that_makes_no_sense_is_refused_before_the_controller_is_touched(pad, given):
    assert "such as A=yes" in failure("ask", "Merge?", "--map", given)
    assert "such as A=yes" in failure("ask", "Merge?", "--map", "A=yes", "--map", "a=no")
    assert pad.now == 0


def test_no_controller_says_what_to_do(pad):
    pad.connected = False
    assert "No game controller is connected" in failure("ask", "Merge?")
    assert json.loads(run("list").stdout) == []


def test_a_controller_with_unknown_buttons_is_listed_but_not_asked(pad):
    pad.known = False
    assert json.loads(run("list").stdout) == [{"name": "Test controller", "battery": "full", "buttons_known": False}]
    assert "No game controller" in failure("ask", "Merge?")


def test_test_names_each_button_as_it_goes_down(pad):
    pad.script = [(1, DOWN, B), (1.1, DOWN, START), (2, DOWN, A), (4, DOWN, X)]
    lines = [json.loads(line) for line in run("test", "--seconds", "3").stdout.splitlines()]
    assert lines == [{"button": "B", "playstation": "circle"}, {"button": "A", "playstation": "cross"}]


def test_without_the_package_the_way_to_install_it_is_named(monkeypatch):
    monkeypatch.setitem(sys.modules, "pygame", None)
    assert "pip install 'connectonion[gamepad]'" in failure("list")


@pytest.mark.skipif(sys.platform != "linux", reason="finds SDL among this process's own libraries, which is Linux's way")
def test_a_press_on_sdls_own_virtual_controller_is_an_answer(monkeypatch):
    pytest.importorskip("pygame")
    monkeypatch.setattr(gamepad, "QUIET", 0.05)
    pygame, controller = gamepad._pygame()
    with open("/proc/self/maps", encoding="utf-8") as maps:
        sdl = ctypes.CDLL(next(line.split()[-1] for line in maps if "libSDL2-2" in line))
    sdl.SDL_JoystickOpen.restype = ctypes.c_void_p
    sdl.SDL_JoystickSetVirtualButton.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint8]
    index = sdl.SDL_JoystickAttachVirtual(1, 6, 15, 0)     # a game controller with 6 axes and 15 buttons
    handle = sdl.SDL_JoystickOpen(index)
    real_wait = gamepad._wait

    def press_b_then_wait(*args):
        sdl.SDL_JoystickSetVirtualButton(handle, B, 1)
        return real_wait(*args)

    monkeypatch.setattr(gamepad, "_pygame", lambda: (pygame, controller))
    monkeypatch.setattr(gamepad, "_wait", press_b_then_wait)
    assert ask("--seconds", "2")[0] == "no"
    sdl.SDL_JoystickDetachVirtual(index)
    pygame.quit()
