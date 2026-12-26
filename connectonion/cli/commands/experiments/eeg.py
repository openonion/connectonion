"""co eeg (#4301): the signal of a brain-signal headband, compared with the wearer's own usual.

The signal is cut into windows of four seconds. A level is how far their theta, alpha and beta are from the baseline.
"""

import json
import os
import sys
import time
from datetime import datetime
from math import log10
from pathlib import Path
from statistics import median, quantiles
from typing import Optional

import typer

from .api import ExperimentError, emit, group

eeg_app = group(
    "eeg",
    "Brain-signal headbands: read a Muse or OpenBCI headband and compare it with your own baseline.",
    "pip install 'connectonion\\[eeg]', and Bluetooth on. Not a medical device: a level is a number compared with your "
    "own quiet minutes and says nothing about health, mood or ability. Everything stays on this computer: the baseline is "
    "kept as averages, and the signal itself only in a file you name with --output. For the wearer's own use",
    "read --board muse-2 --seconds 30",
    writes="Writes only the baseline, and the file you name with --output.",
)

BOARDS = {  # name: BrainFlow's name, how it connects
    "muse-2": ("MUSE_2_BOARD", "Bluetooth"),
    "muse-s": ("MUSE_S_BOARD", "Bluetooth"),
    "muse-s-athena": ("MUSE_S_ATHENA_BOARD", "Bluetooth"),
    "ganglion": ("GANGLION_NATIVE_BOARD", "Bluetooth"),
    "cyton": ("CYTON_BOARD", "USB dongle, --device"),
    "synthetic": ("SYNTHETIC_BOARD", "made-up signal, nothing to connect"),
}
# Below 4 Hz is mostly blinks and movement, above 30 Hz mostly muscles, so neither is reported.
BANDS = {"theta": (4, 8), "alpha": (8, 13), "beta": (13, 30)}
WINDOW, STALLED = 4, 6  # seconds: of signal looked at together, and without a new sample
SETTLE, MINUTE = 2, 15  # windows: dropped while the amplifier settles, and compared by watch, so one blink changes nothing
SILENT, NOISY, SAME = 1, 75, 0.1  # microvolts between which an electrode is worn well; and a quarter more is no change yet

BOARD = typer.Option(..., "--board", "-b", help=f"Which headband: {', '.join(BOARDS)}")
DEVICE = typer.Option(None, "--device", "-d", help="The headband's name, such as Muse-1A2B, when several are near. For "
                                                   "cyton, the port of its USB dongle: /dev/cu.usbserial-... or COM3")
RECORDING = typer.Option(None, "--recording", help="Play a file made with --output, in real time, in place of the headband")


def _brainflow():
    try:
        import brainflow
    except ImportError:
        raise ExperimentError("BrainFlow, which reads the headband, is missing. Next: pip install 'connectonion[eeg]'") from None
    brainflow.BoardShim.disable_board_logger()
    return brainflow


def _board_id(board: str) -> int:
    if board not in BOARDS:
        raise ExperimentError(f"No headband called {board}. Choose one of {', '.join(BOARDS)}. Next: co eeg devices")
    return _brainflow().BoardIds[BOARDS[board][0]].value


def _connect(board: str, device: Optional[str], recording: Optional[Path]):
    """The headband, sending. A recording plays like one."""
    if board == "cyton" and not (device or recording):
        raise ExperimentError("cyton needs --device, the port of its USB dongle. Next: co eeg read --help")
    if recording and not recording.expanduser().is_file():
        raise ExperimentError(f"--recording {recording}: no such file. Next: co eeg read --help")
    board_id, brainflow = _board_id(board), _brainflow()
    params = brainflow.BrainFlowInputParams()
    params.serial_port, params.serial_number = (device or "", "") if board == "cyton" else ("", device or "")
    if recording:
        params.file, params.master_board = str(recording.expanduser()), board_id
        board_id = brainflow.BoardIds.PLAYBACK_FILE_BOARD.value
    shim = brainflow.BoardShim(board_id, params)
    try:
        shim.prepare_session()
        shim.start_stream()
    except brainflow.BrainFlowError as error:
        raise ExperimentError(
            f"No {board} answered (BrainFlow: {str(error).split(':')[0]}). Is it on, charged, close by and not connected to "
            f"another app or phone, and is {f'its dongle on {device}' if board == 'cyton' else 'Bluetooth on'}? Next: check "
            "that, then repeat the command") from None
    return shim


