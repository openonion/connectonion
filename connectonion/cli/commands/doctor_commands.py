"""
Purpose: Diagnose ConnectOnion installation and configuration issues
LLM-Note:
  Dependencies: imports from [sys, os, shutil, pathlib, requests, rich.console, rich.panel, rich.table, credentials, project, __version__] | imported by [cli/main.py via handle_doctor()] | checks local files and backend connectivity
  Data flow: receives no args → checks system/config files → inspects credential sources without loading or rewriting them → compares an inspectable OpenOnion token account with the canonical project identity → tests backend connectivity → displays results with ✓/✗ indicators
  State/Effects: no state modifications | reads from filesystem | makes HTTP request | writes to stdout via rich.Console
  Integration: exposes handle_doctor() for CLI | helps users self-diagnose setup issues
  Performance: fast local checks (<100ms) | network check to backend (1-2s)
  Errors: lets errors crash naturally - no try-except unless absolutely needed
"""

import errno
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import requests
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from ...backend import backend_url
from ...credentials import account_in_token, api_key_account_mismatch
from ...project import project_co_dir, project_identity

console = Console(highlight=False)   # colour by role only, never by what a line contains (#2008)

# The right-hand column of every credential row is a command, not an
# instruction. "set OPENAI_API_KEY in global keys.env" told people what to
# achieve and left them to find the file; `co env set` is the file.
CREDENTIAL_ACTIONS = {
    "OPENONION_API_KEY": "co auth",
    "OPENAI_API_KEY": "co env set OPENAI_API_KEY <key>",
    "ANTHROPIC_API_KEY": "co env set ANTHROPIC_API_KEY <key>",
    "GEMINI_API_KEY": "co env set GEMINI_API_KEY <key>",
    "GOOGLE_API_KEY": "co env set GOOGLE_API_KEY <key>",
    "GROQ_API_KEY": "co env set GROQ_API_KEY <key>",
    "XAI_API_KEY": "co env set XAI_API_KEY <key>",
    "OPENROUTER_API_KEY": "co env set OPENROUTER_API_KEY <key>",
    "MISTRAL_API_KEY": "co env set MISTRAL_API_KEY <key>",
    "TELEGRAM_BOT_TOKEN": "co env set TELEGRAM_BOT_TOKEN <token>",
    "DISCORD_BOT_TOKEN": "co env set DISCORD_BOT_TOKEN <token>",
    "SLACK_APP_TOKEN": "co env set SLACK_APP_TOKEN <xapp-token>",
    "SLACK_BOT_TOKEN": "co env set SLACK_BOT_TOKEN <xoxb-token>",
}


def _repair_runtime(*, yes: bool) -> None:
    """Show the complete plan, apply approved mutations, and print outcomes."""
    import typer

    from .doctor_runtime import repair_runtime, runtime_checks

    checks = runtime_checks()
    unhealthy = [check for check in checks if check.status not in {"ok", "idle"}]
    plan = Table(show_header=True, box=box.SIMPLE, padding=(0, 1))
    plan.add_column("Check", style="cyan", overflow="fold")
    plan.add_column("State", overflow="fold")
    plan.add_column("Proposed change", overflow="fold")
    for check in unhealthy:
        change = shlex.join(check.repair) if check.repair else "no safe automatic repair"
        plan.add_row(check.label, check.status, change)
    if not unhealthy:
        plan.add_row("Runtime", "healthy", "nothing to change")
    console.print(Panel(plan, title="[bold]Repair plan[/bold]", border_style="yellow"))

    def approve(check):
        if yes:
            return True
        if not sys.stdin.isatty():
            return False
        return typer.confirm(f"Apply repair for {check.label}: {shlex.join(check.repair)}?", default=False)

    outcomes = repair_runtime(checks, approve=approve)
    result = Table(show_header=True, box=box.SIMPLE, padding=(0, 1))
    result.add_column("Check", style="cyan", overflow="fold")
    result.add_column("Outcome", overflow="fold")
    result.add_column("Detail", overflow="fold")
    if outcomes:
        for outcome in outcomes:
            style = {"repaired": "green", "still-blocked": "red"}.get(outcome.outcome, "yellow")
            result.add_row(
                outcome.label,
                f"[{style}]{outcome.outcome}[/{style}]",
                outcome.detail,
            )
    else:
        result.add_row("Runtime", "[green]healthy[/green]", "no repair needed")
    console.print(Panel(result, title="[bold]Repair results[/bold]", border_style="cyan"))
    console.print()


