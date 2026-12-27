"""Somebody on the last stable release upgrades, and finds everything where it was."""

import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.timeout(900)]   # it installs two versions with their dependencies

STABLE = "1.9.8.post1"
WHEEL = os.environ.get("RELEASE_WHEEL")
NOTEBOOK = sys.platform != "win32"   # REM has no scheduler there, so co init makes no notebook

PAGE = """---
type: person
title: 李娜
emails: [lina@partner.example]
---
# 李娜

## Brief

Orders the boxes for the spring launch.
"""


@pytest.mark.skipif(not WHEEL, reason="RELEASE_WHEEL names the wheel to upgrade to")
def test_an_upgrade_keeps_the_identity_the_settings_and_the_notebook(tmp_path):
    from .conftest import Computer

    tool = tmp_path / "tool"
    venv.create(tool, with_pip=True)
    scripts = tool / ("Scripts" if sys.platform == "win32" else "bin")
    me = Computer(tmp_path / "me")
    me.env["PATH"] = os.pathsep.join([str(scripts), me.env["PATH"]])

    def install(what: str) -> None:
        subprocess.run([str(scripts / "python"), "-m", "pip", "install", "--quiet", what], check=True)

    def co(*args) -> str:
        done = subprocess.run([str(scripts / "co"), *args], cwd=me.work, env=me.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert done.returncode == 0, f"co {' '.join(args)}:\n{done.stdout}{done.stderr}"
        return done.stdout

    install(f"connectonion=={STABLE}")
    assert STABLE in co("--version")
    co("init", "--yes", "--no-host")
    co("env", "set", "MY_NOTE", "hello")
    co("env", "set", "MY_SECRET", "made-up", "--secret")
    home = me.home / ".co"
    page = home / "rem" / "people" / "李娜.md"
    if NOTEBOOK:
        page.write_text(PAGE, encoding="utf-8")
    key = (home / "keys" / "agent.key").read_bytes()

    install(WHEEL)

    assert co("--version").split()[-1] in Path(WHEEL).name
    assert (home / "keys" / "agent.key").read_bytes() == key
    assert "hello" in co("env", "get", "MY_NOTE")
    assert "made-up" in co("env", "get", "MY_SECRET")
    if NOTEBOOK:
        assert "李娜" in co("rem", "search", "boxes")
    co("init", "--yes", "--no-host")   # running it again repairs, and replaces nothing
    assert (home / "keys" / "agent.key").read_bytes() == key
    if NOTEBOOK:
        assert page.read_text(encoding="utf-8") == PAGE
