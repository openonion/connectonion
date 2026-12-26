"""`multi_edit` read and wrote in text mode, so Python translated every newline:
on Windows an LF file came back as CRLF, on Linux a CRLF file came back as LF.
One edited line produced a diff of the whole file. The sibling `edit()` tool was
fixed for this in #3462; `multi_edit` still rewrote the endings. The file's
bytes are the owner's, not the tool's."""

import importlib

edit_module = importlib.import_module("connectonion.useful_tools.file_tools.multi_edit")
multi_edit = edit_module.multi_edit


def test_a_crlf_file_keeps_its_endings(tmp_path):
    path = tmp_path / "win.py"
    path.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")

    assert "Successfully" in multi_edit(str(path), [{"old_string": "beta", "new_string": "BETA"}])
    assert path.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


def test_an_lf_file_keeps_its_endings(tmp_path):
    path = tmp_path / "posix.py"
    path.write_bytes(b"alpha\nbeta\ngamma\n")

    assert "Successfully" in multi_edit(str(path), [{"old_string": "beta", "new_string": "BETA"}])
    assert path.read_bytes() == b"alpha\nBETA\ngamma\n"


def test_a_mixed_file_keeps_each_lines_ending(tmp_path):
    path = tmp_path / "mixed.py"
    path.write_bytes(b"one\r\ntwo\nthree\r\nfour\n")

    assert "Successfully" in multi_edit(str(path), [{"old_string": "three", "new_string": "THREE"}])
    assert path.read_bytes() == b"one\r\ntwo\nTHREE\r\nfour\n"


def test_a_mixed_file_allows_editing_both_styles_in_one_call(tmp_path):
    path = tmp_path / "mixed2.py"
    path.write_bytes(b"one\r\ntwo\nthree\r\n")

    edits = [
        {"old_string": "one", "new_string": "ONE"},
        {"old_string": "two", "new_string": "TWO"},
    ]
    assert "Successfully applied 2 edits" in multi_edit(str(path), edits)
    assert path.read_bytes() == b"ONE\r\nTWO\nthree\r\n"
