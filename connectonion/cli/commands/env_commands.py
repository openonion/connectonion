"""
Purpose: `co env` — show, read, set and remove settings in the selected env file, and explain a broken one
LLM-Note:
  Dependencies: imports from [re, pathlib, typer, rich, environment, env_file, command_tips] | imported by [cli/main.py via handle_env_*] | tested by [tests/unit/test_co_env.py]
  Data flow: handle_env_show() → selected_env_file() + read_env_file() → one row per setting with a masked value and its source (file / process override / ignored provider record) | handle_env_get(key) → whole provider record, or process value then file for other keys, printed bare for $(...) | handle_env_set(key, value) → name/record checks → env_file.upsert_env() (lock, atomic replace, 0600) | handle_env_unset(key) → upsert_env(remove=...) and secret_store.drop() — a provider record field removes the whole record
  State/Effects: reads and writes the selected env file (global ~/.co/keys.env unless --env-file was given) and, for --secret, .co/keys/secrets/ | never rewrites a file that fails to parse | overview hides all values unless --reveal; get explicitly prints one effective value | never touches os.environ
  Integration: the one command that still runs when the selected file is broken — every other command exits 2 and names it | tips keep the --env-file selector through command_tips.print_tip
  Performance: one file read per command; no network
  Errors: exit 2 for a bad name, a protected key (AGENT_CONFIG_PATH, provider record fields), a missing explicitly selected file, or a file that does not parse | exit 1 when `get`/`unset` names a setting that is not there | every failure names the next command
"""

import re
import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from ... import environment

from ...environment import (
    PROVIDER_PREFIXES,
    EnvironmentError,
    display_path,
    explicit_env_file,
    process_environment,
    provider_keys,
    read_env_file,
    selected_env_file,
    selection_error,
)
from .command_tips import print_tip

console = Console()

# What a dotenv parser accepts as a key. Anything else would be written as a
# line the next read refuses, and `co env` is the command that fixes those.
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_PROVIDER_AUTH = {"GOOGLE": "co auth google", "MICROSOFT": "co auth microsoft", "NOTION": "co auth notion",
                  "FEISHU": "co auth feishu", "LARK": "co auth lark"}
_PROVIDER_LABEL = {"GOOGLE": "Google", "MICROSOFT": "Microsoft", "NOTION": "Notion",
                   "FEISHU": "Feishu", "LARK": "Lark"}

# An application's credentials are not an OAuth record — two names, not five —
# so they are listed here rather than in PROVIDER_FIELDS. They are refused for
# the same reason: one command writes them, and that command can also create
# the application they belong to.
_APP_CREDENTIALS = {f"{prefix}_{field}": prefix
                    for prefix in ("FEISHU", "LARK")
                    for field in ("APP_ID", "APP_SECRET")}


def _provider_of(key: str) -> str | None:
    """The provider whose account record this field belongs to, if any."""
    return next((prefix for prefix in PROVIDER_PREFIXES if key in provider_keys(prefix)), None)


def _file_label() -> str:
    return "global" if explicit_env_file() is None else "selected with --env-file"


def _fail(message: str, code: int) -> None:
    print_tip(message)
    raise typer.Exit(code)


def _valid_name(key: str) -> None:
    if not _NAME.match(key):
        # Not repeated: with the two swapped, the "name" is the secret.
        _fail("That is not a setting name: use letters, digits and underscores, "
              "starting with a letter or underscore. Next: co env set <KEY> <value>", 2)


def _writable_file() -> Path:
    """The selected file, once it is safe to rewrite.

    A missing file is fine to create. A file that does not parse is not
    rewritten around the bad line: dropping that line silently is exactly the
    kind of change nobody can explain afterwards.
    """
    error = selection_error()
    path = selected_env_file()
    if error is not None and path.exists():
        print(str(error))
        raise typer.Exit(2)
    return path


_PROCESS_PREFIXES = ('CO_', 'CONNECTONION_', 'OPENONION_', 'OPENAI_', 'ANTHROPIC_',
                     'GEMINI_', 'GOOGLE_', 'MICROSOFT_')


