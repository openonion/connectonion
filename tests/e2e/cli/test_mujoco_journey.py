"""The page docs/cli/mujoco.md, followed word for word by a fresh `co` process for each command.

It falls over, it gets a controller, it stays up. If the page stops working, this fails.
"""

import json
import re
import shlex
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
PAGE = (ROOT / "docs/cli/mujoco.md").read_text(encoding="utf-8")
pytestmark = [pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra"), pytest.mark.timeout(180)]


def block(language: str, containing: str) -> str:
    return next(text for text in re.findall(rf"```{language}\n(.*?)```", PAGE, re.S) if containing in text)


def test_the_page_works_as_written(tmp_path):
    (tmp_path / "robot.xml").write_text(block("xml", "<mujoco"))
    (tmp_path / "balance.py").write_text(block("python", "def control"))
    answers = []

    def co(line):
        words = shlex.split(line)
        assert words[0] == "co"
        done = subprocess.run([sys.executable, "-m", "connectonion.cli.main", *words[1:]], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if words[2] == "frames" and "can't draw 3D" in done.stderr:
            return
        assert done.returncode == 0, done.stderr
        answers.append(json.loads(done.stdout))

    for line in block("bash", "load robot.xml").splitlines():
        co(line)
    fallen = next(answer for answer in answers if answer.get("time"))
    assert fallen["base"]["tilt_degrees"] > 60
    for line in block("bash", "run balance.sim").splitlines():
        co(line)
    assert "tilt_passed_60_degrees_at" not in answers[-1]
    assert abs(answers[-1]["moved"][0]) < 0.2 and answers[-1]["state"]["base"]["tilt_degrees"] < 2
