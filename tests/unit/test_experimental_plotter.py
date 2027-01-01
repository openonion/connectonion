"""co plotter: a small program stands in for axicli and answers in its words."""

import json
import signal
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import plotter
from connectonion.cli.commands.experiments.api import ExperimentError

CARD = '<svg xmlns="http://www.w3.org/2000/svg" width="148mm" height="105mm"><path d="M10 10 H90" stroke="black"/></svg>'
SAID = "Estimated print time: 14 Seconds\nLength of path to draw: {ink} m\nPen-up travel distance: 0.136 m\n\n"
TEXT = "Note (plain-text): This file contains some plain text\n found in the document root.\n\n"
BOUNDS = "Warning (bounds): AxiDraw movement was limited by its\nphysical range of motion.\n\n"


@pytest.fixture
def card(tmp_path):
    file = tmp_path / "card.svg"
    file.write_text(CARD, encoding="utf-8")
    return file


@pytest.fixture(autouse=True)
def maker(monkeypatch, tmp_path):
    """axicli: what it says in a preview, with and without the cut at the page edge, and what it was asked."""
    class Maker:
        ink, uncut_ink, extra, uncut_extra, code, said = "0.614", "0.614", "", "", 0, None
        asked = []

        def run(self, words, **_):
            if words[0] == "ps":
                return subprocess.CompletedProcess(words, 0, "")
            self.asked.append(words[1:])
            uncut = "--config" in words
            said = SAID.format(ink=self.uncut_ink if uncut else self.ink) + (self.uncut_extra if uncut else self.extra)
            return subprocess.CompletedProcess(words, self.code, said if self.said is None else self.said)

    maker = Maker()
    maker.asked = []
    monkeypatch.setenv("AXIDRAW_MODEL", "a3")
    monkeypatch.setattr(plotter.shutil, "which", lambda name: name)
    monkeypatch.setattr(plotter.subprocess, "run", maker.run)
    monkeypatch.setattr(plotter, "_state_file", lambda: tmp_path / "state" / "plotter.json")
    return maker


@pytest.fixture
def machine(monkeypatch):
    """The process that draws: it writes what axicli would print, and the copy with how far it got."""
    class Machine:
        said, code, pause_dist, words = "", 0, -25400, None

        def start(self, words, stdout, **_):
            self.words = words
            stdout.write(self.said)
            if self.pause_dist is not None:
                copy = CARD.replace("</svg>", f'<plotdata pause_dist="{self.pause_dist}"/></svg>')
                plotter.Path(words[words.index("--output_file") + 1]).write_text(copy, encoding="utf-8")
            self.pid, self.returncode = 4321, None
            return self

        def wait(self):
            self.returncode = self.code

    machine = Machine()
    monkeypatch.setattr(plotter.subprocess, "Popen", machine.start)
    return machine


def co(*words):
    return CliRunner().invoke(plotter.plotter_app, [str(word) for word in words])


def answer(*words):
    result = co(*words)
    assert result.exception is None, result.exception
    return json.loads(result.stdout)


def refusal(*words):
    error = co(*words).exception
    assert isinstance(error, ExperimentError), error
    assert "Next:" in str(error)
    return str(error)


def test_check_says_the_paper_the_time_and_the_ink(card):
    said = answer("check", card)
    assert said["page_mm"] == [148, 105] and said["time"] == "14 Seconds" and said["ink_m"] == 0.614
    assert said["reach_mm"] == [430, 297] and said["problems"] == [] and said["turned"] is False


@pytest.mark.parametrize("width, height, page", [("10cm", "2in", [100, 50.8]), ("96px", "96", [25.4, 25.4])])
def test_the_paper_is_measured_in_mm_whatever_the_unit(card, width, height, page):
    card.write_text(f'<svg width="{width}" height="{height}"/>', encoding="utf-8")
    assert answer("check", card)["page_mm"] == page


def test_what_is_cut_off_at_the_page_edge_is_told(card, maker):
    maker.uncut_ink = "0.700"
    assert "outside the page" in answer("check", card)["problems"][0]


def test_lines_left_of_the_page_are_told_too(card, maker):
    maker.uncut_extra = BOUNDS
    assert "outside the page" in answer("check", card)["problems"][0]


def test_the_makers_own_warnings_are_passed_on(card, maker):
    maker.extra = maker.uncut_extra = TEXT + BOUNDS
    problems = answer("check", card)["problems"]
    assert [one.split(":")[0] for one in problems] == ["Note (plain-text)", "Warning (bounds)"]


@pytest.mark.parametrize("text", ["hello", '<svg viewBox="0 0 1 1"/>', '<svg width="100%" height="100%"/>',
                                  '<html width="1mm" height="1mm"/>'])