def environment_overview() -> dict:
    """Describe the selected file and relevant process overrides without values."""
    path = environment.selected_env_file()
    values = environment.read_env_file(path, required=environment.explicit_env_file() is not None)
    process = environment.process_environment()
    blocked = {key for provider in environment.PROVIDER_PREFIXES
               if any(key in process for key in environment.provider_keys(provider))
               for key in environment.provider_keys(provider)}
    from ...secret_store import stored_names
    encrypted = {name.upper() for name in stored_names(environment.global_config_dir())}
    names = set(values) | encrypted | {key for key in process
                                       if key.startswith(_PROCESS_PREFIXES) or key == 'AGENT_CONFIG_PATH'}
    rows = []
    for key in sorted(names):
        source = ('process' if key in process else 'ignored: process provider record'
                  if key in blocked else 'file' if key in values else 'encrypted')
        rows.append({'name':key, 'source':source, 'value':'[redacted]',
                     'overrides_file':key in process and key in values})
    return {'schema_version':1, 'mode':'explicit' if environment.explicit_env_file() else 'global',
            'file':str(path), 'exists':path.is_file(), 'variables':rows,
            'next_command':environment.selected_command('co status') if path.is_file() else 'co init'}



def handle_env_show(reveal: bool = False, json_output: bool = False) -> None:
    """Every setting in the selected file, where it wins or loses, and what to run next."""
    path = selected_env_file()
    error = selection_error()
    if json_output:
        if reveal:
            print(json.dumps({'schema_version':1,'ok':False,'error':'JSON values are always redacted; use show --reveal separately.'}))
            raise typer.Exit(2)
        if error is not None:
            print(json.dumps({'schema_version':1,'ok':False,'error':str(error)}))
            raise typer.Exit(2)
        print(json.dumps(environment_overview()))
        return
    print(f"Env file: {display_path(path)} ({_file_label()})")
    if error is not None:
        if error.line is not None:
            print(f"✗ Invalid syntax on line {error.line}. Fix that line in an editor "
                  "(it is not printed here: it may hold a secret), then check the file again.")
            _fail("Next: co env", 2)
        if not path.exists():
            _fail("✗ Not found. Create it by saving the first setting. Next: co env set <KEY> <value>", 2)
        _fail(str(error), 2)
    if not path.exists():
        print("✗ Not found. Global setup creates it together with the machine identity.")
        _fail("Next: co init", 0)

    values = read_env_file(path)
    inherited = process_environment()
    overview = environment_overview()
    table = Table('SETTING', 'VALUE', 'SOURCE', box=None, pad_edge=False)
    for row in overview['variables']:
        key = row['name']
        source = row['source'] + (' (overrides file)' if row['overrides_file'] else '')
        value = inherited[key] if row['source'] == 'process' else values.get(key, '[encrypted]')
        table.add_row(Text(key), Text(value if reveal else '[redacted]'), Text(source))
    if overview['variables']:
        console.print(table)
    else:
        print('(no settings yet)')
    if not reveal:
        print('All values are hidden; use show --reveal for full values. Keep revealed output out of shared logs.')
    print_tip("Next: co env set <KEY> <value>")


def handle_env_path() -> None:
    """The selected file's path and nothing else, for $(co env path)."""
    print(selected_env_file())


