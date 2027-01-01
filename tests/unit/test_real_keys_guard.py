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
