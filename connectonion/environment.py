"""One selected dotenv file, with provenance separate from inherited settings.

The default is $AGENT_CONFIG_PATH/keys.env (normally ~/.co/keys.env). Only the
CLI's explicit --env-file option selects another file; cwd never selects one.
The one layer on top is host()'s: a hosted project's own .env (load_project_env).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from dotenv.main import resolve_variables
from dotenv.parser import parse_stream

PROVIDER_FIELDS = ("ACCESS_TOKEN", "REFRESH_TOKEN", "TOKEN_EXPIRES_AT", "SCOPES", "EMAIL")
PROVIDER_PREFIXES = ("GOOGLE", "MICROSOFT", "NOTION")
# A Notion sign-in is one bot installed in one workspace: the bot id names the
# grant (its email is the owner's and may be withheld), the workspace says
# where it acts. They belong to the record, so they travel and vanish with it.
PROVIDER_EXTRA_FIELDS = {
    "NOTION": ("BOT_ID", "WORKSPACE_ID", "WORKSPACE_NAME"),
    "MICROSOFT": ("PUBLIC_CLIENT_ID", "DIRECTORY_ID", "MAIL_READER"),
}
_selected: Path | None = None
_loaded: dict[str, str] = {}
_sources: dict[str, str] = {}   # the file each _loaded key was read from
# `co host --agent` becomes agent.py, a new process that sees every value the CLI
# read from a file as if a shell had exported it, and an export outranks the
# project's .env (#2768). This names those values and their files, not the values.
_HANDOVER = "CO_SETTINGS_READ_FROM"
_announced: set[Path] = set()   # files CO_DEBUG_ENV has already named
# A selection that failed at CLI startup. Every other command exits on it;
# `co env` runs anyway, because it is the command that explains the failure.
_selection_error: "EnvironmentError | None" = None


class EnvironmentError(ValueError):
    """A selected configuration file cannot be used (never includes its contents).

    `path` and `line` are carried separately so `co env` can say which line to
    fix without the message ever quoting what is on it — the broken line of a
    credentials file is as likely as any other to hold a secret.
    """

    def __init__(self, message: str, *, path: Path | None = None, line: int | None = None):
        super().__init__(message)
        self.path = path
        self.line = line


def selection_error() -> "EnvironmentError | None":
    return _selection_error


def display_path(path: Path) -> str:
    """The path as people write it: ~ for the home directory, otherwise absolute."""
    resolved = Path(path).expanduser().resolve()
    try:
        # Both sides resolved: on macOS a temporary home is /var/... while the
        # file resolves to /private/var/..., and the two never match otherwise.
        return "~/" + resolved.relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(resolved)


def global_config_dir() -> Path:
    """Resolve the global directory from the process, never from a dotenv file."""
    return Path(os.environ.get("AGENT_CONFIG_PATH") or Path.home() / ".co").expanduser().resolve()


def selected_env_file() -> Path:
    """Return the sole env-file read/write destination for this invocation."""
    return _selected if _selected is not None else global_config_dir() / "keys.env"


def explicit_env_file() -> Path | None:
    return _selected


def selected_command(command: str) -> str:
    """Keep the explicitly chosen account in the next command's copyable tip."""
    import shlex
    if _selected is not None and command.startswith("co ") and not command.startswith("co --env-file "):
        return f"co --env-file {shlex.quote(str(_selected))} {command[3:]}"
    return command


def parse_env_file(path: Path) -> list:
    """Every binding in the file, or an EnvironmentError that names the first bad line.

    The error's tip is `co env`: the one command that still runs on a broken
    file, and the one that says which line to fix. It used to be `co --help`,
    which lists commands and repairs nothing.
    """
    if not path.exists():
        shown = display_path(path)
        raise EnvironmentError(f"Selected env file does not exist: {shown}. "
                               f"Next: {selected_command('co env set <KEY> <value>')} "
                               "(creates it owner-only)", path=path)
    try:
        with path.open(encoding="utf-8") as stream:
            bindings = list(parse_stream(stream))
    except (OSError, UnicodeError):
        raise EnvironmentError(f"Cannot read {display_path(path)}. No configuration was changed. "
                               f"Next: {selected_command('co env')}", path=path) from None
    for binding in bindings:
        if binding.error:
            # Measured with the text-only tip test: "invalid syntax on line 2.
            # Next: co env" made the model reply `cat -n ~/.co/keys.env`. The
            # tip has to say what `co env` does that cat does not.
            raise EnvironmentError(f"{display_path(path)}: invalid syntax on line "
                                   f"{binding.original.line}. Do not cat this file into a log; "
                                   f"it holds secrets. Next: {selected_command('co env')} "
                                   "(explains the line without printing it)",
                                   path=path, line=binding.original.line)
    return bindings


