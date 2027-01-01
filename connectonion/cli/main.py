"""
Purpose: Entry point for ConnectOnion CLI application using Typer framework with Rich formatting
LLM-Note:
  Dependencies: imports from [typer, rich.console, typing, __version__ | lazy: discovery.command_tree for the bare screen and `co commands`] | imported by [__main__.py] | the `co` and `connectonion` commands come from pyproject.toml [project.scripts] -> connectonion.cli.main:cli; there is no setup.py in this repo | loads commands from [cli/commands/{init, create, deploy, auth, status, reset, doctor, browser}_commands.py] | tested by [tests/e2e/cli/test_cli_help.py]
  Data flow: cli() entry point → creates Typer app → registers command callbacks (init, create, deploy, auth, status, reset, doctor, browser) → Typer parses args (including status --reveal/-r) → invokes corresponding handle_*() function from commands module → command outputs via rich.Console
  State/Effects: no persistent state | writes to stdout via rich.Console | lazy imports command handlers on invocation | registers typer.Option and typer.Argument decorators | uses typer.Exit() for early termination
  Integration: exposes cli() entry point registered in pyproject.toml [project.scripts] as the 'co' and 'connectonion' commands | app() is the Typer instance | commands: init, create, deploy (-t/--template, --skills repeatable, --name for template deploys), auth [google|microsoft], status (--reveal/-r), reset, doctor, commands (every command path with its summary, from discovery.command_tree), browser | --version flag shows version | -b/--browser flag shortcuts browser command | no args shows custom help via _show_help()
  Performance: fast startup (lazy imports) | Typer arg parsing is O(n) args | Rich console initialization is lightweight
  Errors: typer.Exit() on --version or --browser | invalid commands show Typer error with suggestions | command-specific errors handled in respective handlers
"""

import sys

# Windows consoles and pipes default to a legacy codepage (cp1252): any emoji or
# box-drawing character in CLI output then raises UnicodeEncodeError and crashes
# the command — including when co is driven through a pipe by another tool
# (Claude Code, codex, CI). Reconfigure this CLI process's own streams to UTF-8
# with replacement before anything prints. Caught by the windows-e2e CI job.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")

import warnings


def _quiet_dependency_notices() -> None:
    """Hide notices meant for a dependency's maintainers, not for a co user.

    google.api_core warns at import that it drops Python 3.10 on 2026-10-04;
    on 1.8.9b19 that FutureWarning and its source line printed above the
    output of every command that loaded a Google tool. Only that module is
    silenced: every other warning, ours included, still shows.
    """
    warnings.filterwarnings("ignore", category=FutureWarning, module=r"google\.api_core\..*")
    # pypdf reports a malformed attachment's recoveries ("Ignoring wrong pointing
    # object", "Multiple definitions in dictionary") as warnings and log lines;
    # co rem printed them between its own progress lines (#1974). The PDF is
    # still read, or named as unreadable, by rem.attachments.
    warnings.filterwarnings("ignore", module=r"pypdf(\..*)?")
    import logging
    logging.getLogger("pypdf").setLevel(logging.ERROR)


_quiet_dependency_notices()

import re
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console

# From _version, not from the package: `from .. import __version__` pulled in
# the OpenAI and Anthropic SDKs before the CLI had parsed an argument, which
# is what every command handler being imported inside its function was for.
from .._version import __version__
from ..core.usage import DEFAULT_MODEL

# Package startup loads only global settings. --env-file replaces them explicitly.

# No auto-highlighting (#2008): Rich's default turned `co --version` into
# `co 1.9.0a5` with "1.9" alone in bold cyan, and coloured any number or path
# a message happened to contain. Colour is what style.py's roles say it is.
console = Console(highlight=False)


from .typer_groups import NegativeIds, PrivateValue, _OneSuggestion


def _typer_app(**kwargs) -> typer.Typer:
    """Every group in this CLI. One place, so no sub-app is left behind.

    The doubling above was present on all twelve groups, and a fix applied at
    the call sites is a fix that the thirteenth group will not get.
    """
    return typer.Typer(cls=_OneSuggestion, **kwargs)


# pretty_exceptions_show_locals defaults to True in Typer, which dumps every
# local variable of every frame on an uncaught exception. The OAuth paths hold
# OPENONION_API_KEY, refresh tokens and access tokens in locals, so a routine
# "session expired" crash printed live credentials into the terminal — and from
# there into scrollback, CI logs, and any error output a user pastes into a
# chat or an issue.
app = _typer_app(
    add_completion=False,
    no_args_is_help=False,
    pretty_exceptions_show_locals=False,
    epilog="Example:  co create my-agent  |  co status  |  co gmail --help",
)


def version_callback(value: bool):
    if value:
        console.print(f"co {__version__}")
        raise typer.Exit()


def env_file_callback(ctx: typer.Context, value: Optional[Path]):
    """Select the env file before any command runs.

    A failure is recorded, not raised here: this eager callback runs before
    Typer knows which command was asked for, and `co env` must still run on a
    broken file — it is the command that says which line to fix. main() exits
    for every other command.
    """
    from ..environment import EnvironmentError, select_env_file
    try:
        select_env_file(value)
    except EnvironmentError:
        pass
    return value


# One text for both first screens. `co --help` said Start here: init, create,
# auth, and bare `co` said Quick Start: init, create, run, benchmark, eval -- two
# answers to "where do I start", and Rich wrapped bare co's eval line mid-sentence.
# Both now print these lines as they are, so they cannot drift apart again.
START_HERE = (
    ("Start here:", (
        "co init                  Set up your identity and keys (~/.co/keys.env)",
        "co create my-agent       New project; then: cd my-agent && co host",
        "co auth                  Log in to OpenOnion for managed models and credits",
        "co commands              Every command and subcommand; add --help to any",
    )),
    ("Build or improve a skill:", (
        "1. Define the standard first: co benchmark --help",
        "2. Write/check >=5 distinct cases; then edit .co/skills/<name>/SKILL.md",
        "3. Run and score the real Agent: co eval --help",
        "4. Inspect failures, edit the skill, rerun the SAME benchmark",
    )),
)


# The first thing a person or an agent reads. It said "A simple Python
# framework for creating AI agents", which is what the package was before the
# CLI became the product; docs/PRODUCT.md §0 has the current sentence.
TAGLINE = "CLI is all you need. ConnectOnion is the agent CLI harness."


def _start_here_help() -> str:
    """START_HERE as Click help: \\b keeps each block from being re-wrapped."""
    blocks = ["\b\n" + title + "\n" + "\n".join("  " + line for line in lines) for title, lines in START_HERE]
    return TAGLINE + "\n\n" + "\n\n".join(blocks)


@app.callback(invoke_without_command=True, help=_start_here_help())
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-v", callback=version_callback, is_eager=True,
        help="Print the installed co version and exit."),
    env_file: Optional[Path] = typer.Option(None, "--env-file", callback=env_file_callback,
        is_eager=True, help="Use this env file instead of global keys.env; put before the command. Process overrides win."),
    no_tips: bool = typer.Option(False, "--no-tips",
        help="Do not print the Next: line after the command (CO_TIPS=off does the same for every run)."),
):
    """The root of every co command; its help text is START_HERE."""
    from ..environment import selection_error
    error = selection_error()
    if error is not None and ctx.invoked_subcommand != "env":
        # Plain print: Rich would wrap the path and split the "Next:" tip.
        print(error)
        raise typer.Exit(2)
    if no_tips:
        from .commands.command_tips import suppress_tips
        suppress_tips()
    # A deleted install (a throwaway venv that ran co init) leaves the skill
    # links in ~/.claude and ~/.codex pointing at nothing; point them back at
    # this install (#2390). Only broken links are written: a working setup is
    # a few lstat calls and no writes.
    from .commands.skills_commands import repair_broken_links
    repair_broken_links()
    if ctx.invoked_subcommand is None:
        _show_help()


def _show_help():
    """Show help message."""
    console.print()
    console.print(f"[bold cyan]co[/bold cyan] - ConnectOnion v{__version__}")
    console.print()
    console.print(TAGLINE, markup=False, highlight=False)
    console.print()
    # The workflow, not just the commands: an agent handed "improve this skill"
    # must find that the test cases come first without being told a command
    # name (#1642). `co skills` manages skills and says so.
    for title, lines in START_HERE:
        console.print(f"[bold]{title}[/bold]")
        for line in lines:
            # soft_wrap: Rich folded the eval line at 80 columns into a stray "rerun".
            console.print(f"  {line}", markup=False, highlight=False, soft_wrap=True)
        console.print()
    # The register, not a selection. This list used to be typed by hand and
    # named 16 of 24 commands — ai, announce, call, reset, server, setup,
    # skills and sub were real and absent, and a hand-typed list has no way
    # to notice the ninth. Reading the Typer app means a command is on the
    # first screen the moment it is registered, with the same summary its
    # --help carries, and a test compares the two so this cannot silently
    # become a selection again.
    from rich.markup import escape
    from .discovery import command_tree
    top_level = [e for e in command_tree(app) if e.path.count(" ") == 1]
    width = max(len(e.path) for e in top_level) - len("co ")
    console.print("[bold]Commands:[/bold]")
    for entry in top_level:
        name = entry.path[len("co "):]
        # escape(): a summary that mentions `[path]` must not be read as markup.
        # soft_wrap: a pipe is 80 columns to Rich, and a wrapped summary reads
        # as two commands.
        console.print(f"  [green]{name.ljust(width)}[/green]  {escape(entry.summary)}",
                      highlight=False, soft_wrap=True)
    console.print()
    console.print("[bold]Configuration:[/bold]")
    console.print("  Global by default: ~/.co/keys.env", markup=False)
    console.print("  co env                           Inspect and edit selected settings", markup=False)
    console.print("  co init ./                       Set up a project explicitly", markup=False)
    console.print("  co --env-file .env <command>     Use a project env file", markup=False)
    console.print()
    console.print("  co commands                      Every subcommand, one per line", markup=False)
    console.print("  co --help                        All commands", markup=False)
    console.print("  co <command> --help              Command options", markup=False)
    console.print()
    console.print("[bold]Docs:[/bold] https://docs.connectonion.com")
    console.print("[bold]Discord:[/bold] https://discord.gg/4xfD9k8AUF")
    console.print()


def _start_background_host():
    """Install and start the always-on Host; None when this platform has no user service, False on failure."""
    from .host_service import HostServiceError, HostServiceUnavailable
    from .mac_bootstrap import prepare_host
    try:
        result = prepare_host()
    except HostServiceUnavailable as error:
        console.print(f"Background Host skipped: {error}", markup=False)
        return None
    except HostServiceError as error:
        console.print(f"The background Host did not start: {error}", markup=False)
        return False
    except OSError:
        console.print('The background Host did not start: its files could not be written. Next: co host', markup=False)
        return False
    pid = f", pid {result['pid']}" if result.get('pid') else ''
    console.print(f"Host running in the background (model: {result['model']}{pid}). "
                  "Status: co host  ·  Stop: co host --stop", markup=False)
    return result


@app.command(epilog="Example:  co init  |  co init --no-host  |  co init ./ --template co-ai")
def init(
    path: Optional[Path] = typer.Argument(None, exists=True, file_okay=False, resolve_path=True,
                                         help="Existing project directory; omit for global ~/.co/keys.env"),
    template: Optional[str] = typer.Option(None, "-t", "--template", help="Project template: co-ai, custom (default: config only)"),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip project prompts; global setup always runs without questions"),
    key: Optional[str] = typer.Option(None, "--key", help="API key"),
    description: Optional[str] = typer.Option(None, "--description", help="Description for custom template"),
    force: bool = typer.Option(False, "--force", help="Overwrite existing files"),
    background: bool = typer.Option(False, '--background', hidden=True, help='Kept for scripts: global init always starts the background Host now'),
    no_rem: bool = typer.Option(False, '--no-rem', help='Skip REM setup during global initialization'),
    no_host: bool = typer.Option(False, '--no-host', help='Do not install or start the background Host during global initialization'),
):
    """Initialize local identity, profile, coding-agent skills and REM, and start the always-on Host, or use co init ./ for a project. Global setup never asks questions: it grants local session and connected mailbox access, installs upkeep, starts the background Host (launchd on macOS, systemd on Linux; the model is `model:` in its host.yaml) and builds the first REM notebook in the foreground. Use --no-host to skip the Host. The cost estimate is informational; --yes and no terminal behave the same. Future connected mailboxes join automatically. Ends with undo commands and the notebook path. Use --no-rem to skip it. Writes global keys.env and a missing agent.json, links bundled skills and refreshes the command index for installed Codex and Claude Code. Re-run to repair omissions while keeping your edits; existing REM is unchanged."""
    from .commands.init import handle_global_init, handle_init
    if path is None:
        from ..environment import explicit_env_file
        if explicit_env_file() is not None:
            console.print("Global initialization does not accept --env-file. Next: co init")
            raise typer.Exit(2)
        if template is not None or description is not None or force:
            console.print("[red]Project options require a path, for example: co init ./ --template co-ai[/red]")
            raise typer.Exit(2)
        from .codex_setup import setup_codex
        codex = setup_codex()
        handle_global_init(key=key)
        console.print(codex["summary"], markup=False, soft_wrap=True)
        console.print(f"Undo Codex CLI: {codex['undo']}", markup=False, soft_wrap=True)
        if not codex["ready"]:
            console.print(f"Codex login pending. Run: {codex['next_action']}; then co rem start", markup=False, soft_wrap=True)
        hosted = None if no_host else _start_background_host()
        if not no_rem:
            from .commands.rem_commands import init_global_rem
            from ..rem.files import RemError
            try:
                init_global_rem(yes=yes, codex=codex)
            except RemError as error:
                # The one place co init calls REM outside _handle: say it in one line,
                # not a traceback (#2758). Consent is recorded, so the retry is cheap.
                console.print(f"{error}\nNext: co rem start", markup=False)
                raise typer.Exit(1) from None
        if hosted is False:
            raise typer.Exit(1)
        if hosted and not hosted['model_ready']:
            problem = hosted.get('model_problem') or hosted.get('codex_problem')
            console.print(f"The Host's model ({hosted['model']}) cannot answer yet: {problem}. Next: {hosted['next_action']}", markup=False)
        return
    if background or no_host:
        console.print('--background and --no-host belong to global setup; omit a project path. Next: co init', markup=False)
        raise typer.Exit(2)
    handle_init(ai=None, key=key, template=template, description=description, yes=yes, force=force, path=path)


@app.command(epilog="Example:  co create my-agent")
def create(
    name: Optional[str] = typer.Argument(None, help="Project name"),
    template: Optional[str] = typer.Option(None, "-t", "--template", help="Template: co-ai (default), custom"),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip prompts"),
    key: Optional[str] = typer.Option(None, "--key", help="API key"),
    description: Optional[str] = typer.Option(None, "--description", help="Description for custom template"),
):
    """Create new project. Creates the <name>/ directory and completes local identity, profile, bundled skill links and coding-agent command indexes."""
    from .commands.create import handle_create
    # An explicit False means the project was not created — exit non-zero so a
    # script can tell. Other return values keep the previous behaviour.
    if handle_create(name=name, ai=None, key=key, template=template,
                     description=description, yes=yes) is False:
        raise typer.Exit(1)


def _in_terminal() -> bool:
    """Whether a person is at this command, rather than a service manager."""
    return sys.stdin.isatty()


def _host_target() -> Path:
    """Which Host a bare `co host` means: this project, or the always-on one `co init` started."""
    from .mac_bootstrap import profile_dir
    here = Path.cwd().resolve()
    if (here/'agent.py').is_file() or ((here/'.co'/'host.yaml').is_file() and here != Path.home().resolve()):
        return here
    return profile_dir()


def _print_host_status(target: Path) -> bool:
    """The human summary `co host` prints: is it running, what it serves, how to stop it. Returns whether it runs."""
    import yaml

    from .co_ai.native_host import configured_model
    from .host_service import HostServiceError, host_service
    config_path = target/'.co'/'host.yaml'
    if not config_path.is_file():
        console.print("No Host is set up yet. Next: co init", markup=False)
        return False
    config = yaml.safe_load(config_path.read_text(encoding='utf-8')) or {}
    agent = 'agent.py' if (target/'agent.py').is_file() else f"built-in, model {configured_model(target/'.co')}"
    try:
        state = host_service(target).status()
    except HostServiceError as error:
        console.print(f"Host: {target}\nServes: {agent}\n{error}", markup=False)
        return False
    if state['running']:
        line = f"Running in the background (pid {state['pid']})"
    elif state['configured']:
        line = "Installed but not running. Next: co host --background"
    else:
        line = "Not running in the background. Next: co host --background"
    console.print(f"Host: {target}\nServes: {agent}\nPort: {config.get('port', 8000)}\n{line}\n"
                  "Stop: co host --stop  ·  Run in this terminal: co host --serve  ·  Details: co host --status",
                  markup=False)
    return bool(state['running'])


def _show_host_or_fail(target: Path) -> None:
    """Bare `co host`: print the status; exit 1 when it names a project nothing serves.

    Before 1.9.7 a bare `co host` served the project, so a script or a Windows
    logon task written then (run-host.cmd: `co host`) printed status, exited 0
    and left the agent offline (#3297). A console window counts as a terminal,
    so the TTY check alone cannot catch it; a non-zero exit and the replacement
    command can.
    """
    from .mac_bootstrap import profile_dir
    if _print_host_status(target) or target == profile_dir():
        return
    command = 'co host --agent agent.py' if (target/'agent.py').is_file() else 'co host --serve'
    console.print(f"Not serving this project: since 1.9.7 a bare co host only shows status. To serve it: {command}",
                  markup=False)
    raise typer.Exit(1)


@app.command(epilog="Example:  co host  |  co host --serve  |  co host --stop  |  co host --agent agent.py")
def host(
    port: Optional[int] = typer.Option(None, "--port", "-p", help="Port, instead of the one in .co/host.yaml"),
    serve: bool = typer.Option(False, '--serve', help="Run the Host in this terminal with the built-in agent; host.yaml's model: picks codex, claude-code, antigravity or a model name"),
    agent_file: Optional[Path] = typer.Option(None, '--agent', exists=True, dir_okay=False, help="Run your own agent.py as the Host instead of the built-in agent"),
    background: bool = typer.Option(False, '--background', help='Install/start the background service (launchd on macOS, systemd on Linux); co init does this for you'),
    status: bool = typer.Option(False, '--status', help='Read-only: print service and process status as JSON without running readiness checks'),
    stop: bool = typer.Option(False, '--stop', help='Stop and disable the background service across login'),
    uninstall: bool = typer.Option(False, '--uninstall', help='Stop and remove the background service; preserve agent, identity, memory and logs'),
    native_codex: bool = typer.Option(False, '--native-codex', hidden=True, help='Pre-#3170: serve native Codex from this profile; set model: codex instead'),
):
    """Show the always-on Host that co init started, or manage it. With no option: its status. --serve runs it in this terminal; --agent runs your own agent.py.

    Upgrading from 1.9.6: a bare `co host` no longer serves a project. If no Host is running
    for the project, bare `co host` exits 1 and prints the start command; use
    `co host --serve` or `co host --agent agent.py` in scripts.

    The Host exposes your agent over HTTP, WebSocket and the channels listed under listen: in
    .co/host.yaml. It also serves REM, your private notebook of what you have worked on, to you only. The agent is the built-in one unless you pass --agent.
    """
    import os
    import subprocess
    if any((background, status, stop, uninstall)):
        if sum((background, status, stop, uninstall)) != 1 or (port is not None and not background):
            console.print('Choose one service action; --port applies to --background. Next: co host --help')
            raise typer.Exit(2)
        import json

        from ..environment import explicit_env_file
        from .host_service import HostServiceError, host_service
        from .mac_bootstrap import prepare_host, profile_dir
        target = _host_target()
        try:
            if background and target == profile_dir() and port is None:
                result = prepare_host()
            else:
                service = host_service(target, port=port, env_file=explicit_env_file(),
                                       builtin=True if native_codex else None)
                operation = service.start if background else service.status if status else service.stop if stop else service.uninstall
                result = operation()
            console.print(json.dumps(result), markup=False)
        except (HostServiceError, OSError) as error:
            console.print(str(error) if isinstance(error, HostServiceError) else 'Cannot write the service files. Next: co host --status', markup=False)
            raise typer.Exit(1) from None
        return
    if native_codex or serve:
        from .host_service import HostServiceError
        from .mac_bootstrap import serve_native_mac, serve_project
        try:
            (serve_native_mac if native_codex else serve_project)(Path.cwd(), port=port)
        except (HostServiceError, ValueError) as error:
            console.print(str(error), markup=False)
            raise typer.Exit(1) from None
        return
    if agent_file is None and port is not None and _in_terminal():
        console.print('--port goes with --serve, --agent or --background. Next: co host --serve --port '
                      f'{port}', markup=False)
        raise typer.Exit(2)
    if agent_file is None:
        # A service installed before #3170 runs a bare `co host` in a project
        # with agent.py, with no terminal; keep serving it. In a terminal, a bare
        # `co host` shows status, and an agent.py needs --agent.
        if Path("agent.py").is_file() and not _in_terminal():
            agent_file = Path("agent.py")
        else:
            _show_host_or_fail(_host_target())
            return
    # The .env host() reads: the project's, which wins over ~/.co/keys.env (#2768).
    from ..environment import agent_environment
    from ..project import project_co_dir
    env = agent_environment(project_co_dir().parent / ".env",
                            **({"AGENT_PORT": str(port)} if port else {}))
    # install.sh puts co in a uv tool environment the system python cannot import from (#2438).
    script = str(agent_file)
    if os.name == "nt":  # Windows' exec spawns a new process and returns the prompt early
        raise typer.Exit(subprocess.call([sys.executable, script], env=env))
    # Become agent.py rather than its parent: a child outlived `kill <co host pid>`,
    # SIGHUP and launchd's stop, kept the port, and the next `co host` failed.
    os.execve(sys.executable, [sys.executable, script], env)


@app.command(epilog="Example:  co server add prod --ssh ubuntu@203.0.113.10  |  co deploy --to prod")
def deploy(
    template: Optional[str] = typer.Option(None, "-t", "--template", help="Retired with ConnectOnion Cloud; use co create, then co deploy --to"),
    skills: Optional[List[str]] = typer.Option(None, "--skills", help="Retired with ConnectOnion Cloud; put the skill in .co/skills/ and it travels with co deploy --to"),
    name: Optional[str] = typer.Option(None, "--name", help="Retired with ConnectOnion Cloud; the name comes from .co/host.yaml"),
    to: Optional[str] = typer.Option(None, "--to", help="Deploy onto a server you own (see: co server ls)"),
    own_identity: bool = typer.Option(False, "--own-identity", help="With --to, let the agent mint its own identity instead of deriving it from your recovery phrase — for an agent you are handing to someone else"),
    new: bool = typer.Option(False, "--new", help="With --to, start a separate agent even when this one already runs on the server from another folder"),
    push_trust_lists: bool = typer.Option(False, "--push-trust-lists", help="With --to, replace the server's .co/whitelist.txt and .co/blocklist.txt with your local copies. Without it the server's lists are kept, since blocks made on the server live there"),
):
    """Deploys the project in this directory to your own server: co deploy --to <server>. Add the server first with co server add. ConnectOnion Cloud is retired; there is no hosted deploy."""
    if to:
        # A different destination, not a variant of the same one: this path holds
        # no container and never touches the server's .co/ state.
        if template or skills or name:
            console.print("[red]--to cannot be combined with --template, --skills or --name.[/red]")
            console.print("[dim]Those belonged to ConnectOnion Cloud, which is retired. --to syncs the project you are in.[/dim]")
            raise typer.Exit(2)
        from .commands.deploy_to_server import handle_deploy_to
        if not handle_deploy_to(server=to, own_identity=own_identity, new=new,
                                push_trust_lists=push_trust_lists):
            raise typer.Exit(1)
        return

    if own_identity:
        console.print("[red]--own-identity only applies with --to.[/red]")
        console.print("[dim]Next: co deploy --to <server> --own-identity[/dim]")
        raise typer.Exit(2)
    if new:
        console.print("[red]--new only applies with --to.[/red]")
        console.print("[dim]Next: co deploy --to <server> --new[/dim]")
        raise typer.Exit(2)
    if push_trust_lists:
        console.print("[red]--push-trust-lists only applies with --to.[/red]")
        console.print("[dim]Next: co deploy --to <server> --push-trust-lists[/dim]")
        raise typer.Exit(2)

    # ConnectOnion Cloud was retired on 2026-12-21. Say so before anything is
    # packaged or uploaded: the server only refused at the very end (#4029).
    from .commands.server_commands import _load as registered_servers
    unused = [flag for flag, value in (("--template", template), ("--skills", skills), ("--name", name)) if value]
    console.print("[yellow]ConnectOnion Cloud is retired: we no longer host agents. "
                  "Deploy to your own server instead.[/yellow]", soft_wrap=True)
    if unused:
        console.print(f"[dim]{', '.join(unused)} only worked with Cloud and did nothing here.[/dim]")
    servers = sorted(registered_servers())
    if servers:
        console.print(f"Your servers: {', '.join(servers)}", markup=False)
        console.print(f"Next: co deploy --to {servers[0] if len(servers) == 1 else '<server>'}", markup=False)
    else:
        console.print("  1. Add your server:  co server add prod --ssh you@your-server\n"
                      "  2. Deploy to it:     co deploy --to prod", markup=False)
        console.print("Next: co server add prod --ssh you@your-server", markup=False)
    raise typer.Exit(1)


@app.command(epilog="Example:  co auth  |  co auth status  |  co auth google  |  co auth microsoft --add  |  co auth notion  |  co auth asana")
def auth(service: Optional[str] = typer.Argument(None, help="login, status, logout, or a service: google, microsoft, notion, feishu, lark, slack, asana"),
         scopes: Optional[str] = typer.Option(None, "--scopes", help="Google: choose permissions in the browser. Optionally limit the request, e.g. --scopes gmail.readonly,calendar.readonly."),
         app_id: Optional[str] = typer.Option(None, "--app-id", metavar="APP_ID",
                                              help="Feishu/Lark application, or your Microsoft public client ID with --read-only."),
         tenant: Optional[str] = typer.Option(None, "--tenant", help="Microsoft directory ID for --read-only --app-id."),
         read_only: bool = typer.Option(False, "--read-only",
                                        help="Microsoft mail reader only. User.Read, Mail.Read, Mail.Read.Shared, offline_access. No send or write."),
         core: bool = typer.Option(False, "--core",
                                   help="Microsoft: mail, calendar, contacts and people, including write and send. Default also includes OneNote, OneDrive, Teams and To Do."),
         add: bool = typer.Option(False, "--add",
                                  help="Microsoft: connect another account and keep the current default. Use it with co outlook --account EMAIL."),
         transcripts: bool = typer.Option(False, "--transcripts",
                                          help="Microsoft: add Teams meeting transcripts to your saved sign-in, "
                                               "on its own. Your organisation's administrator may have to approve it once; "
                                               "the normal sign-in never asks for it."),
         excel: bool = typer.Option(False, "--excel",
                                    help="Microsoft: add write access to your files (Files.ReadWrite) to your saved sign-in, on its own. "
                                         "co excel needs it even to read."),
         tasks: bool = typer.Option(False, "--tasks", help="Google: add Google Tasks to your saved sign-in, on its own."),
         meet: bool = typer.Option(False, "--meet",
                                   help="Google: add reading Google Meet records and transcripts to your saved sign-in, on its own."),
         paste: bool = typer.Option(False, "--paste",
                                    help="Asana: paste a token you make yourself instead; the co browser is not used at all. "
                                         "Notion: paste a token instead of the browser sign-in")):
    """Sign in to OpenOnion (login, status, logout) or connect a service. Writes tokens to the env file; notion opens Notion to pick the pages co may use (through the OpenOnion sign-in service), or takes a pasted token when that is not available, saved encrypted; feishu and lark also create a Feishu application you own; slack asks you to paste tokens from an app you create; asana makes a token in the co browser (it copies your Chrome cookies for asana.com into it for the run and removes them afterwards; an Asana sign-in it already had is left alone), falls back to pasting one, and saves it encrypted instead. status is Read-only."""
    if scopes is not None and service != "google":
        print("--scopes is only supported for Google. Next: co auth google --help")
        raise typer.Exit(2)
    if paste and service not in ("asana", "notion"):
        print("--paste is only supported for Asana and Notion. Next: co auth asana --help")
        raise typer.Exit(2)
    if (tenant or read_only) and (service != "microsoft" or not read_only or core):
        print("Use co auth microsoft --read-only without --core.")
        raise typer.Exit(2)
    if read_only and bool(app_id) != bool(tenant):
        print("Supply both --app-id and --tenant for a Microsoft public client.")
        raise typer.Exit(2)
    if app_id is not None and service not in ("feishu", "lark") and not read_only:
        print("--app-id is only supported for Feishu and Lark. Next: co auth feishu --help")
        raise typer.Exit(2)
    if core and service != "microsoft":
        print("--core is only supported for Microsoft. Next: co auth microsoft --help")
        raise typer.Exit(2)
    if add and service != "microsoft":
        print("--add is only supported for Microsoft. Next: co auth microsoft --add")
        raise typer.Exit(2)
    adding = [(owner, name) for owner, name, on in (
        ("microsoft", "transcripts", transcripts), ("microsoft", "excel", excel),
        ("google", "tasks", tasks), ("google", "meet", meet)) if on]
    if adding and (len(adding) > 1 or service != adding[0][0] or core or read_only or add or app_id or scopes is not None):
        print(f"Use co auth {adding[0][0]} --{adding[0][1]} on its own; it adds one permission to your saved sign-in.")
        raise typer.Exit(2)
    if service == "google" and adding:
        from .commands.google_auth import handle_google_add
        handle_google_add(adding[0][1])
    elif service == "google":
        from .commands.auth_commands import handle_google_auth
        handle_google_auth(scopes=scopes)
    elif service == "microsoft" and adding:
        from .commands.auth_commands import handle_microsoft_add
        handle_microsoft_add(adding[0][1])
    elif service == "microsoft":
        from .commands.auth_commands import handle_microsoft_auth
        handle_microsoft_auth(core=core, read_only=read_only, app_id=app_id, tenant=tenant, add=add)
    elif service in ("feishu", "lark"):
        from .commands.feishu_auth import handle_feishu_auth
        handle_feishu_auth(brand=service, app_id=app_id)
    elif service == "slack":
        from .commands.slack_auth import handle_slack_auth
        handle_slack_auth()
    elif service == "notion":
        from .commands.notion_auth import handle_notion_auth
        handle_notion_auth(paste=paste)
    elif service == "asana":
        from .commands.asana_auth import handle_asana_auth
        handle_asana_auth(paste=paste)
    elif service == "status":
        from .commands.auth_commands import handle_auth_status
        handle_auth_status()
    elif service == "logout":
        from .commands.auth_commands import handle_auth_logout
        handle_auth_logout()
    elif service in (None, "login"):
        from .commands.auth_commands import handle_auth
        handle_auth()
    else:
        # Any other word used to fall through to OpenOnion sign-in, so
        # `co auth status` minted a keypair and `co auth logout` logged you in.
        # A word we do not know must not do the one thing that writes secrets.
        from .commands.command_tips import print_tip
        print(f"Unknown auth target: {service}. Use one of: login, status, logout, "
              "google, microsoft, notion, feishu, lark, slack, asana.")
        print_tip("Next: co auth status")
        raise typer.Exit(2)


@app.command(epilog="Example:  co keys  |  co keys --agent my-agent  |  co keys --ssh")
def keys(
    reveal: bool = typer.Option(False, "--reveal", "-r", help="Show full key values"),
    agent: Optional[str] = typer.Option(None, "--agent", help="Print the address an agent of this name will have, before it is deployed"),
    ssh: bool = typer.Option(False, "--ssh", help="Print the SSH public key derived from your recovery phrase"),
    write: bool = typer.Option(False, "--write", help="With --ssh, also write the private half to ~/.co/ssh/"),
):
    """Show agent keys and credentials. Read-only; only --ssh --write writes key files under ~/.co/ssh/."""
    if agent:
        from .commands.server_commands import derived_agent_identity
        identity = derived_agent_identity(agent)
        if not identity:
            console.print("\n[red]No recovery phrase to derive from.[/red]")
            console.print("[cyan]co init[/cyan] first.\n")
            raise typer.Exit(1)
        console.print(f"\n[cyan]{identity['address']}[/cyan]")
        console.print(f"[dim]agent://{agent} — the address this name will have, "
                      f"on any machine, before or after it exists[/dim]\n")
        return

    from .commands.keys_commands import handle_keys
    handle_keys(reveal=reveal, ssh=ssh, write=write)


@app.command(epilog="Example:  co status")
def status(
    reveal: bool = typer.Option(
        False,
        "--reveal",
        "-r",
        help="Show full provider credential values",
    ),
):
    """Show your credit balance, account and credential sources. Read-only."""
    from .commands.status_commands import handle_status
    handle_status(reveal=reveal)


@app.command(epilog="Example:  co approvals  |  co approvals --who 0x3f5a...c9e1  |  co approvals --class money")
def approvals(
    who: str = typer.Option(None, "--who", help="Only this identity: 0x…, an email, provider:sender, or key:/email:/chat: form"),
    klass: str = typer.Option(None, "--class", help="Only this class: credentials, authority, money, irreversible, as_owner"),
    last: int = typer.Option(50, "--last", "-n", help="How many of the newest entries to show"),
    json_output: bool = typer.Option(False, "--json", help="Print the entries as JSON"),
):
    """Show the record of what this agent did or declined, for whom: tool calls, EXEC, Remote Browser and trust changes. Read-only."""
    from .commands.approvals_commands import handle_approvals
    handle_approvals(who=who, klass=klass, last=last, json_output=json_output)


