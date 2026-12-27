"""`co rem` help, printed verbatim from rem_help.md.

The help pages are the design (#1656): they were agreed first, and the code
follows them. Generated help reflowed every page -- the Usage and Example
columns ran together, and a flag with no help string printed nothing at all,
which is how `reflect --basis` and `review --verdict` reached users with no
explanation. So each command prints its page as written, and a test holds the
page to the command's real options. A terminal sees the same words in the
shared palette (#1996): headings, the command column and every `co rem ...`.
"""

import re
from functools import lru_cache
from pathlib import Path

import typer.core

SOURCE = Path(__file__).with_name("rem_help.md")

# The night's stages that `co rem catchup --only STAGE` runs alone. Each was a command of its own until #4165;
# the old name still works and says the new one.
NIGHT_STAGES = ("collect", "abstract", "translate", "tag")


# Old first words whose arguments stay as they were.
RENAMED = {"reflections": ["reflect"], "map-skills": ["map", "skills"], "backfill": ["map"], "stub": ["investigate"],
           "models": ["config", "models"]}


def spelled(arguments: list) -> list:
    """A command's words as they are spelled today: `tag` is `catchup --only tag`, `list people` is `search --in people`."""
    if not arguments:
        return []
    word, *rest = arguments
    if word in NIGHT_STAGES:
        return ["catchup", "--only", word, *rest]
    if word == "list":
        return ["search", *([] if not rest or rest[0].startswith("--") else ["--in"]), *rest]
    if word == "scan":
        return ["map", *(rest or ["people"]), "--scan"]
    return [*RENAMED[word], *rest] if word in RENAMED else list(arguments)


def only_stage(arguments: list) -> tuple[str, list]:
    """(stage, that stage's own arguments) for `catchup --only STAGE ...`; ("", arguments) for anything else."""
    if arguments[:1] != ["catchup"]:
        return "", arguments
    rest = arguments[1:]
    for at, word in enumerate(rest):
        if word == "--":
            break
        flag, given, value = word.partition("=")
        if flag == "--only":
            stage, after = (value, at + 1) if given else ((rest[at + 1:at + 2] or [""])[0], at + 2)
            return (stage, [*rest[:at], *rest[after:]]) if stage in NIGHT_STAGES else ("", arguments)
    return "", arguments


def json_first(group, arguments: list) -> list:
    """`status --json` is `--json status`: agents type the flag after the command, so it works in both places (#4165).

    A command with a --json of its own keeps it, a value of another option is left alone, and so is all after `--`."""
    at = 0
    while at < len(arguments) and arguments[at].startswith("-"):
        at += 2 if arguments[at] == "--root" else 1
    stage, rest = only_stage(arguments[at:])
    command, words = group, [stage, *rest] if stage else arguments[at:]
    while words and words[0] in getattr(command, "commands", {}):
        command, words = command.commands[words[0]], words[1:]
    flags = {name: param for param in command.params for name in param.opts}
    if command is group or "--json" in flags:
        return arguments
    for index in range(at, len(arguments)):
        if arguments[index] == "--":
            break
        before = flags.get(arguments[index - 1])
        if arguments[index] == "--json" and (before is None or getattr(before, "is_flag", False)):
            return ["--json", *arguments[:index], *arguments[index + 1:]]
    return arguments


@lru_cache(maxsize=1)
def pages() -> dict[str, str]:
    text = SOURCE.read_text(encoding="utf-8")
    return dict(re.findall(r"^## (co rem[^\n]*)\n\n```\n(.*?)\n```", text, re.M | re.S))


def page(name: str) -> str:
    """One page, spelled for the program that invoked it (a wrapper names itself)."""
    text = pages()[name]
    from ...rem.migrate import program
    program = program()
    return text if program == "co rem" else text.replace("co rem", program)


def summary(name: str) -> str:
    """The one line `co commands` lists for this page, taken from the pages.

    A command listed on the root page is summarised by that line, so the
    listing and the page cannot disagree; any other page by its first sentence.
    """
    found = re.search(rf"^  {re.escape(name.split()[-1])}\s{{2,}}(.+)$", pages()["co rem"], re.M)
    if found and len(name.split()) == 3:
        return found.group(1).strip()
    text = pages()[name].split(" — ", 1)[-1] if name == "co rem" else pages()[name]
    first = " ".join(text.split("\n\n")[0].split())
    match = re.match(r"(.+?\.)(?:\s|$)", first)
    return match.group(1) if match else first


def show(name: str, end: str = "\n") -> None:
    """Print one page: styled in a terminal, word for word as written anywhere else."""
    from . import rem_look
    text = page(name)
    rem_look.say(rem_look.page(text), plain=text, end=end)


def verbatim(name: str, base=typer.core.TyperCommand):
    """A command (or group) class whose --help is exactly one page."""
    def format_help(self, ctx, formatter):
        from ..style import console
        if not console().is_terminal:
            formatter.write(page(name) + "\n")
            return
        # Click prints what the formatter holds and then a newline; a styled
        # page is printed here instead, so the newline ends it the same way.
        show(name, end="")

    def __init__(self, *args, **kwargs):
        base.__init__(self, *args, **kwargs)
        self.help = self.help if self.help and self.help != name else summary(name)
    return type("RemHelp", (base,), {"format_help": format_help, "__init__": __init__})
