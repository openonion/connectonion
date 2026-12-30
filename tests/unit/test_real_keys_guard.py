"""No test sees a value from the operator's own ~/.co/keys.env (#2890)."""

import os
import subprocess
import sys
from pathlib import Path


def test_the_key_a_test_sees_is_never_a_live_one():
    assert os.environ["OPENONION_API_KEY"] != "live-key"
    assert "GEMINI_API_KEY" not in os.environ or os.environ["GEMINI_API_KEY"] != "live-gemini"


def test_a_run_on_a_machine_with_saved_keys_hides_them(tmp_path):
    (tmp_path / ".co").mkdir()
    (tmp_path / ".co" / "keys.env").write_text("OPENONION_API_KEY=live-key\nGEMINI_API_KEY=live-gemini\n")
    env = {key: value for key, value in os.environ.items()
           if key not in ("OPENONION_API_KEY", "GEMINI_API_KEY", "AGENT_CONFIG_PATH")}
    inner = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         f"{Path(__file__).relative_to(Path(__file__).parents[2])}::test_the_key_a_test_sees_is_never_a_live_one"],
        cwd=Path(__file__).parents[2], env={**env, "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=50)
    assert inner.returncode == 0 and "1 passed" in inner.stdout, inner.stdout[-2000:]


def test_unit_collection_does_not_open_the_saved_key_file(tmp_path):
    keys = tmp_path / ".co" / "keys.env"
    keys.parent.mkdir()
    keys.write_text("OPENONION_API_KEY=synthetic-only\n")
    script = """
import os, sys
from pathlib import Path
import pytest
keys = Path.home() / ".co" / "keys.env"
opened = []
def audit(event, args):
    if event == "open" and isinstance(args[0], str) and Path(args[0]) == keys:
        opened.append(True)
sys.addaudithook(audit)
result = pytest.main(["-q", "-p", "no:cacheprovider", sys.argv[1]])
assert result == 0
assert not opened, "unit pytest opened the operator's keys.env"
"""
    env = {k: v for k, v in os.environ.items() if k not in ("OPENONION_API_KEY", "AGENT_CONFIG_PATH")}
    inner = subprocess.run(
        [sys.executable, "-c", script,
         "tests/unit/test_real_keys_guard.py::test_the_key_a_test_sees_is_never_a_live_one"],
        cwd=Path(__file__).parents[2], env={**env, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)},
        capture_output=True, text=True, timeout=60,
    )
    assert inner.returncode == 0, (inner.stdout + inner.stderr)[-1800:]
