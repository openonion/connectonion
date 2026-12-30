"""Exercise the installed REM reader's local snapshot on each OS."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def opened(root: Path) -> str:
    """The page that `co rem open` writes for this notebook."""
    command = [sys.executable, "-m", "connectonion.cli.main", "rem",
               "--root", str(root), "--json", "open", "--no-launch"]
    # Run outside the checkout so Python imports the installed wheel,
    # rather than the source tree that built it.
    # UTF-8 whatever the console code page (cp1252 on Windows lost the error
    # text to a UnicodeDecodeError), and the child's own words on failure.
    result = subprocess.run(command, cwd=root.parent, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    assert result.returncode == 0, f"exit {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    output = json.loads(result.stdout)
    assert output["ok"] is True, output
    page = Path(output["data"]["page"])
    assert page.is_file(), page
    return page.read_text(encoding="utf-8")


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "unstarted notebook"
        for _ in range(2):
            assert "Not started" in opened(root)
            assert not root.exists(), "opening a reader must not create a notebook"
        # A page brings in its receipts and versions, whose paths are built from its name.
        started = Path(directory) / "notebook"
        (started / "people").mkdir(parents=True)
        (started / "people" / "ada.md").write_text("# Ada\n\nWorks with us.\n", encoding="utf-8")
        assert "Works with us." in opened(started)
        print("REM reader snapshot opens an empty notebook twice without changing it, and one with a page")


if __name__ == "__main__":
    main()
