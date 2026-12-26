"""Edit, delete and react say they refuse on a provider that cannot do them.

Every inbox group has the same verbs, and their help used to be the same too:
"Prints the edit's id" on Discord, Telegram, Feishu and Lark, where the command
only prints that it is not implemented (found testing 1.8.8b7). The CLI's
`writes=` flag is checked here against what each provider class really has,
so the two cannot drift.
"""

import importlib
import json
import re

import pytest
from typer.testing import CliRunner

from connectonion.cli import main as cli_main
from connectonion.inbox import PROVIDERS

VERB_METHOD = {"edit": "edit", "delete": "revoke", "react": "react"}


def help_line(group: str, verb: str) -> str:
    page = CliRunner().invoke(cli_main.app, [group, "--help"], env={"COLUMNS": "200"}).output
    for line in re.sub(r"\x1b\[[0-9;]*m", "", page).splitlines():
        words = line.replace("│", " ").split()
        if words and words[0] == verb:
            return line
    raise AssertionError(f"co {group} --help does not list {verb}")


# co outlook is a mail command group first: it adds only listen, receive, ls,
# log, done and check to its own verbs, and has no edit, delete or react.
# co github is read-only: it has no send, reply, edit, delete or react at all
# (tests/unit/test_inbox_github.py holds it to that). co alexa, co xiaodu and
# co glasses only answer: no send, edit, delete or react (test_experimental_speaker.py).
INBOX_GROUPS = sorted(set(PROVIDERS) - {"outlook", "github", "alexa", "xiaodu", "glasses"})


@pytest.mark.parametrize("group", INBOX_GROUPS)
@pytest.mark.parametrize("verb", sorted(VERB_METHOD))
def test_the_help_matches_what_the_provider_can_do(group, verb):
    module, cls, _ = PROVIDERS[group]
    can = callable(getattr(getattr(importlib.import_module(module), cls), VERB_METHOD[verb], None))
    line = help_line(group, verb)
    if group == "discord":
        # Discord routes these verbs to the bot REST commands. Adding them to
        # the inbox provider would also let a personal listener auto-react.
        assert not can
        assert "bot" in line and "--yes" in line
        method, args = {"edit": ("PATCH", ["hello"]), "delete": ("DELETE", []),
                        "react": ("PUT", ["👍"])}[verb]
        result = CliRunner().invoke(cli_main.app, [group, verb, "345", *args, "--channel", "234", "--json"])
        assert result.exit_code == 0, result.output
        preview = json.loads(result.stdout)
        assert preview["preview"] and preview["method"] == method
        assert preview["path"].startswith("/channels/234/messages/345")
        can = True
    assert ("Not implemented" in line) is (not can), line
