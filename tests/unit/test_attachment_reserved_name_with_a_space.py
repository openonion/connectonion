"""A reserved device name with trailing punctuation is still reserved."""

import pytest

from connectonion.useful_tools.email_attachments import safe_attachment_filename


@pytest.mark.parametrize(
    "name",
    [
        "CON.txt",
        "CON .txt",
        "CON  .txt",
        "CON. .txt",
        "nul .txt",
        "com1 .pdf",
        "LPT2 .log",
    ],
)
def test_a_reserved_stem_is_prefixed_even_with_trailing_space_or_dot(name):
    # On Windows, CreateFile resolves "CON .txt" to the CON device after
    # stripping the space before the dot. Writing it is not an ordinary file.
    safe = safe_attachment_filename(name, 42)
    assert safe.startswith("_"), (name, safe)
    assert not safe.split(".")[0].rstrip(" .").upper().startswith(("CON", "NUL", "COM", "LPT"))


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("purchase order.pdf", "purchase order.pdf"),
        ("../../po.pdf", "po.pdf"),
        ("CONVOY.txt", "CONVOY.txt"),
        ("report:v2?.txt", "report_v2_.txt"),
        ("  ", "attachment-42"),
    ],
)
def test_ordinary_names_are_unchanged(name, expected):
    assert safe_attachment_filename(name, 42) == expected
