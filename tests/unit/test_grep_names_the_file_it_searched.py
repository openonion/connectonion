"""Searching one file has to say which file matched.

`grep(pattern, "notes/today.md")` searched that file and printed `.` for it,
because the path was made relative to itself. In `content` mode the header was
`.:`, in `count` mode `.: 3 matches` — the one thing the caller does not know
is which file it passed, and that is exactly what came back.
"""

from pathlib import Path

from connectonion.useful_tools.file_tools.grep import grep


def test_a_single_file_search_names_that_file(tmp_path):
    target = tmp_path / "today.md"
    target.write_text("# today\nbuy milk\ncall the plumber\n")

    assert grep("milk", str(target)) == str(target)


def test_the_content_header_names_that_file(tmp_path):
    target = tmp_path / "today.md"
    target.write_text("# today\nbuy milk\n")

    output = grep("milk", str(target), output_mode="content")

    assert output.startswith(f"\n{target}:")
    assert ":" in output


def test_the_count_line_names_that_file(tmp_path):
    target = tmp_path / "today.md"
    target.write_text("milk\nmilk\n")

    assert grep("milk", str(target), output_mode="count") == f"{target}: 2 matches"


def test_a_relative_path_is_echoed_as_given(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "today.md").write_text("buy milk\n")

    assert grep("milk", "today.md") == "today.md"


def test_a_directory_search_still_prints_paths_relative_to_it(tmp_path):
    # The case the "." came from: one search root, matches below it.
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.md").write_text("buy milk\n")

    assert grep("milk", str(tmp_path)) == str(Path("sub") / "a.md")