def _add_skill_preflight_rows(skills_table, found: list[str], skills) -> None:
    """Add local runtime requirement results; optional misses are informational."""
    from ...skill_preflight import preflight_skills

    preflight = preflight_skills((s.name, s.requirements) for s in skills)
    for check in preflight.missing_required + preflight.missing_optional:
        requirement = check.requirement
        label = f"{check.skill_name}/{requirement.category}/{requirement.name}"
        setup = f" — {requirement.setup}" if requirement.setup else ""
        if check.required:
            skills_table.add_row(label, f"[red]✗[/red] {check.detail}{setup}")
            found.append(f"skill {label}: {check.detail}{setup}")
        else:
            skills_table.add_row(label, f"[yellow]○[/yellow] optional: {check.detail}{setup}")


def verdict(problems: list, warnings: list = ()) -> int:
    """The last line, and the exit code, saying what the body already said.

    `co doctor` printed `✅ Diagnostics complete!` and exited 0 whatever it
    found — including, on a real project, right under its own
    `user/email-outreach ✗ broken symlink`. People read the last line, and a
    deploy script reads the exit code; both were told everything was fine.

    Five places add a `✗` row. They now record what they found, and this says
    it back.

    Warnings are the `○` rows that ask for action — another `co` first on
    PATH, a model it cannot price. They do not fail the exit code (running a
    venv's co by path is legitimate), but 1.8.8b9 printed "nothing wrong" right
    under one, so the last line now counts them too.
    """
    if not problems and not warnings:
        console.print("[bold green]✓ Diagnostics complete — nothing wrong[/bold green]\n")
        return 0

    if problems:
        console.print(f"[bold red]✗ Diagnostics complete — {_count(problems, 'problem')}"
                      f"{', ' + _count(warnings, 'warning') if warnings else ''}[/bold red]")
    else:
        console.print(f"[bold yellow]⚠ Diagnostics complete — nothing broken, "
                      f"{_count(warnings, 'warning')}[/bold yellow]")
    for problem in problems:
        console.print(f"  [red]•[/red] {problem}")
    for warning in warnings:
        console.print(f"  [yellow]•[/yellow] {warning}")
    console.print()
    return 1 if problems else 0


def _count(items: list, noun: str) -> str:
    return f"{len(items)} {noun}{'s' if len(items) > 1 else ''}"


EVALS_NOTE_THRESHOLD_MB = 20


