"""A command file without a frontmatter body must fail as ValueError, not TypeError.

`load()` goes through `_parse_file`, which is documented to raise `ValueError`
for a file it cannot use. An empty `---\n---` block loads as `None`, and the
`"name" not in frontmatter` test then raised `TypeError: argument of type
'NoneType' is not iterable` — an exception no caller of a documented
`ValueError` is prepared for.

`_why_the_command_cannot_be_read`, which the menu uses, already answers this
input with "frontmatter is not a mapping". The two paths describe the same file
differently; this makes them agree.
"""

from pathlib import Path

import pytest
import yaml

from connectonion.useful_tools.slash_command import SlashCommand, _why_the_command_cannot_be_read


def write_command(directory: Path, name: str, body: str) -> Path:
    path = directory / f"{name}.md"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "frontmatter, label",
    [
        ("\n", "an empty block"),
        ("# only a comment\n", "a block with only a comment"),
    ],
)
def test_a_frontmatter_without_fields_is_a_value_error(tmp_path: Path, frontmatter: str, label: str) -> None:
    path = write_command(tmp_path, "empty", f"---{frontmatter}---\nDo the thing.\n")

    with pytest.raises(ValueError) as raised:
        SlashCommand._parse_file(path)

    assert "not a mapping" in str(raised.value), label


def test_a_scalar_frontmatter_is_a_value_error_too(tmp_path: Path) -> None:
    # A bare string parses to a str, where `"name" not in frontmatter` is a
    # substring test: it raised ValueError by accident, with a message that
    # described the wrong problem.
    path = write_command(tmp_path, "scalar", "---\njust a string\n---\nBody.\n")

    with pytest.raises(ValueError):
        SlashCommand._parse_file(path)


def test_the_parse_path_and_the_menu_path_agree_on_the_reason(tmp_path: Path) -> None:
    path = write_command(tmp_path, "empty", "---\n---\nDo the thing.\n")

    assert _why_the_command_cannot_be_read(path) == "frontmatter is not a mapping"
    with pytest.raises(ValueError, match="not a mapping"):
        SlashCommand._parse_file(path)


def test_a_valid_command_still_parses(tmp_path: Path) -> None:
    path = write_command(
        tmp_path,
        "good",
        "---\nname: good\ndescription: A fine command\ntools:\n  - read_file\n---\nDo the thing.\n",
    )

    command = SlashCommand._parse_file(path)

    assert command.name == "good"
    assert command.description == "A fine command"
    assert command.tools == ["read_file"]
    assert command.prompt == "Do the thing."


def test_broken_yaml_still_raises_the_yaml_error(tmp_path: Path) -> None:
    path = write_command(tmp_path, "broken", "---\nname: [unclosed\n---\nBody.\n")

    with pytest.raises(yaml.YAMLError):
        SlashCommand._parse_file(path)
