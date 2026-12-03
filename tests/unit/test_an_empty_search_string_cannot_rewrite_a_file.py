"""edit() must refuse an empty old_string instead of rewriting the file.

`"".join`-style replacement matches every position. `replace_all=True` with an
empty search string therefore interleaves the replacement between every
character, and `edit()` reported it as a successful edit:

    before: 'hello world\\n'
    edit(path, "", "X", replace_all=True)  ->  "Replaced 13 occurrences"
    after : 'XhXeXlXlXoX XwXoXrXlXdX\\nX'

`multi_edit()` already rejects this input ("Edit N missing 'old_string'"); the
two tools disagreed about the same mistake.
"""

from pathlib import Path

import pytest

from connectonion.core.tool_result import ToolFailure
from connectonion.useful_tools.file_tools.edit import edit
from connectonion.useful_tools.file_tools.multi_edit import multi_edit


@pytest.fixture
def hello(tmp_path: Path) -> Path:
    path = tmp_path / "hello.txt"
    path.write_text("hello world\n", encoding="utf-8")
    return path


def test_an_empty_old_string_is_refused_and_the_file_is_untouched(hello: Path) -> None:
    before = hello.read_bytes()

    result = edit(str(hello), "", "X", replace_all=True)

    assert isinstance(result, ToolFailure)
    assert "empty" in result
    assert hello.read_bytes() == before


def test_an_empty_old_string_is_refused_without_replace_all_too(hello: Path) -> None:
    before = hello.read_bytes()

    result = edit(str(hello), "", "X")

    assert isinstance(result, ToolFailure)
    # It used to answer "String appears 13 times", which described an empty
    # search as a uniqueness problem instead of an empty search.
    assert "appears" not in result
    assert hello.read_bytes() == before


def test_the_two_edit_tools_agree_about_the_empty_search(hello: Path) -> None:
    single = edit(str(hello), "", "X", replace_all=True)
    multiple = multi_edit(str(hello), [{"old_string": "", "new_string": "X"}])

    assert isinstance(single, ToolFailure)
    assert isinstance(multiple, ToolFailure)
    assert hello.read_text(encoding="utf-8") == "hello world\n"


def test_a_real_edit_still_works(hello: Path) -> None:
    assert edit(str(hello), "world", "there") == f"Successfully edited '{hello}'"
    assert hello.read_text(encoding="utf-8") == "hello there\n"
