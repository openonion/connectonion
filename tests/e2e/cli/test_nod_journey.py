"""co nod on a real Mac: build the app from source, open it, and get an answer from macOS.

No machine on GitHub wears AirPods, so this stops where they would start: the app must build, start with its reason for
reading motion, say what macOS allows, and quit. It runs only with CO_NOD_E2E=1, as .github/workflows/tests.yml does.
"""

import json
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("CO_NOD_E2E") != "1",
                                reason="builds and opens a Mac app; set CO_NOD_E2E=1 to run it")


def co(*args, fails=False):
    done = subprocess.run([sys.executable, "-m", "connectonion.cli.main", "nod", *args], capture_output=True, text=True,
                          timeout=300)
    assert (done.returncode != 0) == fails, done.stdout + done.stderr
    return done.stderr if fails else done.stdout


def running():
    return subprocess.run(["pgrep", "-f", "ConnectOnion Nod.app"], capture_output=True, text=True).stdout.split()


@pytest.mark.timeout(240)     # macOS gets a minute to ask a person who is not there
def test_build_open_and_quit(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    assert "Next: co nod setup" in co("status", fails=True)
    app = json.loads(co("setup"))["installed"]
    subprocess.run(["codesign", "--verify", "--strict", app], check=True)
    status = json.loads(co("status"))
    print(status)
    assert status["access"] in ("undecided", "denied", "allowed") and isinstance(status["motion_available"], bool)
    said = co("ask", "Is anyone there?", fails=True)     # no AirPods here, so it must not ask
    print(said)
    assert "Next: " in said
    assert running() == []
