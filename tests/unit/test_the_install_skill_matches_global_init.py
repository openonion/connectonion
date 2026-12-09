"""The bundled install skill describes global `co init` as it is (#3235).

Global init never prompts and, unless `--no-rem` is passed, grants access to
local coding sessions and connected mailboxes, installs background upkeep and
builds the first notebook. The skill used to call it credentials-only, so an
agent following it would start all of that without asking the user.
"""

from pathlib import Path

SKILL = (
    Path(__file__).resolve().parents[2]
    / "connectonion/useful_skills/install-connectonion/SKILL.md"
)


def test_the_skill_does_not_call_global_init_credentials_only():
    text = SKILL.read_text(encoding="utf-8")

    assert "global credentials only" not in text
    assert "co init --no-rem" in text
    assert "never asks" in text
