"""`co project`: show, find, update and share. An agent reads and writes REM's projects through these.

The user of these commands is an AI agent, so every answer is JSON and says what to do next. The work is in
rem/project_state.py (show), rem/project_find.py, rem/project_log.py (update) and rem/project_share.py; the form an agent fills in, and the
help page made from it, are in rem/project_form.py.
"""

import json
from pathlib import Path
import re
import sys
from typing import Optional

import typer
import typer.core

from .command_tips import mark_next_step_named

MAX_INPUT = 1_000_000
TASK_ID = re.compile(r"t-[0-9A-Z]{26}")


class UpdateHelp(typer.core.TyperCommand):
    """`co project update --help` is the form itself, made from the schema."""

    def format_help(self, ctx, formatter):
        from ...rem.project_form import page
        from ..style import console
        from . import rem_look
        if console().is_terminal:
            rem_look.say(rem_look.page(page()), end="")
        else:
            formatter.write(page() + "\n")


def _print(value) -> None:
    """JSON with one field, or one entry of a list, to a line: whole for a parser and short for a reader."""
    def text(item):
        return json.dumps(item, ensure_ascii=False)

    def field(item):
        if isinstance(item, list) and item and isinstance(item[0], dict):
            return "[\n    " + ",\n    ".join(map(text, item)) + "\n  ]"
        return text(item)
    typer.echo("{\n  " + ",\n  ".join(f"{text(key)}: {field(item)}" for key, item in value.items()) + "\n}")


def _answer(work, following: str, code: int = 1) -> None:
    """Print what `work` returns. A refusal says what to change and ends on the command to run next."""
    from ...rem.files import RemError
    try:
        value = work()
    except (RemError, OSError, UnicodeError) as error:
        message = str(error)
        named = re.search(r"`(co [^`<>]+)`", message)
        typer.echo(message, err=True)
        typer.echo(f"Next: {named.group(1) if named else following}", err=True)
        mark_next_step_named()
        raise typer.Exit(code) from None
    _print(value)


def _sent():
    """The update on stdin."""
    from ...rem.files import RemError
    if sys.stdin.isatty():
        raise RemError("Send one JSON update on stdin: `co project update < update.json`.")
    sent = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(sent) > MAX_INPUT:
        raise RemError(f"Nothing was saved. An update is limited to {MAX_INPUT:,} bytes.")
    text = sent.decode("utf-8-sig")  # the pipe's own encoding is not UTF-8 on Windows, and PowerShell adds a mark
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        raise RemError(f"Nothing was saved. That is not one JSON object: {error}.") from None


