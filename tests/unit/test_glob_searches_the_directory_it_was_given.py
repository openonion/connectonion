"""`glob("*.py", path="build")` answered "No files found" for a directory that
had files: the ignore list was matched against the whole path, so the root the
caller named counted as an ignored segment. Ignoring prunes noise met while
walking; it should not discard the directory the caller asked about. `grep()`
already behaves that way — it never prunes the root it was given."""

import importlib

glob_module = importlib.import_module("connectonion.useful_tools.file_tools.glob")
glob = glob_module.glob


def test_a_named_ignored_directory_is_searched(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    (build / "a.py").write_text("x", encoding="utf-8")
    (build / "b.txt").write_text("y", encoding="utf-8")

    assert glob("*.py", path=str(build)) == "a.py"


def test_a_named_ignored_directory_keeps_names_matching_the_patterns(tmp_path):
    egg = tmp_path / "pkg.egg-info"
    egg.mkdir()
    (egg / "PKG-INFO").write_text("x", encoding="utf-8")

    assert glob("*", path=str(egg)) == "PKG-INFO"


def test_nested_ignored_directories_are_still_pruned(tmp_path):
    (tmp_path / "a.py").write_text("x", encoding="utf-8")
    nested = tmp_path / "node_modules" / "pkg"
    nested.mkdir(parents=True)
    (nested / "b.js").write_text("y", encoding="utf-8")

    assert glob("**/*.js", path=str(tmp_path)) == "No files found matching '**/*.js'"