def disk_usage_note() -> "str | None":
    """What to say about the space `co` has taken, or None.

    One eval per distinct first prompt, plus a directory of runs for it. Runs
    inside an eval are capped at KEEP_RUNS_PER_EVAL and trimmed after every
    write, so a repeated prompt stays bounded. The number of evals is not capped
    by anything: a one-off prompt leaves its directory for good.

    Two directories grow this way, and only one used to be reported. `co ai`
    writes to ~/.co/evals; the library's logger writes to the PROJECT's
    .co/evals whenever an agent runs inside a project, which is the normal case
    for `Agent(...)` — the shipped quickstart from a fresh `co init` put its eval
    in <project>/.co/evals/.

    On the machine this was written on, ~/.co/evals held 857 evals across 227 MB
    and nothing in `co doctor` or `co status` mentioned it — the largest thing
    `co` writes was the one thing the diagnostic did not report.

    A note, not a problem row, and not a deletion: which evals are worth keeping
    is the user's call. Not being able to see the size is what stops them making
    it. Quiet below the threshold, because a line printed every run is a line
    nobody reads.
    """
    # Both places, because they are different growths. `co ai` writes to
    # ~/.co/evals, and the library's logger writes to the PROJECT's .co/evals
    # whenever an agent runs inside a project — which is the normal case for
    # `Agent(...)`. Measured on this machine: ~/.co/evals held 1085 evals across
    # 237 MB while the project directory beside it held its own, and only the
    # first was ever reported. A project that crossed the threshold said nothing.
    candidates = [("~/.co/evals", Path.home() / ".co" / "evals")]
    project = project_co_dir()
    if project:
        here = project / "evals"
        if here.resolve() != (Path.home() / ".co" / "evals").resolve():
            # _shown, not the absolute path: this panel is narrow, and the helper
            # exists because resolving the project properly once made these rows
            # print the machine's whole directory tree. An absolute path here
            # wrapped so far that the note began mid-sentence with "holds 3
            # evals across 42 MB" and never said which directory.
            candidates.append((_shown(here), here))

    notes = [_evals_note(label, path) for label, path in candidates]
    notes = [n for n in notes if n]
    return "  ".join(notes) if notes else None


def _evals_note(label: str, evals: Path) -> "str | None":
    """The note for one evals directory, or None if it is absent or small."""
    if not evals.is_dir():
        return None

    # scandir, not rglob+stat: the directory entry already carries the size, so
    # this does not stat() every file. 0.05s against 0.145s on the 227 MB that
    # prompted this — and the cost grows with the directory, which is exactly the
    # case this note exists for.
    #
    # The directory is live: the logger trims old runs after every write, so an
    # agent running beside `co doctor` removes files and run directories between
    # our listing them and opening them (#1653 — the test suite's parallel
    # workers do exactly this to the repo's .co/evals). Something already gone
    # takes no space; skip it rather than fail the whole diagnostic.
    total = 0
    count = 0
    stack = [str(evals)]
    while stack:
        try:
            entries = os.scandir(stack.pop())
        except FileNotFoundError:
            continue
        with entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    try:
                        size = entry.stat().st_size
                    except FileNotFoundError:
                        continue
                    total += size
                    if entry.name.endswith(".yaml") and Path(entry.path).parent == evals:
                        count += 1

    megabytes = total / (1024 * 1024)
    if megabytes < EVALS_NOTE_THRESHOLD_MB:
        return None

    return (f"{label} holds {count} evals across {megabytes:.0f} MB — "
            f"runs within one eval are capped, the number of evals is not. "
            f"Delete the ones you no longer want.")


def model_pricing_note(model) -> "str | None":
    """What to say about a model 1.6.0 no longer prices, or None.

    #603 dropped thirty pre-2025 models from the price table and deliberately
    left routing alone, so a project that still names `gpt-4o-mini` keeps
    working — but every cost shown for it is DEFAULT_PRICING now, six times the
    real figure in that example, marked only by a `~`.

    The `~` says the number is a guess. It does not say why, and `co doctor` —
    which is what people run after an upgrade when something looks off — said
    nothing at all.

    Not a problem row: the agent runs. A note, next to the model.
    """
    if not model or not model.strip():
        return None

    from ...core.usage import is_estimated_price

    model = model.strip()
    if not is_estimated_price(model):
        return None

    return (f"{model} is no longer in the price table — it still runs, "
            f"and costs shown for it are estimates")


def local_network_allowed() -> "bool | None":
    """Whether macOS lets this program talk to the local network. None: cannot tell.

    The router is asked because it is always there: this Mac is using it. A NAS
    that gives no answer may only be switched off. Any reply will do, even a
    refusal or silence; a blocked program gets "no route to host" instead.
    """
    if sys.platform != "darwin":
        return None
    route = subprocess.run(["/sbin/route", "-n", "get", "default"], capture_output=True, text=True).stdout
    gateway = re.search(r"gateway: ([\d.]+)$", route, re.MULTILINE)
    # A VPN's own interface (utun) is not the local network.
    if not gateway or not re.search(r"interface: en\d+$", route, re.MULTILINE):
        return None
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex((gateway[1], 53)) != errno.EHOSTUNREACH


