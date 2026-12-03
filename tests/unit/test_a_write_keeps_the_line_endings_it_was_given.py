"""A write leaves the line endings it was given, on every platform.

`write()` handed the content to `path.write_text()`, which translates every
"\\n" into `os.linesep`. On Windows that turns a "\\r\\n" already in the content
into "\\r\\r\\n": the caller's ending is kept and an extra carriage return is
inserted before it. `confirm_written()` built its expectation with the same
`content.replace("\\n", os.linesep)`, so the doubled bytes matched and the tool
answered "verified on disk":

    write(path, "line one\\r\\nline two\\r\\n")
    -> Successfully wrote 22 bytes ... (verified on disk, mtime ...)
    on disk: b'line one\\r\\r\\nline two\\r\\r\\n'

The text is now collapsed to "\\n" before the write, so text mode restores the
CRLF it was given instead of adding a second one. On a platform whose separator
has no carriage return there is nothing to collapse and the content is written
byte for byte, unchanged from before.
"""

import os

import pytest

from connectonion.useful_tools.diff_writer import DiffWriter
from connectonion.useful_tools.file_tools.write import (
    bytes_as_written,
    write,
)


def test_crlf_content_lands_as_crlf(tmp_path):
    target = tmp_path / "crlf.txt"
    content = "line one\r\nline two\r\n"

    assert "Successfully wrote" in write(str(target), content)
    assert target.read_bytes() == content.encode("utf-8")


def test_a_doubled_carriage_return_never_reaches_the_disk(tmp_path):
    target = tmp_path / "crlf.txt"
    write(str(target), "line one\r\nline two\r\n")

    assert b"\r\r\n" not in target.read_bytes()


def test_the_reported_size_is_the_size_on_disk(tmp_path):
    target = tmp_path / "crlf.txt"
    content = "line one\r\nline two\r\n"

    result = write(str(target), content)

    assert f"wrote {len(target.read_bytes())} bytes" in result


@pytest.mark.skipif(os.linesep == "\n", reason="only a CRLF platform translates newlines")
def test_plain_newlines_still_become_the_platform_separator(tmp_path):
    # The documented behaviour of text mode is kept: "\n" is written as
    # os.linesep, so a normal write on Windows still produces CRLF.
    target = tmp_path / "lf.txt"
    write(str(target), "line one\nline two\n")

    assert target.read_bytes() == b"line one\r\nline two\r\n"


def test_a_lone_carriage_return_is_content_and_survives(tmp_path):
    # A "\r" that is not part of a line ending is how a progress line is
    # written; it is not a newline and must not be turned into one.
    target = tmp_path / "progress.txt"
    write(str(target), "progress 10%\r50%\ndone\n")

    assert b"progress 10%\r50%" in target.read_bytes()
    assert b"10%\r\n50%" not in target.read_bytes()


def test_the_shared_expectation_has_no_doubled_separator():
    # confirm_written() and the write itself must agree, or a correct write is
    # reported as failed and a wrong one as verified.
    assert b"\r\r\n" not in bytes_as_written("a\r\nb")


def test_the_diff_writer_path_keeps_them_too(tmp_path):
    target = tmp_path / "d.txt"
    content = "one\r\ntwo\r\n"

    assert "Wrote" in DiffWriter(mode="auto").write(agent=None, path=str(target), content=content)
    assert target.read_bytes() == content.encode("utf-8")
