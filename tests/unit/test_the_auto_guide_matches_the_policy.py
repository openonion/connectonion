"""The guide and refusal text the model reads describe the policy as it is (#3282).

Auto allows an ordinary shell command by default and names what it holds back.
The guide used to call it a narrow allowlist, so a headless model avoided
commands that would have run and asked for grants it did not need.
"""

from pathlib import Path

from connectonion.useful_plugins.tool_approval.policy import (
    evaluate_auto_approve,
    refusal_reminder,
)

GUIDE = (
    Path(__file__).resolve().parents[2]
    / "connectonion/cli/co_ai/prompts/connectonion/useful_plugins/tool_approval.md"
)


def test_the_auto_row_promises_default_allow_not_an_allowlist():
    text = GUIDE.read_text(encoding="utf-8")
    auto_row = next(line for line in text.splitlines() if line.startswith("| `auto` |"))

    assert "ordinary shell commands" in auto_row
    assert "narrow allowlist" not in text


def test_a_refused_find_names_the_flag_that_refused_it():
    command = "find . -exec rm {} +"
    policy = evaluate_auto_approve("bash", {"command": command}, Path.cwd())
    reminder = refusal_reminder("bash", {"command": command}, policy)

    assert policy["effect_class"] == "command"
    assert "-exec" in reminder
    assert "read-only" not in reminder.lower()