def test_a_drawing_without_a_paper_size_is_refused_before_axicli_runs(card, maker, text):
    card.write_text(text, encoding="utf-8")
    refusal("check", card)
    assert maker.asked == []


def test_a_missing_file_a_missing_program_and_an_unknown_model_say_what_to_do(card, monkeypatch, tmp_path):
    assert "no such file" in refusal("check", tmp_path / "none.svg")
    assert "AXIDRAW_MODEL" in refusal("check", card, "--model", "a9")
    monkeypatch.setattr(plotter.shutil, "which", lambda name: None)
    assert "pip install" in refusal("check", card)


def test_a_picture_never_replaces_a_file(card, maker):
    assert "already there" in refusal("check", card, "--picture", card)
    assert card.read_text(encoding="utf-8") == CARD


def test_draw_only_shows_the_plan_until_yes(card, machine):
    said = answer("draw", card)
    assert said["preview"] and said["body"]["time"] == "14 Seconds" and "undoes" in said["note"]
    assert machine.words is None


def test_a_tall_page_is_announced_as_turned(card, machine):
    card.write_text(CARD.replace('"148mm" height="105mm"', '"105mm" height="148mm"'), encoding="utf-8")
    assert "turned" in answer("draw", card)["note"]


def test_a_file_without_a_line_is_not_drawn(card, maker, machine):
    maker.ink = maker.uncut_ink = "0.000"
    refusal("draw", card, "--yes")
    assert machine.words is None


def test_a_finished_drawing_leaves_no_extra_file(card, machine, tmp_path):
    assert answer("draw", card, "--yes")["finished"] is True
    assert machine.words[machine.words.index("--model") + 1] == "2"
    assert not (tmp_path / "card.progress.svg").exists()


def test_a_paused_drawing_is_kept_and_resumed_from_its_copy(card, machine, tmp_path):
    machine.pause_dist, machine.code, machine.said = 239700, 1, "\nPlot paused by button press.\n\n"
    said = answer("draw", card, "--yes")
    assert said["finished"] is False and said["ink_drawn_mm"] == 240 and said["said"] == "Plot paused by button press."
    assert "co plotter resume" in refusal("draw", card)
    machine.words = None
    assert answer("resume", card)["body"]["ink_drawn_mm"] == 240 and machine.words is None
    machine.pause_dist, machine.code, machine.said = -25400, 0, ""
    assert answer("resume", card, "--yes")["finished"] is True
    assert machine.words[1] == str(tmp_path / "card.progress.svg") and "res_plot" in machine.words


def test_a_plotter_that_is_not_there_keeps_the_paused_drawing(card, machine, tmp_path):
    machine.pause_dist = 239700
    answer("draw", card, "--yes")
    machine.said, machine.code = "Failed to connect to AxiDraw.\n", 1
    assert "USB" in refusal("resume", card, "--yes")
    assert (tmp_path / "card.progress.svg").exists()


def test_a_plotter_without_motor_power_is_not_called_finished(card, machine):
    machine.said = "Elapsed time: 14 Seconds\n\nNote (voltage): Low voltage detected.\nCheck that power supply is plugged in.\n"
    assert "no power" in refusal("draw", card, "--yes")


def test_nothing_to_resume_and_nothing_to_pause_are_said(card):
    assert "co plotter draw" in refusal("resume", card)
    refusal("pause")


@pytest.mark.skipif(sys.platform == "win32", reason="co cannot reach the drawing on Windows")
def test_a_second_command_waits_and_pause_reaches_the_drawing(card, monkeypatch, maker, machine, tmp_path):
    state = tmp_path / "state" / "plotter.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"pid": 4321, "file": str(card)}), encoding="utf-8")
    monkeypatch.setattr(plotter, "_program", lambda: "axicli")
    listed = lambda words, **_: subprocess.CompletedProcess(words, 0, "python axicli card.svg") if words[0] == "ps" \
        else maker.run(words)
    monkeypatch.setattr(plotter.subprocess, "run", listed)
    assert "right now" in refusal("pen", "down") and "right now" in refusal("draw", card, "--yes")
    sent = []
    monkeypatch.setattr(plotter.os, "kill", lambda pid, what: sent.append((pid, what)))
    assert answer("pause")["pausing"] == str(card)
    assert sent == [(4321, signal.SIGINT)] and machine.words is None


def test_pen_and_align_act_at_once(maker):
    assert answer("pen", "down") == {"pen": "down"} and answer("align")["motors"] == "off"
    assert "lower_pen" in maker.asked[0] and maker.asked[1] == ["--mode", "align"]
    assert "up or down" in refusal("pen", "sideways")
    maker.code, maker.said = 1, "Failed to connect to AxiDraw.\n"
    assert "not reached" in refusal("pen", "up")
