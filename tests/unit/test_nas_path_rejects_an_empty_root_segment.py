"""A double slash is two empty segments, not another spelling of the root."""

import pytest

from connectonion.useful_tools.synology_files import nas_path
from connectonion.useful_tools.synology_transport import SynologyError


@pytest.mark.parametrize("path", ["//", "///", "/a//", "////a"])
def test_repeated_slashes_are_rejected(path):
    # The old check stripped every trailing slash first, so '//' became ''
    # and its empty segments were never examined. nas_path('/') is still the
    # documented root and is deliberately not in this list.
    with pytest.raises(SynologyError) as error:
        nas_path(path)
    assert error.value.code == "invalid_path"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("/home/", "/home"),
        ("/home/notes", "/home/notes"),
    ],
)
def test_ordinary_paths_are_unchanged(path, expected):
    assert nas_path(path) == expected


def test_root_only_path_is_still_refused_when_a_folder_is_required():
    with pytest.raises(SynologyError):
        nas_path("//", root=False)