def read_env_file(path: Path, *, required: bool = False) -> dict[str, str]:
    """Parse without logging dotenv contents or interpolating other accounts."""
    if not path.exists() and not required:
        return {}
    bindings = parse_env_file(path)
    return {item.key: item.value for item in bindings if item.key and item.value is not None
            and item.key != "AGENT_CONFIG_PATH"}


def process_environment() -> dict[str, str]:
    """Exclude values inserted by us; later application overrides remain explicit."""
    return {key: value for key, value in os.environ.items() if _loaded.get(key) != value}


def _adopt_handover() -> None:
    """Take back which inherited values the `co` that became this process read from a file."""
    handed_over = os.environ.pop(_HANDOVER, None)
    if not handed_over:
        return
    for key, path in json.loads(handed_over).items():
        if key in os.environ:
            _loaded[key] = os.environ[key]
            _sources[key] = path


def agent_environment(project_env: Path, **overrides: str) -> dict[str, str]:
    """What `co host` gives agent.py: the project's .env over keys.env, and where each came from.

    The project's .env is applied here rather than left to host(), so an agent
    built at the top of agent.py, before it calls host(), gets the project's
    model key too. An explicit --env-file keeps outranking the project, as a
    shell export does: someone typed it for this run. So do `overrides`.
    """
    if _selected is not None:
        return {**os.environ, "CONNECTONION_ENV_FILE": str(_selected), **overrides}
    load_project_env(project_env)
    from_files = {key: _sources[key] for key, value in _loaded.items()
                  if os.environ.get(key) == value and key in _sources and key not in overrides}
    return {**os.environ, _HANDOVER: json.dumps(from_files), **overrides}


def setting_source(name: str) -> str | None:
    """Where the value in use came from, in words an operator can act on; never the value."""
    value = os.environ.get(name)
    if not value:
        return None
    path = _sources.get(name) if _loaded.get(name) == value else None
    if path is None:
        # `co deploy --to` runs the agent under systemd, which reads this file.
        path = os.environ.get("CONNECTONION_ENV_FILE", "").strip()
        return path or "the process environment"
    whose = "global settings" if Path(path) == global_config_dir() / "keys.env" else "set by the project"
    return f"{display_path(Path(path))} ({whose})"


def subprocess_environment() -> dict[str, str]:
    """Children reload file-backed OAuth records so refreshes keep their provenance.

    Exported tokens look like shell overrides in a fresh process: they bypass
    the file lock, rotation recovery and atomic save. Keep genuine overrides.
    Ordinary settings (including OpenOnion authentication) remain inherited.
    """
    oauth = {key for provider in PROVIDER_PREFIXES for key in provider_keys(provider)}
    inherited = process_environment()
    return {key: value for key, value in os.environ.items()
            if key not in oauth or key in inherited}


def provider_keys(provider: str) -> tuple[str, ...]:
    fields = PROVIDER_FIELDS + PROVIDER_EXTRA_FIELDS.get(provider.upper(), ())
    return tuple(f"{provider.upper()}_{field}" for field in fields)


def publish_values(values: dict[str, str], *, managed: bool = True, source: Path | None = None) -> None:
    """Publish a saved record without making it look like inherited credentials.

    `source` is the file it was read from or saved to: the selected one unless said.
    """
    os.environ.update(values)
    if managed:
        _loaded.update(values)
        _sources.update(dict.fromkeys(values, str(source or selected_env_file())))


def publish_authorization(provider: str, values: dict[str, str]) -> None:
    """Explicit consent replaces the whole in-process account as well as its file."""
    for key in provider_keys(provider):
        os.environ.pop(key, None)
        _loaded.pop(key, None)
    publish_values(values)


def load_environment() -> None:
    """Fill ordinary settings and whole provider records from the selected file."""
    path = selected_env_file()
    values = read_env_file(path, required=_selected is not None)
    inherited = process_environment()
    # A record `co host` took from the project's .env is as whole as an inherited one.
    elsewhere = {key for key in _loaded if _sources.get(key, str(path)) != str(path)}
    blocked = {key for provider in PROVIDER_PREFIXES
               if any(key in inherited or key in elsewhere for key in provider_keys(provider))
               for key in provider_keys(provider)}
    # Ordinary application variables retain dotenv interpolation. Provider fields
    # stay literal so ${GOOGLE_*} cannot import fields from a different account.
    resolved = resolve_variables(values.items(), override=False)
    oauth_keys = {key for provider in PROVIDER_PREFIXES for key in provider_keys(provider)}
    for key, value in values.items():
        if key not in os.environ and key not in blocked:
            publish_values({key: value if key in oauth_keys else resolved[key]})
    # Only on request, once per file (#2008): printed whenever stderr was a
    # terminal, `[env] …/keys.env` opened every command 2-3 times over (this
    # runs at import and again per command). `co status`, `co doctor` and
    # `co env` already name the file where someone is asking about it.
    if path.is_file() and os.getenv("CO_DEBUG_ENV") == "1" and path not in _announced:
        _announced.add(path)
        print(f"[env] {path}", file=sys.stderr)


