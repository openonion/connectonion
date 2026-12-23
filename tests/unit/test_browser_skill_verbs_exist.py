"""Every `co browser <verb>` the bundled co-browser skill teaches exists (#2966).

The skill kept teaching `co browser do "<instruction>"` after the CLI removed
`do`, so every agent that followed it paid a failed round trip first, and a
scripted step that only checked the exit code silently did nothing.
"""

import re
import shlex
from pathlib import Path

from connectonion.cli.commands import browser_commands
from connectonion.useful_tools.browser_tools import BrowserAutomation

SKILL = Path(browser_commands.__file__).resolve().parents[2] / "useful_skills" / "co-browser" / "SKILL.md"


def _commands_in_code():
    """The argv after `co browser` on each command line inside the skill's code blocks."""
    inside = False
    for line in SKILL.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if not inside:
            continue
        found = re.search(r"\bco browser\b(.*)", line.split("#", 1)[0])
        if found:
            try:
                yield shlex.split(found.group(1))
            except ValueError:
                continue


def _verb(argv):
    """Skip -t/--tab NAME and other leading flags; return the first word after them."""
    words = list(argv)
    while words and words[0].startswith("-"):
        flag = words.pop(0)
        if flag in ("-t", "--tab", "--engine") and words:
            words.pop(0)
    return words[0] if words else None


def _known_verbs():
    cli = set(re.findall(r"co browser (?:\[-t TAB\] |-t TAB |--engine \w+ )?([a-z][\w-]*)", browser_commands.USAGE))
    methods = {name for name in dir(BrowserAutomation) if not name.startswith("_")}
    return cli | methods


def test_every_verb_the_skill_shows_exists():
    known = _known_verbs()
    unknown = sorted({
        verb for argv in _commands_in_code()
        if (verb := _verb(argv)) and " " not in verb  # a quoted task is an instruction, not a verb
        and verb not in known
    })
    assert not unknown, f"co-browser SKILL.md teaches verbs co browser does not have: {unknown}"


def test_the_check_would_catch_the_removed_do_verb():
    assert _verb(shlex.split('-t scrape do "extract every plan"')) == "do"
    assert "do" not in _known_verbs()