def make_project_app(factory):
    app = factory(
        help=("Experimental: REM's projects, for the agents that work on them. See where a project stands, search "
              "projects, tasks and decisions, record progress, and let someone read a project. Bare 'co project' "
              "shows this page. show and find are Read-only; update Writes to REM's notebook.db, and share to the "
              "project's policy file."),
        epilog="Example:  co project show  |  co project find \"windows build\"  |  co project update < update.json  |  "
               "Workflow:  show  →  do the work  →  update  |  Back: co --help",
        no_args_is_help=True)

    @app.callback()
    def project(ctx: typer.Context,
                root: Optional[Path] = typer.Option(None, "--root", help="Notebook folder (default ~/.co/rem)")):
        ctx.obj = (root or Path.home() / ".co/rem").expanduser().resolve()

    @app.command("show", epilog="Example:  co project show harbour-search  |  co project show  |  "
                                "Next: co project update --help  |  Back: co project --help")
    def show(ctx: typer.Context,
             name: str = typer.Argument("", metavar="[NAME]", help="The project's name or page, such as "
                                        "harbour-search. Default: the project whose repo or folder you are in")):
        """Print everything needed to start work on a project, with what needs attention first. Read-only.

        Without a name it uses the project whose repository or folder you are in. Anywhere else it lists the active
        projects, each with what needs attention. Every item says what to do about it. Prints JSON.
        """
        from ...rem import project_state

        def work():
            if name:
                return project_state.show(ctx.obj, project_state.resolve(ctx.obj, name))
            records = project_state.here(ctx.obj, Path.cwd())
            if len(records) == 1:
                return project_state.show(ctx.obj, records[0])
            return {"projects": project_state.active(ctx.obj, records)}
        _answer(work, "co project show")

    @app.command("find", epilog="Example:  co project find \"titles\" --project harbour-search  |  "
                                "co project find \"guides\" --in decisions  |  "
                                "co project find --in tasks --status open --owner people/fern.md  |  "
                                "Back: co project --help")
    def find(ctx: typer.Context,
             words: Optional[list[str]] = typer.Argument(None, metavar="[WORDS]", help="Exact text, in any case, or one task's ID"),
             project: str = typer.Option("", "--project", help="Only this project"),
             kind: str = typer.Option("", "--in", help="tasks, updates, readings, resources, decisions or principles"),
             status: str = typer.Option("", "--status", help="Tasks that are idea, open, doing, done or ignored"),
             owner: str = typer.Option("", "--owner", help="Tasks of this page, such as people/fern.md"),
             since: str = typer.Option("", "--since", help="Tasks, updates and readings from this day on, YYYY-MM-DD")):
        """Search what REM has saved about projects, and all of REM's decisions and principles. Read-only.

        Look here for an earlier decision before you ask anyone. A task's ID prints that task with its history. Without
        words it only filters. It finds linked sites, repos and folders by name; open them with your own tools.
        Prints JSON: each result has the command that opens it.
        """
        from ...rem import project_find, project_state

        def work():
            text = " ".join(words or [])
            if TASK_ID.fullmatch(text):
                return project_find.one_task(ctx.obj, text)
            record = project_state.resolve(ctx.obj, project) if project else ""
            return project_find.find(ctx.obj, text, project=record, kind=kind, status=status, owner=owner, since=since)
        _answer(work, "co project find --help")

    @app.command("update", cls=UpdateHelp)
    def update(ctx: typer.Context,
               schema: bool = typer.Option(False, "--schema", help="Print the JSON Schema this page is made from")):
        """Record progress on a project, start one or finish one, with one JSON update on stdin. Writes to notebook.db."""
        from ...rem import project_form, project_log, project_state
        if schema:
            typer.echo(json.dumps(project_form.schema(), ensure_ascii=False, indent=2))
            return
        _answer(lambda: project_state.reply(ctx.obj, project_log.put(ctx.obj, _sent())), "co project update --help")

    @app.command("share", epilog="Example:  co project share harbour-search --with people/fern.md  |  "
                                 "co project share harbour-search --with people/fern.md --stop  |  "
                                 "Next: read `do` in the reply  |  Back: co project --help")
    def share(ctx: typer.Context,
              name: str = typer.Argument(..., metavar="NAME", help="The project's name or page, such as harbour-search"),
              who: str = typer.Option(..., "--with", help="Who may read it: a page such as people/fern.md, orgs/NAME.md, "
                                      "agents/NAME.md or devices/NAME.md"),
              stop: bool = typer.Option(False, "--stop", help="Take the access away, or clear an earlier no. Asks nobody")):
        """Let someone read a project, and print what they may read. Writes to the project's policy file.

        You don't decide this. The Trust Agent does when one of the owner's written policies covers it, which can call a
        model. Otherwise the owner is asked once, on their To Do. Run it again to see where it stands. It never sends
        anything, and it leaves out what is sensitive, local paths and REM's other pages. Prints JSON.
        """
        from ...rem import project_share, project_state

        def work():
            project = project_state.resolve(ctx.obj, name)
            if stop:
                return project_share.stop(ctx.obj, project, who)
            return project_share.share(ctx.obj, project, who, trust=lambda question: _trust_agent(ctx.obj, question))
        _answer(work, "co project share --help")

    return app


def _trust_agent(root: Path, question: str):
    """The Trust Agent's verdict, from the policies of this notebook and the owner's own trust policy."""
    from ...environment import global_config_dir
    from ...network.host.config import load_host_config
    from ...network.trust import TrustAgent
    home = global_config_dir()
    trust = TrustAgent(str(load_host_config(home).get("trust") or "careful"), co_dir=home, notebook=root)
    return trust.answer(question, ["Yes", "No"])
