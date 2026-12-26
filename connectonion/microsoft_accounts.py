"""More than one Microsoft account on one machine, one of them the default (#3100, #3148).

The default account is the MICROSOFT_* record in the selected env file, as it
always was, so every existing setup keeps working unchanged. Each extra account
is a whole record of its own in `<config dir>/microsoft-accounts/<email>.env`,
which holds nothing else. A record is never split or merged: refreshing one
account rewrites only its own file, so it can never invalidate another.

`co auth microsoft --add` saves into the store instead of replacing the
default, `co outlook --account EMAIL ...` reads one stored account for that
command, and `co outlook accounts default EMAIL` swaps it with the default.
"""

from __future__ import annotations

import re
from pathlib import Path

from .env_file import env_lock, write_env_unlocked
from . import environment
from .environment import global_config_dir, provider_keys, read_env_file

PROVIDER = "microsoft"
_EMAIL = re.compile(r"^[^@\s/\\]+@[^@\s/\\]+\.[^@\s/\\]+$")


class AccountError(ValueError):
    """A request about stored accounts that cannot be done; the message ends with a Next: tip."""


def store_dir() -> Path:
    return global_config_dir() / "microsoft-accounts"


def _normalized(email: str) -> str:
    email = (email or "").strip().casefold()
    if not _EMAIL.match(email) or email.startswith("."):
        raise AccountError(f"Not an email address: {email or '(empty)'}. "
                           "Next: co outlook accounts (lists the connected accounts)")
    return email


def account_file(email: str) -> Path:
    return store_dir() / f"{_normalized(email)}.env"


def is_stored(path: Path | None) -> bool:
    return path is not None and Path(path).resolve().parent == store_dir().resolve()


def _record(path: Path) -> dict[str, str]:
    values = read_env_file(path)
    return {key: values[key] for key in provider_keys(PROVIDER) if key in values}


def default_email() -> str:
    return (_record(environment.selected_env_file()).get("MICROSOFT_EMAIL") or "").casefold()


def stored_accounts() -> list[str]:
    folder = store_dir()
    if not folder.is_dir():
        return []
    return sorted(path.name[:-len(".env")] for path in folder.glob("*.env")
                  if _record(path).get("MICROSOFT_EMAIL"))


def accounts() -> list[dict]:
    """Every connected account, the default first."""
    rows = []
    default = default_email()
    if default:
        rows.append({"email": default, "default": True,
                     "mail_only": bool(_record(environment.selected_env_file()).get("MICROSOFT_MAIL_READER"))})
    for email in stored_accounts():
        if email != default:
            rows.append({"email": email, "default": False,
                         "mail_only": bool(_record(account_file(email)).get("MICROSOFT_MAIL_READER"))})
    return rows


def saved_path_for(email: str, *, add: bool) -> Path:
    """Where a new sign-in goes: the default record, or with --add the store.

    Signing in again with --add to the account that is already the default
    renews the default rather than keeping a second copy of the same account.
    """
    email = _normalized(email)
    if not add or email == default_email() or not default_email():
        return environment.selected_env_file()
    store_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    return account_file(email)


def path_for(email: str) -> Path:
    """The file holding this account's record, default or stored."""
    email = _normalized(email)
    if email == default_email():
        return environment.selected_env_file()
    path = account_file(email)
    if not _record(path).get("MICROSOFT_EMAIL"):
        raise AccountError(f"No Microsoft account {email} is connected. "
                           "Next: co auth microsoft --add (connects it beside the default)")
    return path


def use(email: str) -> Path:
    """Read this account for the rest of the command; returns its file."""
    from .provider_credentials import select_record_file
    path = path_for(email)
    select_record_file(PROVIDER, None if path == environment.selected_env_file() else path)
    return path


def _write_record(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with env_lock(path):
        write_env_unlocked(path, values, strip_prefix="MICROSOFT_")


def set_default(email: str) -> str:
    """Swap a stored account with the default; returns the old default's email (or '')."""
    email = _normalized(email)
    old = default_email()
    if email == old:
        return old
    chosen = path_for(email)
    values = _record(chosen)
    if old:
        # The old default goes into the store first, so a failure part way
        # through leaves both accounts on disk rather than losing one.
        _write_record(account_file(old), _record(environment.selected_env_file()))
    _write_record(environment.selected_env_file(), values)
    chosen.unlink(missing_ok=True)
    return old


def remove(email: str) -> None:
    email = _normalized(email)
    if email == default_email():
        others = [row["email"] for row in accounts() if not row["default"]]
        tip = (f"co outlook accounts default {others[0]} (then remove {email})" if others
               else "co env (the default account lives in the env file)")
        raise AccountError(f"{email} is the default account and stays until another one is. Next: {tip}")
    path = path_for(email)
    with env_lock(path):
        path.unlink(missing_ok=True)