def setting(name: str) -> str | None:
    """One setting: the process and the selected file, then `co env set --secret`'s store.

    os.environ never holds the encrypted store, so a command that reads only
    os.environ cannot see a key saved the way `co env set --help` shows. The
    store comes last, as in `co env get`, so it never changes what a plain
    setting resolves to. A stored value that will not open raises rather than
    reading as unset.
    """
    if os.environ.get(name):
        return os.environ[name]
    from .secret_store import get, stored_names
    if name.lower() in stored_names(global_config_dir()):
        return get(global_config_dir(), name)
    return None


def load_project_env(path: Path) -> list[str]:
    """Layer a hosted project's .env over keys.env; the process environment still wins.

    Called by host(), not at import: the CLI rule above ("cwd never selects a
    file") is about which account a `co` command acts as, and a stray .env in
    whatever directory someone typed `co` in must not change that. A hosted
    agent is different — its .env is where `co create` put its invite code,
    and without this the owner was told "no one can onboard" beside a .env
    that held the code.

    Precedence, highest first: the process (shell export, systemd
    EnvironmentFile) > this file > keys.env. A provider record is taken whole
    from one source, as load_environment() does, so a project token is never
    paired with the global account's email. Returns the keys it applied.
    """
    if not path.is_file():
        return []
    values = read_env_file(path)
    inherited = process_environment()
    oauth_keys = {key for provider in PROVIDER_PREFIXES for key in provider_keys(provider)}
    resolved = resolve_variables(values.items(), override=False)
    applied = {key: value if key in oauth_keys else resolved[key]
               for key, value in values.items() if key not in inherited}
    for provider in PROVIDER_PREFIXES:
        record = provider_keys(provider)
        if not any(key in applied for key in record):
            continue
        if any(key in inherited for key in record):
            for key in record:
                applied.pop(key, None)
            continue
        # Drop the keys.env half of the record before publishing this one.
        for key in record:
            if key in _loaded and os.environ.get(key) == _loaded[key]:
                os.environ.pop(key, None)
            _loaded.pop(key, None)
    publish_values(applied, source=path.resolve())
    return sorted(applied)


def select_env_file(path: Path | None) -> None:
    """Switch files before command execution, preserving only explicit overrides.

    The selection is recorded before the file is read, so that when the read
    fails, `co env` and every tip still name the file the user asked for.
    """
    global _selected, _selection_error
    _selected = path.expanduser().resolve() if path is not None else None
    _selection_error = None
    try:
        read_env_file(selected_env_file(), required=_selected is not None)
    except EnvironmentError as error:
        _selection_error = error
        raise
    for key, value in _loaded.items():
        if os.environ.get(key) == value:
            os.environ.pop(key, None)
    _loaded.clear()
    load_environment()


def deployment_environment() -> dict[str, str]:
    """Export the selected app configuration without copying global personal accounts.

    Explicit --env-file is also the opt-in for deploying that file's accounts.
    Never export the entire OS environment (it can contain unrelated secrets).
    """
    values = read_env_file(selected_env_file(), required=_selected is not None)
    if _selected is None:
        from .cli.commands.env_inheritance import is_personal_account_credential, is_operator_identity
        values = {key: value for key, value in values.items()
                  if not is_personal_account_credential(key) and not is_operator_identity(key)}
    return {key: os.environ.get(key, value) for key, value in values.items()}


_PLACEHOLDER_VALUES = {
    "changeme",
    "replace-me",
    "replace_me",
    "your-api-key-here",
    "your_api_key_here",
}


def configured_secret(value: object) -> bool:
    """Return whether *value* looks like a real configured secret.

    Values are inspected only in memory unless the caller explicitly selects
    the ``--reveal`` display path.
    """
    if value is None:
        return False
    normalized = str(value).strip().strip("\"'")
    if not normalized:
        return False
    lowered = normalized.lower()
    return not (
        lowered in _PLACEHOLDER_VALUES
        or lowered.startswith(("sk-your", "your-", "your_", "<"))
        or (lowered.startswith("${") and lowered.endswith("}"))
    )


_adopt_handover()