def handle_env_get(key: str) -> None:
    """The value a command would see: the process wins, then the file. Bare, for $(...)."""
    _valid_name(key)
    error = selection_error()
    if error is not None:
        print(str(error))
        raise typer.Exit(2)
    provider = _provider_of(key)
    if provider is not None:
        from ...provider_credentials import resolve_provider_credentials
        record = resolve_provider_credentials(provider.lower())
        if key in record.values:
            print(record.values[key])
            return
        _fail(f"{key} is absent from the selected {provider.title()} record ({record.source}). "
              f"Other account records are not merged. Next: {record.auth_command}", 1)
    inherited = process_environment()
    if key in inherited:
        print(inherited[key])
        return
    path = selected_env_file()
    values = read_env_file(path)
    if key in values:
        print(values[key])
        return

    # The encrypted store is last, after the process and the file, so adding it
    # cannot change what any existing setup resolves to.
    from ...environment import global_config_dir
    from ...secret_store import SecretStoreError, get as get_secret

    try:
        # Plain on stdout, like every other branch of this command. `co env get`
        # exists to be substituted — `export LARK_APP_SECRET=$(co env get
        # LARK_APP_SECRET)` — so a redacted answer here would be a wrong answer.
        # Encrypting changes what sits on disk, not what a caller asking for the
        # value by name receives. `co env show` is the browsing command, and that
        # one redacts by default. (CodeQL py/clear-text-logging-sensitive-data
        # flags this line and not the three prints above it, which reveal OAuth
        # tokens and API keys the same way; the rule is about incidental logging,
        # and this is the command's contract.)
        print(get_secret(global_config_dir(), key))
        return
    except SecretStoreError as error:
        # Only surface this when something is actually stored under the name;
        # otherwise "not set" is the honest answer and the agent key is beside
        # the point.
        from ...secret_store import stored_names
        if key.strip().lower() in stored_names(global_config_dir()):
            _fail(str(error), 1)

    _fail(f"{key} is not set in the process environment, {display_path(path)}, "
          f"or the encrypted store. Next: co env set {key} <value>", 1)


def handle_env_rotate(key: str) -> None:
    """Re-encrypt one stored secret under the next derived key.

    The value never changes — what changes is which key opens it. The old
    ciphertext stops being derivable, which is the whole reason `slip13_path`
    carries an index.
    """
    _valid_name(key)
    from ...environment import global_config_dir
    from ...secret_store import SecretStoreError, rotate

    try:
        index = rotate(global_config_dir(), key)
    except SecretStoreError as error:
        _fail(f"{error}\nNext: co env set {key} <value> --secret", 1)

    print(f"✓ {key} re-encrypted at index {index}")
    print("  Anything holding the previous ciphertext can no longer open it.")
    print_tip(f"Next: co env get {key}")


def _set_encrypted(key: str, value: str, *, from_console: bool) -> None:
    """Store one value encrypted under a key derived from this agent's own key.

    The same rule as the plaintext path applies first: an app credential still
    has to say where it came from. Encrypting it does not make a value pasted
    from the wrong place any more checkable.
    """
    from ...env_file import upsert_env
    from ...environment import global_config_dir
    from ...secret_store import MissingAgentKey, put

    app_provider = _APP_CREDENTIALS.get(key)
    if app_provider is not None and not from_console:
        auth = _PROVIDER_AUTH[app_provider]
        _fail(f"{key} is written by {auth}. Encrypting a hand-typed one does not make "
              f"its source checkable, so --secret does not waive that.\n"
              f"  co env set {key} <value> --from-console --secret\n"
              f"Next: {auth}", 2)

    env_file = _writable_file()
    co_dir = global_config_dir()
    try:
        path = put(co_dir, key, value)
    except MissingAgentKey as error:
        _fail(f"{error}", 2)

    print(f"✓ {key} encrypted to {display_path(path)}")
    print("  The key is derived from this agent's own key and is not stored "
          "anywhere; your recovery phrase reaches it on any machine.")
    if key in read_env_file(env_file):
        # The file is read before the store: a plain line left there keeps winning.
        upsert_env(env_file, {}, remove={key})
        print(f"✓ Removed the plain-text {key} from {display_path(env_file)}")
    inherited = process_environment()
    if key in inherited:
        print(f"! Your shell exports {key}, and process values win over stored ones. "
              f"Commands in this shell keep the shell's value until you run: unset {key}")
    print_tip(f"Next: co env get {key}")


