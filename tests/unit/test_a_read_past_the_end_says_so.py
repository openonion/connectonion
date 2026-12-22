"""A read that can select no line must not answer with an empty string.

Before this, `read_file(path, offset=99)` on a five-line file returned `""`,
which is exactly what an empty file returns. The agent could not tell "you
asked for lines that are not there" from "this file has no content", and the
next thing it did was overwrite the file. A negative `limit` was worse: it
sliced to nothing and then announced `... (5 more lines)` — an offer of
content that was never printed.
"""

from pathlib import Path

import pytest

from connectonion.core.tool_result import ToolFailure
from connectonion.useful_tools.file_tools.read import read_file


@pytest.fixture
def five_lines(tmp_path: Path) -> Path:
    path = tmp_path / "five.txt"
    path.write_text("l1\nl2\nl3\nl4\nl5\n", encoding="utf-8")
    return path


def test_an_offset_past_the_end_is_reported(five_lines: Path) -> None:
    result = read_file(str(five_lines), offset=99)

    assert isinstance(result, ToolFailure)
    assert "99" in result
    assert "5 lines" in result


def test_the_last_line_is_still_readable(five_lines: Path) -> None:
    # Offset 5 is the last line; 6 is one past it. The boundary must be exact,
    # not off by one in either direction.
    assert read_file(str(five_lines), offset=5) == "     5\tl5"
    assert isinstance(read_file(str(five_lines), offset=6), ToolFailure)


def test_a_negative_limit_is_rejected(five_lines: Path) -> None:
    result = read_file(str(five_lines), offset=2, limit=-1)

    assert isinstance(result, ToolFailure)
    assert "-1" in result
    assert "more lines" not in result


def test_an_empty_file_still_reads_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.txt"
    path.write_text("", encoding="utf-8")

    # Zero lines is a real answer; only an unreachable offset is a failure.
    assert read_file(str(path)) == ""
    assert read_file(str(path), offset=1) == ""


def test_a_readable_range_is_unchanged(five_lines: Path) -> None:
    assert read_file(str(five_lines), offset=2, limit=2) == (
        "     2\tl2\n     3\tl3\n\n... (2 more lines)"
    )
    assert read_file(str(five_lines), limit=2).endswith("(3 more lines)")
