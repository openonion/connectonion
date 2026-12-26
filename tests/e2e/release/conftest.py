"""Journeys that run the installed co the way a person does, before a release is published.

Every command is the real `co` in its own process, in a home directory of its own, started outside
the checkout. RELEASE_CO names the co to test; without it, the one on PATH is used.
"""

import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DEAD = "http://127.0.0.1:9"   # nothing listens here: a call that leaves the machine fails at once


class Computer:
    """One person's machine: a home, a work folder and the installed co."""

    def __init__(self, home: Path, **env):
        self.home, self.work = home, home / "work"
        self.work.mkdir(parents=True)
        kept = ("PATH", "USERNAME", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "LANG", "LD_LIBRARY_PATH")
        self.env = {key: os.environ[key] for key in kept if key in os.environ}
        self.env["PATH"] = os.pathsep.join([str(Path(CO).parent), self.env["PATH"]])   # as an install leaves it
        self.env.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "AppData" / "Local"),
                        HTTP_PROXY=DEAD, HTTPS_PROXY=DEAD, NO_PROXY="127.0.0.1,localhost", COLUMNS="200", NO_COLOR="1",
                        CONNECTONION_BACKEND_URL=DEAD, **env)
        if sys.platform == "darwin":   # Chrome keeps a key in the login Keychain; without one, a dialog waits for a person
            (home / "Library").mkdir()
            (home / "Library" / "Keychains").symlink_to(f"/Users/{getpass.getuser()}/Library/Keychains")

    def start(self, *args, **options) -> subprocess.Popen:
        options = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL, **options}
        return subprocess.Popen([CO, "--no-tips", *map(str, args)], cwd=self.work, env=self.env,
                                text=True, encoding="utf-8", **options)

    def co(self, *args, exits: int = 0) -> str:
        """Run one command to its end and return everything it printed."""
        process = self.start(*args)
        said, _ = process.communicate(timeout=120)
        assert process.returncode == exits, f"co {' '.join(map(str, args))} exited {process.returncode}:\n{said}"
        assert "Traceback" not in said, said
        return said


CO = os.environ.get("RELEASE_CO") or shutil.which("co")


@pytest.fixture
def computer(tmp_path):
    """`computer("alice")`: a machine that has just run co init, offline."""
    def new(name: str, **env) -> Computer:
        machine = Computer(tmp_path / name, **env)
        machine.co("init", "--yes", "--no-host")
        return machine
    return new