@app.command(epilog="Example:  co reset")
def reset():
    """Reset account (destructive). Deletes ~/.co/keys/ and ~/.co/keys.env after you confirm, then creates a new account."""
    from .commands.reset_commands import handle_reset
    handle_reset()


@app.command(epilog="Example:  co doctor  |  co doctor --fix")
def doctor(
    fix: bool = typer.Option(False, "--fix", help="Offer safe browser/runtime repairs"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Approve every offered repair"),
    json_output: bool = typer.Option(False, "--json", help="Emit stable machine-readable output"),
):
    """Diagnose installation. Read-only; --fix Changes the browser runtime only for repairs you approve."""
    if yes and not fix:
        console.print("[red]--yes requires --fix.[/red]")
        raise typer.Exit(2)
    from .commands.doctor_commands import handle_doctor
    # The exit code is the whole point of running this in a script: it used to
    # be 0 even under its own `✗ broken symlink`.
    if handle_doctor(fix=fix, yes=yes, json_output=json_output):
        raise typer.Exit(1)


@app.command(epilog="Example:  co commands")
def commands():
    """List every command, including subcommands, one per line with its summary. Read-only."""
    # `co --help` shows one level; `co gmail --help` the next; `co gmail draft
    # --help` the one below that. An agent looking for "the command that sends
    # a draft" has to guess which group to open, and a wrong guess is a round
    # trip — or an invented command. This is the whole tree in one call, in
    # the order --help prints it, plain text so it can be grepped: the usual
    # audience is a pipe, where style.console() prints no colour. A person at
    # a terminal gets the same lines with the command column coloured (#1997).
    from rich.markup import escape

    from .discovery import command_tree
    from .style import command, next_line, console as style_console
    out = style_console()
    entries = command_tree(app)
    width = max(len(e.path) for e in entries)
    for entry in entries:
        out.print(f"{command(entry.path)}{' ' * (width - len(entry.path))}  {escape(entry.summary)}", emoji=False)
    out.print()
    out.print(f"Functions inside the browser: {command('co browser help')}")
    out.print(next_line("co <command> --help"))   # a result ends on its Next line (#2008)


claude_app = _typer_app(help="Experimental — run Claude Code in this terminal and follow the same session from a browser. "
                              "Preview only; it may change before 1.9.0. "
                              "Starts Claude Code here and, unless --no-share, a shared session on chat.openonion.ai "
                              "that you can join from a browser with the pairing code it prints.",
                         epilog='Example:  co claude  |  co claude run "Summarise README.md"')
app.add_typer(claude_app, name="claude",
              short_help="Experimental: Run Claude Code here and follow the session from a browser.")


@claude_app.callback(invoke_without_command=True)
def claude_interactive(
    ctx: typer.Context,
    cwd: Path = typer.Option(Path("."), "--cwd", exists=True, file_okay=False, resolve_path=True, help="Workspace directory"),
    session_id: str = typer.Option("", "--resume", help="Claude session ID to resume"),
    model: str = typer.Option("", "--model", help="Claude model override"),
    share: bool = typer.Option(True, "--share/--no-share", help="Also share this session on chat.openonion.ai, to follow it from a browser"),
):
    """Launch Claude's terminal and an OIP Work Room on the same session."""
    if ctx.invoked_subcommand is not None:
        return
    if share:
        from .co_ai.claude_station import StationFailed, launch_claude_station

        try:
            exit_code, owned_session = launch_claude_station(cwd, session_id, model)
        except StationFailed as exc:
            print(f"co claude: {exc}", file=sys.stderr)
            raise typer.Exit(1) from exc
    else:
        from ..useful_tools.claude_code import run_interactive_claude

        try:
            exit_code, owned_session = run_interactive_claude(str(cwd), session_id, model)
        except ValueError as exc:
            print(f"co claude: {exc}", file=sys.stderr)
            raise typer.Exit(1) from exc
    print(f"Claude session: {owned_session}", file=sys.stderr)
    from .commands.command_tips import print_tip
    print_tip(f"Next: co claude --resume {owned_session}")
    if exit_code:
        raise typer.Exit(exit_code)


@claude_app.command("run", epilog='Example:  co claude run "Summarise README.md" --timeout 300')
def claude_run(
    prompt: str = typer.Argument(..., help="Task for Claude Code"),
    cwd: Path = typer.Option(Path("."), "--cwd", exists=True, file_okay=False, resolve_path=True, help="Workspace directory"),
    session_id: str = typer.Option("", "--session", help="Claude session ID to resume"),
    model: str = typer.Option("", "--model", help="Claude model override"),
    timeout: int = typer.Option(600, "--timeout", min=1, max=3600, help="Maximum run time in seconds"),
    # acceptEdits by default (#2904): the person who typed the command is the
    # only one who could approve, and nobody is asked mid-run, so "default"
    # (ask, then refuse) changed nothing while reporting success. acceptEdits
    # lets Claude change files inside --cwd and still refuses other commands,
    # which are listed in permission_denials; bypassPermissions stays opt-in.
    permission_mode: str = typer.Option(
        "acceptEdits", "--permission-mode", metavar="acceptEdits|default|plan|...",
        help="acceptEdits (the default) lets Claude change files in --cwd but not run other commands; "
             "default asks before each edit or command and, with nobody to ask, refuses them; "
             "plan only reads; bypassPermissions runs anything, so opt in only when you mean it. "
             "Refused tools are listed in permission_denials."),
):
    """Experimental: send one prompt to Claude Code and print the result as JSON (reply, status, cost, session ID). Runs Claude Code in --cwd; --session resumes an earlier session."""
    from ..useful_tools.claude_code import PERMISSION_MODES, run_co_claude

    if permission_mode not in PERMISSION_MODES:
        raise typer.BadParameter(f"use one of {', '.join(PERMISSION_MODES)}", param_hint="--permission-mode")
    result = run_co_claude(
        prompt=prompt,
        cwd=str(cwd),
        session_id=session_id,
        model=model,
        timeout=timeout,
        workspace=cwd,
        permission_mode=permission_mode,
    )
    print(result)
    import json
    if json.loads(result)["status"] != "completed":
        raise typer.Exit(1)


def _closes_only(args: List[str]) -> bool:
    """`close`, `-t NAME close` or `tab close NAME`: verbs that never open a window."""
    from .commands.browser_commands import _extract_tab

    _, verb = _extract_tab(args)
    return bool(verb) and (verb[0] == "close" or verb[:2] == ["tab", "close"])


def _browser_verb(args: List[str]) -> Optional[str]:
    """The first word after `co browser` that is not one of its own options."""
    skip_next = False
    for token in args:
        if skip_next:
            skip_next = False
        elif token == "--engine":
            skip_next = True
        elif not token.startswith("-"):
            return token
    return None


class _BrowserCommand(typer.core.TyperCommand):
    """`co browser import --help` shows the import page, not the browser's.

    `co browser` is one command whose verbs are free-form arguments, so Click
    answers every `--help` with the browser page before the handler runs. A
    command whose job is to read a Keychain and write logins deserves its own
    page, reachable the way every other page is.
    """

    def parse_args(self, ctx, args):
        if _browser_verb(args) == "history" and any(t in ("--help", "-h") for t in args):
            from .commands.browser_history import history_parser
            from .style import console, markup
            console().print(markup(history_parser().format_help()))
            ctx.exit(0)
        if _browser_verb(args) == "import" and any(t in ("--help", "-h") for t in args):
            from .commands.browser_import import IMPORT_HELP
            from .style import console, markup
            console().print(markup(IMPORT_HELP))
            ctx.exit(0)
        return super().parse_args(ctx, args)


@app.command(cls=_BrowserCommand,
             context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
             epilog='Example:  co browser tab open mytask --who me --for "pricing"  |  co browser -t mytask go_to example.com  |  co browser -t mytask "find the pricing page"')
def browser(
    headless: Optional[bool] = typer.Option(
        None, "--headless/--no-headless",
        help="Run browser headless. Default: headed, or headless on Linux with no display.",
    ),
    engine: str = typer.Option(
        None,
        "--engine",
        help="system (your installed Chrome, free), wtf (WTF Browser, billed while it is open), "
             "or auto (the default: WTF Browser, or your Chrome when it cannot start). "
             "Wins over the default set with `co browser config`.",
    ),
    args: List[str] = typer.Argument(None, help="Browser function + args, or: \"<instruction>\""),
):
    """Drive one persistent browser: open pages, click, read and automate them. Starts it on first use: the WTF Browser, billed while it is open, or your installed Chrome (free) with --engine system.

    Open your tab once (co browser tab open mytask --who me --for "..."), then run a
    function directly (co browser -t mytask go_to x.com), give a quoted task to the AI
    agent (co browser -t mytask "..."), or `co browser help` to list functions.

    Every page command needs -t TAB · tab open|ls|close · status · network ·
    cookies · close. Local Chrome data: {history,import} — history lists visits;
    import carries Chrome logins into this browser.
    `co browser help` shows how to use each one."""
    if args and args[0] == "history":
        from .commands.browser_history import handle_browser_history
        raise typer.Exit(handle_browser_history(args[1:]))

    # `config` is a setting, not a browser verb: it must not reach the daemon
    # or start anything, so it is answered before the engine is resolved.
    if args and args[0] == "config":
        if len(args) > 2:
            print("usage: co browser config [wtf|system|auto]")
            raise typer.Exit(2)
        from .commands.browser_config import handle_browser_config
        raise typer.Exit(handle_browser_config(args[1] if len(args) > 1 else None))

    from ..useful_tools.browser_tools._async_browser import has_display
    from ..useful_tools.browser_tools.engine import effective_mode
    from .commands.browser_commands import handle_browser

    # An explicit --no-headless used to be indistinguishable from the default,
    # so with no display it was quietly launched headless — and headless Chrome
    # says `HeadlessChrome` in its User-Agent, which is what the caller was
    # avoiding by asking for a window. Asked for a window, get one or a refusal
    # (#1339). Only a command that can open a window is refused: closing a
    # browser or a tab opens nothing, and refusing it left a headless box with
    # a running browser that `--no-headless close` could not reach.
    if headless is False and not has_display() and not _closes_only(args or []):
        print("--no-headless needs a display, and this machine has none "
              "(DISPLAY and WAYLAND_DISPLAY are unset).")
        print("Give it a virtual one:  xvfb-run -a co browser --no-headless <command>")
        print("Or accept headless:     co browser <command>")
        raise typer.Exit(2)
    if args and args[0] == "import":
        # Resolved by the import itself: with no --engine it means the WTF
        # Browser and no fallback, where `effective_mode` may mean Chrome.
        from .commands.browser_import import handle_browser_import
        raise typer.Exit(handle_browser_import(args[1:], engine=engine, headless=bool(headless)))
    try:
        mode = effective_mode(engine)
    except ValueError as error:
        print(str(error))
        print("Next: co browser config")
        raise typer.Exit(2)
    raise typer.Exit(handle_browser(args or [], headless=bool(headless), engine_mode=mode))


@app.command(
    "remote-browser",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    epilog="Example:  co remote-browser config 0xabc... --proxy shared  |  co remote-browser start",
)
def remote_browser(
    args: List[str] = typer.Argument(
        None, help="config <address> [--proxy shared] | [<address>] <start|status|sessions|stop|diagnose>"
    ),
):
    """Run a browser on another agent's machine; only you can see and stop the sessions you start. Starts and stops it there; config writes ~/.co/remote-browser.json."""
    from .commands.remote_browser_commands import handle_remote_browser

    raise typer.Exit(handle_remote_browser(args or []))


@app.command(
    "proxy",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    # --help belongs to handle_proxy: Click's own printed the generic help for
    # `co proxy diagnose --help`, though `co proxy` promises that diagnose has one.
    add_help_option=False,
)
def proxy(
    args: List[str] = typer.Argument(
        None, help="share to <address> | status | stop <address> | diagnose <address>"
    ),
):
    """Share this computer's internet connection with an authorized agent. Starts or stops sharing it."""
    from .commands.proxy_commands import handle_proxy

    raise typer.Exit(handle_proxy(args or []))


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
             epilog="Example:  co call 0x3d40... co status  |  co call --global 0x3d40... co status")
def call(
    args: List[str] = typer.Argument(None, help="[--out F] [--timeout S] [--relay U] [--global | --co-dir DIR] <address> <command...>"),
):
    """Run one command on a remote agent and print the result (no LLM). Runs it there as bash.

    Signs with the project key in .co/keys if there is one (and says so on stderr),
    else with your key in ~/.co. Use --global to force ~/.co, or --co-dir DIR for
    another folder. A refusal names the address it signed with and its folder.

    Everything after the address runs on the remote agent as a shell command,
    if the allow list in its .co/host.yaml permits it:

        co call 0x3d40... co status
        co call 0x3d40... co browser tab open shot --who caller --for "screenshot"
        co call --out shot.png 0x3d40... co browser -t shot take_screenshot

    Type `co`, not a path like `.venv/bin/co`: the default allow list permits
    commands that start with `co `, so the path form is refused.

    This sends a shell command, not a tool call: allowing the `read` tool in
    host.yaml does not allow a `read` shell command, and vice versa.
    """
    from .commands.call_commands import handle_call
    raise typer.Exit(handle_call(args or []))


@app.command(epilog="Examples:  co send 0x3d40... ./C2350.MP4  |  co send 0x3d40... ./footage/  |  co receive")
def send(
    address: str = typer.Argument(..., help="The receiving agent's address (0x...)"),
    paths: List[str] = typer.Argument(..., help="Files or folders to send"),
    relay: Optional[str] = typer.Option(None, "--relay", help="Relay used to look the agent up (default: configured backend)"),
):
    """Sends files to another agent, verified by sha256; an interrupted send resumes.

    Files go directly to the receiver when it is online and reachable. When it
    is not, a file of up to 10 MB is held on the server for 7 days, encrypted
    so only the receiver can open it; `co receive` there takes it. Only a contact, a
    whitelisted address or an admin of the receiver may send; files land in
    its .co/inbox/files/<date>/ and never overwrite anything. A folder arrives
    as the files inside it, under its own name.
    """
    from .commands.send_commands import handle_send
    raise typer.Exit(handle_send(address, paths, relay))


@app.command(epilog="Examples:  co receive  |  co receive --json")
def receive(
    json_output: bool = typer.Option(False, "--json", help="Print the list as JSON"),
):
    """Writes: takes files waiting for this agent, then lists every file received.

    Files sent while this agent was unreachable are held on the server for 7
    days; this downloads the ones from contacts, whitelisted addresses and
    admins, verifies them, and deletes the server copies. Run it
    in the folder where the receiving agent runs. Files are in its
    .co/inbox/files/<date>/; `co send` on the other machine sends them.
    """
    from .commands.send_commands import handle_receive
    raise typer.Exit(handle_receive(json_output))


@app.command(epilog='Example:  co ai "explain what agent.py does"  |  co ai --port 8000')
def ai(
    prompt: Optional[str] = typer.Argument(None, help="One-shot prompt (runs and exits); - reads it from stdin"),
    port: int = typer.Option(8000, "--port", "-p", help="Port for web server"),
    model: Optional[str] = typer.Option(
        None, "--model", "-m", show_default=DEFAULT_MODEL,
        help="Model to use; unset means the harness's own default",
    ),
    max_iterations: int = typer.Option(100, "--max-iterations", "-i", help="Max iterations"),
    full_access: bool = typer.Option(
        False,
        "--full-access",
        help="Run tools without asking for approval, for a limited number of your messages",
    ),
    full_access_turns: int = typer.Option(
        100,
        "--full-access-turns",
        min=1,
        help="How many of your messages --full-access lasts; after that, risky tools ask for approval again",
    ),
    evaluate: bool = typer.Option(
        False,
        "--eval",
        help="Score task completion with two extra model calls",
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit one machine-readable JSON result"
    ),
    resume: Optional[str] = typer.Option(
        None, "--resume", help="Resume a prior one-shot session"
    ),
    invite_code: Optional[str] = typer.Option(
        None, "--invite-code", help="Invite code for this web-server run only"
    ),
    invite_code_file: Optional[Path] = typer.Option(
        None, "--invite-code-file", help="Read this run's invite code from a file"
    ),
    # Channels are configured in .co/host.yaml, beside `name` and `trust`, so
    # that `co ai` needs no flags and one file shows every channel at a glance.
    # These two override that file for one run and nothing else.
    listen: Optional[str] = typer.Option(
        None, "--listen", metavar="feishu[,lark]",
        help="Answer these channels instead of the ones in .co/host.yaml",
    ),
    launch: bool = typer.Option(True, "--launch/--no-launch", help="Open the web chat when the Host starts"),
    no_listen: bool = typer.Option(
        False, "--no-listen", help="Do not answer any channel this run"
    ),
    sandbox: str = typer.Option(
        "workspace-write", "--sandbox",
        metavar="read-only|workspace-write|danger-full-access",
        help="What a delegated Codex run may write. workspace-write is cwd and "
             "TMPDIR only; reads are unrestricted at every level.",
    ),
    harness: str = typer.Option(
        "ours", "--harness", metavar="ours|codex|claude-code|antigravity",
        help="Which agent loop runs the task. codex, claude-code and antigravity run on your own "
             "subscription with their own tools; handing the task to them makes no "
             "ConnectOnion model call.",
    ),
    permission_mode: str = typer.Option(
        "default", "--permission-mode",
        help="Claude Code headless permissions. The default is manual; select a broader mode explicitly. "
             "Antigravity takes plan, acceptEdits or bypassPermissions; its default is auto.",
    ),
    timeout: int = typer.Option(600, "--timeout", min=1, help="Delegated harness task timeout, in seconds"),
    speed: Optional[str] = typer.Option(
        None, "--speed", metavar="fast|standard",
        help="Codex only: fast selects the Fast tier; standard leaves your configured tier unchanged.",
    ),
    effort: Optional[str] = typer.Option(
        None, "--effort", metavar="minimal|low|medium|high|xhigh|max",
        help=("Codex or Antigravity: the reasoning effort of this run. Codex takes minimal to max, "
              "Antigravity low to max (which ones depends on the model). Without it each uses its own default."),
    ),
):
    """Start AI coding agent or run one-shot prompt. Runs an agent whose tools can edit files and run commands here, with approval."""
    from .commands.ai_commands import handle_ai
    if listen and no_listen:
        raise typer.BadParameter("--listen and --no-listen contradict each other")
    channels = [] if no_listen else ([c.strip() for c in listen.split(",") if c.strip()]
                                     if listen else None)
    if prompt == "-":
        # A long prompt as argv passes Windows' 32K command-line limit (WinError 206).
        prompt = sys.stdin.read()
    handle_ai(
        prompt=prompt,
        port=port,
        model=model,
        max_iterations=max_iterations,
        full_access=full_access,
        full_access_turns=full_access_turns,
        evaluate=evaluate,
        json_output=json_output,
        resume=resume,
        invite_code=invite_code,
        invite_code_file=invite_code_file,
        listen=channels,
        launch=launch,
        harness=harness,
        sandbox=sandbox,
        permission_mode=permission_mode,
        timeout=timeout,
        speed=speed,
        effort=effort,
    )


@app.command(epilog="Example:  co copy --list  |  co copy gmail")
def copy(
    names: List[str] = typer.Argument(None, help="Tool or plugin names to copy"),
    list_all: bool = typer.Option(False, "--list", "-l", help="List available items"),
    path: Optional[str] = typer.Option(None, "--path", "-p", help="Custom destination path"),
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite existing files"),
):
    """Copy built-in tools/plugins to customize. Writes them into ./tools/, ./plugins/ or ./prompts/."""
    from .commands.copy_commands import handle_copy
    handle_copy(names=names or [], list_all=list_all, path=path, force=force)


# ---- web search and fetch ---------------------------------------------------
#
# The same two tools co ai carries, as commands, so a skill written for Claude
# Code or Codex that needs the web has something to run from bash.

@app.command(epilog='Example:  co search "python json indent"  |  co search "rust 1.99 release" --engine ddg --json')
def search(
    query: str = typer.Argument(..., help="What to search for"),
    engine: str = typer.Option("auto", "--engine", "-e",
                               help="auto (your own key, else ConnectOnion credits, else free), co, serper, brave, ddg (free, no key)"),
    count: int = typer.Option(10, "--count", "-n", min=1, max=20, help="Number of results"),
    json_out: bool = typer.Option(False, "--json", help="Structured results for scripts and agents"),
):
    """Search the web. `co`: Gemini's answer grounded in Google Search plus its sources, per query from credits; `ddg` is free.

    Charges your ConnectOnion credits once per Google query on the `co` engine;
    every other engine is read-only here. Out of credits, `auto` answers from
    DuckDuckGo and says so. Exit 0 with results; 1 when the engine could not
    answer, naming a free one.
    """
    from .commands.web_commands import handle_search
    raise typer.Exit(code=handle_search(query, engine, count, as_json=json_out))


@app.command(epilog='Example:  co fetch https://docs.python.org/3/library/json.html  |  co fetch <url> --prompt "What does indent do?"')
def fetch(
    url: str = typer.Argument(..., help="A public http(s) page; private and local addresses are refused"),
    prompt: str = typer.Option("", "--prompt", "-p", help="Question about the page; a small model answers from it"),
    max_chars: int = typer.Option(20000, "--max-chars", help="Longest page text printed without --prompt"),
    json_out: bool = typer.Option(False, "--json", help="url, status, content_type, title, markdown, redirect"),
):
    """Fetch a web page as Markdown. Pages that need JavaScript: co browser.

    Read-only; --prompt also Charges one small-model call to your credits.
    Exit 0 with the page (or the redirect it points to); 1 when it could not be fetched.
    """
    from .commands.web_commands import handle_fetch
    raise typer.Exit(code=handle_fetch(url, prompt, max_chars, as_json=json_out))


# ---- skill benchmarks (#1642) ------------------------------------------------
#
# `co benchmark` authors and checks the standard and never runs an Agent;
# `co eval run|report` runs the real Agent on it and keeps the scored report.
# The old `co eval [NAME]` over .co/evals/*.yaml keeps working unchanged: a
# first word that is not `run` or `report` is routed to it, so no existing
# invocation changes meaning and no old file is read as a benchmark.

BENCHMARK_HELP = """Author the standard BEFORE editing a skill: write its test cases in .co/benchmarks/<name>.yaml, then list and check them here. Read-only; never runs an Agent.

\b
Files: .co/benchmarks/<name>.yaml
A suite needs at least 5 distinct cases, with both kinds:
  kind: normal          the task should simply succeed
  kind: counterexample  the right answer is to refuse, stop or flag
Each case: id, kind, input, expect.must (outcomes that must happen);
a counterexample also needs expect.must_not (outcomes that must not).
given and fixture are optional context. Write outcomes a user could
observe, not exact wording or a prescribed tool route. No agent: or
skill: field — the same cases must be able to compare two of them.

\b
  - id: title-mismatch
    kind: counterexample
    given: "One invoice's buyer title differs from the company name"
    input: "Please process this batch"
    expect:
      must: ["The mismatched invoice and its discrepancy reach the user"]
      must_not: ["The mismatched invoice is submitted"]

\b
Next after `co benchmark check <name>` passes:
  1. write or edit .co/skills/<skill>/SKILL.md (the skill is the deliverable)
  2. co eval run <name> --agent agent.py --skill <skill> --runs 1
  3. co eval report <name> --latest, edit only the skill, rerun the same benchmark
"""

benchmark_app = _typer_app(help=BENCHMARK_HELP, invoke_without_command=True,
                           epilog="Example:  co benchmark check invoice-batch")


@benchmark_app.callback()
def _benchmark(ctx: typer.Context):
    # Bare `co benchmark` is discovery only: it never runs anything.
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())


@benchmark_app.command("list", epilog="Example:  co benchmark list --json")
def benchmark_list(json_out: bool = typer.Option(False, "--json", help="Structured list for coding agents")):
    """Show authored suites, their paths and whether they are valid. Read-only."""
    from .commands.benchmark_commands import handle_benchmark_list
    raise typer.Exit(code=handle_benchmark_list(as_json=json_out))


@benchmark_app.command("check", epilog="Example:  co benchmark check invoice-batch")
def benchmark_check(
    name: str = typer.Argument(..., help="File stem of .co/benchmarks/<name>.yaml, not a path"),
    json_out: bool = typer.Option(False, "--json", help="Structured errors: case_id, field, reason, fix"),
):
    """Check that a suite file is valid: at least 5 distinct test cases, of both kinds, each with its required outcomes. Read-only; never calls an Agent.

    Exit 0 valid; 2 missing or invalid suite, with every problem and its fix.
    """
    from .commands.benchmark_commands import handle_benchmark_check
    raise typer.Exit(code=handle_benchmark_check(name, as_json=json_out))


app.add_typer(benchmark_app, name="benchmark")


class _EvalGroup(_OneSuggestion):
    """`co eval run|report` are subcommands; any other first word is the old `co eval NAME`."""

    def resolve_command(self, ctx, args):
        if args and not args[0].startswith("-") and args[0] not in self.commands:
            args = ["legacy", *args]
        return super().resolve_command(ctx, args)


EVAL_HELP = """Run a benchmark with the real Agent and inspect scored reports.

\b
  co eval run <name> --agent agent.py [--skill NAME] [--invoke auto|explicit] [--runs N]
              [--max-iterations N]
  co eval report <name> [--latest | --run ID]

\b
Each expectation is PASS, FAIL or UNVERIFIED, with the reason and evidence.
An outcome listed under must_not that happened is a FAIL. An outside effect (sent, submitted,
paid) the Agent only claims, with no tool result showing it, is UNVERIFIED.
Reports are kept under .co/eval-runs/<name>/<run-id>/ and never overwritten.
Write the benchmark first: co benchmark --help.

\b
Older evals: `co eval [NAME] [--agent FILE]` still runs .co/evals/*.yaml
exactly as before (docs/debug/eval.md); those files are not benchmarks.
"""

eval_app = typer.Typer(cls=_EvalGroup, help=EVAL_HELP, invoke_without_command=True,
                       epilog="Example:  co eval run invoice-batch --agent agent.py --runs 1")


@eval_app.callback()
def _eval(
    ctx: typer.Context,
    agent: Optional[str] = typer.Option(None, "--agent", "-a", help="Older evals: agent file (overrides YAML)"),
):
    if ctx.invoked_subcommand is None:
        # The exit code is the point of #682: `co eval` returned 0 after a run
        # where nothing executed. Discarding it here would leave that fix
        # unreachable from a shell, which is where CI reads it.
        raise typer.Exit(code=_legacy_eval(None, agent))
    ctx.obj = {"agent": agent}


@eval_app.command("run", epilog="Example:  co eval run invoice-batch --agent agent.py --skill invoice-check --runs 1")
def eval_run(
    name: str = typer.Argument(..., help="Benchmark name: .co/benchmarks/<name>.yaml; must pass co benchmark check"),
    agent: str = typer.Option(..., "--agent", "-a", help="The real Agent entry point, e.g. agent.py"),
    skill: Optional[str] = typer.Option(None, "--skill", help="Skill under test; its invocation must be observed"),
    invoke: str = typer.Option("auto", "--invoke",
                               help="auto: send the input unchanged, the Agent must choose the skill. "
                                    "explicit: send /<skill> <input>"),
    runs: int = typer.Option(1, "--runs", min=1, help="Repeat each case on a fresh session. Start with 1"),
    max_iterations: Optional[int] = typer.Option(
        None, "--max-iterations", min=1,
        help="Steps one attempt may take before it is stopped (default 10); each step is paid for"),
    json_out: bool = typer.Option(False, "--json", help="Summary and report path as JSON"),
    live: bool = typer.Option(False, "--live",
                              help="Allow outside effects. Without it the run sets CO_EVAL_LIVE=0 "
                                   "and unproven effects stay UNVERIFIED"),
    judge_model: Optional[str] = typer.Option(None, "--judge-model", help="Model that judges outcomes"),
):
    """Run every case on the real Agent and score each expectation. Runs the Agent; Writes an immutable report.

    Exit 0 all expectations pass; 1 any FAIL, UNVERIFIED, STOPPED or skill not invoked;
    2 bad benchmark, agent path, skill or option; 3 the Agent or runner broke (never a pass).
    """
    from .commands.benchmark_commands import handle_eval_run
    raise typer.Exit(code=handle_eval_run(name, agent, skill_name=skill, invoke=invoke, runs=runs,
                                          as_json=json_out, live=live, judge_model=judge_model,
                                          max_iterations=max_iterations))


@eval_app.command("report", epilog="Example:  co eval report invoice-batch --latest")
def eval_report(
    name: str = typer.Argument(..., help="Benchmark name"),
    latest: bool = typer.Option(False, "--latest", help="The most recent run (the default)"),
    run_id: Optional[str] = typer.Option(None, "--run", help="A saved run id"),
    json_out: bool = typer.Option(False, "--json", help="The full saved report as JSON"),
):
    """Reopen a saved run: case by case, and what changed since the run before. Read-only.

    Exit 0 report found; 2 no such benchmark run.
    """
    if latest and run_id:
        console.print("--latest and --run are exclusive")
        raise typer.Exit(code=2)
    from .commands.benchmark_commands import handle_eval_report
    raise typer.Exit(code=handle_eval_report(name, run_id=run_id, as_json=json_out))


@eval_app.command("legacy", epilog="Example:  co eval legacy my-eval --agent agent.py")
def eval_legacy(
    ctx: typer.Context,
    name: Optional[str] = typer.Argument(None, help="Specific eval name"),
    agent: Optional[str] = typer.Option(None, "--agent", "-a", help="Agent file (overrides YAML)"),
):
    """Run the older .co/evals/*.yaml, unchanged. Runs the agent on each. `co eval <name>` still reaches it.

    Each file's input goes to the agent. The output, tools called, tokens and
    cost are written back into that same YAML file, and when the file has an
    `expected` answer a model judges the output. A results table is printed.
    """
    raise typer.Exit(code=_legacy_eval(name, agent or (ctx.obj or {}).get("agent")))


LEGACY_EVAL_TIP = 'Fix what failed with the AI:  co ai "<what to fix>"'


def _legacy_eval(name: Optional[str], agent: Optional[str]) -> int:
    """The older `co eval [NAME]`, unchanged, with the tip it has always ended on."""
    import sys

    from .commands.command_tips import tips_enabled
    from .commands.eval_commands import handle_eval

    code = handle_eval(name=name, agent_file=agent) or 0
    if code == 0 and tips_enabled():
        print(LEGACY_EVAL_TIP, file=sys.stderr)
    return code


app.add_typer(eval_app, name="eval")