def _windows(board: str, device: Optional[str], recording: Optional[Path], seconds: Optional[int]):
    """The signal as it arrives, one window at a time, until seconds are over or a recording ends."""
    shim = _connect(board, device, recording)
    try:
        size = shim.get_sampling_rate(_board_id(board)) * WINDOW
        done, before, since = 0, 0, time.monotonic()
        while seconds is None or done < seconds // WINDOW:
            ready = shim.get_board_data_count()
            if ready >= size:
                yield shim.get_board_data(size)
                done, before, since = done + 1, 0, time.monotonic()
            elif ready > before:
                before, since = ready, time.monotonic()
            elif time.monotonic() - since > STALLED:
                if recording and done:
                    return
                raise ExperimentError(f"No signal of a {board} for {STALLED} seconds. The headband may be off, empty or out of "
                                      "range, or the recording is another one's. Next: check that, then repeat the command")
            time.sleep(0.05)
    finally:
        shim.release_session()


def _powers(table, board_id: int) -> dict:
    """{electrode: {band: power, "fit": how well it was read}} for one window."""
    import numpy

    brainflow, powers = _brainflow(), {}
    description, measure = brainflow.BoardShim.get_board_descr(board_id), brainflow.DataFilter
    rate, rows = description["sampling_rate"], description["eeg_channels"]
    names = description.get("eeg_names", "1,2,3,4").split(",")  # the Ganglion's four electrodes go anywhere
    size = measure.get_nearest_power_of_two(rate)
    for name, row in zip(names, rows):
        signal = numpy.ascontiguousarray(table[row]).copy()
        measure.detrend(signal, brainflow.DetrendOperations.LINEAR.value)
        spectrum = measure.get_psd_welch(signal, size, size // 2, rate, brainflow.WindowOperations.HANNING.value)
        powers[name] = {band: measure.get_band_power(spectrum, *edges) for band, edges in BANDS.items()}
        microvolts = measure.get_band_power(spectrum, 2, 45) ** 0.5
        powers[name]["fit"] = "no signal" if microvolts < SILENT else "noisy" if microvolts > NOISY else "good"
    return powers


def _fit(windows: list) -> dict:
    """How well each electrode was read in four of five windows, or what was most often wrong."""
    fits = {name: [window[name]["fit"] for window in windows] for name in (windows[0] if windows else [])}
    return {name: "good" if fit.count("good") >= 0.8 * len(fit) else max(("no signal", "noisy"), key=fit.count)
            for name, fit in fits.items()}


def _usable(windows: list, names) -> list:
    """The windows in which at least half of these electrodes were read well. Stops when most windows are not."""
    usable = [window for window in windows if sum(window[name]["fit"] == "good" for name in names) * 2 >= len(names) > 0]
    if len(usable) * 2 >= len(windows) > 0:
        return usable
    fit = ", ".join(f"{name} {how}" for name, how in _fit(windows).items()) or "it is too short"
    raise ExperimentError(f"The signal is too poor to compare: {fit}. Next: moisten the electrodes that are not good, press "
                          "them on, sit still, then repeat the command")


def _distance(window: dict, usual: dict, band: str) -> float:
    """How far a band is from the baseline: 0 is the same, 0.3 is twice the power. The middle electrode counts."""
    return median(log10(window[name][band] / usual[name][band]) for name in usual
                  if window[name]["fit"] == "good")


def _make_baseline(windows: list) -> dict:
    """The middle power of each electrode that was read well, and the range that nine of ten windows stayed in."""
    names = [name for name, how in _fit(windows).items() if how == "good"]
    windows, ranges = _usable(windows, names), {}
    usual = {name: {band: median(window[name][band] for window in windows) for band in BANDS} for name in names}
    for band in BANDS:
        steps = quantiles([_distance(window, usual, band) for window in windows], n=20, method="inclusive")
        ranges[band] = [round(min(steps[0], -SAME), 3), round(max(steps[-1], SAME), 3)]
    return {"usual": usual, "range": ranges}


def _levels(windows: list, baseline: dict) -> dict:
    windows, levels = _usable(windows, baseline["usual"]), {}
    for band, (low, high) in baseline["range"].items():
        distance = median(_distance(window, baseline["usual"], band) for window in windows)
        levels[band] = {"level": "higher" if distance > high else "lower" if distance < low else "usual",
                        "times_baseline": round(10 ** distance, 2)}
    return levels


def _saved_baselines() -> tuple:
    from ....environment import global_config_dir

    path = global_config_dir() / "eeg-baselines.json"
    return path, json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _baseline(board: str) -> tuple:
    board_id, saved = _board_id(board), _saved_baselines()[1].get(board)
    if not saved:
        raise ExperimentError(f"There is no baseline for {board} yet, and the numbers mean nothing without one. "
                              f"Next: co eeg baseline --board {board}")
    return board_id, saved


@eeg_app.command("devices", epilog="Example: co eeg devices")
def devices():
    """List the headbands co eeg can read, how they connect, and when you made a baseline for each. Read-only."""
    emit([{"board": name, "connects": connects, "baseline": _saved_baselines()[1].get(name, {}).get("made")}
          for name, (_, connects) in BOARDS.items()])


@eeg_app.command("baseline", epilog="Example: co eeg baseline --board muse-2")
def baseline(board: str = BOARD, device: Optional[str] = DEVICE, recording: Optional[Path] = RECORDING,
             seconds: int = typer.Option(120, "--seconds", min=60, max=600, help="How long to record")):
    """Record two quiet minutes and save their averages, which read and watch compare with. Writes one small file and replaces this board's older baseline.

    Do what "usual" should mean while it runs, such as reading at the desk, and sit still. The signal itself is not kept.
    """
    board_id = _board_id(board)
    typer.echo(f"Sit still and do something ordinary. {seconds} seconds.", err=True)
    windows = [_powers(table, board_id) for table in _windows(board, device, recording, seconds)][SETTLE:]
    path, saved = _saved_baselines()
    saved[board] = {"made": datetime.now().isoformat(timespec="minutes"), **_make_baseline(windows)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(saved, file)
    emit({"baseline": board, "seconds": seconds, "electrodes": _fit(windows), "saved": str(path),
          "note": "Only averages were saved. To forget them, delete this file."})


@eeg_app.command("read", epilog="Example: co eeg read --board muse-2 --seconds 30  |  co eeg read --board synthetic")
def read(board: str = BOARD, device: Optional[str] = DEVICE, recording: Optional[Path] = RECORDING,
         seconds: int = typer.Option(30, "--seconds", min=20, max=3600, help="How long to read"),
         output: Optional[Path] = typer.Option(None, "--output", "-o", help="Also keep the raw signal, in this new file")):
    """Read the headband once and print theta, alpha and beta, each usual, higher or lower than your baseline. Read-only unless you name a file with --output.

    usual means inside the range that nine of ten baseline windows stayed in. It is no statement about the person.
    """
    board_id, usual = _baseline(board)
    if output and (output.expanduser().exists() or not output.expanduser().absolute().parent.is_dir()):
        raise ExperimentError(f"--output {output} must be a new file in a folder that is there. Next: co eeg read --help")
    tables = list(_windows(board, device, recording, seconds))
    for table in tables if output else []:
        _brainflow().DataFilter.write_file(table, str(output.expanduser()), "a")
    windows = [_powers(table, board_id) for table in tables][SETTLE:]
    emit({"board": board, "seconds": len(tables) * WINDOW, "levels": _levels(windows, usual), "electrodes": _fit(windows),
          "baseline_from": usual["made"], **({"signal": str(output)} if output else {})})


@eeg_app.command("watch", epilog="Example: co eeg watch --board muse-2  |  co eeg watch --board muse-2 --seconds 3600")
def watch(board: str = BOARD, device: Optional[str] = DEVICE, recording: Optional[Path] = RECORDING,
          seconds: Optional[int] = typer.Option(None, "--seconds", min=60, help="Stop after this long. Without it, runs "
                                                "until Ctrl-C")):
    """Print one JSON line after the first minute, and one each time the level or the fit of the last minute changes. Read-only."""
    board_id, usual = _baseline(board)
    windows, said = [], {}
    for number, table in enumerate(_windows(board, device, recording, seconds), 1):
        windows = [*windows, _powers(table, board_id)][-MINUTE:]
        try:
            now = {"signal": "good", **{band: one["level"] for band, one in _levels(windows, usual).items()}}
        except ExperimentError:
            now = {"signal": "poor", "electrodes": _fit(windows)}
        if number >= MINUTE and now != said:
            emit({"time": datetime.now().isoformat(timespec="seconds"), "after_seconds": number * WINDOW, **now})
            sys.stdout.flush()
            said = now