def handle_env_set(key: str, value: str, *, from_console: bool = False,
                   secret: bool = False) -> None:
    """Save one setting to the selected file, preserving everything else in it."""
    _valid_name(key)
    provider = _provider_of(key)
    if provider is not None:
        auth = _PROVIDER_AUTH[provider]
        _fail(f"{provider}_* account fields are written only by {auth}, as one record, so a single "
              f"field can never describe a different account than the rest. Next: {auth}", 2)
    if secret:
        _set_encrypted(key, value, from_console=from_console)
        return
    if key == "AGENT_CONFIG_PATH":
        _fail("AGENT_CONFIG_PATH chooses which global directory is read, so a file inside it "
              "cannot set it. Export it in your shell instead:\n"
              "  export AGENT_CONFIG_PATH=/path/to/.co\nNext: co env", 2)
    app_provider = _APP_CREDENTIALS.get(key)
    if from_console and app_provider is None:
        # A flag that quietly does nothing on the wrong key teaches people it is
        # a general override, and the next person tries it on the account fields
        # below — which it must never open, because those are one record and a
        # single hand-set field would describe a different account than the rest.
        _fail(f"--from-console is for the Feishu/Lark application id and secret, and "
              f"{key} is not one of those:\n"
              f"  {', '.join(sorted(_APP_CREDENTIALS))}\n"
              f"Next: co env set {key} <value>", 2)
    if app_provider is not None and not from_console:
        auth = _PROVIDER_AUTH[app_provider]
        # Refusing outright is right by default: there is no API that hands out
        # an app secret, so a typed one has no source this command can check.
        #
        # The door exists because plenty of people already keep an application in
        # the Developer Console and have its credentials in hand — not, as this
        # message claimed in 1.8.5b9, because `co auth` cannot serve some
        # tenants. It can; that claim named the wrong cause (#1537, fixed in
        # b10) and pointed people at manual work they did not need. A refusal
        # that offers a detour must not imply the main road is closed.
        _fail(f"{key} is written by {auth}, which also creates the application it belongs to. "
              f"There is no API that hands out an app secret, so a hand-typed one came from "
              f"somewhere this command cannot check.\n\n"
              f"If you already have an application in the Developer Console and want to use "
              f"its credentials, take the id and secret from there and say where they came "
              f"from:\n"
              f"  co env set {key} <value> --from-console\n\n"
              f"Next: {auth}", 2)
    path = _writable_file()
    from ...env_file import upsert_env
    try:
        upsert_env(path, {key: value})
    except EnvironmentError as error:
        print(str(error))
        raise typer.Exit(2)
    print(f"✓ {key} saved to {display_path(path)}")
    inherited = process_environment()
    if key in inherited and inherited[key] != value:
        print(f"! Your shell exports {key} with a different value, and process values win. "
              f"Commands in this shell keep the shell's value until you run: unset {key}")
    print_tip(f"Next: co env get {key}")


def handle_env_unset(key: str) -> None:
    """Remove one setting; a provider account field removes its whole record."""
    _valid_name(key)
    path = _writable_file()
    values = read_env_file(path)
    from ...env_file import upsert_env
    provider = _provider_of(key)
    if provider is not None:
        label, auth = _PROVIDER_LABEL[provider], _PROVIDER_AUTH[provider]
        present = [name for name in provider_keys(provider) if name in values]
        if not present:
            _fail(f"No {label} account record in {display_path(path)}. Next: co env", 1)
        upsert_env(path, {}, remove=set(provider_keys(provider)))
        console.print(f"✓ Removed the {label} account record ({len(present)} fields) from "
                      f"{display_path(path)}. Records are all-or-nothing: one field never outlives "
                      "the rest to be mixed with another account.", markup=False)
        print_tip(f"Next: {auth}")
        return
    # The store is global, so a file chosen with --env-file never reaches into it.
    from ...secret_store import drop
    dropped = explicit_env_file() is None and drop(environment.global_config_dir(), key)
    if key not in values and not dropped:
        _fail(f"{key} is not in {display_path(path)}. Next: co env", 1)
    if key in values:
        upsert_env(path, {}, remove={key})
        print(f"✓ {key} removed from {display_path(path)}")
    if dropped:
        print(f"✓ {key} removed from the encrypted store")
    # "Next: co env" alone measured as `cat ~/.co/keys.env` in the tip test;
    # the tip must say why the command beats cat.
    print_tip("Next: co env (lists what the file holds now, secrets masked)")
