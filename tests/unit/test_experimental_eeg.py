"""`co eeg` (#4301), offline: levels against a baseline, on waves made here. BrainFlow does the arithmetic."""

import json
import stat
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

pytest.importorskip("brainflow")
import brainflow  # noqa: E402
import numpy  # noqa: E402

from connectonion import environment  # noqa: E402
from connectonion.cli.commands.experiments import api, eeg  # noqa: E402
from connectonion.cli.main import app  # noqa: E402

runner = CliRunner()
MUSE = brainflow.BoardIds.MUSE_2_BOARD.value
RATE, ROWS = 256, brainflow.BoardShim.get_eeg_channels(MUSE)


class Headband:
    """A Muse whose four electrodes carry 6, 10 and 20 Hz waves of a given size, in microvolts, plus a little noise."""

    def __init__(self, plan: list):
        generator, seconds = numpy.random.default_rng(1), sum(length for length, _ in plan)
        self.table, start = numpy.zeros((brainflow.BoardShim.get_num_rows(MUSE), seconds * RATE)), 0
        for length, sizes in plan:
            clock = numpy.arange(length * RATE) / RATE
            for number, row in enumerate(ROWS):
                theta, alpha, beta = sizes[number] if isinstance(sizes, list) else sizes
                self.table[row, start:start + len(clock)] = 800 + bool(theta) * generator.normal(0, 2, len(clock)) + sum(
                    size * numpy.sin(2 * numpy.pi * pitch * clock) for size, pitch in ((theta, 6), (alpha, 10), (beta, 20)))
            start += len(clock)
        self.released = False

    def get_sampling_rate(self, _):
        return RATE

    def get_board_data_count(self):
        return self.table.shape[1]

    def get_board_data(self, size):
        given, self.table = self.table[:, :size].copy(), self.table[:, size:]
        return given

    def release_session(self):
        self.released = True


USUAL, SILENT, LOOSE = (8, 8, 8), (0, 0, 0), (200, 200, 200)


@pytest.fixture
def wear(tmp_path, monkeypatch):
    """wear(plan) puts a headband on. The clock runs only while the command waits."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(eeg, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")

    def put_on(*plan):
        headband = Headband(list(plan))
        monkeypatch.setattr(eeg, "_connect", lambda *_: headband)
        return headband

    return put_on


def run(*args):
    result = runner.invoke(app, ["eeg", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith(("{", "["))]


def failure(*args):
    error = runner.invoke(app, ["eeg", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def words(answer):
    return {band: one["level"] for band, one in answer["levels"].items()}


def test_the_same_signal_is_usual_and_more_alpha_is_higher(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    wear((40, USUAL))
    assert words(run("read", "-b", "muse-2")[0]) == {"theta": "usual", "alpha": "usual", "beta": "usual"}
    wear((40, (8, 16, 4)))
    [answer] = run("read", "-b", "muse-2")
    assert words(answer) == {"theta": "usual", "alpha": "higher", "beta": "lower"}
    assert answer["levels"]["alpha"]["times_baseline"] == pytest.approx(4, rel=0.1)     # twice the size, four times the power


def test_a_little_more_is_not_called_a_change_however_even_the_baseline(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    wear((40, (8.5, 8.5, 8.5)))
    assert set(words(run("read", "-b", "muse-2")[0]).values()) == {"usual"}


def test_the_baseline_is_a_few_averages_and_only_its_owner_can_read_it(wear, tmp_path):
    wear((60, USUAL))
    [answer] = run("baseline", "-b", "muse-2", "--seconds", 60)
    path = tmp_path / "co" / "eeg-baselines.json"
    assert answer["saved"] == str(path) and path.stat().st_size < 1000
    saved = json.loads(path.read_text())["muse-2"]
    assert set(saved) == {"made", "usual", "range"} and set(saved["usual"]) == {"TP9", "AF7", "AF8", "TP10"}
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_loose_electrode_is_named_and_left_out(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    wear((40, [LOOSE, USUAL, USUAL, SILENT]))
    [answer] = run("read", "-b", "muse-2")
    assert answer["electrodes"] == {"TP9": "noisy", "AF7": "good", "AF8": "good", "TP10": "no signal"}
    assert set(words(answer).values()) == {"usual"}


def test_a_headband_that_sits_badly_gives_no_level(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    wear((40, [LOOSE, USUAL, SILENT, SILENT]))
    said = failure("read", "-b", "muse-2")
    assert "TP9 noisy" in said and "TP10 no signal" in said and "moisten" in said
    wear((60, SILENT))
    assert "too poor" in failure("baseline", "-b", "muse-2", "--seconds", 60)


def test_watch_prints_only_what_changed_and_a_short_burst_changes_nothing(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    wear((80, USUAL), (12, LOOSE), (80, USUAL), (80, (8, 20, 8)), (80, SILENT))
    first, more_alpha, off = run("watch", "-b", "muse-2", "--seconds", 332)
    assert (first["after_seconds"], first["alpha"]) == (60, "usual")
    assert more_alpha["alpha"] == "higher" and 172 < more_alpha["after_seconds"] <= 212
    assert off["signal"] == "poor" and set(off["electrodes"].values()) == {"no signal"}


def test_a_headband_that_stops_sending_is_reported_and_let_go(wear):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    headband = wear((20, USUAL))
    assert "No signal of a muse-2 for 6 seconds" in failure("read", "-b", "muse-2", "--seconds", 40)
    assert headband.released


def test_without_a_baseline_there_is_no_answer_and_nothing_is_connected(wear, monkeypatch):
    monkeypatch.setattr(eeg, "_connect", lambda *_: pytest.fail("connected"))
    assert "Next: co eeg baseline --board muse-2" in failure("read", "-b", "muse-2")
    assert "Next: co eeg baseline --board muse-2" in failure("watch", "-b", "muse-2")


def test_the_raw_signal_is_kept_only_when_asked_and_never_over_a_file(wear, tmp_path):
    wear((60, USUAL)), run("baseline", "-b", "muse-2", "--seconds", 60)
    raw = tmp_path / "raw.tsv"
    wear((40, USUAL))
    run("read", "-b", "muse-2", "--seconds", 40, "-o", raw)
    assert brainflow.DataFilter.read_file(str(raw)).shape[1] == 40 * RATE
    assert "must be a new file" in failure("read", "-b", "muse-2", "-o", raw)


@pytest.mark.parametrize("args,said", [
    (["-b", "muse-3"], "No headband called muse-3"),
    (["-b", "cyton"], "cyton needs --device"),
    (["-b", "cyton", "--recording", "nothing.tsv"], "no such file"),
])
def test_what_cannot_be_reached_is_refused_with_what_to_do(tmp_path, monkeypatch, args, said):
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.chdir(tmp_path)
    assert said in failure("baseline", *args)


def test_without_brainflow_the_answer_is_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "brainflow", None)
    assert "pip install 'connectonion[eeg]'" in failure("baseline", "-b", "synthetic")


def test_brainflows_own_made_up_headband_sends_a_signal():
    [first] = [eeg._powers(table, brainflow.BoardIds.SYNTHETIC_BOARD.value)
               for table in eeg._windows("synthetic", None, None, 4)]
    assert len(first) == 16 and all(first["Fz"][band] > 0 for band in eeg.BANDS)


def test_help_makes_no_claim_about_the_person():
    said = " ".join(runner.invoke(app, ["eeg", "--help"]).output.replace("│", " ").split())
    assert "Not a medical device" in said and "nothing about health, mood or ability" in said