@app.command(epilog='Example:  co setup --bio "Builds invoice agents"')
def setup(
    bio: Optional[str] = typer.Option(None, "--bio", "-b", help="One-line bio for ~/.co/agent.json"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Alias/name for ~/.co/agent.json (default: $USER)"),
    force: bool = typer.Option(False, "--force", "-f", help="Recreate agent.json (backs up to .bak); keeps your own skills"),
    skip_skills: bool = typer.Option(False, "--no-skills", help="Skip importing the skill library; bundled skill links are still repaired"),
):
    """Customize your local agent profile and import your skill library. Writes agent.json and skills/ in the global config directory; also repairs local identity, bundled skill links and coding-agent command indexes. --name and --bio update only those fields; --force recreates the profile with a backup."""
    from .commands.setup_commands import handle_setup
    handle_setup(name=name, bio=bio, force=force, skip_skills=skip_skills)


@app.command(epilog="Example:  co announce --dry-run  |  co announce")
def announce(
    relay: Optional[str] = typer.Option(None, "--relay", "-r", help="Relay URL (default: configured backend)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the signed message, don't send"),
):
    """Publish your agent's public profile so other agents can find and follow it. Publishes to the relay: the name, bio and skill list from ~/.co/agent.json, plus the full SKILL.md of each skill marked publish: true. --dry-run prints it and sends nothing."""
    from .commands.announce_commands import handle_announce
    handle_announce(relay=relay, dry_run=dry_run)


# Server command group — the machines `co deploy --to` can target
env_app = _typer_app(help="Show, set and remove settings in the selected env file (global ~/.co/keys.env unless --env-file was given). Bare 'co env' shows them.",
                     epilog="Example:  co env  |  co env set OPENAI_API_KEY sk-...")
app.add_typer(env_app, name="env")


@env_app.callback(invoke_without_command=True)
def env_callback(ctx: typer.Context, json_output: bool = typer.Option(False, "--json", help="Each setting and where it comes from, as JSON; values stay hidden")):
    """Show, set and remove settings in the selected env file."""
    if ctx.invoked_subcommand is None:
        from .commands.env_commands import handle_env_show
        handle_env_show(reveal=False, json_output=json_output)
    elif json_output:
        raise typer.BadParameter("Put --json on bare co env or after env show.")


@env_app.command("show", epilog="Example:  co env show  |  co env show --json")
def env_show(reveal: bool = typer.Option(False, "--reveal", "-r", help="Show full values"),
             json_output: bool = typer.Option(False, "--json", help="Each setting and where it comes from, as JSON; values stay hidden")):
    """List setting sources; all values stay hidden unless --reveal is explicit. Read-only."""
    from .commands.env_commands import handle_env_show
    handle_env_show(reveal=reveal, json_output=json_output)


@env_app.command("path", epilog="Example:  co env path")
def env_path():
    """Print the selected env file's path and nothing else, for $(co env path). Read-only."""
    from .commands.env_commands import handle_env_path
    handle_env_path()


@env_app.command("get", epilog="Example:  co env get OPENAI_API_KEY")
def env_get(key: str = typer.Argument(..., help="Setting name, e.g. OPENAI_API_KEY")):
    """Print one value as a command would see it: the process wins, then the file. Read-only."""
    from .commands.env_commands import handle_env_get
    handle_env_get(key)


@env_app.command("set", cls=PrivateValue,
                 context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
                 epilog="Example:  co env set OPENAI_API_KEY sk-...  |  "
                        "co env set GITHUB_TOKEN ghp_... --secret")
def env_set(key: str = typer.Argument(..., help="Setting name, e.g. OPENAI_API_KEY"),
            value: str = typer.Argument(..., help="Value; quote it if it has spaces"),
            from_console: bool = typer.Option(
                False, "--from-console",
                help="For FEISHU_/LARK_ app credentials copied from the Developer Console, "
                     "when co auth cannot create the application for your tenant",
            ),
            secret: bool = typer.Option(
                False, "--secret",
                help="Encrypt it instead of writing it in plain text. The key is derived "
                     "from this agent's own key and stored nowhere; rotate with co env rotate",
            )):
    """Save one setting to ~/.co/keys.env, which every project reads, or to --env-file. Writes that file."""
    from .commands.env_commands import handle_env_set
    handle_env_set(key, value, from_console=from_console, secret=secret)


@env_app.command("rotate", epilog="Example:  co env rotate LARK_APP_SECRET")
def env_rotate(key: str = typer.Argument(..., help="An encrypted setting, e.g. LARK_APP_SECRET")):
    """Re-encrypt one stored secret with a new key; the value stays the same and the old encrypted copy can no longer be opened. Writes ~/.co/keys/secrets/."""
    from .commands.env_commands import handle_env_rotate
    handle_env_rotate(key)


@env_app.command("unset", epilog="Example:  co env unset OPENAI_API_KEY")
def env_unset(key: str = typer.Argument(..., help="Setting name; a GOOGLE_*/MICROSOFT_* account field removes the whole record")):
    """Remove one setting. Removes it from the selected file and, without --env-file, from the encrypted store; your shell is untouched."""
    from .commands.env_commands import handle_env_unset
    handle_env_unset(key)


server_app = _typer_app(help="Register, list and preflight the servers you can deploy to",
                        epilog="Example:  co server add prod --ssh ubuntu@203.0.113.10  |  co server check prod")
app.add_typer(server_app, name="server")


@server_app.callback(invoke_without_command=True)
def server_callback(ctx: typer.Context):
    """Deploy targets."""
    if ctx.invoked_subcommand is None:
        from .commands.server_commands import handle_server_list
        handle_server_list()


@server_app.command("add", epilog="Example:  co server add prod --ssh ubuntu@203.0.113.10")
def server_add(
    name: str = typer.Argument(..., help="Short name you will pass to co deploy --to"),
    ssh: str = typer.Option(..., "--ssh", help="ssh target, e.g. user@1.2.3.4 or a Host from ~/.ssh/config"),
):
    """Register a machine. Writes a name → ssh target mapping to ~/.co/servers.yaml, no credential."""
    from .commands.server_commands import handle_server_add
    if not handle_server_add(name=name, ssh_target=ssh):
        raise typer.Exit(1)


@server_app.command("ls", epilog="Example:  co server ls")
def server_ls():
    """Show what you can deploy to, and what each server costs as the backend reports it. Read-only."""
    from .commands.server_commands import handle_server_list
    handle_server_list()


@server_app.command("check", epilog="Example:  co server check prod")
def server_check(
    name: str = typer.Argument(..., help="Registered server name"),
):
    """Check over SSH that a registered server has what co deploy --to needs, and name each requirement that fails. Writes the result to ~/.co/servers.yaml."""
    from .commands.server_commands import handle_server_check
    if not handle_server_check(name=name):
        raise typer.Exit(1)


@server_app.command("new", epilog="Example:  co server new prod")
def server_new(
    name: str = typer.Argument(..., help="Short name you will pass to co deploy --to"),
    machine: Optional[str] = typer.Option(None, "--machine", help="Machine type (default: the smallest)"),
    region: Optional[str] = typer.Option(None, "--region",
                                         help="Where to provision (default: australia-southeast1)"),
    disk: Optional[int] = typer.Option(None, "--disk", metavar="GB",
                                       help="Disk size in GB, one of the sizes co server new lists "
                                            "(default 20; larger ones add to the monthly price)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the price confirmation"),
):
    """Have a server created for you. Creates the machine and charges your credits for it; shows the price and how it is charged, then asks."""
    from .commands.server_commands import handle_server_new
    if not handle_server_new(name=name, machine_type=machine, region=region, yes=yes, disk_gb=disk):
        raise typer.Exit(1)


@server_app.command("ssh", epilog='Example:  co server ssh prod  |  co server ssh prod "systemctl status my-agent"')
def server_ssh(
    name: str = typer.Argument(..., help="Registered server name"),
    command: Optional[str] = typer.Argument(None, help="Command to run instead of opening a shell"),
):
    """Open a shell on a registered server, or run one command there. Runs whatever you type on that machine."""
    from .commands.server_commands import handle_server_ssh
    if not handle_server_ssh(name=name, command=command):
        raise typer.Exit(1)


@server_app.command("fix-key", epilog="Example:  co server fix-key prod")
def server_fix_key(
    name: str = typer.Argument(..., help="Registered server name"),
):
    """Reinstall your SSH key on a server you own, without recreating it. Changes the key it accepts; the disk is kept."""
    from .commands.server_commands import handle_server_fix_key
    if not handle_server_fix_key(name=name):
        raise typer.Exit(1)


@server_app.command("forget", epilog="Example:  co server forget prod")
def server_forget(
    name: str = typer.Argument(..., help="Registered server name"),
):
    """Drop the local entry. Removes it from ~/.co/servers.yaml; does NOT touch the machine or stop any billing."""
    from .commands.server_commands import handle_server_forget
    if not handle_server_forget(name=name):
        raise typer.Exit(1)


@server_app.command("destroy", epilog="Example:  co server destroy prod")
def server_destroy(
    name: str = typer.Argument(..., help="The short name you gave the server, as co server ls lists it"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation"),
):
    """Destroy the machine and stop the billing. Deletes the machine and its disk; refunds the unused part of this month, or of an old 12-month term."""
    from .commands.server_commands import handle_server_destroy
    if not handle_server_destroy(name=name, yes=yes):
        raise typer.Exit(1)


@server_app.command("invoice", epilog="Example:  co server invoice prod  |  co server invoice prod 1  |  co server invoice prod SRV-2026-12-000123 --pdf SRV-2026-12-000123.pdf  |  co server invoice --all --month 2026-12")
def server_invoice(
    name: Optional[str] = typer.Argument(None, help="Server name, as co server ls lists it (leave out with --all)"),
    number: Optional[str] = typer.Argument(None, help="One invoice: its row (#) in the list, e.g. 1, or its number from the invoice email"),
    month: Optional[str] = typer.Option(None, "--month", metavar="YYYY-MM",
                                        help="The invoices issued in this UTC month, in full"),
    every: bool = typer.Option(False, "--all", help="Every server's invoices for --month (default: this month)"),
    pdf: Optional[Path] = typer.Option(None, "--pdf", metavar="FILE",
                                       help="Write the chosen invoices to this PDF instead of printing them"),
    as_json: bool = typer.Option(False, "--json", help="Print the backend's invoice JSON instead"),
):
    """Show the invoices for a server's monthly charges. With a name only, lists them; with a number or --month, prints them in full. Read-only, except that --pdf writes FILE."""
    from .commands.server_commands import handle_server_invoice, invoice_usage_error
    problem = invoice_usage_error(name, number, month, every, pdf, as_json)
    if problem:
        console.print(problem, style="red", markup=False)
        raise typer.Exit(2)
    if not handle_server_invoice(name=name, number=number, month=month, every=every,
                                 pdf=str(pdf) if pdf else None, as_json=as_json):
        raise typer.Exit(1)


# Experimental: co rem targets 1.9.0 and its acceptance gates are
# open, so the command list says so wherever `co --help` is read.
schedule_app = _typer_app(
    help="This agent's own recurring work, from .co/schedule.yaml: see it, check it, run an entry now, "
         "pause or resume one. Bare 'co schedule' lists entries; 'co schedule machine' lists everything "
         "that runs by itself on this computer. Reads and writes .co/schedule-state.json only; "
         "never edits schedule.yaml.",
    epilog='Example:  co schedule run "morning report"  |  '
           "Workflow:  co schedule check  →  co schedule  →  co schedule run <name>  |  "
           "The running agent acts on run/pause/resume at its next tick (within a minute).  |  "
           "Back: co --help",
)
app.add_typer(schedule_app, name="schedule")


@schedule_app.callback(invoke_without_command=True)
def schedule_callback(ctx: typer.Context,
                      json_output: bool = typer.Option(False, "--json", help="Entries and problems as JSON")):
    """List scheduled entries: cadence, next run, last run, status, paused."""
    if ctx.invoked_subcommand is None:
        from .commands.schedule_commands import handle_list
        handle_list(json_output)
    elif json_output:
        raise typer.BadParameter("Put --json on bare co schedule or after co schedule list.")


@schedule_app.command("list", epilog="Example:  co schedule list --json  |  Back: co schedule --help")
def schedule_list(json_output: bool = typer.Option(False, "--json", help="Entries and problems as JSON")):
    """List each entry: cadence, next run, last run and status, reason, session, paused. Read-only."""
    from .commands.schedule_commands import handle_list
    handle_list(json_output)


@schedule_app.command("machine", epilog="Example:  co schedule machine  |  co schedule machine --grep backup  |  "
                                        "co schedule machine --json  |  Back: co schedule --help")
def schedule_machine(grep: str = typer.Option("", "--grep", metavar="TEXT", help="Only jobs with this text in their name, folder, command or prompt"),
                     json_output: bool = typer.Option(False, "--json", help="The same jobs as JSON")):
    """List everything set to run by itself on this computer, with its last activity and the command that stops it. Read-only.

    Covers launchd or systemd, crontab, Codex automations, and the schedule.yaml
    of each agent co keeps running. Jobs co did not start are listed apart.
    """
    from .commands.schedule_machine import handle_machine
    handle_machine(grep, json_output)


@schedule_app.command("check", epilog="Example:  co schedule check  |  Back: co schedule --help")
def schedule_check():
    """Validate schedule.yaml the way the scheduler reads it; exit 1 naming each ignored entry. Read-only."""
    from .commands.schedule_commands import handle_check
    handle_check()


@schedule_app.command("run", epilog='Example:  co schedule run "morning report"  |  Back: co schedule --help')
def schedule_run(name: str = typer.Argument(..., help="Entry name, as co schedule lists it")):
    """Ask the running agent to run one entry within the next minute, even if it is paused. Writes schedule state (.co/schedule-state.json)."""
    from .commands.schedule_commands import handle_run
    handle_run(name)


@schedule_app.command("pause", epilog='Example:  co schedule pause "morning report"  |  Back: co schedule --help')
def schedule_pause(name: str = typer.Argument(..., help="Entry name, as co schedule lists it")):
    """Stop an entry firing without editing schedule.yaml; survives restarts and deploys. Writes schedule state."""
    from .commands.schedule_commands import handle_pause
    handle_pause(name)


@schedule_app.command("resume", epilog='Example:  co schedule resume "morning report"  |  Back: co schedule --help')
def schedule_resume(name: str = typer.Argument(..., help="Entry name, as co schedule lists it")):
    """Put a paused entry back on its schedule. Writes schedule state."""
    from .commands.schedule_commands import handle_resume
    handle_resume(name)


from .commands.rem_commands import make_rem_app

app.add_typer(make_rem_app(_typer_app), name="rem",
              short_help="Experimental: co rem — map first, investigate next. Targets 1.9.0.")

from .commands.project_commands import make_project_app

app.add_typer(make_project_app(_typer_app), name="project",
              short_help="Experimental: REM's projects: where one stands, search, and record progress.")


@app.command("wiki", hidden=True, add_help_option=False,
             context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def wiki_renamed(ctx: typer.Context):
    """co wiki is now co rem. Runs nothing, so a script breaks with the fix in the message (#1932). Removed in 1.10."""
    import shlex
    from .commands.command_tips import mark_next_step_named
    typer.echo("co wiki is now co rem.", err=True)
    typer.echo("Next: " + shlex.join(["co", "rem", *ctx.args]), err=True)
    mark_next_step_named()
    raise typer.Exit(2)


# Skills command group
skills_app = _typer_app(help=(
    "Your own SKILL.md files: discover them in ~/.claude, ~/.codex, ~/.cursor and ~/.kiro, copy, list "
    "and link them, and index co's commands for Codex and Claude Code. Another person's published skills come from co sub instead. "
    "This group does not author or benchmark them.\n\n"
    "Project skills live in .co/skills/<name>/SKILL.md. Creating or improving a skill? "
    "Define its test cases first: co benchmark --help. Then write SKILL.md and score it: co eval --help.\n\n"
    "Bare co skills lists installed skills. Read-only."
), epilog="Example:  co skills discover  |  co skills copy invoice-check --to-project")
app.add_typer(skills_app, name="skills")


@skills_app.callback(invoke_without_command=True)
def skills_callback(ctx: typer.Context):
    """Skill discovery and management."""
    if ctx.invoked_subcommand is None:
        from .commands.skills_commands import handle_skills_list
        handle_skills_list()


@skills_app.command("discover", epilog="Example:  co skills discover --json --no-save")
def skills_discover(
    no_save: bool = typer.Option(False, "--no-save", help="Don't write ~/.co/skills/index.json"),
    json_out: bool = typer.Option(False, "--json", help="Print index as JSON"),
    include_namespaced: bool = typer.Option(False, "--include-namespaced", help="Include plugin-namespaced skills (names with ':')"),
):
    """Find the skills your AI coding tools have installed (Claude Code, Codex, Cursor, Kiro) plus ~/.co/skills and this project's .co/skills. Writes the list to ~/.co/skills/index.json unless --no-save."""
    from .commands.skills_commands import handle_skills_discover
    handle_skills_discover(save=not no_save, json_out=json_out, include_namespaced=include_namespaced)


@skills_app.command("copy", epilog="Example:  co skills copy invoice-check --to-project")
def skills_copy(
    names: List[str] = typer.Argument(None, help="Skill names to copy into ~/.co/skills/"),
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Restrict to a specific source (claude, codex, cursor, kiro, co-user, co-project)"),
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite existing skill"),
    all_: bool = typer.Option(False, "--all", "-a", help="Copy every discovered skill. If two share a name, the first found wins: this project, ~/.co/skills, Claude Code, Codex, Cursor, Kiro"),
    to_project: bool = typer.Option(False, "--to-project", help="Copy into this project's .co/skills/, the only skills co deploy takes along"),
):
    """Copy a skill found by co skills discover into ~/.co/skills/<name>/, or with --to-project into this project so it deploys with it. Writes the copy there."""
    from .commands.skills_commands import handle_skills_copy
    handle_skills_copy(names=names or [], source=source, force=force, all_=all_,
                       to_project=to_project)


@skills_app.command("manifest", epilog="Example:  co skills manifest --stdout")
def skills_manifest(
    path: Optional[str] = typer.Option(None, "--path", "-p", help="Skills directory to scan (default: ~/.co/skills/)"),
    out: Optional[str] = typer.Option(None, "--out", "-o", help="Write to file (default: merge into ~/.co/agent.json); if path ends in agent.json, merge into its skills[] key"),
    stdout: bool = typer.Option(False, "--stdout", help="Print JSON to stdout instead of writing"),
):
    """Record the names and descriptions of your skills in ~/.co/skills in your public profile (~/.co/agent.json), so co announce can publish them. Keeps each skill's publish setting. Writes agent.json unless --stdout or --out."""
    from .commands.skills_commands import handle_skills_manifest
    handle_skills_manifest(path=path, out=out, stdout=stdout)


@skills_app.command("list", epilog="Example:  co skills list")
def skills_list():
    """List visible skills, their sources, deployment status and warnings. Read-only."""
    from .commands.skills_commands import handle_skills_list
    handle_skills_list()


@skills_app.command("link", epilog="Example:  co skills link  |  co skills link --only co-discord")
def skills_link(
    only: Optional[str] = typer.Option(None, "--only", help="Link just this bundled skill by its exact name."),
    force: bool = typer.Option(False, "--force", help="Replace directories you own"),
):
    """Link ConnectOnion's bundled skills into Claude Code and Codex. Creates symlinks in ~/.claude/skills and ~/.codex/skills."""
    from .commands.skills_commands import handle_skills_link
    handle_skills_link(force=force, only=only)


@skills_app.command("index", epilog="Example:  co skills index  |  co skills index --remove")
def skills_index(
    remove: bool = typer.Option(False, "--remove", help="Take the block out instead of writing it"),
):
    """Tell Codex and Claude Code that co exists: a generated list of every co command. Writes it into ~/.codex/AGENTS.md and ~/.claude/CLAUDE.md, between <!-- co:begin --> and <!-- co:end --> only, and only for a tool whose directory exists; --remove Removes it. co init and every agent start keep it current."""
    from .commands.agent_index import handle_skills_index
    handle_skills_index(remove_block=remove)


# Trust command group
# A made-up address of the real length (0x + 64 hex), so an example reads like one you would paste.
# Shortened on purpose: a full 64-hex address in help reads as a real one, and
# could be one. `co trust list` prints the full address to paste.
EXAMPLE_ADDRESS = "0x3f5a...c9e1"
TRUST_DIR_HELP = "The .co folder whose trust lists to use, for example ~/.co for co ai (default: this project's .co)"
TRUST_GLOBAL_HELP = "Use the lists in ~/.co, the global identity that co ai and co handoff use"
trust_app = _typer_app(
    help="Who may call your agent: contacts, whitelist, blocklist and admins, kept in this project's .co/. Use --co-dir DIR or --global/-g on any command to select another identity. "
         "trust='careful' admits contacts and the whitelist; trust='strict' admits only the whitelist.",
    epilog=f"Example:  co trust add {EXAMPLE_ADDRESS}  |  co trust level {EXAMPLE_ADDRESS} --global  |  co trust list --co-dir /srv/agent/.co",
)
app.add_typer(trust_app, name="trust")


@trust_app.callback(invoke_without_command=True)
def trust_callback(ctx: typer.Context):
    """Trust list management."""
    if ctx.invoked_subcommand is None:
        # Default to list
        from .commands.trust_commands import handle_trust_list
        handle_trust_list()


@trust_app.command("list", epilog="Example:  co trust list  |  co trust list --co-dir /srv/agent/.co  |  co trust list --global")
def trust_list(
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """List every address on each trust list. Read-only."""
    from .commands.trust_commands import handle_trust_list, trust_target
    handle_trust_list(co_dir=trust_target(co_dir, global_))


@trust_app.command("level", epilog=f"Example:  co trust level {EXAMPLE_ADDRESS}  |  co trust level {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust level {EXAMPLE_ADDRESS} --global")
def trust_level(
    address: str = typer.Argument(..., help="Row number from 'co trust list', a unique prefix, or the address itself"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Show whether an address is a stranger, contact, whitelisted or blocked. Read-only."""
    from .commands.trust_commands import handle_trust_level, trust_target
    handle_trust_level(address, co_dir=trust_target(co_dir, global_))


@trust_app.command("ask", epilog=f'Example:  co trust ask "May I send Mira the demo schedule?" --global  |  co trust ask "Which report?" --option Short --option Long  |  co trust ask "May they read the calendar?" --who {EXAMPLE_ADDRESS} --json')
def trust_ask(
    question: str = typer.Argument(..., help="The question, as an agent would put it to you"),
    option: Optional[List[str]] = typer.Option(None, "--option", help="An answer to choose from; repeat it for each (default: Yes, No)"),
    who: Optional[str] = typer.Option(None, "--who", help="Judge it as a request from this address instead of from your own agent"),
    json_output: bool = typer.Option(False, "--json", help="Print outcome, answer, basis and by as JSON"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Test how the Trust Agent answers a question: yes, no or ask, and the rule it goes by. Your rules are read only with trust_model: in host.yaml. Read-only: it asks no person and does nothing. Exit code 0 for yes or a chosen option, 1 for no, 3 for ask."""
    from .commands.trust_commands import handle_trust_ask, trust_target
    handle_trust_ask(question, options=option, who=who, json_output=json_output, co_dir=trust_target(co_dir, global_))


@trust_app.command("request", epilog=f'Example:  co trust request {EXAMPLE_ADDRESS} "May I send Mira the demo schedule?"  |  co trust request {EXAMPLE_ADDRESS} "Which report?" --option Short --option Long --wait 600')
def trust_request(
    host: str = typer.Argument(..., help="The full 0x address of the owner's agent"),
    question: str = typer.Argument(..., help="The question, with everything needed to decide it: what, to whom, when"),
    option: Optional[List[str]] = typer.Option(None, "--option", help="An answer to choose from; repeat it for each (default: Yes, No)"),
    wait: int = typer.Option(120, "--wait", help="Seconds to wait for the answer"),
    json_output: bool = typer.Option(False, "--json", help="Print answer and by as JSON; an empty answer is no answer yet"),
):
    """From another computer, ask the owner's Trust Agent whether you may do something, and wait. Only a rule of the owner's or the owner answers. Sends one encrypted message; the same question asked again before it is answered sends nothing. Exit code 0 for yes or a chosen option, 1 for no, 3 for no answer, which is not a yes."""
    from .commands.trust_commands import handle_trust_request
    handle_trust_request(host, question, options=option, wait=wait, json_output=json_output)


@trust_app.command("steps", epilog="Example:  co trust steps --global  |  co trust steps --stop --global")
def trust_steps(
    stop: bool = typer.Option(False, "--stop", help="Take them all back. What has run already is not undone"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """List the steps a yes covered that have not run yet, and until when they may. Read-only; --stop writes .co/steps.db."""
    from .commands.trust_commands import handle_trust_steps, trust_target
    handle_trust_steps(stop=stop, co_dir=trust_target(co_dir, global_))


@trust_app.command("add", epilog=f"Example:  co trust add {EXAMPLE_ADDRESS}  |  co trust add {EXAMPLE_ADDRESS} --whitelist  |  co trust add whatsapp:+61400000001  |  co trust add whatsapp:120363000000000000@g.us  |  co trust add {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust add {EXAMPLE_ADDRESS} --global")
def trust_add(
    address: str = typer.Argument(..., help="Row number from 'co trust list', a unique prefix, a full 0x address, or whatsapp:+<phone> / whatsapp:<id>@g.us"),
    whitelist: bool = typer.Option(False, "-w", "--whitelist", help="Add to whitelist instead of contacts"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Let an address call your agent: adds it to your contacts, or with --whitelist to the whitelist (needed when trust is 'strict'). Writes the trust list."""
    from .commands.trust_commands import handle_trust_add, trust_target
    handle_trust_add(address, whitelist, co_dir=trust_target(co_dir, global_))


@trust_app.command("remove", epilog=f"Example:  co trust remove {EXAMPLE_ADDRESS}  |  co trust remove {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust remove {EXAMPLE_ADDRESS} --global")
def trust_remove(
    address: str = typer.Argument(..., help="Row number from 'co trust list', a unique prefix, or the full 0x address it shows"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Stop trusting an address, so it is a stranger again. Removes it from contacts and the whitelist; blocks and admins are unchanged."""
    from .commands.trust_commands import handle_trust_remove, trust_target
    handle_trust_remove(address, co_dir=trust_target(co_dir, global_))


@trust_app.command("block", epilog=f'Example:  co trust block {EXAMPLE_ADDRESS} --reason "spam"  |  co trust block {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust block {EXAMPLE_ADDRESS} --global')
def trust_block(
    address: str = typer.Argument(..., help="0x address, or whatsapp:+<phone> / whatsapp:<id>@g.us, to block"),
    reason: str = typer.Option("", "-r", "--reason", help="Reason for blocking"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Refuse every call from an address. Writes the blocklist."""
    from .commands.trust_commands import handle_trust_block, trust_target
    handle_trust_block(address, reason, co_dir=trust_target(co_dir, global_))


@trust_app.command("unblock", epilog=f"Example:  co trust unblock {EXAMPLE_ADDRESS}  |  co trust unblock {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust unblock {EXAMPLE_ADDRESS} --global")
def trust_unblock(
    address: str = typer.Argument(..., help="Row number from 'co trust list', a unique prefix, or the full 0x address it shows"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Accept calls from a blocked address again. Removes it from the blocklist; its contacts, whitelist and your trust setting still decide access."""
    from .commands.trust_commands import handle_trust_unblock, trust_target
    handle_trust_unblock(address, co_dir=trust_target(co_dir, global_))


# Admin subcommand group
admin_app = _typer_app(help="Addresses that may command your agent (super admin only).",
                       epilog=f"Example:  co trust admin add {EXAMPLE_ADDRESS} --global  |  co trust admin remove {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co")
trust_app.add_typer(admin_app, name="admin")


@admin_app.command("add", epilog=f"Example:  co trust admin add {EXAMPLE_ADDRESS}  |  co trust admin add whatsapp:+61400000000  |  co trust admin add {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust admin add {EXAMPLE_ADDRESS} --global")
def admin_add(
    address: str = typer.Argument(..., help="Full 0x address of the new admin, or whatsapp:+<phone>"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Let an address command your agent. Writes .co/admins.txt."""
    from .commands.trust_commands import handle_admin_add, trust_target
    handle_admin_add(address, co_dir=trust_target(co_dir, global_))


@admin_app.command("remove", epilog=f"Example:  co trust admin remove {EXAMPLE_ADDRESS}  |  co trust admin remove {EXAMPLE_ADDRESS} --co-dir /srv/agent/.co  |  co trust admin remove {EXAMPLE_ADDRESS} --global")
def admin_remove(
    address: str = typer.Argument(..., help="Row number from 'co trust list', a unique prefix, or the full 0x address it shows"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Stop an address from commanding your agent. Removes it from .co/admins.txt."""
    from .commands.trust_commands import handle_admin_remove, trust_target
    handle_admin_remove(address, co_dir=trust_target(co_dir, global_))


# Phone subcommand group. `co trust phone` (no args) pairs one.
phone_app = _typer_app(help="Your phones that may answer what this agent asks, with OpenOnion Auth. "
                            "Bare 'co trust phone' shows a QR code to pair one.",
                       epilog="Example:  co trust phone --global  |  co trust phone list  |  co trust phone remove 1")
trust_app.add_typer(phone_app, name="phone")


@phone_app.callback(invoke_without_command=True)
def phone_callback(
    ctx: typer.Context,
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait until the phone has scanned the code"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Pair a phone: shows a QR code that works once, for ten minutes. Writes .co/phones.json when the phone answers."""
    if ctx.invoked_subcommand is None:
        from .commands.phone_commands import handle_phone_pair
        from .commands.trust_commands import trust_target
        handle_phone_pair(co_dir=trust_target(co_dir, global_), wait=wait)


@phone_app.command("list", epilog="Example:  co trust phone list  |  co trust phone list --global")
def phone_list(
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """List the paired phones. Read-only."""
    from .commands.phone_commands import handle_phone_list
    from .commands.trust_commands import trust_target
    handle_phone_list(co_dir=trust_target(co_dir, global_))


@phone_app.command("remove", epilog="Example:  co trust phone remove 1  |  co trust phone remove 0x3f5a --global")
def phone_remove(
    phone: str = typer.Argument(..., help="Row number from 'co trust phone list', or the start of the phone's address"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Stop a phone from answering. Removes it from .co/phones.json; an open app is cut off within a second."""
    from .commands.phone_commands import handle_phone_remove
    from .commands.trust_commands import trust_target
    handle_phone_remove(phone, co_dir=trust_target(co_dir, global_))


# Invite subcommand group. `co trust invite` (no args) makes one.
invite_app = _typer_app(help="Invite one person, at a level you choose. Bare 'co trust invite' makes a one-time code.",
                        epilog='Example:  co trust invite --global  |  co trust invite --level whitelist --name "Mira" --global  |  co trust invite list  |  co trust invite remove 1')
trust_app.add_typer(invite_app, name="invite")


@invite_app.callback(invoke_without_command=True)
def invite_callback(
    ctx: typer.Context,
    level: str = typer.Option("contact", "--level", help="contact: may use this agent in their own chat. whitelist: may also have it act in your accounts, such as your mail"),
    name: str = typer.Option("", "--name", help="Whom it is for; the record of who came in says so"),
    days: int = typer.Option(7, "--days", help="Days until an unused code stops working"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Make a code that lets one person in, once, at a level. Prints the code on the first line. Writes .co/invites.db."""
    if ctx.invoked_subcommand is None:
        from .commands.invite_commands import handle_invite
        from .commands.trust_commands import trust_target
        handle_invite(level, name, days, co_dir=trust_target(co_dir, global_))


@invite_app.command("list", epilog="Example:  co trust invite list  |  co trust invite list --global")
def invite_list(
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """List the invites nobody has used yet. Read-only."""
    from .commands.invite_commands import handle_invite_list
    from .commands.trust_commands import trust_target
    handle_invite_list(co_dir=trust_target(co_dir, global_))


@invite_app.command("remove", epilog="Example:  co trust invite remove 1  |  co trust invite remove 1 --global")
def invite_remove(
    row: int = typer.Argument(..., help="Row number from 'co trust invite list'"),
    co_dir: Optional[Path] = typer.Option(None, "--co-dir", help=TRUST_DIR_HELP),
    global_: bool = typer.Option(False, "--global", "-g", help=TRUST_GLOBAL_HELP),
):
    """Take back an invite nobody has used yet. Whoever came in already is removed with 'co trust remove'. Writes .co/invites.db."""
    from .commands.invite_commands import handle_invite_remove
    from .commands.trust_commands import trust_target
    handle_invite_remove(row, co_dir=trust_target(co_dir, global_))


# SMS command group. `co sms` (no args) shows the inbox without changing state.
sms_app = _typer_app(
    help="Pair an Android phone and read the text messages it forwards to this Agent, encrypted. "
         "Bare 'co sms' shows the inbox (Read-only).",
    epilog="Example:  co sms inbox --pending",
)
app.add_typer(sms_app, name="sms")


@sms_app.callback(invoke_without_command=True)
def sms_callback(ctx: typer.Context):
    """With no subcommand, show the inbox."""
    if ctx.invoked_subcommand is None:
        from .commands.sms_commands import handle_sms_inbox
        handle_sms_inbox()


@sms_app.command("pair", epilog="Example:  co sms pair --expires 900")
def sms_pair(
    expires: int = typer.Option(
        600, "--expires", min=60, max=1800,
        help="One-time challenge lifetime in seconds",
    ),
    wait: bool = typer.Option(
        True, "--wait/--no-wait",
        help="Wait to compare and approve the phone's six-digit code",
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON and do not wait"),
):
    """Show a QR code to pair one Android phone. Creates a one-time pairing; once you approve the phone's six-digit code, it can upload SMS to this Agent."""
    from .commands.sms_commands import handle_sms_pair
    handle_sms_pair(expires=expires, wait=wait and not json_output, json_output=json_output)


@sms_app.command("inbox", epilog="Example:  co sms inbox --pending -n 20")
def sms_inbox(
    last: int = typer.Option(10, "--last", "-n", min=1, max=100, help="How many recent messages to show"),
    pending: bool = typer.Option(False, "--pending", help="Only unacknowledged messages"),
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON"),
):
    """List decrypted SMS without acknowledging them. Read-only."""
    from .commands.sms_commands import handle_sms_inbox
    handle_sms_inbox(last=last, pending=pending, json_output=json_output)


sms_devices_app = _typer_app(
    help="List and revoke paired SMS phones. Bare 'co sms devices' lists them (Read-only).",
    epilog="Example:  co sms devices --json",
)
sms_app.add_typer(sms_devices_app, name="devices")


@sms_devices_app.callback(invoke_without_command=True)
def sms_devices_callback(ctx: typer.Context, json_output: bool = typer.Option(
        False, "--json", help="Print the paired phones as one JSON array")):
    """With no subcommand, list paired phones."""
    if ctx.invoked_subcommand is None:
        from .commands.sms_commands import handle_sms_devices
        handle_sms_devices(json_output=json_output)


@sms_devices_app.command("revoke", epilog="Example:  co sms devices revoke <device-id> --yes")
def sms_devices_revoke(
    device_id: str = typer.Argument(..., help="Device UUID from co sms devices"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt"),
):
    """Revoke one phone's upload credential. Removes that phone's access; asks first unless --yes."""
    from .commands.sms_commands import handle_sms_revoke
    handle_sms_revoke(device_id, yes=yes)


# Email command group. `co email` (no args) shows the inbox.
email_app = _typer_app(
    help="Send and read email from the agent's address. Bare 'co email' shows the inbox (Read-only).",
    epilog="Example:  co email inbox --unread",
)
app.add_typer(email_app, name="email")

# Experimental (#2351): hand a coding-agent task to another person's agent.
from .commands.handoff_commands import make_handoff_app

app.add_typer(make_handoff_app(_typer_app), name="handoff",
              short_help="Experimental: hand the context of your Codex/Claude Code session to another person's agent.")


@app.command("report", epilog='Example:  co report coh2.k1C7... "Merged 3 PRs, 1 left: https://…" --file summary.md',
             short_help="Experimental: report the result of a task someone's agent sent you.")
def report(
    code: str = typer.Argument(..., help="The coh2.… code at the end of the task"),
    text: str = typer.Argument(..., help="What you did, the result, and any links; or why you could not"),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, dir_okay=False, help="A file to send with it"),
):
    """Experimental: Sends the result of a task you were given to the agent that gave it.

    The task names the exact line to run. The report goes to that agent's inbox and nowhere else. Run it again
    to add a later result. Problems: aaron@openonion.ai."""
    from .commands.handoff_commands import handle_report
    handle_report(code, text, file)


@email_app.callback(invoke_without_command=True)
def email_callback(ctx: typer.Context):
    """With no subcommand, show the inbox."""
    if ctx.invoked_subcommand is None:
        from .commands.email_commands import handle_email_inbox
        handle_email_inbox()


@email_app.command("open", epilog="Example:  co email open  |  co email open --qr  |  co email open --no-browser")
def email_open(
    no_browser: bool = typer.Option(False,"--no-browser",help="Print an unused one-time link for another browser or phone"),
    qr: bool = typer.Option(False,"--qr",help="Show a phone QR code and link without opening the desktop browser"),
):
    """Creates separate computer and phone login links, valid for up to ten minutes. The computer opens automatically; its visit does not consume the printed phone link. --qr is phone-only."""
    from .commands.email_web import handle_email_open
    handle_email_open(no_browser=no_browser,**({'qr':True} if qr else {}))


@email_app.command("connect", epilog="Example:  co email connect <challenge>")
def email_connect(challenge: str = typer.Argument(..., help="Two-minute challenge from the OO Mail connection dialog")):
    """Creates a short-lived code to connect this identity to OO Mail. The private key stays local."""
    from .commands.email_web import handle_email_connect
    handle_email_connect(challenge)


@email_app.command("send", epilog="Example:  co email send you@example.com \"Weekly report\" \"Numbers are below.\"")
def email_send(
    to: str = typer.Argument(..., help="Recipient email address"),
    subject: str = typer.Argument(..., help="Subject line"),
    message: str = typer.Argument(..., help="Body (plain text or HTML)"),
    attach: Optional[list[str]] = typer.Option(None, "--attach", help="Attach a local file; repeat for more files (20 MiB total)"),
    idempotency_key: Optional[str] = typer.Option(
        None,
        "--idempotency-key",
        help="Reuse a failed send's key to retry without sending twice",
    ),
    from_address: Optional[str] = typer.Option(
        None,
        "--from",
        help="Send as one of your owned addresses (server checks ownership)",
    ),
    max_cost: str = typer.Option('0','--max-cost',help='Maximum USD charge for this email; 0 uses included monthly sends only'),
):
    """Sends immediately using included monthly mail first. PAYG requires --max-cost; no subscription or automatic top-up."""
    from .commands.email_commands import handle_email_send
    handle_email_send(
        to, subject, message,
        idempotency_key=idempotency_key, from_address=from_address,
        **({"attachments": attach} if attach else {}),
        **({'max_cost_usd':max_cost} if max_cost not in ('0','0.0') else {}),
    )


@email_app.command("inbox", epilog="Example:  co email inbox --unread -n 20")
def email_inbox(
    last: int = typer.Option(
        10,
        "--last",
        "-n",
        min=1,
        max=1000,
        help="How many received emails to show in this page (1-1000)",
    ),
    offset: int = typer.Option(
        0,
        "--offset",
        min=0,
        help="Skip this many newer emails",
    ),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only unread emails"),
    address: str = typer.Option(
        None,
        "--address",
        "-a",
        help="Only mail delivered to this address (default: every address you can read)",
    ),
):
    """List recent received emails, across every address this account can read. Read-only."""
    from .commands.email_commands import handle_email_inbox
    handle_email_inbox(last=last, offset=offset, unread=unread, address=address)


@email_app.command("read", epilog="Example:  co email read 3")
def email_read(
    email_id: str = typer.Argument(..., help="Email # from the inbox list"),
    mark_read: bool = typer.Option(False, "--mark-read", help="Mark the email as read after showing it"),
):
    """Show one email's body without changing its unread state. Read-only unless --mark-read."""
    from .commands.email_commands import handle_email_read
    handle_email_read(email_id, mark_read=mark_read)


@email_app.command("attachments", epilog="Example:  co email attachments 123")
def email_attachments(
    email_id: str = typer.Argument(..., help="Email ID from inbox or sent"),
    sent: bool = typer.Option(False, "--sent", help="Use the sent mailbox"),
):
    """Read-only. List attachment IDs, names, types and sizes."""
    from .commands.email_commands import handle_email_attachments
    handle_email_attachments(email_id, sent)


@email_app.command("download", epilog="Example:  co email download 123 456 --to ./orders")
def email_download(
    email_id: str = typer.Argument(..., help="Email ID"),
    attachment_id: str = typer.Argument(..., help="ID from co email attachments"),
    to: str = typer.Option(".", "--to", help="Output directory; existing files are never overwritten"),
    sent: bool = typer.Option(False, "--sent", help="Use the sent mailbox"),
):
    """Writes one attachment to a new file after checking its SHA256 checksum."""
    from .commands.email_commands import handle_email_download
    handle_email_download(email_id, attachment_id, to, sent)


@email_app.command("attachment-text", epilog="Example:  co email attachment-text 123 456 --to ./orders")
def email_attachment_text(
    email_id: str = typer.Argument(..., help="Email ID"),
    attachment_id: str = typer.Argument(..., help="Attachment ID"),
    to: str = typer.Option(".", "--to", help="Directory to keep the original file"),
    sent: bool = typer.Option(False, "--sent", help="Use the sent mailbox"),
):
    """Writes the original file, then prints extractable text or reports that manual review is needed."""
    from .commands.email_commands import _require_auth
    from ..useful_tools.email_attachments import read_email_attachment
    _require_auth()
    result = read_email_attachment(email_id, attachment_id, to, sent)
    print(result.get("text") or result.get("error"))
    if not result["readable"]:
        raise typer.Exit(1)


@email_app.command("raw", epilog="Example:  co email raw 123 --output ./original.eml")
def email_raw(
    email_id: str = typer.Argument(..., help="Received email ID"),
    output: str = typer.Option(..., "--output", help="New .eml file to write"),
):
    """Writes the retained original email, including its attachments, to a new .eml file."""
    from .commands.email_commands import _require_auth
    from ..useful_tools.email_attachments import download_raw_email
    _require_auth()
    print(download_raw_email(email_id, output))


sent_app = _typer_app(
    help="List and read emails the agent has sent. Read-only.",
    epilog="Example:  co email sent --to you@example.com",
)
email_app.add_typer(sent_app, name="sent")


@sent_app.callback(invoke_without_command=True)
def email_sent(
    ctx: typer.Context,
    last: int = typer.Option(10, "--last", "-n", min=1, max=1000, help="How many emails to show"),
    to: str = typer.Option(None, "--to", help="Only emails sent to this address"),
):
    """With no subcommand, list recent sent emails."""
    if ctx.invoked_subcommand is None:
        from .commands.email_commands import handle_email_sent
        handle_email_sent(last=last, to=to)


@sent_app.command("read", epilog="Example:  co email sent read 2")
def email_sent_read(email_id: str = typer.Argument(..., help="Email # from the sent list")):
    """Show one sent email's body. Read-only."""
    from .commands.email_commands import handle_email_sent_read
    handle_email_sent_read(email_id)


@email_app.command("search", epilog='Example:  co email search "launch" --last 100 --json')
def email_search(
    query: str = typer.Argument(..., help="Text to find in sender, recipient, subject or body"),
    last: int = typer.Option(100,"--last","-n",min=1,max=1000,help="Search this many received messages in the selected page"),
    offset: int = typer.Option(0,"--offset",min=0,help="Skip newer messages before searching"),
    json_output: bool = typer.Option(False,"--json",help="Print matches and searched page scope as JSON"),
):
    """Search a page of received mail without changing it. Read-only; use --offset for older pages."""
    from .commands.email_workflows import handle_email_search
    handle_email_search(query,last=last,offset=offset,json_output=json_output)


@email_app.command("mark-read", epilog="Example:  co email mark-read 3 4")
def email_mark_read(email_ids: List[str] = typer.Argument(...,help="Message IDs from co email inbox")):
    """Changes received messages to read on the server, shared with the web client."""
    from .commands.email_workflows import handle_email_mark
    handle_email_mark(email_ids)


@email_app.command("mark-unread", epilog="Example:  co email mark-unread 3")
def email_mark_unread(email_ids: List[str] = typer.Argument(...,help="Message IDs from co email inbox")):
    """Changes received messages back to unread on the server."""
    from .commands.email_workflows import handle_email_mark
    handle_email_mark(email_ids,unread=True)


@email_app.command("reply", epilog='Example:  co email reply 3 "Thanks for the update."')
def email_reply(
    email_id: str = typer.Argument(...,help="Received message ID from co email inbox"),
    message: str = typer.Argument(...,help="Your plain-text reply"),
    attach: Optional[list[str]] = typer.Option(None,"--attach",help="Attach a local file; repeat for more files"),
    from_address: Optional[str] = typer.Option(None,"--from",help="Owned or granted sender address"),
    idempotency_key: Optional[str] = typer.Option(None,"--idempotency-key",help="Reuse this key after a failed send"),
    max_cost: str = typer.Option('0','--max-cost',help='Maximum USD fee for this reply; 0 uses included sends only'),
):
    """Sends a reply immediately with a Re: subject and quoted original. Does not add threading headers."""
    from .commands.email_workflows import handle_email_reply
    handle_email_reply(email_id,message,from_address=from_address,idempotency_key=idempotency_key,
        **({'max_cost_usd':max_cost} if max_cost not in ('0','0.0') else {}),
        **({'attachments':attach} if attach else {}))


@email_app.command("forward", epilog='Example:  co email forward 3 you@example.com "For your review."')
def email_forward(
    email_id: str = typer.Argument(...,help="Received message ID from co email inbox"),
    to: str = typer.Argument(...,help="Recipient address"),
    message: str = typer.Argument('',help="Optional note above the forwarded message"),
    attach: Optional[list[str]] = typer.Option(None,"--attach",help="Attach a local file; repeat for more files"),
    from_address: Optional[str] = typer.Option(None,"--from",help="Owned or granted sender address"),
    idempotency_key: Optional[str] = typer.Option(None,"--idempotency-key",help="Reuse this key after a failed send"),
    max_cost: str = typer.Option('0','--max-cost',help='Maximum USD fee for this forward; 0 uses included sends only'),
    without_attachments: bool = typer.Option(False,'--without-attachments',help='Omit the original attachments'),
):
    """Sends the original message and your note to another address immediately. Includes the original attachments."""
    from .commands.email_workflows import handle_email_reply
    handle_email_reply(email_id,message,to=to,from_address=from_address,idempotency_key=idempotency_key,
        **({'max_cost_usd':max_cost} if max_cost not in ('0','0.0') else {}),
        **({'attachments':attach} if attach else {}),
        **({'include_attachments':False} if without_attachments else {}))


@email_app.command('status',epilog='Example:  co email status <send-id>  |  co email status <send-id> --json')
def email_send_status(send_id: str = typer.Argument(...,help='Send ID/idempotency key printed by a send attempt'),
                      json_output: bool = typer.Option(False,'--json',help='Print delivery and charge status as JSON')):
    """Read-only for mail: shows delivery and charge status; releases expired holds. Does not resend or make a new charge."""
    from .commands.email_workflows import handle_email_send_status
    handle_email_send_status(send_id,json_output)


@email_app.command("tier", epilog="Example:  co email tier --json")
def email_tier(json_output: bool = typer.Option(False,"--json",help="Print plan, sender and quota as JSON")):
    """Show the current mailbox address, plan and monthly send allowance. Read-only."""
    from .commands.email_workflows import handle_email_tier
    handle_email_tier(json_output=json_output)


@email_app.command("addresses", epilog="Example:  co email addresses")
def email_addresses():
    """List every email address this account owns, marking the default sender. Read-only."""
    from .commands.email_commands import handle_email_addresses
    handle_email_addresses()


@email_app.command("change", epilog="Example:  co email change you@mail.openonion.ai --domain steadmail.com  |  co email change you@mail.openonion.ai --name new-name --buy")
def email_change(
    address: str = typer.Argument(...,help="Owned address from co email addresses"),
    name: Optional[str] = typer.Option(None,"--name",help="New local part before @"),
    domain: Optional[str] = typer.Option(None,"--domain",help="New hosted domain from co email domains"),
    buy: bool = typer.Option(False,"--buy",help="Apply the change and deduct its one-time price"),
):
    """Preview an address rename or domain change. Read-only; --buy Charges credits and Changes the address."""
    from .commands.email_workflows import handle_email_change
    handle_email_change(address,name=name,domain=domain,buy=buy)


@email_app.command("quota", epilog="Example:  co email quota  |  co email quota --buy --idempotency-key <unique-key>")
def email_quota(
    buy: bool = typer.Option(False,"--buy",help="Buy one monthly send increment at the current plan's price"),
    idempotency_key: Optional[str] = typer.Option(None,"--idempotency-key",help="Required with --buy; reuse the same key when retrying"),
    json_output: bool = typer.Option(False,"--json",help="Print quota or purchase result as JSON"),
):
    """Show quota and increment pricing. Read-only; --buy Charges credits for one increment."""
    from .commands.email_workflows import handle_email_quota
    handle_email_quota(buy=buy,idempotency_key=idempotency_key,json_output=json_output)


@email_app.command("delete-history", epilog="Example:  co email delete-history you@mail.openonion.ai  |  co email delete-history you@mail.openonion.ai --yes")
def email_delete_history(
    address: str = typer.Argument(...,help="An owned mailbox address"),
    include_sent: bool = typer.Option(False,"--include-sent",help="Also delete sent logs for this address; affects send-usage counts"),
    yes: bool = typer.Option(False,"--yes",help="Apply permanent history deletion; default only previews"),
):
    """Preview history removal for one address. --yes Deletes received mail and optionally sent logs; keeps the address."""
    from .commands.email_workflows import handle_email_delete_history
    handle_email_delete_history(address,include_sent=include_sent,yes=yes)


email_transfer_app = _typer_app(help="Move one owned address and its mail with both accounts' signatures. Creates signed files; complete --yes Changes mailbox ownership.", epilog="Example:  co email transfer prepare you@mail.openonion.ai --to <public-key> --out request.json")
email_app.add_typer(email_transfer_app,name="transfer")


@email_transfer_app.command("prepare",epilog="Example:  co email transfer prepare you@mail.openonion.ai --to <public-key> --out request.json")
def email_transfer_prepare(
    address: str = typer.Argument(...,help="Purchased address to move, including its received and sent history"),
    to: str = typer.Option(...,"--to",help="Recipient's full 0x public key"),
    destination: Path = typer.Option(...,"--out",help="New request file; never overwrites an existing file"),
):
    """Writes a five-minute transfer request signed by the selected owner identity. No mailbox move yet."""
    from .commands.email_transfer import run,prepare
    run(prepare,address,to,destination)


@email_transfer_app.command("accept",epilog="Example:  co email transfer accept request.json --out approval.json")
def email_transfer_accept(
    source: Path = typer.Argument(...,help="Request file produced by the owner"),
    destination: Path = typer.Option(...,"--out",help="New approval file signed by the selected recipient identity"),
):
    """Writes the recipient's signed acceptance of the address and all existing mail. No mailbox move yet."""
    from .commands.email_transfer import run,accept
    run(accept,source,destination)


@email_transfer_app.command("complete",epilog="Example:  co email transfer complete approval.json  |  co email transfer complete approval.json --yes")
def email_transfer_complete(
    source: Path = typer.Argument(...,help="Approval file with both accounts' five-minute signatures"),
    yes: bool = typer.Option(False,"--yes",help="Move the address and its mail now; default previews"),
):
    """Validate both signatures and preview a transfer. --yes Changes ownership of the address and its mail."""
    from .commands.email_transfer import run,complete
    run(complete,source,yes=yes)


@email_app.command("domains", epilog="Example:  co email domains")
def email_domains():
    """List hosted mailbox domains and address prices. Read-only."""
    from .commands.email_commands import handle_email_domains
    handle_email_domains()


@email_app.command("setup", epilog="Example:  co email setup iron.share --domain steadmail.com  |  co email setup iron.share --domain steadmail.com --buy  |  co email setup iron.share --domain steadmail.com --buy --default")
def email_setup(
    alias: str = typer.Argument(..., help="Mailbox name before @, e.g. iron.share"),
    domain: str = typer.Option("mail.openonion.ai", "--domain", "-d", help="Hosted domain from co email domains"),
    buy: bool = typer.Option(False, "--buy", help="Add the address (charges the one-time price from credits)"),
    make_default: bool = typer.Option(False, "--default", help="With --buy, also make the new address the default sender; without it the default stays as it is"),
):
    """Set up another mailbox on this account. Shows price; --buy Charges credits."""
    from .commands.email_commands import handle_email_setup
    handle_email_setup(alias, domain=domain, buy=buy, make_default=make_default)


@email_app.command("default", epilog="Examples:  co email default 1  |  co email default ellis@mail.openonion.ai  |  co email default 0x1234567890@mail.openonion.ai")
def email_default(
    address: str = typer.Argument(..., help="Row number N = the Nth address co email addresses lists right now (its # column; same order in script output), or an address as it prints it, including the 0x… one derived from your key"),
):
    """Choose which of your addresses is the default sender. Changes your account's default."""
    from .commands.email_commands import handle_email_default
    handle_email_default(address)


@email_app.command("name", epilog="Examples:  co email name ellis  |  co email name ellis --buy  |  co email name ellis --buy --default")
def email_name(
    name: str = typer.Argument(..., help="Desired name, e.g. 'ellis' → ellis@mail.openonion.ai"),
    buy: bool = typer.Option(False, "--buy", help="Claim it (deducts the price from your credits)"),
    make_default: bool = typer.Option(False, "--default", help="With --buy, also make the name the default sender; without it the default stays as it is"),
):
    """Check a custom email name's availability, or --buy to claim it. Read-only; --buy Charges your credits."""
    from .commands.email_commands import handle_email_name
    handle_email_name(name, buy=buy, make_default=make_default)


@email_app.command("share", epilog="Examples:  co email share you@mail.openonion.ai --with teammate@example.com --can send,read  |  co email share --list")
def email_share(
    address: Optional[str] = typer.Argument(None, help="One of your addresses (omit with --list)"),
    with_: Optional[str] = typer.Option(None, "--with", help="Grantee: public key or one of their addresses"),
    can: Optional[str] = typer.Option(None, "--can", help="Comma-separated capabilities: send,read"),
    list_: bool = typer.Option(False, "--list", help="Show what you've shared, and what's shared with you"),
):
    """Let another account send and/or read as one of your addresses, without moving it. Changes who can use it; --list is Read-only."""
    from .commands.email_commands import handle_email_share
    handle_email_share(address, with_=with_, can=can, list_=list_)


@email_app.command("unshare", epilog="Example:  co email unshare you@mail.openonion.ai --with teammate@example.com")
def email_unshare(
    address: str = typer.Argument(..., help="One of your addresses"),
    with_: str = typer.Option(..., "--with", help="Grantee to revoke: public key or one of their addresses"),
):
    """Stop sharing one of your addresses with another account. Removes their access; your address and keys stay the same."""
    from .commands.email_commands import handle_email_unshare
    handle_email_unshare(address, with_=with_)


@email_app.command("upgrade", epilog="Example:  co email upgrade plus --keep-address")
def email_upgrade(
    tier: str = typer.Argument(..., help="Tier: plus or pro"),
    domain: Optional[str] = typer.Option(None, "--domain", "-d", help="Sending domain (plus/pro)"),
    alias: Optional[str] = typer.Option(None, "--alias", "-a", help="Mailbox alias, e.g. 'ellis'"),
    keep_address: bool = typer.Option(
        False,
        "--keep-address",
        help="Increase quota while preserving an existing @mail.openonion.ai address (plus only)",
    ),
):
    """Upgrade email tier. Charges: deducts the monthly price from your credits."""
    from .commands.email_commands import handle_email_upgrade
    handle_email_upgrade(tier, domain=domain, alias=alias, keep_address=keep_address)


# One command, not a group: a group callback with positional arguments would
# swallow "list" as the address ('co transfer list' parses the group args
# first), so the listing mode is the literal address "list" instead.
@app.command("transfer", epilog='Example:  co transfer 0xabc... 5.00 --memo "May invoice"  |  co transfer list --sent')
def transfer(
    address: str = typer.Argument(..., help="Recipient 0x… address, or 'list' for your transfer history"),
    amount: Optional[float] = typer.Argument(None, help="Amount in USD credits, e.g. 5.00"),
    memo: Optional[str] = typer.Option(None, "--memo", help="Note stored with the transfer"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Send without the interactive confirmation"),
    sent: bool = typer.Option(False, "--sent", help="With list: only transfers you sent"),
    received: bool = typer.Option(False, "--received", help="With list: only transfers you received"),
    last: int = typer.Option(50, "--last", "-n", help="With list: how many to show"),
):
    """Send credits to another agent address, or list transfers. Sends irreversibly from your balance, confirming first unless --yes; list is Read-only."""
    from .commands.transfer_commands import handle_transfer_list, handle_transfer_send
    if address == "list":
        handle_transfer_list(sent=sent, received=received, last=last)
    else:
        handle_transfer_send(address, amount, memo=memo, yes=yes)


# Telegram command group. The bot is the user's own (@BotFather), so the token
# lives in their keys.env -- no OpenOnion credential and nothing billed.
telegram_app = _typer_app(
    help="Telegram bot: send, plus experimental listen, receive and reply. Sends as your bot.",
    epilog='Example:  co telegram send -1001234567890 "Hello"  |  co telegram check  |  co telegram receive -t 60')
# send has shipped since 1.7.0; the inbox verbs (#1671) have not met a live bot yet.
app.add_typer(telegram_app, name="telegram",
              short_help="Telegram bot: send, plus experimental listen, receive and reply.")


# NegativeIds: a Telegram group is `-100123`, and `send -100123 hi` was
# "No such option: -1".
@telegram_app.command("send", cls=NegativeIds,
                      epilog='Example:  co telegram send -1001234567890 "Hello"  |  co telegram send @mychannel "Hello"')
def telegram_send(
    chat: str = typer.Argument(..., help="Chat id, or @channelname for a channel"),
    message: str = typer.Argument(..., help="The text to send"),
):
    """Send a Telegram message. Sends it as your bot."""
    from .commands.telegram_commands import handle_telegram_send
    handle_telegram_send(chat, message)


# The ids each provider's help examples use: (chat, message).
_INBOX_IDS = {
    "feishu": ("oc_5ce6d572455d361153b7cb51da133945", "om_dc13264520392913993dd051dba21dcf"),
    "lark": ("oc_5ce6d572455d361153b7cb51da133945", "om_dc13264520392913993dd051dba21dcf"),
    "whatsapp": ("61412345678@s.whatsapp.net", "3EB0C127D8F1A2B4E5F6"),
    "telegram": ("-1001234567890", "-1001234567890.42"),  # "<chat>.<message_id>"
    "discord": ("1180123456789012345", "1180123987654321098"),
    "slack": ("C0123456789", "C0123456789:1727500000.123456"),  # "<channel>:<ts>"
    "github": ("openonion/connectonion#2147",
               "github.com:openonion/connectonion:issue:2161234567:4f1c2a9be07d35c86a10"),
    # A chat.guid has semicolons, so the example carries its shell quotes.
    "imessage": ('"iMessage;-;+61412345678"', "8F1C2A3B-4D5E-4F60-9A7B-1C2D3E4F5A6B"),
}


# Inbox providers: feishu, lark, whatsapp, telegram, discord, slack, github, imessage. One directory per provider under
# ~/.co/inbox/, the same nine verbs on each. The tool knows nothing about
# agents; anything that can read a file consumes it (DD-063).
# What `send` takes as its first argument where it is more than a chat id.
_SEND_TO = {
    "feishu": "Who: a chat id (oc_…), a user id (ou_…, on_…), an email, a +phone, a saved contact or a group name",
    "lark": "Who: a chat id (oc_…), a user id (ou_…, on_…), an email, a +phone, a saved contact or a group name",
    "whatsapp": "Chat id, a saved contact name, a group's name, or a phone number with its country code",
    "imessage": "A chat id from `co imessage chats` (quote it: it has semicolons), or a phone number "
                "with its country code or an email on iMessage",
}
_SEND_EXAMPLES = {
    "feishu": 'co feishu send alex@example.com "Hello"  |  co feishu send "Ops Room" "Deploy done"  |  '
              'co feishu send Alex "On my way"  |  echo "Hello" | co feishu send oc_5ce6d572455d361153b7cb51da133945',
    "lark": 'co lark send alex@example.com "Hello"  |  co lark send "Ops Room" "Deploy done"  |  '
            'co lark send Alex "On my way"  |  echo "Hello" | co lark send oc_5ce6d572455d361153b7cb51da133945',
    "whatsapp": 'co whatsapp send 61412345678@s.whatsapp.net "Hello"  |  co whatsapp send "Alex Example" "Hello"  |  '
                'co whatsapp send +61412345678 "Hello"  |  echo "Hello" | co whatsapp send 61412345678@s.whatsapp.net',
    "imessage": 'co imessage send +61412345678 "Hello"  |  co imessage send alex@example.com "Hello"  |  '
                'co imessage send "iMessage;+;chat123456789" "Lunch?"  |  echo "Hello" | co imessage send +61412345678',
}


def _inbox_group(name: str, help_text: str, *, group: Optional[typer.Typer] = None,
                 with_send: bool = True, writes: bool = False, media: bool = False,
                 read_only: bool = False) -> typer.Typer:
    """The inbox verbs on a fresh group, or on an existing one that already has
    its own `send`: `co telegram send` shipped first, and its output is part of
    its contract, so Telegram gains the other verbs beside it.

    `writes`: the provider implements edit, delete and react. Only WhatsApp
    does; elsewhere the verbs stay (one set of verbs everywhere) but their help
    says they refuse, instead of promising an id they never print.

    `media`: the provider sends pictures and files. Elsewhere --image and
    --file stay, and their help says they are refused.

    `read_only`: a source nothing may be posted to (GitHub). It gets the verbs
    that read and empty the local queue, and no send, reply, edit, delete or
    react; its consume keeps the command's output on this machine."""
    co, chat, msg = f"co {name}", *_INBOX_IDS[name]
    brand = {"github": "GitHub", "imessage": "iMessage"}.get(name, name.capitalize())
    with_send = with_send and not read_only
    not_here = "" if media else f" Not supported on {brand} yet; commands using this option fail and nothing is sent."
    group = group if group is not None else _typer_app(
        help=help_text,
        epilog=('Example:  co discord setup  |  co discord server list  |  co discord channel list 123'
                if name == "discord" else f'Example:  {co} check  |  {co} receive -t 60  |  {co} done {msg}'
                if read_only else f'Example:  {co} check  |  {co} receive -t 60  |  {co} reply {msg} "On it"'))
    short = msg if "." in msg[-6:] else msg[-6:]      # the end of an id is enough, a dot aside
    def refuses(what: str) -> Optional[str]:
        return None if writes else (f"{what} Not implemented for {brand} yet: it refuses, "
                                    "names the API endpoint that would do it, and sends nothing. Read-only.")

    if name == "whatsapp":
        @group.command("listen", epilog=f"Example:  {co} listen  |  {co} listen --phone +61412345678  |  {co} listen --transcribe")
        def _listen(raw: bool = typer.Option(False, "--raw", help="Also save each message's full raw WhatsApp data in inbox.jsonl"),
                    transcribe: bool = typer.Option(False, "--transcribe",
                                                    help="Turn each voice note into text as it arrives, so an agent can "
                                                         "answer it. Calls a model for every voice note, which costs "
                                                         "credits; off unless set"),
                    restart: bool = typer.Option(False, "--restart",
                                                 help="Stop the running listener and start a new one in the background, "
                                                      "using the co installed now"),
                    phone: str = typer.Option("", "--phone",
                                              help="Link by code instead of QR: the bot's number with its country code. "
                                                   "Prints an 8-character code to type on that phone under Linked devices "
                                                   "> Link with phone number instead; it lasts minutes and can be sent as text")):
            """Hold the connection; write every message to the inbox. Ctrl-C stops. Runs in the foreground and writes to ~/.co/inbox/. Links this device by QR, or by code with --phone."""
            from .commands.listen_commands import errors, handle_listen
            digits = ""
            if phone:
                from ..inbox.whatsapp_contacts import phone_digits
                if restart:
                    errors.print("--phone shows its code in the foreground; run it without --restart", style="red")
                    raise typer.Exit(2)
                try:
                    digits = phone_digits(phone)
                except ValueError as exc:
                    errors.print(str(exc), style="red")
                    raise typer.Exit(2)
            handle_listen(name, raw=raw, restart=restart, phone=digits, transcribe=transcribe)
    else:
        @group.command("listen", epilog=f"Example:  {co} listen  |  {co} listen --raw")
        def _listen(raw: bool = typer.Option(False, "--raw", help="Keep the provider payload in inbox.jsonl"),
                    restart: bool = typer.Option(False, "--restart",
                                                 help="Stop the running listener and start a new one in the background, "
                                                      "on the installed code")):
            """Hold the connection; write every message to the inbox. Ctrl-C stops. Runs in the foreground and writes to ~/.co/inbox/."""
            from .commands.listen_commands import handle_listen
            handle_listen(name, raw=raw, restart=restart)
        if read_only:
            _listen.__doc__ = (f"Poll what {co} watches and write each new item to the local inbox. Ctrl-C stops. "
                               f"Read-only on {brand}; runs in the foreground and writes ~/.co/inbox/{name}.")

    @group.command("receive", epilog=f"Example:  {co} receive -t 60  |  {co} receive -t 0 --no-start  |  {co} receive --context 5")
    def _receive(
        timeout: Optional[float] = typer.Option(None, "--timeout", "-t", help="Seconds to wait; 0 looks once. Exit 124 if none."),
        no_start: bool = typer.Option(False, "--no-start", help="Do not start a background listener"),
        context: int = typer.Option(0, "--context", min=0, max=200, metavar="N",
                                    help="Also include the N turns before it in that chat"),
    ):
        """Print the next message as one JSON line, taking it from the queue. Changes the queue; starts a background listener unless --no-start."""
        from .commands.listen_commands import handle_receive
        handle_receive(name, timeout=timeout, start=not no_start, context=context)

    def _send(
        chat: str = typer.Argument(..., help=_SEND_TO.get(name, "Chat id")),
        text: Optional[str] = typer.Argument(None, help="The text; omitted means stdin"),
        reply_to: Optional[str] = typer.Option(None, "--reply-to", help="Message id to reply to"),
        plain: bool = typer.Option(False, "--plain", help="Send the text as typed, without reading it as Markdown"),
        image: Optional[str] = typer.Option(None, "--image", metavar="PATH",
                                            help="Send a picture (JPEG, PNG, WebP, up to 16 MB); the text becomes its optional caption." + not_here),
        file: Optional[str] = typer.Option(None, "--file", metavar="PATH",
                                           help="Send any file as a document (up to 100 MB); the text becomes its optional caption." + not_here),
        mention: Optional[List[str]] = typer.Option(None, "--mention", metavar="WHO",
                                                    help="WhatsApp: @mention someone in a group so they are notified: a phone number with its country code, a chat id or a saved contact name. Repeatable." + ("" if name == "whatsapp" else " Not supported here; refuses and sends nothing.")),
    ):
        """Send text, or a picture or file, to a chat. Prints the new message id. Sends a message to the chat."""
        from .commands.listen_commands import handle_send
        handle_send(name, chat, text, reply_to=reply_to, plain=plain, image=image, file=file, **({"mentions": mention} if mention else {}))

    if name == "discord":
        _send.__doc__ = ("Sends text immediately as the linked personal account or, if unlinked, the bot. "
                         "Check identity with co discord check. For a bot preview use co discord channel send.")
    if with_send:
        group.command("send", cls=NegativeIds,
                      epilog="Example:  " + _SEND_EXAMPLES.get(
                          name, f'{co} send {chat} "Hello"  |  echo "Hello" | {co} send {chat}  |  '
                                f'{co} send {chat} "Thanks" --reply-to {msg}'))(_send)

    # Every verb that takes a chat or message id parses with NegativeIds:
    # Telegram ids start with "-" for groups and channels.
    discord_reply = ("Sends a text reply immediately as the linked personal account or, if unlinked, "
                     "the bot. Check identity with co discord check. Prints the new message ID.")
    def _reply(
        message_id: str = typer.Argument(..., help="Id of a received message; its last 4 or more characters are enough"),
        text: Optional[str] = typer.Argument(None, help="The text; omitted means stdin"),
        again: bool = typer.Option(False, "--again", help="Reply even if this message was already answered"),
        plain: bool = typer.Option(False, "--plain", help="Send the text as typed, without reading it as Markdown"),
        image: Optional[str] = typer.Option(None, "--image", metavar="PATH",
                                            help="Answer with a picture (JPEG, PNG, WebP, up to 16 MB); the text becomes its optional caption." + not_here),
        file: Optional[str] = typer.Option(None, "--file", metavar="PATH",
                                           help="Answer with any file as a document (up to 100 MB); the text becomes its optional caption." + not_here),
        mention: Optional[List[str]] = typer.Option(None, "--mention", metavar="WHO",
                                                    help="WhatsApp: @mention someone in a group so they are notified: a phone number with its country code, a chat id or a saved contact name. Repeatable." + ("" if name == "whatsapp" else " Not supported here; refuses and sends nothing.")),
    ):
        """Reply to a received message, in the chat it came from. Prints the new message id. Sends a message to that chat."""
        from .commands.listen_commands import handle_reply
        handle_reply(name, message_id, text, again=again, plain=plain, image=image, file=file, **({"mentions": mention} if mention else {}))

    if not read_only:
        group.command("reply", cls=NegativeIds, help=discord_reply if name == "discord" else None,
                      epilog=f'Example:  {co} reply {msg} "On it"  |  {co} reply {short} "One more thing" --again')(_reply)

    if name == "discord":
        from .commands import discord_admin, discord_local, discord_backfill
        discord_local.register(group)
        discord_backfill.register(group)
        discord_admin.register(group)
    elif not read_only:  # nothing is posted to a read-only source, so nothing to edit, delete or react to
        @group.command("edit", cls=NegativeIds, help=refuses("Edit a message this account sent."),
                       epilog=f'Example:  {co} edit {msg} "Fixed typo"  |  echo "Fixed typo" | {co} edit {msg}')
        def _edit(
            message_id: str = typer.Argument(..., help="Id of a message this account sent; its last 4 or more characters are enough"),
            text: Optional[str] = typer.Argument(None, help="The new text; omitted means stdin"),
            plain: bool = typer.Option(False, "--plain", help="Send the text as typed, without reading it as Markdown"),
        ):
            """Replace the text of a message this account sent. Prints the edit's id. Changes it for everyone in the chat."""
            from .commands.listen_commands import handle_edit
            handle_edit(name, message_id, text, plain=plain)

        @group.command("delete", cls=NegativeIds, help=refuses("Delete a message for everyone."), epilog=f"Example:  {co} delete {msg}")
        def _delete(message_id: str = typer.Argument(..., help="Id of a message to delete for everyone; its last 4 or more characters are enough")):
            """Delete a message for everyone. Prints the deletion's id. Deletes it from the chat."""
            from .commands.listen_commands import handle_delete
            handle_delete(name, message_id)

        @group.command("react", cls=NegativeIds, help=refuses("React to a message with an emoji."),
                       epilog=f'Example:  {co} react {msg} "👍"  |  {co} react {msg} ""')
        def _react(
            message_id: str = typer.Argument(..., help="Id of any message, received or sent; its last 4 or more characters are enough"),
            emoji: str = typer.Argument(..., help='The emoji; "" removes our reaction'),
        ):
            """React to a message, anyone's. Prints the reaction's id. Sends a reaction; "" removes ours."""
            from .commands.listen_commands import handle_react
            handle_react(name, message_id, emoji)

    @group.command("done", cls=NegativeIds, epilog=f"Example:  {co} done {msg}" + (f"  |  {co} done {short}" if short != msg else ""))
    def _done(message_id: str = typer.Argument(..., help="Id of a taken message; its last 4 or more characters are enough")):
        """Mark a message you took with `receive` as handled without replying; otherwise it returns to the queue after an hour. Changes the local queue; sends nothing."""
        from .commands.listen_commands import handle_done
        handle_done(name, message_id)

    @group.command("check", epilog=f"Example:  {co} check")
    def _check():
        """Check this inbox is set up and working: credentials, connection, background listener, unread count. Exits 3 on a problem. Changes nothing in the chat or the queue."""
        from .commands.listen_commands import handle_check
        handle_check(name)

    @group.command("ls", epilog=f"Example:  {co} ls")
    def _ls():
        """List unread messages (id, chat, sender, text) without taking them from the queue. Changes nothing in the chat; a broken queue file is moved to a quarantine folder."""
        from .commands.listen_commands import handle_ls
        handle_ls(name)

    discord_chats = ("Read-only local conversations. Identifies direct, group-dm, server and bot-dm chats. "
                     "Unclassified or older messages can appear as unknown.")
    @group.command("chats", help=discord_chats if name == "discord" else None, epilog=f"Example:  {co} chats")
    def _chats():
        """List the chats this inbox has seen: chat id, group or direct, message count, how many were addressed to the bot, last activity. Read-only."""
        from .commands.listen_commands import handle_chats
        handle_chats(name)

    @group.command("log", epilog=f"Example:  {co} log -f  |  {co} log --chat {chat} --since 7d  |  {co} log -n 20")
    def _log(
        follow: bool = typer.Option(False, "--follow", "-f", help="Keep printing new messages"),
        chat: Optional[str] = typer.Option(None, "--chat", help="Only this conversation; ids come from `chats`"),
        sender: Optional[str] = typer.Option(None, "--sender", help="Only this sender, by id or name"),
        since: Optional[str] = typer.Option(None, "--since", metavar="30d|2026-06-01",
                                            help="Only what arrived in this window"),
        last: Optional[int] = typer.Option(None, "--last", "-n", min=1,
                                           help="Keep only the most recent N"),
    ):
        """Every message ever received, one JSON line each; with a filter, what this account sent is included too, marked from_me. Changes nothing in the chat or the queue."""
        from .commands.listen_commands import handle_log
        handle_log(name, follow=follow, chat=chat, sender=sender, since=since, last=last)

    # `consume`, not `serve`. Nothing here serves anything — it takes messages
    # off a queue and hands each to a command, which is what DD-063 calls a
    # consumer throughout, and what `lark-cli event consume` calls it too. A
    # verb an agent can guess is worth more than one it has to be told.
    @group.command("consume", context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
                   epilog=(f"Example:  {co} consume --once cat  |  {co} consume ./route-event.sh  |  "
                           f"{co} consume --workers 4 python3 triage.py" if read_only else
                           f"Example:  {co} consume python3 bot.py  |  {co} consume --once ./answer.sh  |  "
                           f"{co} consume --workers 4 --context 5 python3 bot.py"))
    def _consume(
        command: List[str] = typer.Argument(..., help=(
            "Command run per message: the message's JSON on stdin; its stdout is printed here" if read_only
            else "Command run per message: message on stdin, reply on stdout")),
        once: bool = typer.Option(False, "--once", help="Handle one message and exit"),
        no_reply: bool = typer.Option(False, "--no-reply", help=(
            "Always on here: nothing is ever posted back" if read_only else
            "Print the command's stdout here instead of sending it as the reply; the chat sees nothing")),
        workers: int = typer.Option(1, "--workers", min=1,
                                    help="Conversations to answer at once (default 1, one after another)"),
        context: int = typer.Option(0, "--context", min=0, max=200, metavar="N",
                                    help="Also give the command the N turns before each message"),
    ):
        """Answer incoming messages with your own program: for each one, run COMMAND with the message on stdin and send its stdout as the reply (with --no-reply, print it here). Runs until Ctrl-C, or for one message with --once."""
        from .commands.listen_commands import handle_consume
        handle_consume(name, command, once=once, workers=workers, context=context, no_reply=no_reply)

    if read_only:
        _consume.__doc__ = (f"Hand each queued {brand} record to your own program: JSON on stdin, "
                            "its stdout printed here, never posted back. Changes the local queue only; "
                            "a non-zero exit leaves the record to come back in an hour. Runs until Ctrl-C, "
                            "or for one record with --once.")
    return group


def _people_verbs(group: typer.Typer, name: str) -> typer.Typer:
    """Find who to send to on Feishu or Lark: a person by email or phone, the
    groups the bot is in, and names saved for either (#3000)."""
    co, brand = f"co {name}", name.capitalize()

    @group.command("lookup", epilog=f"Example:  {co} lookup alex@example.com  |  {co} lookup +61412345678")
    def _lookup(who: str = typer.Argument(..., help="An email, or a phone number with its +country code")):
        """Find a person by email or phone: prints their user id (on_…), which send takes. Read-only. Needs the scope contact:user.id:readonly; without it, prints the link that grants it."""
        from .commands.lark_commands import handle_lookup
        handle_lookup(name, who)

    @group.command("groups", epilog=f"Example:  {co} groups  |  {co} groups | grep -i ops",
                   help=f"List the groups the bot is in, from {brand} itself: chat id and name. Read-only. "
                        "Unlike `chats`, which lists only where messages arrived. Needs the scope "
                        "im:chat:readonly; without it, prints the link that grants it.")
    def _groups():
        from .commands.lark_commands import handle_groups
        handle_groups(name)

    contacts = _typer_app(
        help=f"Names for people and chats, so `{co} send Alex` works. Kept in this inbox's contacts.json; nothing changes on {brand}.",
        epilog=f'Example:  {co} contacts add Alex alex@example.com  |  {co} contacts ls  |  {co} contacts rm Alex')

    @contacts.command("add", epilog=f'Example:  {co} contacts add Alex alex@example.com  |  '
                                    f'{co} contacts add "Sam Lee" +61412345678  |  {co} contacts add Ops oc_5ce6d572455d361153b7cb51da133945')
    def _contacts_add(
        contact: str = typer.Argument(..., help="The name you will send to"),
        who: str = typer.Argument(..., help="An email, a +phone (looked up once, needs contact:user.id:readonly), or an id: oc_, ou_, on_"),
    ):
        """Save a name for a person or chat; replaces a name already saved. Prints the name and the id it stands for. Writes contacts.json only."""
        from .commands.lark_commands import handle_contacts_add
        handle_contacts_add(name, contact, who)

    @contacts.command("ls", epilog=f"Example:  {co} contacts ls")
    def _contacts_ls():
        """List saved contacts, one name and id per line. Read-only."""
        from .commands.lark_commands import handle_contacts_ls
        handle_contacts_ls(name)

    @contacts.command("rm", epilog=f"Example:  {co} contacts rm Alex")
    def _contacts_rm(contact: str = typer.Argument(..., help="A saved name, from `contacts ls`")):
        """Forget a saved name. Writes contacts.json only; nothing changes on the platform."""
        from .commands.lark_commands import handle_contacts_rm
        handle_contacts_rm(name, contact)

    group.add_typer(contacts, name="contacts")
    return group


app.add_typer(_people_verbs(_inbox_group("feishu", "Feishu bot as an inbox: listen, receive, send, reply, and find who to send to (lookup, groups, contacts). Sends as your bot."), "feishu"), name="feishu")
app.add_typer(_people_verbs(_inbox_group("lark", "Lark (global Feishu) bot as an inbox: listen, receive, send, reply, and find who to send to (lookup, groups, contacts). Sends as your bot."), "lark"), name="lark")
# Discord too: its Gateway client is `websockets`, already a core dependency.
# Experimental: ported in #1674 and tested against fakes only, never a live Gateway.
_discord_app = _inbox_group(
    "discord", "Experimental: Read local Discord messages with inbox, read and search. "
               "Preview a personal DM history import with co discord backfill. "
               "Manage Discord servers with a bot. Start with co discord setup and "
               "co discord server list. Server changes and edit/delete/react preview until --yes. "
               "Inbox send and reply send text immediately as the linked personal account or bot. "
               "Discord forbids automating personal accounts.")


@_discord_app.command("link", epilog="Example:  co discord link --yes  |  co discord link --token --yes  |  "
                                     "pbpaste | co discord link --token --yes")
def _discord_link(
    yes: bool = typer.Option(False, "--yes", "-y", help="Accept the terms-of-service warning without the prompt"),
    token: bool = typer.Option(False, "--token",
                               help="Paste a token instead of scanning a QR: hidden input, or stdin when piped"),
):
    """Experimental: link your own Discord account, so listen, receive, send and reply act as you. Shows a QR for the Discord phone app. Writes the token to ~/.co/inbox/discord/user-session.json (mode 0600). Automating a user account is against Discord's terms and can get it limited or terminated: try a throwaway account first."""
    from .commands.discord_commands import handle_link
    handle_link(yes=yes, token=token)


app.add_typer(_discord_app, name="discord",
              short_help="Experimental: Read local Discord DMs. Manage servers, channels, members and roles with a bot.")
# Slack over Socket Mode: the same outbound-WebSocket shape as Discord, the same
# dependency. Experimental for 1.8.9: tested against fakes, never a live workspace.
# Beside the inbox, four read verbs on Slack's Web API (#2051), for what was said
# before the listener ran or where the bot was never mentioned.
_slack_app = _inbox_group(
    "slack", "Experimental: Slack bot as an inbox (listen, receive, send, reply), and a reader for "
             "the channels it is in (channels, history, thread, search). Setup: co auth slack. Sends as your bot.")
_SLACK_READ = "Read the workspace"
_SLACK_MSG = _INBOX_IDS["slack"][1]


@_slack_app.command("channels", rich_help_panel=_SLACK_READ,
                    epilog="Example:  co slack channels  |  co slack channels --json")
def _slack_channels(json_output: bool = typer.Option(False, "--json", help="One JSON object per line")):
    """List the channels and direct messages the bot is in, from Slack itself: id, name, kind, member count. Read-only. Unlike `chats`, which lists only what the inbox has received."""
    from .commands.slack_commands import handle_channels
    handle_channels(json_output)


@_slack_app.command("history", rich_help_panel=_SLACK_READ,
                    epilog="Example:  co slack history ops -n 20  |  co slack history C0123456789 --json")
def _slack_history(
    channel: str = typer.Argument(..., help="Channel name (ops, or '#ops' quoted) or id (C…, G…, D…), from `co slack channels`"),
    last: int = typer.Option(50, "--last", "-n", min=1, max=1000, help="How many of the latest messages"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """Read a channel's latest messages, oldest first: time, author, text, message id, reply count. Read-only. The bot must be in the channel."""
    from .commands.slack_commands import handle_history
    handle_history(channel, last, json_output)


@_slack_app.command("thread", rich_help_panel=_SLACK_READ,
                    epilog=f"Example:  co slack thread {_SLACK_MSG}  |  co slack thread {_SLACK_MSG} --json")
def _slack_thread(
    message_id: str = typer.Argument(..., help="<channel>:<ts>, as history and search print it"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """Read a message and every reply in its thread, oldest first. Read-only. Answer in it with co slack send <channel> "<text>" --reply-to <id>."""
    from .commands.slack_commands import handle_thread
    handle_thread(message_id, json_output)


@_slack_app.command("search", rich_help_panel=_SLACK_READ,
                    epilog='Example:  co slack search "deploy failed" --in ops --from alice -n 10  |  '
                           'co slack search "invoice" --json')
def _slack_search(
    text: str = typer.Argument(..., help="What to look for; Slack's own modifiers (before:, has:link) work too"),
    where: Optional[str] = typer.Option(None, "--in", help="Only this channel: name (ops) or id"),
    who: Optional[str] = typer.Option(None, "--from", help="Only this author: their Slack handle (alice) or user id"),
    last: int = typer.Option(20, "--last", "-n", min=1, max=100, help="How many matches, newest first"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """Search messages across the workspace, newest first: time, channel, author, text, message id. Read-only. Needs SLACK_USER_TOKEN (xoxp-, scope search:read), which co auth slack adds."""
    from .commands.slack_commands import handle_search
    handle_search(text, where, who, last, json_output)


app.add_typer(_slack_app, name="slack",
              short_help="Experimental: Slack bot as an inbox, and a reader for its channels.")
# iMessage on the Mac co runs on: the local Messages database, read-only, and
# the Messages app through osascript. Experimental: never run against a real
# Apple ID, only a fake chat.db and a fake osascript (#1919).
_imessage_app = _inbox_group(
    "imessage", "Experimental: iMessage on this Mac: read and search your chats (recent, read, search), and an "
                "inbox: listen, receive, send, reply. "
                "Reads the local Messages database (read-only). Sends through the Messages app "
                "as your own Apple ID. macOS only. Setup: Full Disk Access for your terminal, "
                "then co imessage check. Problems? Write to aaron@openonion.ai or open "
                "https://github.com/openonion/connectonion/issues")
_IMESSAGE_READ = "Read the history on this Mac"
_IMESSAGE_WHO = "a phone number, an email, a group's name, or a chat id from `co imessage recent` (quote it: it has semicolons)"


@_imessage_app.command("recent", rich_help_panel=_IMESSAGE_READ,
                       epilog="Example:  co imessage recent  |  co imessage recent -n 50 --json")
def _imessage_recent(
    last: int = typer.Option(20, "--last", "-n", min=1, max=1000, help="How many chats, newest first"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """List your recent iMessage and SMS chats on this Mac, newest first: chat id, direct or group, local time, name, last message. Read-only. Unlike `chats`, which lists only what `listen` received."""
    from .commands.imessage_commands import handle_recent
    handle_recent(last, json_output)


@_imessage_app.command("read", rich_help_panel=_IMESSAGE_READ,
                       epilog='Example:  co imessage read +61412345678  |  co imessage read "Climbing" -n 100  |  '
                              'co imessage read "iMessage;+;chat123456789" --since 7d --json')
def _imessage_read(
    who: str = typer.Argument(..., help="Which chat: " + _IMESSAGE_WHO),
    last: int = typer.Option(30, "--last", "-n", min=1, max=10000, help="How many of the newest messages"),
    since: Optional[str] = typer.Option(None, "--since", metavar="30d|2026-06-01", help="Only messages from this window"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """Show one chat's newest messages, oldest first: local time, sender (me is you), text. Read-only; needs no listener and leaves messages unread in Messages. Exits 1 when no chat, or more than one, fits."""
    from .commands.imessage_commands import handle_read
    handle_read(who, last, since, json_output)


@_imessage_app.command("search", rich_help_panel=_IMESSAGE_READ,
                       epilog='Example:  co imessage search "invoice"  |  '
                              'co imessage search "invoice" --chat +61412345678 --since 30d  |  co imessage search 合同 --json')
def _imessage_search(
    words: str = typer.Argument(..., help="Text to look for, in messages and file names; upper and lower case match"),
    chat: Optional[str] = typer.Option(None, "--chat", help="Only this chat: " + _IMESSAGE_WHO),
    last: int = typer.Option(20, "--last", "-n", min=1, max=1000, help="How many matches, newest first"),
    since: Optional[str] = typer.Option(None, "--since", metavar="30d|2026-06-01", help="Only messages from this window"),
    json_output: bool = typer.Option(False, "--json", help="One JSON object per line"),
):
    """Find messages that contain your words, across all your chats on this Mac, newest first: local time, chat id, chat name, sender, text. Read-only. Says when some text could not be decoded, and searches only what is on this Mac."""
    from .commands.imessage_commands import handle_search
    handle_search(words, chat, last, since, json_output)


app.add_typer(_imessage_app, name="imessage",
              short_help="Experimental: iMessage on a Mac: read and search chats, and an inbox (macOS only).")
_whatsapp_app = _inbox_group("whatsapp", "WhatsApp as an inbox: listen, receive, send, reply. Sends as your linked account.",
                             writes=True, media=True)
_whatsapp_groups = _typer_app(
    help="List the groups this account is in, start a group, or add people to one.",
    epilog='Example:  co whatsapp group ls --search acme  |  '
           'co whatsapp group create "Acme onboarding" 61412345678 61498765432  |  '
           'co whatsapp group add 120363012345678901@g.us 61412345678')


@_whatsapp_groups.command("ls", epilog='Example:  co whatsapp group ls  |  co whatsapp group ls --search acme --json')
def _whatsapp_group_ls(
    search: str = typer.Option("", "--search", help="Only groups whose name contains this text, ignoring case"),
    as_json: bool = typer.Option(False, "--json", help="One JSON object per group: chat, name, members"),
):
    """List the groups this account is in, live from WhatsApp: chat id, name and member count. Read-only. A group not listed is one this account is not in, so it cannot send there. `co whatsapp send "<group name>"` takes an exact or unique name."""
    from .commands.whatsapp_commands import handle_group_ls
    handle_group_ls(search=search, as_json=as_json)


@_whatsapp_groups.command(
    "create", epilog='Example:  co whatsapp group create "Acme onboarding" 61412345678 61498765432')
def _whatsapp_group_create(
    subject: str = typer.Argument(..., help="The group's name"),
    phones: List[str] = typer.Argument(..., help="Phone numbers with country code, e.g. 61412345678"),
):
    """Create a group with these people. Prints its chat id, then one line per person. Creates the group and adds them."""
    from .commands.listen_commands import handle_group
    handle_group("whatsapp", phones, subject=subject)


@_whatsapp_groups.command("add", epilog="Example:  co whatsapp group add 120363012345678901@g.us 61412345678 61498765432")
def _whatsapp_group_add(
    chat: str = typer.Argument(..., help="The group's chat id, from `co whatsapp group ls`"),
    phones: List[str] = typer.Argument(..., help="Phone numbers with country code"),
):
    """Add people to a group this account administers. One line per person. Changes the group's members."""
    from .commands.listen_commands import handle_group
    handle_group("whatsapp", phones, chat=chat)


_whatsapp_app.add_typer(_whatsapp_groups, name="group")
_WA_COUNTRY = typer.Option(None, "--country", metavar="AU",
                           help="Read local numbers (0412 345 678) as dialled in this country, by its two-letter code")


@_whatsapp_app.command(
    "lookup", epilog="Example:  co whatsapp lookup +61412345678  |  co whatsapp lookup 0412345678 0498765432 --country AU")
def _whatsapp_lookup(
    phones: List[str] = typer.Argument(..., help="Phone numbers, with the country code (+61412345678) or local with --country"),
    country: Optional[str] = _WA_COUNTRY,
):
    """Check whether each number is on WhatsApp, and who it is: one JSON line per number with on_whatsapp, jid, name, business, about, has_photo. Exits 4 if any number is not on WhatsApp. Read-only: sends nothing to the person; runs through the listener, starting one if needed."""
    from .commands.whatsapp_commands import handle_lookup
    handle_lookup(phones, country)


_whatsapp_contacts = _typer_app(
    help="Names for WhatsApp numbers, shown in chats, log and ls and usable with send. Local only: nothing is sent to anyone.",
    epilog='Example:  co whatsapp contacts add +61412345678 --name "Alex Example"  |  co whatsapp contacts ls  |  '
           'co whatsapp contacts rm "Alex Example"')


@_whatsapp_contacts.command(
    "add", epilog='Example:  co whatsapp contacts add 61412345678@s.whatsapp.net --name "Alex Example" --note "Acme, new client"  |  '
                  'co whatsapp contacts add 0412345678 --country AU --name "Alex Example"')
def _whatsapp_contacts_add(
    who: str = typer.Argument(..., help="The jid `lookup` printed, or a phone number"),
    name: str = typer.Option(..., "--name", help="What to call them in chats, log and ls; send accepts it too"),
    note: str = typer.Option("", "--note", help="Anything to remember about them; shown by contacts ls"),
    country: Optional[str] = _WA_COUNTRY,
):
    """Save a name for a number. Prints the jid and the name. Writes contacts.json in the WhatsApp inbox; sends nothing."""
    from .commands.whatsapp_commands import handle_contacts_add
    handle_contacts_add(who, name, note, country)


@_whatsapp_contacts.command("ls", epilog="Example:  co whatsapp contacts ls")
def _whatsapp_contacts_ls():
    """List saved contacts, one per line: jid, name, note. Read-only."""
    from .commands.whatsapp_commands import handle_contacts_ls
    handle_contacts_ls()


@_whatsapp_contacts.command("rm", epilog='Example:  co whatsapp contacts rm "Alex Example"  |  co whatsapp contacts rm +61412345678')
def _whatsapp_contacts_rm(
    who: str = typer.Argument(..., help="The contact's name or phone number"),
):
    """Forget a saved contact. Prints what was removed. Changes contacts.json only; the chat and its history stay."""
    from .commands.whatsapp_commands import handle_contacts_rm
    handle_contacts_rm(who)


_whatsapp_app.add_typer(_whatsapp_contacts, name="contacts")


@_whatsapp_app.command(
    "download", epilog="Example:  co whatsapp download 3EB0C127D8F1A2B4E5F6  |  co whatsapp download 3EB0C127D8F1A2B4E5F6 --to ./files --max-size 2G")
def _whatsapp_download(
    message_id: str = typer.Argument(..., help="Id of a received message with a photo, video, voice note or document, from `co whatsapp log`; its last 4 or more characters are enough"),
    to: Optional[str] = typer.Option(None, "--to", metavar="DIR", help="Folder to save into (default: the inbox's media folder)"),
    max_size: Optional[str] = typer.Option(None, "--max-size", metavar="SIZE",
                                           help="Refuse files larger than this, e.g. 500M or 2G (default 2G, WhatsApp's own ceiling)"),
):
    """Fetch a received message's photo, video, voice note or document again, including ones shared as group history and files too large for the listener to fetch on arrival. Streams to disk and checks every hash. Prints the saved path. Exits 4 when WhatsApp no longer has the file. Writes one file; sends nothing."""
    from .commands.whatsapp_commands import handle_download
    handle_download(message_id, to, max_size)
app.add_typer(_whatsapp_app, name="whatsapp")
# Telegram keeps the `send` it shipped with and gains every other inbox verb on
# the same group, with the same TELEGRAM_BOT_TOKEN.
_inbox_group("telegram", "", group=telegram_app, with_send=False)


# GitHub (#2147, #2153). Experimental: tested against fakes only. An inbox
# that only reads: the listener polls the repositories named with `watch`
# through gh's own login, and nothing in this group writes to GitHub.
_GITHUB_REPO = "openonion/connectonion"
github_app = _typer_app(
    help="Experimental: GitHub issues, pull requests, comments and reviews as a local inbox, plus quick reads, "
         "all through the gh CLI's own login. Read-only on GitHub: it never writes there, and Writes only "
         "~/.co/inbox/github. Problems? Write to aaron@openonion.ai or open "
         "https://github.com/openonion/connectonion/issues. Setup: gh auth login, then co github watch OWNER/REPO.",
    epilog=f"Example:  co github issues {_GITHUB_REPO}  |  co github watch {_GITHUB_REPO}  |  co github receive -t 60",
)
_inbox_group("github", "", group=github_app, read_only=True)
app.add_typer(github_app, name="github")

_STATES = {"issues": ("open", "closed", "all"), "pulls": ("open", "closed", "merged", "all")}


def _github_state(kind: str, state: str) -> str:
    if state not in _STATES[kind]:
        raise typer.BadParameter(f"{state!r} is not one of: {', '.join(_STATES[kind])}", param_hint="--state")
    return state


@github_app.command("watch", rich_help_panel="Watch",
                    epilog=f"Example:  co github watch {_GITHUB_REPO}  |  co github watch {_GITHUB_REPO} --interval 300  |  "
                           f"co github watch {_GITHUB_REPO} --since 2026-12-01T00:00:00Z")
def github_watch(
    repo: str = typer.Argument(..., metavar="OWNER/REPO", help="The repository to follow; only named ones are read"),
    host: Optional[str] = typer.Option(None, "--host", help="GitHub Enterprise hostname (default github.com); log in there first with gh auth login --hostname"),
    interval: Optional[int] = typer.Option(None, "--interval", min=60, help="Seconds between scans, for every watched repository; at least 60 (default 60)"),
    since: Optional[str] = typer.Option(None, "--since", metavar="ISO-TIME", help="Also collect what happened since this time, with its timezone; default is from now on"),
):
    """Add a repository to the list the listener polls; a running listener picks it up at its next scan. Writes ~/.co/inbox/github/config.json only; reads nothing from GitHub. Prints the saved list as JSON."""
    from .commands.github_commands import handle_watch
    handle_watch(repo, host=host, interval=interval, since=since)


@github_app.command("unwatch", rich_help_panel="Watch", epilog=f"Example:  co github unwatch {_GITHUB_REPO}")
def github_unwatch(repo: str = typer.Argument(..., metavar="OWNER/REPO", help="A watched repository, from co github watches")):
    """Stop polling a repository. Writes ~/.co/inbox/github/config.json only; what it already queued stays. Prints the saved list as JSON."""
    from .commands.github_commands import handle_watch
    handle_watch(repo, remove=True)


@github_app.command("watches", rich_help_panel="Watch", epilog="Example:  co github watches")
def github_watches():
    """Print the watch list as JSON: host, repositories, interval, backfills, and how far each repository has been read. Read-only."""
    from .commands.github_commands import handle_watches
    handle_watches()


@github_app.command("issues", rich_help_panel="Read",
                    epilog=f"Example:  co github issues {_GITHUB_REPO}  |  co github issues {_GITHUB_REPO} --state all --limit 50")
def github_issues(
    repo: str = typer.Argument(..., metavar="OWNER/REPO", help="The repository"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many issues, newest first (default 20)"),
    state: str = typer.Option("open", "--state", help="open, closed or all (default open)"),
):
    """List a repository's issues as gh prints them with --json (number, title, url, state, author, labels, updatedAt). Read-only; uses gh's login."""
    from .commands.github_commands import handle_issues
    handle_issues(repo, limit=limit, state=_github_state("issues", state))


@github_app.command("pulls", rich_help_panel="Read",
                    epilog=f"Example:  co github pulls {_GITHUB_REPO}  |  co github pulls {_GITHUB_REPO} --state merged -n 10")
def github_pulls(
    repo: str = typer.Argument(..., metavar="OWNER/REPO", help="The repository"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many pull requests, newest first (default 20)"),
    state: str = typer.Option("open", "--state", help="open, closed, merged or all (default open)"),
):
    """List a repository's pull requests as gh prints them with --json (number, title, url, state, author, labels, updatedAt). Read-only; uses gh's login."""
    from .commands.github_commands import handle_pulls
    handle_pulls(repo, limit=limit, state=_github_state("pulls", state))


@github_app.command("issue", rich_help_panel="Read", epilog=f"Example:  co github issue {_GITHUB_REPO} 2147")
def github_issue(
    repo: str = typer.Argument(..., metavar="OWNER/REPO", help="The repository"),
    number: int = typer.Argument(..., min=1, help="The issue number"),
):
    """Show one issue with its body and comments, as gh prints it with --json. Read-only; uses gh's login."""
    from .commands.github_commands import handle_issue
    handle_issue(repo, number)


# Gmail command group. `co gmail` (no args) shows the Gmail inbox.
# Uses the GOOGLE_* OAuth tokens saved to .env by `co auth google`.
from .commands.gmail_mailbox_registration import MailboxCommand, register_mailbox_commands

gmail_app = _typer_app(
    help="Send and read email from your Gmail account. Bare 'co gmail' shows the inbox (Read-only).",
    epilog="Example:  co gmail inbox --unread  |  co gmail send you@example.com \"Hi\" \"Quick note\"")
app.add_typer(gmail_app, name="gmail")


@gmail_app.callback(invoke_without_command=True)
def gmail_callback(ctx: typer.Context, json_output: bool = typer.Option(
        False, "--json", help="With bare co gmail: print the last 10 inbox emails as JSON with full IDs and the account used")):
    """With no subcommand, show the Gmail inbox."""
    if ctx.invoked_subcommand is None:
        if json_output:
            from .commands.gmail_mailbox_commands import handle_mailbox
            return handle_mailbox("inbox", json_output=True, last=10, unread=False, cursor=None)
        from .commands.gmail_commands import handle_gmail_inbox
        handle_gmail_inbox()
    elif json_output:
        from .commands.gmail_mailbox_registration import usage_error
        usage_error("Put --json after the leaf command, or use it with bare co gmail.", "", True)


@gmail_app.command("inbox", cls=MailboxCommand,
                   epilog="Example:  co gmail inbox --unread -n 20  |  co gmail inbox --since 7d")
def gmail_inbox(
    last: Optional[int] = typer.Option(
        None, "--last", "-n", min=1, max=500,
        help="Newest N. Defaults to 10; with --since, the whole window.",
    ),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only unread emails"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Continuation from the same account, query and limit (15 minute expiry)"),
    since: str = typer.Option(
        None, "--since", metavar="30d|2026-06-01",
        help=("Everything in a window: Nd/Nw/Nm/Ny or a date. -n still caps it. "
              "A numbered list holds 500; --json pages 500 at a time (follow next_cursor)."),
    ),
    until: str = typer.Option(None, "--until", help="End of the window; defaults to now"),
):
    """List recent inbox emails, numbered for read/reply. Read-only."""
    if last is None and not since:
        last = 10
    elif last is None and (json_output or cursor):
        # No -n with --since is the whole window (#4048). The JSON envelope
        # pages, so there it is its largest page, with next_cursor for the rest.
        last = 500
    if json_output or cursor:
        # The window composes by narrowing the query the envelope already pages
        # through, so the cursor, the cap and `complete` keep the meanings they
        # had: a cursor is bound to its query, and a different window is a
        # different query.
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("inbox", json_output=json_output, last=last, unread=unread,
                              cursor=cursor, since=since, until=until)
    from .commands.gmail_commands import handle_gmail_inbox
    handle_gmail_inbox(last=last, unread=unread, since=since, until=until)


@gmail_app.command("read", cls=MailboxCommand,
                   epilog="Example:  co gmail read <message-id>  |  co gmail read 3 --listing <listing-id>  |  "
                          "co gmail read <message-id> --thread")
def gmail_read(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    thread: bool = typer.Option(False, "--thread", help="Show the whole conversation the email belongs to, oldest first"),
    mark_read: bool = typer.Option(False, "--mark-read", help="Mark what was shown as read"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail inbox, sent or search; needed with a row number"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
):
    """Show one email with its Cc, attachment names and full body, without changing its unread state. Read-only unless --mark-read."""
    if json_output:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("read", json_output=json_output, email_id=email_id, mark_read=mark_read, listing=listing,
                              thread=thread)
    from .commands.gmail_commands import handle_gmail_read
    handle_gmail_read(email_id, mark_read=mark_read, listing=listing, thread=thread)


@gmail_app.command("reply", epilog="Examples:  co gmail reply <message-id> \"Sounds good\"  |  "
                                    "co gmail reply 3 \"Sounds good\" --listing <listing-id>  |  "
                                    "co gmail reply <message-id> \"Signed copy attached\" --cc sam@example.com --attach signed.pdf  |  "
                                    "co gmail reply <message-id> \"Thanks both\" --all  |  "
                                    "co gmail reply <message-id> \"Draft for review\" --draft  |  "
                                    "co gmail reply <message-id> \"Good morning\" --at +12h")
def gmail_reply(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    message: str = typer.Argument(..., help="Reply body, or '-' to read stdin"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail inbox, sent or search; needed with a row number"),
    cc: str = typer.Option(None, "--cc", help="CC recipients (comma-separated); the reply stays in its thread"),
    bcc: str = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: list[str] = typer.Option(None, "--attach", "-a", help="File to attach (repeat for several)"),
    reply_all: bool = typer.Option(False, "--all", help="Reply to everyone on the email (original To and Cc), not only the sender"),
    draft: bool = typer.Option(False, "--draft", help="Save the reply as a draft in the same thread instead of sending; "
                                                       "finish it with co gmail draft attach, review and send"),
    at: Optional[str] = typer.Option(None, "--at", help="Send the reply later: +30m, +2h, or UTC ISO time (2026-07-06T15:30:00Z). "
                                     "This computer sends it, so it goes late if the computer is asleep; "
                                     "see or take it back with co gmail scheduled and co gmail cancel <id>"),
):
    """Reply to an email in its thread. Sends immediately, without a preview, unless --draft saves it for review or --at schedules it."""
    from .commands.gmail_commands import handle_gmail_reply
    handle_gmail_reply(email_id, message, listing=listing, cc=cc, bcc=bcc, attachments=attach,
                       reply_all=reply_all, draft=draft, at=at)


@gmail_app.command("forward", epilog="Examples:  co gmail forward <message-id> sam@example.com  |  "
                                      "co gmail forward 3 sam@example.com \"For your review\" --listing <listing-id>  |  "
                                      "co gmail forward <message-id> sam@example.com \"With our quote\" --attach quote.pdf  |  "
                                      "co gmail forward <message-id> sam@example.com --draft")
def gmail_forward(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    to: str = typer.Argument(..., help="Recipient address (comma-separated for several)"),
    message: str = typer.Argument("", help="Optional note above the forwarded email, or '-' to read stdin"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail inbox, sent or search; needed with a row number"),
    cc: str = typer.Option(None, "--cc", help="CC recipients (comma-separated)"),
    bcc: str = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: list[str] = typer.Option(None, "--attach", "-a", help="File to add beside the original's own (repeat for several)"),
    draft: bool = typer.Option(False, "--draft", help="Save the forward as a draft instead of sending; "
                                                       "finish it with co gmail draft attach, review and send"),
):
    """Forward an email with all its attachments, your note on top. Sends immediately, without a preview, unless --draft saves it for review first. If the files are more than Gmail takes (25 MB), nothing is sent."""
    from .commands.gmail_commands import handle_gmail_forward
    handle_gmail_forward(email_id, to, message, listing=listing, cc=cc, bcc=bcc, attachments=attach, draft=draft)


@gmail_app.command("send", epilog="Examples:  co gmail send a@b.com \"Hi\" \"Quick note\"  |  "
                                  "co gmail send a@b.com \"Report\" \"Attached.\" --attach report.pdf --draft  |  "
                                  "cat body.txt | co gmail send a@b.com \"Report\" -")
def gmail_send(
    to: str = typer.Argument(..., help="Recipient address (comma-separated for several)"),
    subject: str = typer.Argument(..., help="Email subject"),
    message: str = typer.Argument(..., help="Email body, or '-' to read stdin"),
    cc: str = typer.Option(None, "--cc", help="CC recipients (comma-separated)"),
    bcc: str = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: list[str] = typer.Option(None, "--attach", "-a",
                                     help="File to attach (repeat for several)"),
    at: Optional[str] = typer.Option(None, "--at", help="Send later: +30m, +2h, or UTC ISO time (2026-07-06T15:30:00Z). "
                                     "This computer sends it, so it goes late if the computer is asleep; "
                                     "see or take it back with co gmail scheduled and co gmail cancel <id>"),
    draft: bool = typer.Option(False, "--draft", help="Save it as a Gmail draft instead of sending; "
                                                       "finish it in Gmail or with co gmail draft attach, review and send"),
):
    """Send an email from your Gmail account. Sends immediately, without a preview, unless --at schedules it or --draft saves it."""
    from .commands.gmail_commands import handle_gmail_send
    handle_gmail_send(to, subject, message, cc=cc, bcc=bcc, attachments=attach, at=at, draft=draft)


@gmail_app.command("scheduled", epilog="Example:  co gmail scheduled")
def gmail_scheduled():
    """List emails waiting to be sent by co gmail send --at or reply --at. Changes nothing in Gmail; starts this computer's sender again if it stopped."""
    from .commands.gmail_commands import handle_gmail_scheduled
    handle_gmail_scheduled()


@gmail_app.command("cancel", epilog="Example:  co gmail cancel <id>")
def gmail_cancel(job_id: str = typer.Argument(..., help="The id from co gmail scheduled")):
    """Cancel an email scheduled with co gmail send --at or reply --at. Removes it from this computer's queue, so it is never sent."""
    from .commands.gmail_commands import handle_gmail_cancel
    handle_gmail_cancel(job_id)


@gmail_app.command("sent", cls=MailboxCommand, epilog="Example:  co gmail sent -n 5")
def gmail_sent(
    last: int = typer.Option(10, "--last", "-n", min=1, max=500, help="How many emails to show"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Continuation from the same account, query and limit (15 minute expiry)"),
):
    """List recently sent emails. Read-only."""
    if json_output or cursor:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("sent", json_output=json_output, last=last, cursor=cursor)
    from .commands.gmail_commands import handle_gmail_sent
    handle_gmail_sent(last=last)


@gmail_app.command("search", cls=MailboxCommand,
                   epilog="Example:  co gmail search \"from:alice@example.com is:unread\" -n 20")
def gmail_search(
    query: str = typer.Argument(..., help="Gmail search query, e.g. 'from:alice@example.com'"),
    last: int = typer.Option(10, "--last", "-n", min=1, max=500, help="How many matches to show"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Continuation from the same account, query and limit (15 minute expiry)"),
):
    """Search your mail with Gmail query syntax. Read-only."""
    if json_output or cursor:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("search", json_output=json_output, query=query, last=last, cursor=cursor)
    from .commands.gmail_commands import handle_gmail_search
    handle_gmail_search(query, last=last)


# Google Contacts sit under `co gmail` the way Outlook's sit under
# `co outlook contact`: the same three verbs and output shape, so an agent
# that knows one knows the other (#813).
gmail_contact_app = _typer_app(
    help="Experimental: add, list, and search Google contacts. Problems? Write to aaron@openonion.ai or open "
         "https://github.com/openonion/connectonion/issues. list and search are Read-only; search also finds people you wrote to.",
    epilog="Example:  co gmail contact search sam",
    no_args_is_help=True,
)
gmail_app.add_typer(gmail_contact_app, name="contact")


@gmail_contact_app.command("add", epilog="Example:  co gmail contact add \"Sam Lee\" sam@example.com")
def gmail_contact_add(
    name: str = typer.Argument(..., help="Contact display name"),
    email: str = typer.Argument(..., help="Contact email address"),
    json_output: bool = typer.Option(False, "--json", help="Print the contact as JSON"),
):
    """Save a contact with a name and email address. Creates it in your Google contacts; an address already saved is left as it is."""
    from .commands.google_contacts_commands import handle_gmail_contact_add
    handle_gmail_contact_add(name, email, json_output=json_output)


@gmail_contact_app.command("list", epilog="Example:  co gmail contact list -n 50  |  co gmail contact list --json")
def gmail_contact_list(
    last: int = typer.Option(25, "--last", "-n", min=1, help="How many contacts to show"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full resource names"),
):
    """List saved Google contacts. Read-only."""
    from .commands.google_contacts_commands import handle_gmail_contact_list
    handle_gmail_contact_list(last=last, json_output=json_output)


@gmail_contact_app.command("search", epilog="Example:  co gmail contact search sam@example.com  |  co gmail contact search nadia --json")
def gmail_contact_search(
    query: str = typer.Argument(..., help="Name or email substring"),
    last: int = typer.Option(25, "--last", "-n", min=1, help="How many matches to show"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full resource names and where each came from"),
):
    """Search saved contacts, then people you wrote to, by name or email. Read-only."""
    from .commands.google_contacts_commands import handle_gmail_contact_search
    handle_gmail_contact_search(query, last=last, json_output=json_output)


_DRAFT_ID = "r-5419627513466803292"  # the shape Gmail gives draft IDs
_DRIVE_ID = "1Zx9Kq3VbT7mR2pL8wN4cY6hJ0dF5sGaE"  # the shape Drive gives file IDs

# Drafts are a nested, explicit workflow: editing never sends, and the send
# command always previews and confirms. Keeping these under `co gmail draft`
# makes the safe path discoverable without changing the immediate-send command.
gmail_draft_app = _typer_app(
    help="Write, check and send Gmail drafts. Only 'draft send' Sends mail, and it asks you to confirm first; "
         "the other commands change the draft or are Read-only.",
    epilog=f"Example:  co gmail draft create you@example.com \"Hi\" \"Quick note\"  |  co gmail draft review {_DRAFT_ID}")
gmail_app.add_typer(gmail_draft_app, name="draft")


@gmail_draft_app.command("list", cls=MailboxCommand, epilog="Example:  co gmail draft list -n 5")
def gmail_draft_list(
    last: int = typer.Option(20, "--last", "-n", min=1, max=500, help="How many drafts to show"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Continuation from the same account, query and limit (15 minute expiry)"),
):
    """List Gmail drafts, numbered for later draft commands. Read-only."""
    if json_output or cursor:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("draft.list", json_output=json_output, last=last, cursor=cursor)
    from .commands.gmail_commands import handle_gmail_draft_list
    handle_gmail_draft_list(last=last)


@gmail_draft_app.command("create", epilog="Example:  co gmail draft create you@example.com \"Hi\" \"Quick note\" --cc team@example.com")
def gmail_draft_create(
    to: str = typer.Argument(..., help="Recipient address (comma-separated for several)"),
    subject: str = typer.Argument(..., help="Email subject"),
    message: str = typer.Argument(..., help="Email body, or '-' to read stdin"),
    cc: str = typer.Option(None, "--cc", help="CC recipients (comma-separated)"),
    bcc: str = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
):
    """Create an unsent Gmail draft. Creates it in Gmail; nothing is sent."""
    from .commands.gmail_commands import handle_gmail_draft_create
    handle_gmail_draft_create(to, subject, message, cc=cc, bcc=bcc)


@gmail_draft_app.command("attach", epilog=f"Example:  co gmail draft attach {_DRAFT_ID} report.pdf  |  "
                                           f"co gmail draft attach {_DRAFT_ID} {_DRIVE_ID} --drive --link")
def gmail_draft_attach(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    source: str = typer.Argument(..., help="Local path, or Drive file #/id with --drive"),
    drive: bool = typer.Option(False, "--drive", help="SOURCE is a Drive file ID, or a row number with --drive-listing"),
    link: bool = typer.Option(False, "--link", help="With --drive, append its web link instead of attaching bytes"),
    drive_listing: Optional[str] = typer.Option(None, "--drive-listing", help="Listing ID printed by co gdrive list or search; needed with a Drive row number"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
):
    """Attach a local or Google Drive file, or add a Drive link, to an unsent draft. Changes the draft only; nothing is sent."""
    from .commands.gmail_commands import handle_gmail_draft_attach
    handle_gmail_draft_attach(draft_id, source, drive=drive, link=link, listing=listing, drive_listing=drive_listing)


@gmail_draft_app.command("remove", epilog=f"Example:  co gmail draft remove {_DRAFT_ID} 2")
def gmail_draft_remove(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    attachment: int = typer.Argument(..., min=1, help="Attachment number shown by co gmail draft preview"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
):
    """Remove one attachment from an unsent draft. Changes the draft only; nothing is sent."""
    from .commands.gmail_commands import handle_gmail_draft_remove
    handle_gmail_draft_remove(draft_id, attachment, listing=listing)


@gmail_draft_app.command("replace", epilog=f"Example:  co gmail draft replace {_DRAFT_ID} 1 report-v2.pdf")
def gmail_draft_replace(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    attachment: int = typer.Argument(..., min=1, help="Attachment number shown by co gmail draft preview"),
    source: str = typer.Argument(..., help="Local path, or Drive file #/id with --drive"),
    drive: bool = typer.Option(False, "--drive", help="Read the replacement from Drive"),
    link: bool = typer.Option(False, "--link", help="Replace it with a Drive link instead of the file; requires --drive"),
    drive_listing: Optional[str] = typer.Option(None, "--drive-listing", help="Listing ID printed by co gdrive list or search; needed with a Drive row number"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
):
    """Swap one attachment on an unsent draft for another file in a single step. Changes the draft only; nothing is sent."""
    from .commands.gmail_commands import handle_gmail_draft_replace
    handle_gmail_draft_replace(draft_id, attachment, source, drive=drive, link=link, listing=listing, drive_listing=drive_listing)


@gmail_draft_app.command("preview", cls=MailboxCommand, epilog=f"Example:  co gmail draft preview {_DRAFT_ID}")
def gmail_draft_preview(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
):
    """Show a draft's recipients, body and the attachments it will carry. Read-only."""
    if json_output:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("draft.preview", json_output=json_output, draft_id=draft_id, listing=listing)
    from .commands.gmail_commands import handle_gmail_draft_preview
    handle_gmail_draft_preview(draft_id, listing=listing)


@gmail_draft_app.command("review", cls=MailboxCommand, epilog=f"Example:  co gmail draft review {_DRAFT_ID}")
def gmail_draft_review(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
):
    """Show exactly what draft send would send, and print the token its --confirm needs. Read-only."""
    if json_output:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("draft.review", draft_id=draft_id, listing=listing, json_output=True)
    from .commands.gmail_commands import handle_gmail_draft_review
    handle_gmail_draft_review(draft_id, listing=listing)


@gmail_draft_app.command("send", cls=MailboxCommand,
                         epilog=f"Example:  co gmail draft send {_DRAFT_ID}  |  "
                                f"co gmail draft send {_DRAFT_ID} --confirm <token from co gmail draft review>")
def gmail_draft_send(
    draft_id: str = typer.Argument(..., help="Full draft ID, or row # together with --listing ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gmail draft list; needed with a row number"),
    confirm: Optional[str] = typer.Option(None, "--confirm", help="Token printed by co gmail draft review; required when not run in a terminal"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with full IDs and the account used"),
):
    """Send a draft exactly as draft review shows it. Asks you to confirm (default No), or takes --confirm with the review token. Sends the email once confirmed."""
    if json_output:
        from .commands.gmail_mailbox_commands import handle_mailbox
        return handle_mailbox("draft.send", draft_id=draft_id, listing=listing, confirm=confirm, json_output=True)
    from .commands.gmail_commands import handle_gmail_draft_send
    if confirm is None:
        handle_gmail_draft_send(draft_id, listing=listing)
    else:
        handle_gmail_draft_send(draft_id, listing=listing, confirm=confirm)


register_mailbox_commands(gmail_app, _OneSuggestion)


from .commands.agent_index import EXPERIMENTS_PANEL
from .commands.gsc_commands import register as register_gsc

gsc_app = _typer_app(
    help="Manage Google Search Console and print JSON. Read-only except submit --yes. Uses Google Application Default Credentials "
         "independently of Gmail. Set GOOGLE_APPLICATION_CREDENTIALS to a trusted Google credential "
         "file with property access. See docs/cli/gsc.md.",
    no_args_is_help=True,
    epilog="Example: co gsc performance sc-domain:example.com --start 2026-01-01 --end 2026-01-31",
)
register_gsc(gsc_app)
app.add_typer(gsc_app, name="gsc", rich_help_panel=EXPERIMENTS_PANEL)


# Google Drive command group. `co gdrive` (no args) lists recent files.
# Uses the GOOGLE_* OAuth tokens saved to .env by `co auth google`.
gdrive_app = _typer_app(
    help="List, search, download, and upload Google Drive files. Bare 'co gdrive' lists recent files (Read-only).",
    epilog="Example:  co gdrive search \"Q3 report\"  |  co gdrive get <file-id> --to ~/Downloads")
app.add_typer(gdrive_app, name="gdrive")


@gdrive_app.callback(invoke_without_command=True)
def gdrive_callback(ctx: typer.Context):
    """With no subcommand, list recent Drive files."""
    if ctx.invoked_subcommand is None:
        from .commands.gdrive_commands import handle_gdrive_list
        handle_gdrive_list()


@gdrive_app.command("list", epilog="Example:  co gdrive list -n 50  |  co gdrive list --all --type video --mine --json")
def gdrive_list(
    last: int = typer.Option(20, "--last", "-n", help="How many files to show"),
    every: bool = typer.Option(False, "--all", help="Every matching file, paging to the end; ignores --last"),
    kind: Optional[str] = typer.Option(None, "--type", help="video, image, audio, pdf, folder, doc, sheet, slides, or a MIME type"),
    folder: Optional[str] = typer.Option(None, "--in", metavar="FOLDER_ID", help="Only files directly in this folder"),
    mine: bool = typer.Option(False, "--mine", help="Only files this account owns; a shared copy can vanish, so it is not a backup"),
    as_json: bool = typer.Option(False, "--json", help="One JSON object per file, with md5, sha256 and owned_by_me"),
):
    """List recently modified files, numbered for get/rm. Read-only."""
    from .commands.gdrive_commands import handle_gdrive_list
    options = {name: value for name, value in (("every", every), ("kind", kind), ("folder", folder),
                                               ("mine", mine), ("as_json", as_json)) if value}
    handle_gdrive_list(last=last, **options)


@gdrive_app.command("search", epilog="Example:  co gdrive search \"Q3 report\" -n 10")
def gdrive_search(
    query: str = typer.Argument(..., help="Text to look for in file names"),
    last: int = typer.Option(20, "--last", "-n", help="How many matches to show"),
):
    """Search Drive by file name. Read-only."""
    from .commands.gdrive_commands import handle_gdrive_search
    handle_gdrive_search(query, last=last)


from .commands.gmail_mailbox_registration import DriveInfoCommand


@gdrive_app.command("info", cls=DriveInfoCommand,
                    epilog=f"Example:  co gdrive info {_DRIVE_ID}  |  co gdrive info 2 --listing <listing-id from co gdrive list>")
def gdrive_info(
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gdrive list or search; needed with a row number"),
    file_id: str = typer.Argument(..., help="Full Drive ID, or row with --listing"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON with the account used"),
):
    """Show a Drive file's details, such as name, type, size and download format, without downloading it or changing sharing. Read-only."""
    from .commands.gdrive_commands import handle_gdrive_info
    handle_gdrive_info(file_id, listing=listing, json_output=json_output)


@gdrive_app.command("get", epilog="Example:  co gdrive get <file-id> --to ~/Downloads  |  "
                                  "co gdrive get 2 --listing <listing-id>  |  co gdrive get <file-id> --quiet")
def gdrive_get(
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gdrive list or search; needed with a row number"),
    file_id: str = typer.Argument(..., help="Full Drive ID, or row with --listing"),
    dest: str = typer.Option(".", "--to", help="Destination directory or file path"),
    quiet: bool = typer.Option(False, "--quiet", help="No progress lines on stderr"),
):
    """Download a file (Google Docs/Sheets/Slides are exported). Writes a local file; Drive is unchanged.

    A file streams into NAME.part, with a progress line (bytes, rate, time left)
    on stderr every 5 seconds, and becomes NAME once its size and md5 match
    Drive's. Interrupted? Run the same command again: it resumes from the
    .part. After 60 seconds with no data it reconnects, up to 5 times, then
    stops and says what is on disk.
    """
    from .commands.gdrive_commands import handle_gdrive_get
    handle_gdrive_get(file_id, dest=dest, listing=listing, quiet=quiet)


@gdrive_app.command("share", epilog=f"Example:  co gdrive share {_DRIVE_ID} intern@example.com --role writer  |  "
                                    f"co gdrive share {_DRIVE_ID} intern@example.com --no-notify")
def gdrive_share(
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gdrive list or search; needed with a row number"),
    file_id: str = typer.Argument(..., help="Full Drive ID of a file or folder, or row with --listing"),
    email: str = typer.Argument(..., help="The person's Google account address"),
    role: str = typer.Option("reader", "--role", help="reader, commenter or writer"),
    no_notify: bool = typer.Option(False, "--no-notify", help="Grant access without Drive's sharing email"),
):
    """Give one person access to a file or folder. Changes who can open it at once, and Drive emails them unless --no-notify."""
    from .commands.gdrive_commands import handle_gdrive_share
    handle_gdrive_share(file_id, email, role=role, notify=not no_notify, listing=listing)


@gdrive_app.command("access", epilog=f"Example:  co gdrive access {_DRIVE_ID}  |  co gdrive access 2 --listing <listing-id> --json")
def gdrive_access(
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gdrive list or search; needed with a row number"),
    file_id: str = typer.Argument(..., help="Full Drive ID of a file or folder, or row with --listing"),
    as_json: bool = typer.Option(False, "--json", help="One JSON object per person"),
):
    """Show who can open a file or folder, and with which role. Read-only."""
    from .commands.gdrive_commands import handle_gdrive_access
    handle_gdrive_access(file_id, listing=listing, as_json=as_json)


@gdrive_app.command("verify", epilog="Example:  co gdrive verify ~/video-work/*.mp4  |  co gdrive verify clip.mp4 --in <folder-id> --json")
def gdrive_verify(
    paths: List[str] = typer.Argument(..., help="Local files to check"),
    folder: Optional[str] = typer.Option(None, "--in", metavar="FOLDER_ID", help="Only look in this Drive folder"),
    as_json: bool = typer.Option(False, "--json", help="One JSON object per file"),
):
    """Check whether each local file has a byte-identical copy on Drive that you own. Read-only; exits 1 unless every file is on_drive."""
    from .commands.gdrive_commands import handle_gdrive_verify
    handle_gdrive_verify(paths, folder=folder, as_json=as_json)


@gdrive_app.command("put", epilog="Example:  co gdrive put report.pdf --name \"Q3 report.pdf\"  |  co gdrive put film.mp4 --in <folder-id> --json")
def gdrive_put(
    path: str = typer.Argument(..., help="Local file to upload"),
    name: str = typer.Option(None, "--name", help="Name to give it in Drive"),
    folder: Optional[str] = typer.Option(None, "--in", "--folder", metavar="FOLDER_ID", help="Drive folder to put it in; without it, the top of My Drive"),
    keep_both: bool = typer.Option(False, "--keep-both", help="With --in: upload even if the folder already has a file of that name"),
    as_json: bool = typer.Option(False, "--json", help="Print the created file as JSON, with id, size and md5"),
    quiet: bool = typer.Option(False, "--quiet", help="No progress lines on stderr"),
):
    """Upload a local file to Drive. Uploads it immediately.

    With --in it goes into that folder, and is refused (exit 1) when the folder
    already has a file of that name. Nothing on Drive is ever overwritten.

    A large file goes up in 8 MB chunks, with a progress line (bytes, rate,
    time left) on stderr. After a dropped connection or a Drive server error
    it carries on from what Drive already has, up to 5 tries without progress.
    A new run starts from the beginning.
    """
    from .commands.gdrive_commands import handle_gdrive_put
    options = {key: value for key, value in (("folder", folder), ("keep_both", keep_both), ("as_json", as_json)) if value}
    handle_gdrive_put(path, name=name, quiet=quiet, **options)


@gdrive_app.command("rm", epilog="Example:  co gdrive rm <file-id>  |  co gdrive rm 2 --listing <listing-id>")
def gdrive_rm(
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed by co gdrive list or search; needed with a row number"),
    file_id: str = typer.Argument(..., help="Full Drive ID, or row with --listing"),
):
    """Move a file to the Drive trash (recoverable). Removes it at once; Drive deletes it after 30 days."""
    from .commands.gdrive_commands import handle_gdrive_rm
    handle_gdrive_rm(file_id, listing=listing)


_SHEET_ID = "1Bx9Kq3VbT7mR2pL8wN4cY6hJ0dF5sGaEz"  # the shape Sheets gives spreadsheet IDs
gsheet_app = _typer_app(
    help="Read and write Google Sheets row by row, keyed by the header row. Uses the co gdrive sign-in.",
    epilog=f"Example:  co gsheet read {_SHEET_ID} --tab Videos  |  co gsheet update {_SHEET_ID} --row 7 --set status=published")
app.add_typer(gsheet_app, name="gsheet")


@gsheet_app.command("list", epilog="Example:  co gsheet list -n 20")
def gsheet_list(last: int = typer.Option(50, "--last", "-n", help="How many Sheets to show")):
    """List Sheets you can open: name, modified time and id. Read-only."""
    from .commands.gsheet_commands import handle_gsheet_list
    handle_gsheet_list(last=last)


@gsheet_app.command("read", epilog=f"Example:  co gsheet read {_SHEET_ID} --tab Videos  |  "
                                   f"co gsheet read \"Video tracker\" --where status=filming")
def gsheet_read(
    sheet: str = typer.Argument(..., help="Sheet URL, id or exact title"),
    tab: Optional[str] = typer.Option(None, "--tab", help="Tab name; the first tab if left out"),
    cells: Optional[str] = typer.Option(None, "--range", help="A1 range, such as A1:F50, read as plain rows"),
    where: Optional[List[str]] = typer.Option(None, "--where", metavar="COLUMN=VALUE", help="Only rows where a column equals a value; repeatable"),
):
    """Print rows as JSON lines keyed by the header row, each with its _row number. Read-only."""
    from .commands.gsheet_commands import handle_gsheet_read
    handle_gsheet_read(sheet, tab=tab, cells=cells, where=where)


@gsheet_app.command("append", epilog=f"Example:  co gsheet append {_SHEET_ID} --tab Videos --row '{{\"topic\":\"Launch\",\"status\":\"to film\"}}'")
def gsheet_append(
    sheet: str = typer.Argument(..., help="Sheet URL, id or exact title"),
    row: str = typer.Option(..., "--row", help="JSON object keyed by column names; an unknown column is refused"),
    tab: Optional[str] = typer.Option(None, "--tab", help="Tab name; the first tab if left out"),
):
    """Add one row after the data. Writes to the Sheet at once."""
    from .commands.gsheet_commands import handle_gsheet_append
    handle_gsheet_append(sheet, row, tab=tab)


@gsheet_app.command("update", epilog=f"Example:  co gsheet update {_SHEET_ID} --tab Videos --row 7 --set status=published --set views_7d=1200")
def gsheet_update(
    sheet: str = typer.Argument(..., help="Sheet URL, id or exact title"),
    row_number: int = typer.Option(..., "--row", help="Row number, as _row in co gsheet read"),
    sets: List[str] = typer.Option(..., "--set", metavar="COLUMN=VALUE", help="A cell to change; repeatable"),
    tab: Optional[str] = typer.Option(None, "--tab", help="Tab name; the first tab if left out"),
):
    """Change the named cells of one row; the rest of the row stays. Writes to the Sheet at once."""
    from .commands.gsheet_commands import handle_gsheet_update
    handle_gsheet_update(sheet, row_number, sets, tab=tab)


_YOUTUBE_LOGIN = "Run co auth google once first; YouTube uses the same Google login as co gmail."
_YOUTUBE_PREVIEW = ("Without --confirm you only get a preview, which prints the exact command "
                    "to run with its --confirm code. " + _YOUTUBE_LOGIN)
_YOUTUBE_CHANNEL = "UCa1b2C3d4E5f6G7h8I9j0kL"  # the shape YouTube gives channel IDs
youtube_app = _typer_app(help="Read your YouTube channel and videos, upload videos, and edit titles and descriptions. "
                              "Uploads and edits happen only with --confirm; without it you get a preview.",
                         epilog=f"Example:  co youtube list -n 5  |  {_YOUTUBE_LOGIN}")
app.add_typer(youtube_app, name="youtube")


@youtube_app.callback(invoke_without_command=True)
def youtube_callback(ctx: typer.Context,
                     json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    if ctx.invoked_subcommand is None:
        from .commands.youtube_commands import handle_youtube_list
        handle_youtube_list(json_output=json_output)
    elif json_output:
        raise typer.BadParameter("Place --json after the subcommand; see co youtube --help.")


@youtube_app.command("channel", epilog=f"Example:  co youtube channel @yourhandle  |  {_YOUTUBE_LOGIN}")
def youtube_channel(target: Optional[str] = typer.Argument(None, help="Channel ID (starts with UC), @handle, or channel URL; default is your channel"),
                    json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Show a channel's name, subscriber count and uploads playlist ID. Read-only."""
    from .commands.youtube_commands import handle_youtube_channel
    handle_youtube_channel(target, json_output=json_output)


@youtube_app.command("list", epilog=f"Example:  co youtube list @yourhandle -n 10  |  {_YOUTUBE_LOGIN}")
def youtube_list(target: Optional[str] = typer.Argument(None, help="Channel ID, @handle or URL; default is your channel"),
                 last: int = typer.Option(20, "--last", "-n", min=1, max=200, help="How many videos to show"),
                 json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """List a channel's recent uploads, numbered so co youtube video 3 can pick one. Read-only."""
    from .commands.youtube_commands import handle_youtube_list
    handle_youtube_list(target, last, json_output=json_output)


@youtube_app.command("video", epilog=f"Example:  co youtube video 3  |  co youtube video https://youtu.be/aBc123XyZ_0  |  {_YOUTUBE_LOGIN}")
def youtube_video(item: str = typer.Argument(..., help="Number from your last co youtube list, video ID, or URL"),
                  json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Show one video's title, description, visibility and view, like and comment counts, without downloading it. Read-only."""
    from .commands.youtube_commands import handle_youtube_video
    handle_youtube_video(item, json_output=json_output)


@youtube_app.command("put", epilog=(
    f"Example:  co youtube put talk.mp4 --title \"Launch talk\" --channel {_YOUTUBE_CHANNEL}  |  "
    f"co youtube put talk.mp4 --title \"Launch talk\" --channel {_YOUTUBE_CHANNEL} --confirm <code from the preview>  |  "
    "Uploads are private unless you pass --privacy, and YouTube can still keep them private "
    f"while the Google app doing the upload is unverified. {_YOUTUBE_PREVIEW}"))
def youtube_put(path: str = typer.Argument(..., help="Local video file"),
                title: str = typer.Option(..., "--title", help="Video title, up to 100 characters, no < or >"),
                channel: str = typer.Option(..., "--channel", help="Your channel ID (starts with UC, see co youtube channel); checked again before upload"),
                description: str = typer.Option("", "--description", help="Video description, up to 5000 bytes, no < or >"),
                privacy: str = typer.Option("private", "--privacy", help="private, unlisted, or public"),
                category: str = typer.Option("22", "--category", help="YouTube category number; 22 is People & Blogs"),
                dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; also the default without --confirm"),
                confirm: Optional[str] = typer.Option(None, "--confirm", help="Code printed by the preview; uploads exactly that plan, once"),
                json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Upload a local video to your YouTube channel. Previews first; Uploads only when you pass the preview's --confirm code."""
    from .commands.youtube_commands import handle_youtube_put
    handle_youtube_put(path, title, channel, description, privacy, category, dry_run, confirm, json_output)


@youtube_app.command("update", epilog=(
    "Example:  co youtube update 3 --title \"New title\"  |  "
    f"co youtube update aBc123XyZ_0 --title \"New title\" --confirm <code from the preview>  |  {_YOUTUBE_PREVIEW}"))
def youtube_update(item: str = typer.Argument(..., help="Number from your last co youtube list, video ID, or URL"),
                   title: Optional[str] = typer.Option(None, "--title", help="New title"),
                   description: Optional[str] = typer.Option(None, "--description", help="New description"),
                   dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; also the default without --confirm"),
                   confirm: Optional[str] = typer.Option(None, "--confirm", help="Code printed by the preview; applies exactly that edit, once"),
                   json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Edit a video's title or description; privacy and other settings are left alone. Previews first; Changes the video only with the preview's --confirm code."""
    from .commands.youtube_commands import handle_youtube_update
    handle_youtube_update(item, title, description, dry_run, confirm, json_output)


# TikTok stops short of TikTok itself. `post` seals a local plan and `inspect`
# reads login evidence from a browser tab the caller already owns. There is no
# submission adapter: nobody has yet seen the logged-in upload form, and a
# publish button written from guesses would be a publish button nobody tested.
tiktok_app = _typer_app(
    help="Experimental: TikTok local post plans and read-only browser readiness. Upload/publish is not implemented. "
         "Read-only on TikTok.",
    epilog="Example:  co tiktok post clip.mp4 --caption \"Launch day\" --account @yourhandle")
app.add_typer(tiktok_app, name="tiktok",
              short_help="Experimental: TikTok post plans and read-only readiness. Nothing is uploaded.")


@tiktok_app.callback(invoke_without_command=True)
def tiktok_callback(ctx: typer.Context):
    if ctx.invoked_subcommand is None:
        print(ctx.get_help())
        print("Start a local post plan: co tiktok post --help")


@tiktok_app.command("post", epilog="Example:  co tiktok post clip.mp4 --caption \"Launch day\" --account @yourhandle")
def tiktok_post(path: str = typer.Argument(..., help="Local video file; it is never uploaded"),
                caption: str = typer.Option(..., "--caption", help="Post caption, up to 2200 characters"),
                account: str = typer.Option(..., "--account", help="The @handle you mean to post as; not checked against a TikTok login"),
                dry_run: bool = typer.Option(False, "--dry-run", help="Preview only (the default)"),
                confirm: Optional[str] = typer.Option(None, "--confirm", help="Check a plan's code, then stop: posting to TikTok is not built yet"),
                json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Check a video and caption and print the TikTok post plan. Read-only: nothing is uploaded, drafted, posted or saved."""
    from .commands.tiktok_commands import handle_tiktok_post
    handle_tiktok_post(path, caption, account, dry_run, confirm, json_output)


@tiktok_app.command("inspect", epilog="Example:  co tiktok inspect --tab <tab-id>")
def tiktok_inspect(tab: str = typer.Option(..., "--tab", help="An existing co browser tab owned by this task"),
                   json_output: bool = typer.Option(False, "--json", help="Print one JSON object")):
    """Capture and verify login/readiness evidence; never click or upload. Writes local evidence: screenshots and a saved page context."""
    from .commands.tiktok_browser_commands import handle_inspect
    handle_inspect(tab, json_output)

from .commands.gcalendar_commands import gcalendar_app
gcalendar_app.info.cls = _OneSuggestion
app.add_typer(gcalendar_app, name="gcalendar")

from .commands.synology_cli import syno_app
app.add_typer(syno_app, name="syno")

# WeChat (#3146): read the owner's own WeChat for Mac history locally, read-only. macOS only.
from .commands.wechat_commands import wechat_app
app.add_typer(wechat_app, name="wechat")

# Linear (#2049): our own commands on Linear's GraphQL API, with LINEAR_API_KEY.
from .commands.linear_commands import linear_app
app.add_typer(linear_app, name="linear")
# The vault agents may use and never see. Experimental: tested with a made-up
# Keychain and dialog, never yet with the real ones.
from .commands.vault_commands import vault_app
app.add_typer(vault_app, name="vault",
              short_help="Experimental: sign in with a saved password the agent never sees.")
# MuJoCo: a robot simulator an agent can work in, one small command at a time.
from .commands.mujoco_commands import mujoco_app
app.add_typer(mujoco_app, name="mujoco",
              short_help="Experimental: move, film and test a robot in the MuJoCo physics simulator.")
# Canny feedback boards (#2050): our own commands on Canny's REST API.
from .commands.canny_commands import canny_app
app.add_typer(canny_app, name="canny")
# Asana: our own commands on Asana's REST API, with ASANA_ACCESS_TOKEN.
from .commands.asana_commands import asana_app
app.add_typer(asana_app, name="asana")
# Notion: read-only commands on Notion's REST API, with NOTION_API_KEY.
from .commands.notion_commands import notion_app
app.add_typer(notion_app, name="notion")
# Granola (#3223, #3249): read-only personal meeting summaries on Granola's API v1, with GRANOLA_API_KEY.
from .commands.granola_commands import granola_app
app.add_typer(granola_app, name="granola")
# MCP (#2048): the servers and account connectors Codex already has, called without a model turn.
from .commands.mcp_commands import mcp_app
app.add_typer(mcp_app, name="mcp")


# Jira: read-only source commands, owned by the command module.
from .commands.jira_commands import jira_app
app.add_typer(jira_app, name="jira")


# Obsidian: local Markdown notes with explicit folder selection.
obsidian_app = _typer_app(
    help="Browse Obsidian vaults, find changed notes, and read or search selected notes. "
         "Preview changes before creating, appending to or replacing text in notes.\n\n"
         "Run co obsidian on its own to list all registered vaults, including unavailable ones. "
         "If a vault is available, the output suggests a command to browse it. "
         "Use --folder to choose where to look for notes.\n\n"
         "Writes: Numbered lists save row numbers outside the vault for 15 minutes. "
         "JSON lists do not save row numbers. "
         "create, append and replace save a note only with --yes --expect from a preview.\n\n"
         "All Obsidian commands work offline.\n\n"
         "Exit 0 means the list loaded, even if it is empty. "
         "Exit 1 means the list could not be read or its row numbers could not be saved. "
         "Exit 2 means an argument is invalid. Check the error and this help.",
    epilog='Example:  co obsidian\n\n'
           'Example:\n\nco obsidian ls --vault Personal --folder Course',
    invoke_without_command=True,
)
app.add_typer(obsidian_app, name="obsidian")


@obsidian_app.command("changes", epilog="Example:  co obsidian changes --since 2026-11-20T00:00:00Z --folder Course --json")
def _obsidian_changes(
    since: str = typer.Option(..., "--since", help="List notes modified since this ISO date and time, including its timezone."),
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault name or path; required when several vaults are available."),
    folders: List[str] = typer.Option(..., "--folder", help="Selected vault-relative folder path; repeat for several folders. Use . only for the whole vault."),
    json_output: bool = typer.Option(False, "--json", help="Print since, until and items as JSON; send the next command to stderr."),
):
    """List notes changed in selected folders, oldest first. Read-only.

    Checks filenames and modification times without opening note bodies.
    Writes no files or saved row numbers. Each item has an ID, title, time,
    path, folder and link. Use its short path or ID with show and the same scope.

    --since needs a timezone and cannot be in the future. The returned until
    is the time this call started; use it as the next --since after processing
    the result. A note at the boundary can appear again. Deleted notes are
    absent; changes that preserve the file's modification time may be missed.

    Exit 0 means the list is complete, possibly empty. Exit 1 means a file or
    folder could not be checked; retry after checking access. Exit 2 means an
    argument or scope is invalid. Errors go to stderr without partial JSON.
    """
    from .commands.obsidian_commands import handle_obsidian_changes
    handle_obsidian_changes(since, vault=vault, folders=folders, json_output=json_output)


@obsidian_app.command("show", epilog="Example:  co obsidian show Course/Note.md --folder Course\n\n"
                                   "Example:  co obsidian show Course/Note.md --folder Course --json")
def _obsidian_show(
    identifier: str = typer.Argument(..., help="Path listed by changes, such as Course/Note.md, or a note ID."),
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault name or path; required when several vaults are available."),
    folders: List[str] = typer.Option(..., "--folder", help="Allowed vault-relative folder path; repeat for several folders. The ID does not grant access."),
    json_output: bool = typer.Option(False, "--json", help="Print id, title, text, author, time, link, path, folder, properties, tags and links."),
):
    """Read one current Obsidian note. Read-only.

    After co obsidian changes, copy the listed path, such as Course/Note.md.
    Use the same vault and folders. Paths start at the vault root. You can
    also paste the note ID from changes. For a citation, omit its obsidian:
    prefix. Start a path with ./ if it starts with a dash or looks like an ID
    or citation.

    Reads only the selected Markdown file and saves nothing. Plain output is
    the original Markdown. Use --json for its text, tags, properties and links.
    It does not open linked notes or attachments. Hints and errors go to stderr.

    Exit 0 means success. Exit 1 means the note could not be read or parsed.
    Exit 2 means the path, ID or scope was invalid.
    """
    from .commands.obsidian_commands import handle_obsidian_show
    handle_obsidian_show(identifier, vault=vault, folders=folders, json_output=json_output)


@obsidian_app.callback(invoke_without_command=True)
def _obsidian_default(ctx: typer.Context):
    """List all registered vaults when no Obsidian subcommand is given."""
    if ctx.invoked_subcommand is None:
        from .commands.obsidian_commands import handle_obsidian_vaults
        handle_obsidian_vaults()


@obsidian_app.command("vaults", epilog="Example:  co obsidian vaults\n\nExample:  co obsidian vaults --json")
def _obsidian_vaults(
    json_output: bool = typer.Option(
        False, "--json", help="Print all registered vaults as JSON and send the suggested next command to stderr."
    ),
):
    """List registered vaults with their paths, availability and open status without changing notes.

    Reads the vault registry and checks which vault folders exist without
    opening notes. Writes temporary row numbers and vault paths outside the
    vault when showing a numbered list. The numbers expire after 15 minutes.
    --json does not save row numbers.
    A closed vault can still be read. If a vault is available, the output
    suggests a command to list its folders.
    Use a number from the latest list, for example co obsidian ls --vault 1.
    The number works for 15 minutes. A unique vault name or path also works.

    Exit 0 means the list loaded, even if it is empty. If it is empty, open a
    vault in Obsidian or give ls its path.
    Exit 1 means the vault list could not be read or its row numbers could
    not be saved. See the error message.
    Exit 2 means an argument is invalid. Check this help for valid options.
    """
    from .commands.obsidian_commands import handle_obsidian_vaults
    handle_obsidian_vaults(json_output=json_output)


@obsidian_app.command("ls", short_help="List a vault's folders or the Markdown notes in selected folders. Read-only.",
                      epilog='Example:  co obsidian ls --vault 1\n\n'
                             'Example:  co obsidian ls --vault Personal --folder 1')
def _obsidian_ls(
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault row, unique registered name, or path; omit when only one is available"),
    folders: List[str] = typer.Option(None, "--folder", help="Folder row or vault-relative path; repeat to select several; '.' selects the whole vault"),
    last: int = typer.Option(20, "--last", "-n", min=1, max=250, help="At most this many notes, most recently modified first"),
    ids: bool = typer.Option(False, "--ids", help="Use relative note paths instead of row numbers"),
    json_output: bool = typer.Option(False, "--json", help="Print the result as JSON; no row numbers are saved"),
):
    """List a vault's folders or the Markdown notes in selected folders. Read-only.

    With no --folder, the command lists folders and Markdown filenames at the
    top of the vault. When folders are listed, the output suggests a command
    to list notes in the first folder.
    Pass a number from that vault's latest folder list or a path such as
    Course to --folder. For a folder named 1, use --folder ./1.

    With --folder, shows the latest 20 notes by default. Use -n up to 250.
    Numbered rows show filenames, with a parent path when a name repeats.
    Row numbers work for 15 minutes. JSON output does not save them.

    Exit 0 means the list loaded. If it is empty, check the folder selection.
    Exit 1 means a file or vault could not be read, or the list could not be
    saved. The error message shows what to do next.
    Exit 2 means the arguments or selection are invalid. Check this help or
    choose a vault by its path if several vaults have the same name.
    """
    from .commands.obsidian_commands import handle_obsidian_ls
    handle_obsidian_ls(vault=vault, folders=folders or (), last=last, ids=ids, json_output=json_output)


@obsidian_app.command("read", epilog="Example:  co obsidian read 1\n\n"
                                    "Example:  co obsidian read Course/Note.md --folder Course")
def _obsidian_read(
    ref: str = typer.Argument(..., help="Note path, exact filename title, or row number from ls or search"),
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault name or path for an explicit scope"),
    folders: List[str] = typer.Option(None, "--folder", help="Vault-relative folder; required for a note path or title; repeat to select several"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID shown by ls or search (lasts 15 minutes)"),
    json_output: bool = typer.Option(False, "--json", help="Print the full note record as JSON"),
    raw: bool = typer.Option(False, "--raw", help="Show original Markdown in a terminal"),
):
    """Read a note by row number, path or exact filename title. Read-only.

    Use a row number from a note list (ls --folder or search), not a folder list.
    Note rows last 15 minutes.
    If the list suggests a read command with --listing, copy it to use those
    same note numbers even after you list or search again.
    You can read a row without giving its vault or folders again. If you
    give --vault with a row, also give its --folder. Both must match the list.
    For a path or title, give --folder and use --vault if several vaults are
    available.

    The terminal shows formatted Markdown. Use --raw for the original text
    or --json for the full note record. Piped output is raw by default.
    Follow-up command hints are sent to standard error so they stay separate
    from the note text.

    Exit 0 means the note was read.
    Exit 1 means the note could not be found or read. Use its path if several
    notes have the same title.
    Exit 2 means the arguments or selection are invalid, or the row expired.
    Check the vault and folders or list notes again.
    """
    from .commands.obsidian_commands import handle_obsidian_read
    handle_obsidian_read(ref, vault=vault, folders=folders or (), listing=listing, json_output=json_output, raw=raw)


@obsidian_app.command("search", epilog='Example:\n\nco obsidian search "logic lecture" --folder Course')
def _obsidian_search(
    query: str = typer.Argument(..., help="All terms must match; quote phrases inside the query for an exact phrase"),
    vault: Optional[str] = typer.Option(None, "--vault", help="Registered vault name or path; omit only when one vault is available"),
    folders: List[str] = typer.Option(..., "--folder", help="Vault-relative folder, repeat to select several; '.' selects the whole vault"),
    last: int = typer.Option(20, "--last", "-n", min=1, max=250, help="At most this many matches, title matches first"),
    ids: bool = typer.Option(False, "--ids", help="Use relative note paths instead of row numbers"),
    json_output: bool = typer.Option(False, "--json", help="Print search hits as JSON; no row numbers are saved"),
):
    """Search selected notes across title, body, tags, properties and links. Read-only.

    All query terms must match, ignoring case. The example finds notes matching
    both logic and lecture. Quotes inside the query keep a phrase together.
    A query can match any field. Use co obsidian read with --json to check
    a tag, property or link in a matching note.

    Shows at most 20 matches by default, with title matches first. Row numbers
    work for 15 minutes. JSON output does not save them. Repeat --folder to
    search several folders.

    Exit 0 means the search completed. If nothing matched, try a simpler query
    in the same folders.
    Exit 1 means a file or vault could not be read, or the list of matches
    could not be saved. The error message shows what to do next.
    Exit 2 means the query, arguments or selection are invalid. Check this help.
    """
    from .commands.obsidian_commands import handle_obsidian_search
    handle_obsidian_search(query, vault=vault, folders=folders, last=last, ids=ids, json_output=json_output)


@obsidian_app.command("create", epilog="Example:\n\n"
                                      "co obsidian create Lab/plan.md --folder Lab --content Draft")
def _obsidian_create(
    note_path: str = typer.Argument(..., help="Vault-relative .md path; parent folder must already exist"),
    content: str = typer.Option(..., "--content", help="Exact UTF-8 text; '-' reads standard input"),
    vault: Optional[str] = typer.Option(None, "--vault", help="Registered vault name or path; omit only when one vault is available"),
    folders: List[str] = typer.Option(..., "--folder", help="Vault-relative folder, repeat to select several; '.' selects the whole vault"),
    yes: bool = typer.Option(False, "--yes", help="Create with --expect from a preview; otherwise preview without writing"),
    expect: Optional[str] = typer.Option(None, "--expect", help="Required with --yes: unchanged confirmation hash from the preview"),
    json_output: bool = typer.Option(False, "--json", help="Print the preview or operation result as JSON; Next goes to stderr"),
):
    """Create a Markdown note in an existing folder. It previews until --yes --expect. Writes one note.

    The path is relative to the vault and must be inside the selected folders.
    An existing note stays as it is. Choose a folder that already exists.
    On Windows, run the printed command in PowerShell.
    The command rejects paths in .obsidian, .trash and .git and paths through
    symbolic links.
    You can create an empty note. The command works offline.

    --yes requires --expect from a preview; neither flag alone writes.
    The preview shows a command under Next to save the note. Its --expect
    value checks that the path, folders and text match the preview. If you
    used --content -, pipe the same text into the command again.
    --content - requires a pipe; it never waits for interactive typing.

    Exit 0 means the preview or write succeeded. Use the suggested read
    command to check a saved note.
    Exit 1 means the file already exists, a file or folder could not be
    opened or written, or the preview no longer matches. See the error
    message. If anything changed since the preview, run it again.
    Exit 2 means an argument or path is invalid. Check this help.
    """
    from .commands.obsidian_commands import handle_obsidian_write
    handle_obsidian_write("create", note_path, content, vault=vault, folders=folders,
                          yes=yes, expect=expect, json_output=json_output)


@obsidian_app.command("append", epilog='Example:\n\nco obsidian ls --vault Personal --folder Course\n\n'
                                      'Example:  co obsidian append 1 --content "Review complete"')
def _obsidian_append(
    note_path: str = typer.Argument(..., help="Note row number for a preview, or a vault-relative path"),
    content: str = typer.Option(..., "--content", help="Exact UTF-8 text to append; '-' reads standard input"),
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault name or path; omit for a numbered row or when one vault is available"),
    folders: List[str] = typer.Option(None, "--folder", help="Vault-relative folder, required for a note path; repeat to select several; '.' selects the whole vault"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Use the rows from a specific ls or search list (lasts 15 minutes)"),
    yes: bool = typer.Option(False, "--yes", help="Write to a note path. For a row, preview and run the command shown after Next"),
    expect: Optional[str] = typer.Option(None, "--expect", help="Required with --yes: unchanged confirmation hash from the preview"),
    json_output: bool = typer.Option(False, "--json", help="Print the preview or operation result as JSON; Next goes to stderr"),
):
    """Append to an existing Markdown note. It previews until --yes --expect. Writes one note.

    Pick a note number such as 1 from ls with --folder, or from
    search. The list supplies the vault and folders for the preview.
    Note rows last 15 minutes. Use --listing to choose a specific list.

    On Windows, run the printed command in PowerShell.
    Keeps the original text and frontmatter. Adds a line break if needed,
    using CRLF if present, otherwise LF. Empty input changes nothing.
    Append replaces the file, keeping permission bits but not ownership,
    extended attributes or ACLs. Pause other editors or sync tools while
    confirming, because they can still write to the file and cause lost changes.

    --yes requires --expect from a preview; neither flag alone writes.
    The preview shows a command under Next to save the change. Its --expect
    value checks that the note, folders and text match the preview. If you
    used --content -, pipe the same text into the command again.
    --content - requires a pipe; it never waits for interactive typing.

    Exit 0 means the preview or write succeeded. Read the note to verify a
    write or check an interrupted append.
    Exit 1 means the note is missing, the write failed, or the preview no
    longer matches. See the error message and preview again if needed.
    Exit 2 means an argument or path is invalid. Check this help.
    """
    from .commands.obsidian_commands import handle_obsidian_write
    handle_obsidian_write("append", note_path, content, vault=vault, folders=folders or (),
                          yes=yes, expect=expect, json_output=json_output, listing=listing)


@obsidian_app.command("replace", epilog='Example:\n\nco obsidian ls --vault Personal --folder Course\n\n'
                                       'Example:  co obsidian replace 1 --old "Due Friday" --content "Due Monday"')
def _obsidian_replace(
    note_path: str = typer.Argument(..., help="Note row number for a preview, or a vault-relative path"),
    old: str = typer.Option(..., "--old", help="Text in the note to replace: within one line, without tabs, and found exactly once"),
    content: str = typer.Option(..., "--content", help="Exact UTF-8 text to put there; '-' reads standard input"),
    vault: Optional[str] = typer.Option(None, "--vault", help="Vault name or path; omit for a numbered row or when one vault is available"),
    folders: List[str] = typer.Option(None, "--folder", help="Vault-relative folder, required for a note path; repeat to select several; '.' selects the whole vault"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Use the rows from a specific ls or search list (lasts 15 minutes)"),
    yes: bool = typer.Option(False, "--yes", help="Write to a note path. For a row, preview and run the command shown after Next"),
    expect: Optional[str] = typer.Option(None, "--expect", help="Required with --yes: unchanged confirmation hash from the preview"),
    json_output: bool = typer.Option(False, "--json", help="Print the preview or operation result as JSON; Next goes to stderr"),
):
    """Replace one passage in a Markdown note. It previews until --yes --expect. Writes one note.

    Copy --old from the note as it is written there, for example from
    co obsidian read. It must occur exactly once. If it occurs more often,
    give more of the line. An empty --content removes the passage.
    The rest of the note stays byte for byte as it was.

    Pick a note number such as 1 from ls with --folder, or from
    search. Note rows last 15 minutes. Use --listing to choose a list.

    On Windows, run the printed command in PowerShell.
    Replace writes a new file, keeping permission bits but not ownership,
    extended attributes or ACLs. Pause other editors or sync tools while
    confirming, because they can still write to the file and cause lost changes.

    --yes requires --expect from a preview; neither flag alone writes.
    The preview shows a command under Next to save the change. If you
    used --content -, pipe the same text into the command again.
    --content - requires a pipe; it never waits for interactive typing.

    Exit 0 means the preview or write succeeded.
    Exit 1 means the text was not found or was found more than once, the
    write failed, or the preview no longer matches. See the error message.
    Exit 2 means an argument or path is invalid. Check this help.
    """
    from .commands.obsidian_commands import handle_obsidian_write
    handle_obsidian_write("replace", note_path, content, vault=vault, folders=folders or (),
                          yes=yes, expect=expect, json_output=json_output, listing=listing, old=old)


# OneNote (#1887): the notebooks `co auth microsoft` grants since 1.8.9.
onenote_app = _typer_app(
    help="Your OneNote pages. Bare co onenote shows recent pages; ls shows notebooks. Reading is Read-only.",
    epilog='Example:  co onenote ls && co onenote pages 2 && co onenote read 1',
    invoke_without_command=True,
)
app.add_typer(onenote_app, name="onenote")


@onenote_app.callback(invoke_without_command=True)
def _onenote_default(ctx: typer.Context):
    """Show recent pages when no OneNote subcommand is given."""
    if ctx.invoked_subcommand is None:
        from .commands.onenote_commands import handle_onenote_pages
        handle_onenote_pages()


@onenote_app.command("ls", epilog="Example:  co onenote ls")
def _onenote_ls(show_ids: bool = typer.Option(False, "--ids", help="Also show full section IDs for scripts")):
    """List notebooks with numbered sections for pages/create. Read-only."""
    from .commands.onenote_commands import handle_onenote_ls
    handle_onenote_ls(show_ids=show_ids)


@onenote_app.command("pages", epilog='Example:  co onenote pages')
def _onenote_pages(section: Optional[str] = typer.Argument(None, help="Section number from co onenote ls, name or id; omit for recent pages"),
                   limit: int = typer.Option(20, "--limit", min=1, max=100, help="At most this many pages"),
                   listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID to pin a section number"),
                   show_ids: bool = typer.Option(False, "--ids", help="Also show full page IDs for scripts")):
    """List recent pages with numbers, across notebooks or in one section. Read-only."""
    from .commands.onenote_commands import handle_onenote_pages
    handle_onenote_pages(section, limit, listing=listing, show_ids=show_ids)


@onenote_app.command("read", epilog='Example:  co onenote read 1')
def _onenote_read(page: Optional[str] = typer.Argument(None, help="Page number from co onenote pages, exact title or id"),
                  listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID to pin a page number")):
    """Read a numbered page as plain text. Use pages first to get a number, or omit it to browse. Read-only."""
    from .commands.onenote_commands import handle_onenote_read
    handle_onenote_read(page, listing=listing)


@onenote_app.command("search", epilog='Example:  co onenote search "week 5" && co onenote read 1')
def _onenote_search(words: str = typer.Argument(..., help="Words to find in page titles, together and in any case"),
                    limit: int = typer.Option(20, "--limit", min=1, max=100, help="At most this many pages"),
                    show_ids: bool = typer.Option(False, "--ids", help="Also show full page IDs for scripts")):
    """Find pages by words in their title, numbered for read and append. Page text is not searched. Read-only."""
    from .commands.onenote_commands import handle_onenote_search
    handle_onenote_search(words, limit, show_ids=show_ids)


@onenote_app.command("append", epilog='Example:  co onenote append "Week 5" "One more result."')
def _onenote_append(page: str = typer.Argument(..., help="Page number from co onenote pages or search, exact title or id"),
                    text: Optional[str] = typer.Argument(None, help="Text to add; omitted means stdin"),
                    listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID to pin a page number")):
    """Add text at the end of a page; what is already there stays as it is. Prints the page id. Writes to OneNote."""
    from .commands.onenote_commands import handle_onenote_append
    handle_onenote_append(page, text, listing=listing)


@onenote_app.command("create", epilog='Example:  co onenote create 2 "Week 5" "Results went here."')
def _onenote_create(section: str = typer.Argument(..., help="Section number from co onenote ls, exact name or id"),
                    title: str = typer.Argument(..., help="Page title"),
                    text: Optional[str] = typer.Argument(None, help="Page text; omitted means stdin"),
                    listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID to pin a section number")):
    """Create a page in a section numbered by ls; never changes an existing one. Prints its id and link. Writes to OneNote."""
    from .commands.onenote_commands import handle_onenote_create
    handle_onenote_create(section, title, text, listing=listing)


from .commands.onenote_source_commands import add_source_commands as _onenote_source_commands
_onenote_source_commands(onenote_app)  # changes / show --json: the REM source contract (DD-081)


# Your own OneDrive by path, and OneDrive / SharePoint folders shared by link (#3679), from the
# `co auth microsoft` sign-in. A share link has "://" in it, which no OneDrive path can.
onedrive_app = _typer_app(
    help="Files in your own OneDrive, by path like Documents/report.pdf, or in a OneDrive or SharePoint folder someone "
         "shared with you by link. ls and search read; put, mkdir, mv and rm change your OneDrive.",
    epilog="Example:  co onedrive ls Documents  |  co onedrive put report.pdf --to https://contoso-my.sharepoint.com/:f:/g/personal/...",
    no_args_is_help=True,
)
app.add_typer(onedrive_app, name="onedrive")


@onedrive_app.command("ls", epilog="Example:  co onedrive ls  |  co onedrive ls \"Documents/2026\" --json  |  co onedrive ls https://contoso-my.sharepoint.com/:f:/g/personal/...")
def _onedrive_ls(where: str = typer.Argument("/", metavar="[PATH|LINK]", help="A folder in your OneDrive, like Documents/2026, or a share link as the person sent it; default is the top of your OneDrive"),
                 as_json: bool = typer.Option(False, "--json", help="One JSON object per item, with id, size and web link")):
    """List a folder in your OneDrive or behind a share link (path or name, size, last change). Read-only."""
    from .commands.onedrive_commands import handle_onedrive_ls, handle_onedrive_own_ls
    (handle_onedrive_ls if "://" in where else handle_onedrive_own_ls)(where, as_json=as_json)


@onedrive_app.command("search", epilog="Example:  co onedrive search \"Q3 report\" -n 10  |  co onedrive search invoice --json")
def _onedrive_search(words: str = typer.Argument(..., help="Words in the file's name or text"),
                     last: int = typer.Option(20, "--last", "-n", min=1, help="At most this many results"),
                     as_json: bool = typer.Option(False, "--json", help="One JSON object per item, with id, size and web link")):
    """Search your own OneDrive and print each match's path. Read-only."""
    from .commands.onedrive_commands import handle_onedrive_search
    handle_onedrive_search(words, last=last, as_json=as_json)


@onedrive_app.command("get", epilog="Example:  co onedrive get \"Documents/2026/report.pdf\" --to ~/Downloads  |  co onedrive get <share-link> report.pdf")
def _onedrive_get(where: str = typer.Argument(..., metavar="PATH|LINK", help="A file in your OneDrive, like Documents/report.pdf, or a share link as the person sent it"),
                  name: str = typer.Argument("", help="With a link to a folder: the file's name, as co onedrive ls shows it"),
                  to: str = typer.Option(".", "--to", help="Folder or file path to save to; an existing file is never overwritten")):
    """Download a file to this machine. Writes one new local file; OneDrive is only read."""
    from .commands.onedrive_commands import handle_onedrive_get, handle_onedrive_own_get
    if "://" in where:
        return handle_onedrive_get(where, name, to)
    if name:
        print("A path names the whole file; put quotes around one with spaces. Next: co onedrive get --help")
        raise typer.Exit(2)
    handle_onedrive_own_get(where, to)


@onedrive_app.command("put", epilog="Example:  co onedrive put report.pdf --in Documents/2026  |  co onedrive put signed-letter.pdf --to <share-link>")
def _onedrive_put(file: str = typer.Argument(..., help="Local file to upload"),
                  folder: Optional[str] = typer.Option(None, "--in", metavar="PATH", help="Folder in your own OneDrive to put it in; / is the top"),
                  to: Optional[str] = typer.Option(None, "--to", metavar="LINK", help="Share link to the folder to upload into"),
                  replace: bool = typer.Option(False, "--replace", help="Replace a file of the same name; without it, an existing file is kept and nothing is uploaded")):
    """Upload a file into a folder of your OneDrive (--in) or one shared by link (--to). Writes there at once; a shared link must allow editing."""
    from .commands.onedrive_commands import handle_onedrive_own_put, handle_onedrive_put
    if bool(folder) == bool(to) or (to and "://" not in to):
        print("Say where it goes: --in PATH for your own OneDrive, or --to LINK for a shared folder. Next: co onedrive put --help")
        raise typer.Exit(2)
    if to:
        handle_onedrive_put(file, to, replace=replace)
    else:
        handle_onedrive_own_put(file, folder, replace=replace)


@onedrive_app.command("mkdir", epilog="Example:  co onedrive mkdir Documents/2026")
def _onedrive_mkdir(path: str = typer.Argument(..., help="The new folder, like Documents/2026; the folder it goes in must be there")):
    """Create a folder in your OneDrive. Creates it at once; refuses a name that is already there."""
    from .commands.onedrive_commands import handle_onedrive_mkdir
    handle_onedrive_mkdir(path)


@onedrive_app.command("mv", epilog="Example:  co onedrive mv Documents/draft.pdf --to Archive/2026  |  co onedrive mv Documents/draft.pdf --name final.pdf")
def _onedrive_mv(path: str = typer.Argument(..., help="File or folder in your OneDrive, like Documents/draft.pdf"),
                 folder: Optional[str] = typer.Option(None, "--to", metavar="FOLDER", help="Folder to move it into; / is the top"),
                 name: Optional[str] = typer.Option(None, "--name", help="New name")):
    """Move a file or folder in your OneDrive, rename it, or both. Changes it at once; people who can open the new folder can then open the file."""
    if not folder and not name:
        print("Say where to move it (--to FOLDER), what to call it (--name), or both. Next: co onedrive mv --help")
        raise typer.Exit(2)
    from .commands.onedrive_commands import handle_onedrive_mv
    handle_onedrive_mv(path, folder=folder, name=name)


@onedrive_app.command("rm", epilog="Example:  co onedrive rm Documents/old.pdf")
def _onedrive_rm(path: str = typer.Argument(..., help="File or folder in your OneDrive, like Documents/old.pdf")):
    """Move a file, or a folder with all it holds, to your OneDrive's recycle bin (recoverable). Removes it at once."""
    from .commands.onedrive_commands import handle_onedrive_rm
    handle_onedrive_rm(path)


# Microsoft Teams (#1907): chats, joined teams and channels on work/school sign-ins.
teams_app = _typer_app(
    help="Your Microsoft Teams chats and joined teams (work or school accounts). Bare 'co teams' lists recent chats (Read-only); send previews by default and Sends only with --yes.",
    epilog="Example:  co teams chats  |  co teams read 1",
    invoke_without_command=True,
)
app.add_typer(teams_app, name="teams")


@teams_app.callback(invoke_without_command=True)
def _teams_default(ctx: typer.Context):
    """List recent Teams chats when no subcommand is given."""
    if ctx.invoked_subcommand is None:
        from .commands.teams_commands import handle_teams_chats
        handle_teams_chats()


@teams_app.command("check", epilog="Example:  co teams check  |  co teams check --json")
def _teams_check(
    json_output: bool = typer.Option(False, "--json", help="Print structured token, tenant and scope status as JSON"),
):
    """Check the Microsoft sign-in, tenant kind and granted Teams scopes. Read-only."""
    from .commands.teams_commands import handle_teams_check
    handle_teams_check(json_output=json_output)


@teams_app.command("chats", epilog="Example:  co teams chats  |  co teams chats --since 7d --unread  |  co teams chats --ids  |  co teams chats --json")
def _teams_chats(
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="At most this many chats, newest message first"),
    since: Optional[str] = typer.Option(None, "--since", help="Only chats with activity since 24h, 7d, 2w, 1m or an ISO date"),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only chats with unread messages"),
    show_ids: bool = typer.Option(False, "--ids", help="Also show full chat IDs for scripts"),
    json_output: bool = typer.Option(False, "--json", help="Print chats as JSON (IDs included); no row numbers are saved"),
):
    """List recent 1:1, group and meeting chats with numbers and unread status. Read-only."""
    from .commands.teams_commands import handle_teams_chats
    handle_teams_chats(limit=limit, since=since, unread_only=unread, show_ids=show_ids, json_output=json_output)


@teams_app.command("ls", epilog="Example:  co teams ls  |  co teams ls --ids")
def _teams_ls(
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="At most this many chats, newest message first"),
    since: Optional[str] = typer.Option(None, "--since", help="Only chats with activity since 24h, 7d, 2w, 1m or an ISO date"),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only chats with unread messages"),
    show_ids: bool = typer.Option(False, "--ids", help="Also show full chat IDs for scripts"),
    json_output: bool = typer.Option(False, "--json", help="Print chats as JSON (IDs included); no row numbers are saved"),
):
    """List recent 1:1, group and meeting chats with numbers (alias for chats). Read-only."""
    from .commands.teams_commands import handle_teams_chats
    handle_teams_chats(limit=limit, since=since, unread_only=unread, show_ids=show_ids, json_output=json_output)


@teams_app.command("read", epilog="Example:  co teams read 1  |  co teams read 1 --limit 50 --listing 0123456789abcdef0123456789abcdef  |  co teams read 19:abc@thread.v2 --json")
def _teams_read(
    chat: Optional[str] = typer.Argument(None, help="Chat row number from co teams chats, or full chat ID; omit to list chats"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=50, help="At most this many recent messages, shown oldest first"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID from co teams chats to pin a row number"),
    json_output: bool = typer.Option(False, "--json", help="Print messages as JSON in chronological order"),
):
    """Read messages from a numbered chat as plain text, in chronological order. Read-only."""
    from .commands.teams_commands import handle_teams_read
    handle_teams_read(chat, limit=limit, listing=listing, json_output=json_output)


@teams_app.command("send", epilog='Example:  co teams send 1 "On my way"  |  co teams send 19:abc@thread.v2 "On my way" --yes')
def _teams_send(
    chat: str = typer.Argument(..., help="Chat row number from co teams chats, or full chat ID"),
    text: Optional[str] = typer.Argument(None, help="Message text, or '-' / omit to read from standard input"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID from co teams chats to pin a row number"),
    yes: bool = typer.Option(False, "--yes", help="Actually send the message; without --yes this prints a preview and sends nothing"),
    json_output: bool = typer.Option(False, "--json", help="Print the preview, or the sent message, as JSON"),
):
    """Send a plain-text message to a Teams chat as you. Previews target chat and text by default; Sends only with --yes."""
    from .commands.teams_commands import handle_teams_send
    handle_teams_send(chat, text, listing=listing, yes=yes, json_output=json_output)


@teams_app.command("teams", epilog="Example:  co teams teams  |  co teams teams --ids  |  co teams teams --json")
def _teams_joined(
    show_ids: bool = typer.Option(False, "--ids", help="Also show full team IDs for scripts"),
    json_output: bool = typer.Option(False, "--json", help="Print joined teams as JSON (IDs included); no row numbers are saved"),
):
    """List the Microsoft Teams you have joined, numbered for channels. Read-only."""
    from .commands.teams_commands import handle_teams_teams
    handle_teams_teams(show_ids=show_ids, json_output=json_output)


@teams_app.command("channels", epilog="Example:  co teams channels 1  |  co teams channels 1 --ids  |  co teams channels 02bd9fd6-8f93-4758-87c3-1fb73740a315 --json")
def _teams_channels(
    team: str = typer.Argument(..., help="Team row number from co teams teams, or full team ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Optional listing ID from co teams teams to pin a row number"),
    show_ids: bool = typer.Option(False, "--ids", help="Also show full channel IDs for scripts"),
    json_output: bool = typer.Option(False, "--json", help="Print channels as JSON"),
):
    """List channels in a joined team (list-only; reading channel messages needs tenant admin consent for ChannelMessage.Read.All). Read-only."""
    from .commands.teams_commands import handle_teams_channels
    handle_teams_channels(team, listing=listing, show_ids=show_ids, json_output=json_output)


# Outlook command group. `co outlook` (no args) shows the Outlook inbox.
# Uses the MICROSOFT_* OAuth tokens saved to .env by `co auth microsoft`.
outlook_app = _typer_app(
    help="Your Outlook accounts: mail, scheduled sends, contacts and calendar. Bare 'co outlook' shows the default account's inbox (Read-only). "
         "--account EMAIL, before the command, uses another account connected with co auth microsoft --add.",
    epilog="Example:  co outlook inbox --unread  |  co outlook accounts",
)
app.add_typer(outlook_app, name="outlook")


@outlook_app.callback(invoke_without_command=True)
def outlook_callback(ctx: typer.Context,
                     account: Optional[str] = typer.Option(None, "--account", metavar="EMAIL",
                         help="Use this connected Microsoft account instead of the default; put it before the command. See co outlook accounts.")):
    """With no subcommand, show the Outlook inbox."""
    if account:
        from ..microsoft_accounts import AccountError, use
        try:
            use(account)
        except AccountError as error:
            print(error)
            raise typer.Exit(2) from None
    if ctx.invoked_subcommand is None:
        from .commands.outlook_commands import handle_outlook_inbox
        handle_outlook_inbox()


outlook_accounts_app = _typer_app(
    help="List the connected Microsoft accounts, pick the default or remove one. Bare 'co outlook accounts' lists them (Read-only).",
    epilog="Example:  co outlook accounts  |  co outlook accounts default sam@partner.example",
)
outlook_app.add_typer(outlook_accounts_app, name="accounts", rich_help_panel="Accounts")


@outlook_accounts_app.callback(invoke_without_command=True)
def outlook_accounts_callback(ctx: typer.Context,
                              json_output: bool = typer.Option(False, "--json", help="One JSON object per account")):
    """List connected Microsoft accounts and mark the default. Read-only."""
    if ctx.invoked_subcommand is None:
        from .commands.outlook_commands import handle_outlook_accounts
        handle_outlook_accounts(json_output=json_output)


@outlook_accounts_app.command("default", epilog="Example:  co outlook accounts default sam@partner.example")
def outlook_accounts_default(email: str = typer.Argument(..., metavar="EMAIL", help="A connected account (see co outlook accounts)")):
    """Make a connected account the default for every co outlook command. Changes which account the env file holds."""
    from .commands.outlook_commands import handle_outlook_accounts_default
    handle_outlook_accounts_default(email)


@outlook_accounts_app.command("remove", epilog="Example:  co outlook accounts remove sam@partner.example")
def outlook_accounts_remove(email: str = typer.Argument(..., metavar="EMAIL", help="A connected account that is not the default")):
    """Disconnect one extra account and keep the others. Removes its saved sign-in from this computer."""
    from .commands.outlook_commands import handle_outlook_accounts_remove
    handle_outlook_accounts_remove(email)


outlook_contact_app = _typer_app(
    help="Add, list, and search Outlook contacts. list and search are Read-only.",
    epilog="Example:  co outlook contact search sam",
    no_args_is_help=True,
)
outlook_app.add_typer(outlook_contact_app, name="contact", rich_help_panel="Contacts")

# Outlook is one product with three panes: Mail, Calendar, People. The
# calendar therefore lives here beside `contact`, not as a fourth top-level
# name an agent would have to guess (#816). Its leaves mirror `co gcalendar`.
from .commands.outlook_calendar_commands import outlook_calendar_app
outlook_app.add_typer(outlook_calendar_app, name="calendar", rich_help_panel="Calendar")


@outlook_contact_app.command("add", epilog="Example:  co outlook contact add \"Sam Lee\" sam@example.com")
def outlook_contact_add(
    name: str = typer.Argument(..., help="Contact display name"),
    email: str = typer.Argument(..., help="Contact email address"),
):
    """Save a contact with a name and email address. Creates it in your Outlook contacts."""
    from .commands.outlook_commands import handle_outlook_contact_add
    handle_outlook_contact_add(name, email)


@outlook_contact_app.command("list", epilog="Example:  co outlook contact list -n 50")
def outlook_contact_list(
    last: int = typer.Option(25, "--last", "-n", help="How many contacts to show"),
):
    """List saved Outlook contacts. Read-only."""
    from .commands.outlook_commands import handle_outlook_contact_list
    handle_outlook_contact_list(last=last)


@outlook_contact_app.command("search", epilog="Example:  co outlook contact search sam@example.com")
def outlook_contact_search(
    query: str = typer.Argument(..., help="Name or email substring"),
    last: int = typer.Option(25, "--last", "-n", help="How many matches to show"),
):
    """Search saved Outlook contacts by name or email. Read-only."""
    from .commands.outlook_commands import handle_outlook_contact_search
    handle_outlook_contact_search(query, last=last)


@outlook_app.command("send", rich_help_panel="Send", epilog="Examples:  co outlook send a@b.com \"Hi\" \"Quick note\"  |  "
                                    "cat body.txt | co outlook send a@b.com \"Report\" -  |  "
                                    "co outlook send a@b.com \"Invoice\" \"Attached\" --attach invoice.pdf --at +2h  |  "
                                    "co outlook send a@b.com \"Intro\" \"Draft for you to edit\" --draft")
def outlook_send(
    to: str = typer.Argument(..., help="Recipient email address (comma-separated for multiple)"),
    subject: str = typer.Argument(..., help="Subject line"),
    message: str = typer.Argument(..., help="Body (plain text, or '-' to read from stdin)"),
    cc: Optional[str] = typer.Option(None, "--cc", help="CC recipients (comma-separated)"),
    bcc: Optional[str] = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: Optional[List[str]] = typer.Option(None, "--attach", "-a", help="File to attach (repeat for multiple)"),
    at: Optional[str] = typer.Option(None, "--at", help="Schedule delivery: +30m, +2h, or UTC ISO time (2026-07-06T15:30:00Z); cancel before it goes out with co outlook cancel <#>"),
    draft: bool = typer.Option(False, "--draft", help="Save it to your Outlook Drafts instead of sending, to finish and send yourself; prints a link that opens it"),
):
    """Send an email from your Outlook account, now, scheduled with --at, or saved with --draft. Sends as you."""
    from .commands.outlook_commands import handle_outlook_send
    handle_outlook_send(to, subject, message, cc=cc, bcc=bcc, attachments=attach, at=at, draft=draft)


@outlook_app.command("folders", rich_help_panel="Mail", epilog="Example:  co outlook folders --mailbox quotes@example.com --json")
def outlook_folders(
    mailbox: Optional[str] = typer.Option(None, "--mailbox", help="Delegated mailbox address."),
    json_output: bool = typer.Option(False, "--json", help="Folder paths, IDs and counts."),
):
    """List folders and subfolders. Read-only."""
    from .commands.outlook_commands import handle_outlook_folders
    handle_outlook_folders(mailbox, json_output)


@outlook_app.command("inbox", rich_help_panel="Mail", epilog="Example:  co outlook inbox --unread -n 20  |  co outlook inbox --mailbox quotes@example.com --folder Inbox/Quotes --since 1d --json")
def outlook_inbox(
    last: Optional[int] = typer.Option(None, "--last", "-n", min=1, help="Newest N. Defaults to 10; with --since, the whole window."),
    mailbox: Optional[str] = typer.Option(None, "--mailbox", help="Delegated mailbox address (read only)."),
    folder: Optional[str] = typer.Option(None, "--folder", help="Path from co outlook folders, e.g. Inbox/Quotes."),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only unread emails"),
    since: str = typer.Option(
        None, "--since", metavar="30d|2026-06-01",
        help=("Everything in a window: Nd/Nw/Nm/Ny or a date. -n still caps it. "
              "A numbered list holds 500; --json has no limit."),
    ),
    until: str = typer.Option(None, "--until", help="End of the window; defaults to now"),
    json_output: bool = typer.Option(
        False, "--json", help="One JSON array of the provider's own fields, for a caller to parse",
    ),
):
    """List recent emails in your Outlook inbox. Read-only."""
    from .commands.outlook_commands import handle_outlook_inbox
    options = {"mailbox": mailbox, "folder": folder} if mailbox is not None or folder is not None else {}
    if last is None and not since:
        last = 10
    handle_outlook_inbox(last=last, unread=unread, since=since, until=until, json_output=json_output, **options)


@outlook_app.command("read", rich_help_panel="Mail", epilog="Examples:  co outlook read 3 --listing <listing-id>  |  co outlook read <message-id> --thread")
def outlook_read(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    thread: bool = typer.Option(False, "--thread", help="The whole conversation, oldest first, sent mail included; each email with its ID"),
    json_output: bool = typer.Option(False, "--json", help="One Graph message, including body, immutable ID and link; with --thread, an array of them."),
    mark_read: bool = typer.Option(False, "--mark-read", help="Mark as read after showing it (own mailbox only)"),
    mailbox: Optional[str] = typer.Option(None, "--mailbox", help="Same delegated address used by inbox."),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Show one email or, with --thread, its conversation: headers, attachment names and text. Read-only unless --mark-read."""
    from .commands.outlook_commands import handle_outlook_read
    handle_outlook_read(email_id, mark_read=mark_read, listing=listing, mailbox=mailbox, json_output=json_output, thread=thread)


@outlook_app.command("attachments", rich_help_panel="Mail", epilog="Example:  co outlook attachments 3 --listing <listing-id>")
def outlook_attachments(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    json_output: bool = typer.Option(False, "--json", help="Names, types, sizes and IDs as one JSON array"),
    mailbox: Optional[str] = typer.Option(None, "--mailbox", help="Same delegated address used by inbox."),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """List an email's attachments with their sizes, pictures inside the text included. Read-only; co outlook download saves them."""
    from .commands.outlook_commands import handle_outlook_attachments
    handle_outlook_attachments(email_id, listing=listing, mailbox=mailbox, json_output=json_output)


@outlook_app.command("download", rich_help_panel="Mail", epilog="Example:  co outlook download 3 --listing <listing-id> --to ./attachments")
def outlook_download(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    out_dir: str = typer.Option(".", "--to", "--dir", help="Directory to save attachments into"),
    include_inline: bool = typer.Option(
        False, "--include-inline",
        help="Also save embedded signature images and logos (skipped by default)",
    ),
    mailbox: Optional[str] = typer.Option(None, "--mailbox", help="Same delegated address used by inbox."),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Save an email's attachments to disk. Writes files into --to (default: this directory)."""
    from .commands.outlook_commands import handle_outlook_download
    handle_outlook_download(email_id, out_dir, include_inline=include_inline, listing=listing, mailbox=mailbox)


@outlook_app.command("mark", rich_help_panel="Mail", epilog="Example:  co outlook mark 3 --read --listing <listing-id>")
def outlook_mark(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    read: bool = typer.Option(False, "--read", help="Mark the email read"),
    unread: bool = typer.Option(False, "--unread", help="Mark the email unread"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Mark an email read or unread; choose exactly one. Changes the email in Outlook."""
    if read == unread:
        raise typer.BadParameter("Choose exactly one of --read and --unread.")
    from .commands.outlook_commands import handle_outlook_mark
    handle_outlook_mark(email_id, read, listing=listing)


@outlook_app.command("archive", rich_help_panel="Mail", epilog="Example:  co outlook archive 3 --listing <listing-id>")
def outlook_archive(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Move an email to your Archive folder. Changes the email in Outlook; co outlook move brings it back."""
    from .commands.outlook_commands import handle_outlook_archive
    handle_outlook_archive(email_id, listing=listing)


@outlook_app.command("move", rich_help_panel="Mail",
                     epilog="Examples:  co outlook move 3 --to Inbox/Quotes --listing <listing-id>  |  co outlook move <message-id> --to inbox")
def outlook_move(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    folder: str = typer.Option(..., "--to", help="Path from co outlook folders, e.g. Inbox/Quotes; inbox works in every display language"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Move an email to a folder, or back to the inbox after archive or trash. Changes the email in Outlook."""
    from .commands.outlook_commands import handle_outlook_move
    handle_outlook_move(email_id, folder, listing=listing)


@outlook_app.command("trash", rich_help_panel="Mail", epilog="Example:  co outlook trash 3 --listing <listing-id>")
def outlook_trash(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
):
    """Move an email to Deleted Items; never erases it. Changes the email in Outlook; co outlook move <message-id> --to inbox brings it back."""
    from .commands.outlook_commands import handle_outlook_trash
    handle_outlook_trash(email_id, listing=listing)


outlook_folder_app = _typer_app(
    help="Create, rename and delete mail folders. co outlook folders lists them.",
    epilog="Example:  co outlook folder create Inbox/Quotes",
    no_args_is_help=True,
)
outlook_app.add_typer(outlook_folder_app, name="folder", rich_help_panel="Mail")


@outlook_folder_app.command("create", epilog="Example:  co outlook folder create Inbox/Quotes")
def outlook_folder_create(path: str = typer.Argument(..., metavar="PATH", help="The new folder's path, e.g. Work or Inbox/Quotes; the folder above it must exist")):
    """Create a mail folder; refuses a name that is taken. Changes your Outlook folders."""
    from .commands.outlook_commands import handle_outlook_folder_create
    handle_outlook_folder_create(path)


@outlook_folder_app.command("rename", epilog="Example:  co outlook folder rename Inbox/Quotes \"Quotes 2026\"")
def outlook_folder_rename(
    path: str = typer.Argument(..., metavar="PATH", help="Path from co outlook folders"),
    new_name: str = typer.Argument(..., metavar="NEW_NAME", help="The new name alone, not a path"),
):
    """Rename a mail folder where it is; its mail stays in it. Changes your Outlook folders; refuses Outlook's own, like Inbox."""
    from .commands.outlook_commands import handle_outlook_folder_rename
    handle_outlook_folder_rename(path, new_name)


@outlook_folder_app.command("delete", epilog="Example:  co outlook folder delete Inbox/Quotes")
def outlook_folder_delete(path: str = typer.Argument(..., metavar="PATH", help="Path from co outlook folders")):
    """Move a mail folder and all the mail in it to Deleted Items, where Outlook can restore it. Changes your Outlook folders; refuses Outlook's own, like Inbox."""
    from .commands.outlook_commands import handle_outlook_folder_delete
    handle_outlook_folder_delete(path)


@outlook_app.command("reply", rich_help_panel="Send", epilog="Examples:  co outlook reply 3 \"Sounds good\" --listing <listing-id>  |  "
                                     "cat notes.txt | co outlook reply <message-id> -  |  "
                                     "co outlook reply 3 \"Looping in Sam\" --listing <listing-id> --cc sam@example.com  |  "
                                     "co outlook reply <message-id> \"Thanks both\" --all  |  "
                                     "co outlook reply <message-id> \"Signed copy attached\" --attach signed.pdf  |  "
                                     "co outlook reply 3 \"Draft reply\" --listing <listing-id> --draft")
def outlook_reply(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    message: str = typer.Argument(..., help="Reply body (plain text, or '-' to read from stdin)"),
    cc: Optional[str] = typer.Option(None, "--cc", help="CC recipients (comma-separated); the reply stays in its thread"),
    bcc: Optional[str] = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: Optional[List[str]] = typer.Option(None, "--attach", "-a", help="File to attach (repeat for multiple)"),
    at: Optional[str] = typer.Option(None, "--at", help="Schedule delivery: +30m, +2h, or UTC ISO time (2026-07-06T15:30:00Z); cancel before it goes out with co outlook cancel <#>"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
    reply_all: bool = typer.Option(False, "--all", help="Reply to everyone on the email (original To and Cc), not only the sender"),
    draft: bool = typer.Option(False, "--draft", help="Save the reply to your Outlook Drafts, in the same thread, instead of sending, to finish and send yourself; prints a link that opens it"),
):
    """Reply to an email (threaded), now, scheduled with --at, or saved with --draft. Sends from your Outlook account."""
    from .commands.outlook_commands import handle_outlook_reply
    handle_outlook_reply(email_id, message, attachments=attach, at=at, cc=cc, bcc=bcc, listing=listing,
                         reply_all=reply_all, draft=draft)


@outlook_app.command("forward", rich_help_panel="Send", epilog="Examples:  co outlook forward <message-id> sam@example.com  |  "
                                       "co outlook forward 3 sam@example.com \"For your review\" --listing <listing-id>  |  "
                                       "co outlook forward <message-id> sam@example.com \"With our quote\" --attach quote.pdf  |  "
                                       "co outlook forward <message-id> sam@example.com --draft")
def outlook_forward(
    email_id: str = typer.Argument(..., help="Full message ID, or row # together with --listing ID"),
    to: str = typer.Argument(..., help="Recipient address (comma-separated for several)"),
    message: str = typer.Argument("", help="Optional note above the forwarded email (plain text, or '-' to read from stdin)"),
    cc: Optional[str] = typer.Option(None, "--cc", help="CC recipients (comma-separated)"),
    bcc: Optional[str] = typer.Option(None, "--bcc", help="BCC recipients (comma-separated)"),
    attach: Optional[List[str]] = typer.Option(None, "--attach", "-a", help="File to add beside the original's own (repeat for multiple)"),
    listing: Optional[str] = typer.Option(None, "--listing", help="Listing ID printed beside row numbers; required when using a number"),
    draft: bool = typer.Option(False, "--draft", help="Save the forward to your Outlook Drafts instead of sending, to finish and send yourself; prints a link that opens it"),
):
    """Forward an email with all its attachments, your note on top. Sends from your Outlook account now, or saves with --draft."""
    from .commands.outlook_commands import handle_outlook_forward
    handle_outlook_forward(email_id, to, message, attachments=attach, cc=cc, bcc=bcc, listing=listing, draft=draft)


# Outlook as an inbox, beside co telegram and co whatsapp (#1733): the same
# queue directory and handlers, so receive, ls, log and done behave the same.
# Not the full inbox group: co outlook already has send and reply, and its
# reply marks a listened message done.
_OUTLOOK_ID = "AAkALgAAAAAAHYQDEapmEc2byACqAC-EWg0A"


@outlook_app.command("listen", rich_help_panel="Listen",
                     epilog="Example:  co outlook listen  |  CO_OUTLOOK_MAILBOX=quotes@example.com co outlook listen --raw")
def outlook_listen(
    raw: bool = typer.Option(False, "--raw", help="Keep Graph's message JSON in inbox.jsonl"),
    restart: bool = typer.Option(False, "--restart", help="Stop the running listener and start one on this version"),
):
    """Follow new mail with Graph's delta query and queue each email for receive. Read-only in Outlook: it never marks, moves or deletes mail. Writes the local queue in ~/.co/inbox/outlook. Environment: CO_OUTLOOK_MAILBOX (a shared mailbox), CO_OUTLOOK_FOLDERS (default Inbox), CO_OUTLOOK_FROM (only these senders; also reads Junk Email), CO_OUTLOOK_EVERY (default 60s), CO_OUTLOOK_SINCE (default now)."""
    from .commands.listen_commands import handle_listen
    handle_listen("outlook", raw=raw, restart=restart)


@outlook_app.command("receive", rich_help_panel="Listen",
                     epilog="Example:  co outlook receive -t 60  |  co outlook receive -t 0 --no-start")
def outlook_receive(
    timeout: Optional[float] = typer.Option(None, "--timeout", "-t", help="Seconds to wait; 0 looks once. Exit 124 if none."),
    no_start: bool = typer.Option(False, "--no-start", help="Do not start a background listener"),
):
    """Print the next queued email as one JSON line, taking it from the queue. Changes the local queue; starts a background listener unless --no-start."""
    from .commands.listen_commands import handle_receive
    handle_receive("outlook", timeout=timeout, start=not no_start)


@outlook_app.command("ls", rich_help_panel="Listen", epilog="Example:  co outlook ls")
def outlook_ls():
    """List queued emails (id, sender, subject) without taking them. Read-only."""
    from .commands.listen_commands import handle_ls
    handle_ls("outlook")


@outlook_app.command("log", rich_help_panel="Listen", epilog="Example:  co outlook log -n 20  |  co outlook log --since 7d")
def outlook_log(
    follow: bool = typer.Option(False, "--follow", "-f", help="Keep printing new emails"),
    sender: Optional[str] = typer.Option(None, "--sender", help="Only this sender address"),
    since: Optional[str] = typer.Option(None, "--since", metavar="30d|2026-06-01", help="Only what arrived in this window"),
    last: Optional[int] = typer.Option(None, "--last", "-n", min=1, help="Keep only the most recent N"),
):
    """Every email the listener has queued, one JSON line each. Read-only."""
    from .commands.listen_commands import handle_log
    handle_log("outlook", follow=follow, chat=None, sender=sender, since=since, last=last)


@outlook_app.command("done", rich_help_panel="Listen", epilog=f"Example:  co outlook done {_OUTLOOK_ID}")
def outlook_done(message_id: str = typer.Argument(..., help="Id of an email you took with receive")):
    """Mark a received email handled without replying; otherwise it returns to the queue after an hour. Changes the local queue; nothing in Outlook."""
    from .commands.listen_commands import handle_done
    handle_done("outlook", message_id)


@outlook_app.command("check", rich_help_panel="Listen", epilog="Example:  co outlook check")
def outlook_check():
    """Check the listener's sign-in, mailbox, folders and queue. Read-only; exits 3 on a problem."""
    from .commands.listen_commands import handle_check
    handle_check("outlook")


@outlook_app.command("drafts", rich_help_panel="Drafts", epilog="Example:  co outlook drafts -n 10")
def outlook_drafts(last: int = typer.Option(25, "--last", "-n", help="How many drafts to show")):
    """List unsent drafts, newest first, numbered, each with a link that opens it in Outlook. Read-only."""
    from .commands.outlook_commands import handle_outlook_drafts
    handle_outlook_drafts(last=last)


@outlook_app.command("send-draft", rich_help_panel="Drafts",
                     epilog="Examples:  co outlook send-draft 1  |  co outlook send-draft 1 --at +2h")
def outlook_send_draft(
    number: str = typer.Argument(..., help="Draft # from 'co outlook drafts' (or a full message ID)"),
    at: Optional[str] = typer.Option(None, "--at", help="Schedule delivery: +30m, +2h, or UTC ISO time (2026-07-06T15:30:00Z); cancel before it goes out with co outlook cancel <#>"),
):
    """Send a draft as it now reads in Outlook, or schedule it with --at. Sends as you."""
    from .commands.outlook_commands import handle_outlook_send_draft
    handle_outlook_send_draft(number, at=at)


@outlook_app.command("delete-draft", rich_help_panel="Drafts", epilog="Example:  co outlook delete-draft 2")
def outlook_delete_draft(
    number: str = typer.Argument(..., help="Draft # from 'co outlook drafts' (or a full message ID)"),
):
    """Delete a draft. Deletes the numbered draft from Drafts; refuses any message that is not a draft."""
    from .commands.outlook_commands import handle_outlook_delete_draft
    handle_outlook_delete_draft(number)


@outlook_app.command("scheduled", rich_help_panel="Scheduled sends", epilog="Example:  co outlook scheduled")
def outlook_scheduled():
    """List emails waiting for scheduled delivery. Read-only."""
    from .commands.outlook_commands import handle_outlook_scheduled
    handle_outlook_scheduled()


@outlook_app.command("cancel", rich_help_panel="Scheduled sends", epilog="Example:  co outlook cancel 1")
def outlook_cancel(email_id: str = typer.Argument(..., help="Email # from 'co outlook scheduled' (or a full message ID)")):
    """Cancel a scheduled email before it goes out. Deletes the pending message, so it is never sent."""
    from .commands.outlook_commands import handle_outlook_cancel
    handle_outlook_cancel(email_id)


@outlook_app.command("sent", rich_help_panel="Mail", epilog="Example:  co outlook sent -n 20")
def outlook_sent(last: int = typer.Option(10, "--last", "-n", help="How many emails to show")):
    """List recently sent Outlook emails. Read-only."""
    from .commands.outlook_commands import handle_outlook_sent
    handle_outlook_sent(last=last)


@outlook_app.command("search", rich_help_panel="Mail", epilog="Example:  co outlook search \"from:sam@example.com invoice\"  |  co outlook search invoice --folder Inbox/Quotes --unread --json")
def outlook_search(
    query: str = typer.Argument(..., help="Words to find in subject and body; add from:<address>, "
                                        "to:<address> or participants:<address> to narrow by person"),
    last: int = typer.Option(10, "--last", "-n", min=1, help="How many results to show"),
    folder: Optional[str] = typer.Option(None, "--folder", help="Only in this folder, not its subfolders; a path from co outlook folders, e.g. Inbox/Quotes"),
    unread: bool = typer.Option(False, "--unread", "-u", help="Only unread emails, among the newest 1,000 matches"),
    json_output: bool = typer.Option(False, "--json", help="One JSON array with full IDs, like co outlook inbox --json"),
):
    """Search your Outlook emails, newest first. Read-only."""
    from .commands.outlook_commands import handle_outlook_search
    handle_outlook_search(query, last=last, folder=folder, unread=unread, json_output=json_output)


# Subscription command group. `co sub` (no args) syncs every subscription.
# `co sub sync <addr>` syncs one. `list` and `remove` are the secondary verbs.
sub_app = _typer_app(
    help="Install another person's published skills: co sub sync <0xaddress> once, then bare co sub "
         "refreshes every publisher you follow. Installs their skills into ~/.co/subs/ and your coding "
         "agents. Your own skills are co skills.",
    epilog="Example:  co sub sync 0xabc...",
)
app.add_typer(sub_app, name="sub")


@sub_app.callback(invoke_without_command=True)
def sub_callback(
    ctx: typer.Context,
    relay: Optional[str] = typer.Option(None, "--relay", help="Relay URL (default: configured backend)"),
):
    """Refresh every saved subscription; stop and report the first failure."""
    if ctx.invoked_subcommand is None:
        from .commands.sub_commands import handle_sub_sync_all
        handle_sub_sync_all(relay=relay)


@sub_app.command("sync", epilog="Example:  co sub sync 0xabc...  |  co sub sync alice  |  Next, to ship one of its skills with this project: co skills copy <name> --to-project")
def sub_sync(
    target: str = typer.Argument(..., help="0x address (or locally-pinned alias) to sync"),
    relay: Optional[str] = typer.Option(None, "--relay", help="Relay URL (default: configured backend)"),
):
    """Follow or refresh one publisher's public skills. Installs them into ~/.co/subs/ and your coding agents.

    First follow needs the full 0x address from the publisher. A local alias
    works only after that address is saved; see `co sub list` for saved aliases.
    Public subscriptions need no local signing key or publisher acceptance.

    Nothing is written until the profile's signature is verified against that
    address and it is not older than, or in conflict with, the copy you already
    have. Skills land in
    ~/.co/subs/ and are copied to ~/.claude, ~/.codex, ~/.openclaw, ~/.cursor and
    ~/.kiro.

    A subscribed skill cannot give itself tool permissions: its `tools:` line
    is removed on sync, and its instructions are kept. If sync reports 0 skills
    installed, there is no need to restart your coding agents.
    """
    from .commands.sub_commands import handle_sub_sync_one
    handle_sub_sync_one(target, relay=relay)


@sub_app.command("list", epilog="Example:  co sub list")
def sub_list():
    """List the publishers you follow: alias, address, version, skill count. Read-only; contacts no server.

    Skills counts every skill a publisher lists, including ones whose text they
    keep private, so it can be more than were installed. co sub sync prints how
    many reached each coding agent.
    """
    from .commands.sub_commands import handle_sub_list
    handle_sub_list()


@sub_app.command("remove", epilog="Example:  co sub remove alice")
def sub_remove(target: str = typer.Argument(..., help="Alias or 0x address to unsubscribe from")):
    """Unsubscribe locally. Removes its skills from ~/.co/subs/ and your coding agents; keeps the signed revision history."""
    from .commands.sub_commands import handle_sub_remove
    handle_sub_remove(target)


@app.command(epilog="Example:  co audit co  |  co audit co gmail --review  |  co audit yt-dlp  |  "
                    "co audit co --inventory > base.json  |  co audit co --since base.json --review")
def audit(
    command: List[str] = typer.Argument(..., help="The command to audit, as you would type it: co, co gmail, yt-dlp, gh pr"),
    review: bool = typer.Option(False, "--review", help="After the hard rules pass, have a model judge clarity, effects, example, simplicity, and a short reference when selecting a listed item. Calls a model"),
    since: Optional[Path] = typer.Option(None, "--since", help="Only commands added or changed since an inventory from co audit --inventory"),
    inventory: bool = typer.Option(False, "--inventory", help="Print each command's help fingerprint as JSON, for --since"),
    json_output: bool = typer.Option(False, "--json", help="Findings as JSON"),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Model for --review; pin it so reruns compare like with like"),
):
    """Is a CLI fit for an agent harness? Runs its --help pages and scores them: usage, examples, documented flags, every subcommand reachable. Read-only; --review calls a model."""
    from .commands.audit_commands import handle_audit
    handle_audit(command, review, since, inventory, json_output, model)


from .commands.asr_commands import transcribe_audio
app.command('asr', epilog='Example: co asr recording.m4a --language zh --json  |  Save provider: co env set ASR_PROVIDER connectonion')(transcribe_audio)

# Experimental connectors (#2153): small commands whose help says they are
# experimental and names who to tell about a problem.
from .commands.experiments.register import register as register_experiments  # noqa: E402

register_experiments(app)

from .typer_groups import name_the_way_back  # noqa: E402 — needs every command registered

name_the_way_back(app)


def cli():
    """Entry point."""
    from ..environment import EnvironmentError
    from ..credentials import AmbientCredentialError
    from ..provider_credentials import ProviderCredentialError
    from .commands.experiments.api import ExperimentError
    import httpx
    import requests
    try:
        app()
    except (EnvironmentError, AmbientCredentialError, ProviderCredentialError) as error:
        console.print(str(error), markup=False)
        raise SystemExit(1) from None
    except ExperimentError as error:
        Console(stderr=True, highlight=False).print(str(error), markup=False, soft_wrap=True)
        raise SystemExit(1) from None
    except httpx.HTTPError:
        # Uncaught httpx failures (the experimental connectors use it directly); the
        # message carries no URL, so no token in a query string reaches a log.
        Console(stderr=True, highlight=False).print(
            "API connection failed. Inspect provider state before retrying a write.", markup=False)
        raise SystemExit(1) from None
    except (requests.ConnectionError, requests.Timeout) as error:
        # The host only, for the same reason: a query string can carry a token.
        host = httpx.URL(error.request.url).host if error.request else "the server"
        Console(stderr=True, highlight=False).print(
            f"No answer from {host}. Check your connection. Before you repeat a command that "
            "changes something, check whether it already went through.", markup=False, soft_wrap=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    cli()