def _shown(path: Path) -> str:
    """A path relative to where you are standing, so the panel stays readable.

    These rows used to interpolate a bare `Path(".co")/…`, which read as
    `.co/keys/agent.key` only because it was relative to begin with. Resolving
    the project properly made them absolute, and the panel started printing the
    machine's whole directory tree. Relative to the cwd it also says which way
    the project lies: `.co/…` at the root, `../.co/…` below it.
    """
    import os

    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return os.path.relpath(path, Path.cwd())


def handle_doctor(*, fix: bool = False, yes: bool = False, json_output: bool = False):
    """Run comprehensive diagnostics on ConnectOnion installation.

    TODO: Replace manual checks with `co ai` powered diagnosis —
    let an LLM agent inspect the environment, interpret errors,
    and suggest fixes conversationally.
    """
    if json_output:
        import json

        from .doctor_runtime import runtime_json_report

        def quiet_run(command, **kwargs):
            return subprocess.run(
                command,
                **kwargs,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        report, code = runtime_json_report(fix=fix, approved=yes, run=quiet_run)
        # stdout.write, not Rich: wrapping or styling would make the document
        # invalid JSON for the CI/support-bundle consumer this mode exists for.
        sys.stdout.write(json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n")
        return code

    if fix:
        _repair_runtime(yes=yes)

    # `found`, not `problems`: find_skill_problems() already puts a list of
    # (location, name, reason) tuples in a local called `problems`, and
    # shadowing it made the loop below unpack my strings into three names.
    # The real CLI caught that; the unit tests could not see it.
    found: list[str] = []
    warnings: list[str] = []
    from ... import __version__
    from .doctor_runtime import runtime_checks

    runtime = {check.id: check for check in runtime_checks()}

    console.print("\n[bold cyan]🔍 ConnectOnion Diagnostics[/bold cyan]\n")

    # System checks. Every column folds rather than cuts: in an 80-column
    # terminal Rich's default turned the package path into `…/connec…`, so a
    # person saw less than a pipe did (#1997).
    system_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    system_table.add_column("Check", style="cyan", overflow="fold")
    system_table.add_column("Status", overflow="fold")

    # Version
    system_table.add_row("Version", f"[green]✓[/green] {__version__}")

    # Python
    python_check = runtime["python"]
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    python_path = sys.executable
    python_mark = "[green]✓[/green]" if python_check.status == "ok" else "[red]✗[/red]"
    system_table.add_row("Python", f"{python_mark} {python_check.detail}")
    if python_check.status != "ok":
        found.append(python_check.detail)
    system_table.add_row("Python Path", f"[dim]{python_path}[/dim]")

    platform_check = runtime["platform"]
    platform_mark = "[green]✓[/green]" if platform_check.status == "ok" else "[red]✗[/red]"
    system_table.add_row("Operating system", f"{platform_mark} {platform_check.detail}")
    if platform_check.status != "ok":
        found.append(platform_check.detail)

    # Virtual environment
    in_venv = hasattr(sys, 'real_prefix') or (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix)
    venv_status = "[green]✓[/green] Virtual environment" if in_venv else "[yellow]○[/yellow] Global Python"
    system_table.add_row("Environment", venv_status)
    if in_venv:
        system_table.add_row("Venv Path", f"[dim]{sys.prefix}[/dim]")

    # Command location
    co_path = shutil.which('co')
    path_version, path_failure = _path_co_version(co_path) if co_path else (None, None)
    if path_failure:
        # 1.8.8b9 turned "could not run it" into None and printed a green ✓:
        # the one check that exists to say which co you get vouched for a co
        # that crashes on --version. Every `co` typed in a new shell runs it.
        system_table.add_row("Command", f"[red]✗[/red] {co_path} does not run ({path_failure}) — "
                             f"reinstall it, or put this environment's bin first on PATH")
        found.append(f"the co on PATH ({co_path}) does not run: {path_failure}")
    elif path_version and path_version != __version__:
        # Found on a first run: ~/.local/bin/co was 1.8.8b3 while this was
        # 1.8.8b8, so every `co` the user typed ran code this report never saw.
        # A warning, not a failure: running a venv's co by path is legitimate.
        system_table.add_row("Command", f"[yellow]○[/yellow] {co_path} is co {path_version}, "
                             f"but this is {__version__} — `co` runs the other one; "
                             f"reinstall it or put this environment's bin first on PATH")
        warnings.append(f"`co` on PATH is {path_version} at {co_path}, not this {__version__}")
    elif co_path:
        system_table.add_row("Command", f"[green]✓[/green] {co_path}")
    else:
        system_table.add_row("Command", "[red]✗[/red] 'co' not found in PATH")
        found.append("'co' is not on PATH")

    # Without this permission a NAS or printer on the same network looks switched off (#3577).
    allowed = local_network_allowed()
    if allowed is False:
        from ...useful_tools.synology_connection import LOCAL_NETWORK_HELP
        help_text = LOCAL_NETWORK_HELP.format(binary=python_path)
        system_table.add_row("Local network", f"[yellow]○[/yellow] {escape(help_text)}")
        warnings.append("macOS is probably keeping co off the local network, so a NAS on it cannot be reached")
    elif allowed:
        system_table.add_row("Local network", "[green]✓[/green] reachable")

    # Package location
    import connectonion
    package_path = Path(connectonion.__file__).parent
    system_table.add_row("Package", f"[dim]{package_path}[/dim]")

    console.print(Panel(system_table, title="[bold]System[/bold]", border_style="blue"))
    console.print()

    # Configuration checks
    config_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    config_table.add_column("Check", style="cyan", overflow="fold")
    config_table.add_column("Status", overflow="fold")

    # Check for host.yaml (project config)
    # The project's, found by walking up -- the rule since #660. As a bare
    # Path(".co") every one of these answered for whatever directory `co doctor`
    # was run from, so a subdirectory of a project was diagnosed as a different
    # project: no config, and the machine's key reported as this agent's with a
    # green tick beside it.
    local_config = project_co_dir() / "host.yaml"
    config = {}

    if local_config.exists():
        config_table.add_row("Config", f"[green]✓[/green] {_shown(local_config)}")
        import yaml
        with open(local_config, 'r', encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
        agent_name = config.get("name", "Not set")
        config_table.add_row("Agent Name", f"[dim]{agent_name}[/dim]")

    # The model this project would use, and whether 1.6.0 still prices it.
    #
    # MODEL comes from the environment because connectonion/__init__.py loads
    # the project .env at import and cli/main.py loads it again — both happen
    # before this runs. The explicit load_dotenv further down is for the API
    # key and comes later; do not reorder this above it expecting to find the
    # value there.
    model = os.getenv("MODEL") or config.get("model")
    if model:
        note = model_pricing_note(model)
        if note:
            config_table.add_row("Model", f"[yellow]○[/yellow] {note}")
            warnings.append(note)
        else:
            config_table.add_row("Model", f"[green]✓[/green] {model}")
    else:
        # This row is about the model, and used to be labelled "Config" — right
        # under a green "Config ✓ .co/host.yaml", as if the file were missing.
        from ...core.usage import DEFAULT_MODEL
        config_table.add_row("Model", f"[dim]○ not set in MODEL or host.yaml (optional) — "
                             f"Agent() uses {DEFAULT_MODEL}[/dim]")

    disk = disk_usage_note()
    if disk:
        config_table.add_row("Disk", f"[yellow]○[/yellow] {disk}")

    # Check for keys
    from ...project import selected_identity_dir
    from ...environment import global_config_dir
    local_keys = selected_identity_dir() / "keys" / "agent.key"
    global_keys = global_config_dir() / "keys" / "agent.key"

    if local_keys.exists():
        config_table.add_row("Keys", f"[green]✓[/green] {_shown(local_keys)}")
    elif global_keys.exists():
        config_table.add_row("Keys", f"[green]✓[/green] {global_keys}")
    else:
        config_table.add_row("Keys", "[yellow]○[/yellow] Not found (run 'co auth' to create)")

    # The same redacted discovery `co status` uses. Doctor used to print the
    # first 20 characters of OPENONION_API_KEY as a "preview" in normal output;
    # that is enough credential material to leak into support logs and has no
    # diagnostic value.
    from .status_commands import (
        _credential_rows,
        _is_configured,
        _oauth_rows,
        _selected_credential_values,
        _short_account,
    )

    credential_actions = CREDENTIAL_ACTIONS
    project_dir = project_co_dir().parent
    selected_api_key = _selected_credential_values(
        ("OPENONION_API_KEY",),
        project_dir=project_dir,
    )["OPENONION_API_KEY"]
    # Preserve the existing connectivity gate: a discovered-but-not-loaded key
    # is useful to diagnose, but does not make the current process configured.
    api_key = os.getenv("OPENONION_API_KEY")
    if not _is_configured(api_key):
        api_key = None
    addr_data = project_identity()
    for row in _credential_rows(project_dir=project_dir):
        status = row["status"]
        source = row["source"]
        action = credential_actions[row["credential"]]
        is_conflict = status == "conflict"
        is_mismatch = False
        if row["credential"] == "OPENONION_API_KEY" and selected_api_key:
            # Inspect only. Diagnostics must never call the CLI resolver that
            # can re-authenticate and rewrite the credential being diagnosed.
            mismatch = api_key_account_mismatch(selected_api_key, addr_data)
            claim = account_in_token(selected_api_key)
            if mismatch is not None:
                _claimed, expected = mismatch
                is_mismatch = True
                status = f"{status} · account mismatch" if is_conflict else "account mismatch"
                source = f"{source} · project account {_short_account(expected)}"
            elif claim is None:
                status = f"{status} · account not inspectable locally"
            elif not addr_data or not addr_data.get("address"):
                status = f"{status} · project identity unavailable"
        if status == "configured":
            mark, style = "✓", "green"
        elif is_conflict or is_mismatch:
            mark, style = "✗", "red"
            if is_conflict:
                found.append(f"credential {row['credential']} is shadowed — {action}")
            if is_mismatch:
                found.append(f"credential {row['credential']} has an account mismatch — {action}")
        else:
            mark, style = "○", "yellow"
        config_table.add_row(
            row["provider"],
            f"[{style}]{mark}[/{style}] {status} · {source} · {action}",
        )
    for row in _oauth_rows(project_dir=project_dir):
        status = row["status"]
        if status == "connected":
            mark, style = "✓", "green"
        elif status in {"conflict", "expired", "invalid expiry", "incomplete (scopes missing)"}:
            mark, style = "✗", "red"
            found.append(f"{row['provider']} is {status} — {row['action']}")
        else:
            mark, style = "○", "yellow"
        config_table.add_row(
            row["provider"],
            f"[{style}]{mark}[/{style}] {status} · {row['source']} · {row['action']}",
        )

    console.print(Panel(config_table, title="[bold]Configuration[/bold]", border_style="green"))
    console.print()

    # Browser checks (stealth driver integrity)
    browser_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    browser_table.add_column("Check", style="cyan", overflow="fold")
    browser_table.add_column("Status", overflow="fold")

    from ...useful_tools.browser_tools.browser import (
        driver_stealth_status,
        installed_browser_path,
    )
    daemon = runtime["browser-daemon"]
    daemon_mark = "[green]✓[/green]" if daemon.status == "ok" else "[yellow]○[/yellow]"
    browser_table.add_row("Browser daemon", f"{daemon_mark} {daemon.detail}")
    os_prerequisites = runtime["os-prerequisites"]
    prereq_mark = "[green]✓[/green]" if os_prerequisites.status == "ok" else "[yellow]○[/yellow]"
    if os_prerequisites.status == "blocked":
        prereq_mark = "[red]✗[/red]"
        found.append(f"browser OS prerequisites: {os_prerequisites.detail}")
    browser_table.add_row("OS prerequisites", f"{prereq_mark} {os_prerequisites.detail}")
    status, browser_version, detail = driver_stealth_status()
    # The package being healthy says nothing about there being a browser to
    # launch. A deployed agent reported "Patchright ✓ / Stealth driver ✓ /
    # nothing wrong" while every browser command answered "Executable doesn't
    # exist at .../chromium-1228/chrome-linux64/chrome".
    browser_binary = installed_browser_path() if status != "missing" else None
    if status == "ok":
        browser_table.add_row("Patchright", f"[green]✓[/green] {browser_version}")
        browser_table.add_row("Stealth driver", f"[green]✓[/green] {detail}")
    elif status == "broken":
        browser_table.add_row("Patchright", f"[yellow]○[/yellow] {browser_version}")
        browser_table.add_row("Stealth driver", f"[red]✗[/red] {detail}")
        found.append(f"stealth driver: {detail}")
    else:  # missing
        browser_table.add_row("Patchright", f"[yellow]○[/yellow] {detail}")

    if status != "missing":
        if browser_binary:
            browser_table.add_row("Browser binary", f"[green]✓[/green] {browser_binary}")
        else:
            browser_table.add_row(
                "Browser binary",
                "[red]✗[/red] none installed — run: patchright install chromium")
            found.append("no browser is installed — run: patchright install chromium")

    console.print(Panel(browser_table, title="[bold]Browser[/bold]", border_style="cyan"))
    console.print()

    # Skills — which tier each came from, because that decides whether it survives
    # a deploy. A user-tier skill works for months and is simply absent everywhere
    # else, and nothing in the agent's output ever says so.
    from ...useful_plugins.skills import (
        TRAVELS_ON_DEPLOY,
        _discover_all_skills,
        find_skill_problems,
    )

    skills = _discover_all_skills()
    problems = find_skill_problems()

    skills_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    skills_table.add_column("Check", style="cyan", overflow="fold")
    skills_table.add_column("Status", overflow="fold")

    counts = {}
    for skill in skills:
        counts[skill.location] = counts.get(skill.location, 0) + 1
    for location, count in sorted(counts.items()):
        mark = "[green]✓[/green]" if location in TRAVELS_ON_DEPLOY else "[yellow]○[/yellow]"
        note = "" if location in TRAVELS_ON_DEPLOY else "  [dim]stays on this machine[/dim]"
        skills_table.add_row(location, f"{mark} {count}{note}")
    if not counts:
        skills_table.add_row("Skills", "[dim]none found[/dim]")

    # One row per finding, not per skill: a machine with ~40 Claude Code skills
    # that declare allowed-tools printed ~40 identical rows and buried the rest.
    grouped: dict = {}
    for location, name, reason in problems:
        grouped.setdefault((location, reason), []).append(name)
    for (location, reason), names in grouped.items():
        if len(names) == 1:
            label = f"{location}/{names[0]}"
        else:
            names = sorted(names)
            shown = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
            label = f"{location} ({len(names)} skills: {shown})"
        skills_table.add_row(label, f"[red]✗[/red] {reason}")
        found.append(f"skill {label}: {reason}")

    _add_skill_preflight_rows(skills_table, found, skills)

    # Whether Codex and Claude Code are told co exists (#2113). Same check
    # host startup and co init use, so the three never disagree.
    from .agent_index import doctor_rows
    for severity, text in doctor_rows():
        mark = "[green]✓[/green]" if severity == "ok" else "[yellow]○[/yellow]"
        skills_table.add_row("Command index", f"{mark} {escape(text)}")
        if severity != "ok":
            warnings.append(text)

    console.print(Panel(skills_table, title="[bold]Skills[/bold]", border_style="yellow"))
    console.print()

    # Connectivity checks (only if API key exists)
    authenticated = False
    if api_key:
        connectivity_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
        connectivity_table.add_column("Check", style="cyan", overflow="fold")
        connectivity_table.add_column("Status", overflow="fold")

        # Check backend reachability
        selected_backend = backend_url()
        try:
            response = requests.get(f"{selected_backend}/health", timeout=5)
        except requests.exceptions.RequestException as exc:
            connectivity_table.add_row("Backend", f"[red]✗[/red] Could not reach {selected_backend}")
            found.append(f"backend unreachable ({type(exc).__name__})")
        else:
            if response.status_code == 200:
                connectivity_table.add_row("Backend", f"[green]✓[/green] {selected_backend}")
            else:
                connectivity_table.add_row("Backend", f"[yellow]⚠[/yellow] Status {response.status_code}")
                warnings.append(f"backend {selected_backend} answered {response.status_code}")

        # Signed as whoever this project acts as. This worked the same rule
        # out a second time, in the same file -- so the identity the panel
        # names above and the identity it authenticates as here were decided
        # independently, and doctor could report on an account that is not the
        # one in question.
        if addr_data:
            import time

            from ... import address


            public_key = addr_data["address"]
            timestamp = int(time.time())
            message = f"ConnectOnion-Auth-{public_key}-{timestamp}"
            signature = address.sign(addr_data, message.encode()).hex()

            try:
                response = requests.post(
                    f"{selected_backend}/api/v1/auth",
                    json={
                        "public_key": public_key,
                        "signature": signature,
                        "message": message
                    },
                    timeout=5
                )
            except requests.exceptions.RequestException:
                connectivity_table.add_row("Authentication", "[red]✗[/red] Backend unreachable")
            else:
                if response.status_code == 200:
                    connectivity_table.add_row("Authentication", "[green]✓[/green] Valid credentials")
                    authenticated = True
                else:
                    connectivity_table.add_row("Authentication", f"[red]✗[/red] Failed (status {response.status_code})")
                    found.append(f"authentication failed (status {response.status_code})")

        console.print(Panel(connectivity_table, title="[bold]Connectivity[/bold]", border_style="magenta"))
        console.print()

    code = verdict(found, warnings)
    # Only when it is true: this line used to follow "✓ Valid credentials".
    if not authenticated:
        console.print("[dim]Not authenticated with OpenOnion: managed models need it.[/dim]")
    # Every result ends on the step to take (#2008); doctor ended on a dim hint.
    from .command_tips import print_tip
    print_tip("Next: co auth" if not authenticated else "Next: co status")
    return code


def _path_co_version(co_path: str) -> "tuple[str | None, str | None]":
    """(version, None) for the `co` on PATH, or (None, why it could not be run).

    Two answers, not one None: "it did not run" is a finding, while "it ran
    and printed no version" is only something we cannot say."""
    # The usual case is doctor run *as* that co: same program, same version,
    # no reason to start a second interpreter to be told so.
    if Path(co_path).resolve() == Path(sys.argv[0]).resolve():
        from ... import __version__
        return __version__, None
    try:
        # NO_COLOR: in a terminal the child sees a TTY-derived colour choice
        # or FORCE_COLOR, and `co --version` answering in colour never equals
        # this version, so a terminal said "`co` runs the other one" where a
        # pipe said ✓ for the very same install (#2008).
        env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
        env.pop("FORCE_COLOR", None)
        result = subprocess.run([co_path, "--version"], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"{type(error).__name__}: {error}"
    if result.returncode != 0:
        last = (result.stderr or result.stdout or "").strip().splitlines()[-1:]
        return None, f"`co --version` exited {result.returncode}" + (f": {last[0][:160]}" if last else "")
    words = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout).split()
    return (words[-1] if words else None), None
