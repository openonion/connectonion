"""co screen on a real Mac: list windows, take pictures, record one window, and end each recording three ways.

It opens Calculator and records the screen, so it runs only when CO_SCREEN_E2E=1 is set, as .github/workflows/tests.yml
does on a Mac that already allows screen recording.
"""

import json
import os
import re
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("CO_SCREEN_E2E") != "1",
                                reason="records the screen of a real Mac; set CO_SCREEN_E2E=1 to run it")


def co(*args, fails=False):
    done = subprocess.run([sys.executable, "-m", "connectonion.cli.main", "screen", *map(str, args)],
                          capture_output=True, text=True, timeout=90)
    assert (done.returncode != 0) == fails, done.stdout + done.stderr
    return done.stderr if fails else done.stdout


def movie(path):
    """(seconds, width, height) as macOS reads them, so a file that does not play fails here."""
    said = subprocess.run(["avmediainfo", str(path)], capture_output=True, text=True, check=True).stdout
    size = re.search(r"Presentation Dimensions: (\d+) x (\d+)", said)
    return float(re.search(r"Duration: ([\d.]+) seconds", said)[1]), int(size[1]), int(size[2])


@pytest.fixture
def calculator():
    subprocess.run(["open", "-a", "Calculator"], check=True)
    for _ in range(40):
        found = [one for one in json.loads(co("windows")) if one["app"] == "Calculator"]
        if found:
            yield found[0]
            break
        time.sleep(0.5)
    else:
        pytest.fail("Calculator did not open")
    subprocess.run(["pkill", "-x", "Calculator"], check=False)


def test_pictures_and_recordings(calculator, tmp_path):
    size = (calculator["width"], calculator["height"])
    assert calculator["title"]        # empty when macOS does not allow screen recording

    assert co("shot", "-o", tmp_path / "all.png").strip() == f"Screenshot saved to: {tmp_path / 'all.png'}"
    co("shot", "--window", "Calculator", "-o", tmp_path / "one.png")
    pixels = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", tmp_path / "one.png"],
                            capture_output=True, text=True, check=True).stdout
    width, height = map(int, re.findall(r"pixel\w+: (\d+)", pixels))
    assert abs(width / height - size[0] / size[1]) < 0.05 and width % size[0] == 0

    # In the background, one window, ended by stop.
    co("record", "--window", "Calculator", "--clicks", "-o", tmp_path / "one.mp4")
    assert "already running" in co("record", "-o", tmp_path / "two.mp4", fails=True)
    time.sleep(3)
    saved = json.loads(co("stop"))
    assert (tmp_path / "one.mp4").read_bytes()[4:12] == b"ftypmp42"
    seconds, width, height = movie(tmp_path / "one.mp4")
    assert seconds > 2.5, saved
    assert abs(width / height - size[0] / size[1]) < 0.1, "not only the window was recorded"

    # The whole screen, for a set time.
    co("record", "--seconds", "4", "-o", tmp_path / "all.mov")
    assert 3 < movie(tmp_path / "all.mov")[0] < 6

    # In the background, ended by its limit.
    co("record", "--limit", "3", "-o", tmp_path / "limit.mp4")
    time.sleep(12)
    assert "had already ended" in json.loads(co("stop"))["note"]
    assert 2 < movie(tmp_path / "limit.mp4")[0] < 5
