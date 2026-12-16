"""A preview must survive a file that is not UTF-8, and say what it showed.

`_generate_diff` read the old file with a bare `encoding="utf-8"`, so a single
non-ASCII byte in a latin-1 or GBK file escaped as `UnicodeDecodeError` — out of
`diff()`, and out of `write()` before the approval prompt ever appeared. The
agent could not preview or overwrite a file it was perfectly able to write.

The write still replaces the bytes with UTF-8, which is a real change, so the
diff now decodes leniently and says which offset it could not read.
"""

from pathlib import Path

import pytest

from connectonion.core.tool_result import ToolFailure
from connectonion.useful_tools.diff_writer import MODE_PLAN, DiffWriter


@pytest.fixture
def latin1_file(tmp_path: Path) -> Path:
    path = tmp_path / "latin.txt"
    path.write_bytes("café\n".encode("latin-1"))
    return path


def test_the_diff_no_longer_raises(latin1_file: Path) -> None:
    diff = DiffWriter()._generate_diff(str(latin1_file), "cafe\n")

    assert "--- a/" in diff
    assert "+++ b/" in diff


def test_the_diff_names_the_byte_it_could_not_read(latin1_file: Path) -> None:
    diff = DiffWriter()._generate_diff(str(latin1_file), "cafe\n")

    assert "not valid UTF-8" in diff
    assert "0xe9" in diff
    assert f"offset {3}" in diff


def test_plan_mode_returns_a_preview_instead_of_raising(latin1_file: Path) -> None:
    writer = DiffWriter(mode=MODE_PLAN)

    result = writer.write(None, str(latin1_file), "cafe\n")

    assert isinstance(result, ToolFailure)
    assert "Preview:" in result


def test_a_utf8_file_gets_no_note(tmp_path: Path) -> None:
    path = tmp_path / "ok.txt"
    path.write_text("café\n", encoding="utf-8")

    diff = DiffWriter()._generate_diff(str(path), "cafe\n")

    assert diff.startswith("--- a/")
    assert "not valid UTF-8" not in diff
