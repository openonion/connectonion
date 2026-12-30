"""Whole-account Google/Microsoft/Notion credentials and stateless broker refresh."""

from __future__ import annotations

import hashlib

from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

import httpx

from .environment import (PROVIDER_EXTRA_FIELDS, explicit_env_file, process_environment, provider_keys,
                          publish_values, publish_authorization, read_env_file, selected_env_file)
from .env_file import env_lock, write_env_unlocked


class ProviderCredentialError(ValueError):
    """Sanitized classification and recovery, safe for both CLI and SDK callers."""

    def __init__(self, code: str, message: str, next_command: str, status: int | None = None):
        self.code = code
        self.next_command = next_command
        # The provider's HTTP status, when there was one. A caller that can say
        # something better than the transport can needs to recognise *which*
        # failure this is, and matching on "404" inside a rendered message is
        # not recognising it.
        self.status = status
        super().__init__(f"{message}\nNext: {next_command}")


@dataclass
class ProviderCredentials:
    provider: str
    values: dict[str, str] = field(repr=False)
    path: Path | None = None

    def get(self, name: str) -> str | None:
        return self.values.get(f"{self.provider.upper()}_{name}")

    @property
    def scopes(self) -> set[str]:
        return {scope.removeprefix("https://www.googleapis.com/auth/")
                for scope in re.split(r"[,\s]+", self.get("SCOPES") or "") if scope}

    @property
    def source(self) -> str:
        return str(self.path) if self.path else "process environment"

    @property
    def auth_command(self) -> str:
        import shlex
        stored = self.provider == "microsoft" and self.path is not None and self.path == _RECORD_FILES.get("microsoft")
        selector = f" --env-file {shlex.quote(str(explicit_env_file()))}" if self.path and explicit_env_file() else ""
        command = f"co{selector} auth {self.provider}" + (" --add" if stored else "")
        if self.provider == "microsoft" and self.get("MAIL_READER"):
            command += " --read-only"
            if self.get("PUBLIC_CLIENT_ID"):
                command += f" --app-id {shlex.quote(self.get('PUBLIC_CLIENT_ID'))} --tenant {shlex.quote(self.get('DIRECTORY_ID') or '')}"
        return command

    def where(self) -> str:
        """Which source the record came from, as a person would name it.

        "Not connected" used to be the whole message, and it sent people to
        re-authorize an account they had connected an hour earlier — in the
        other env file. Naming the source, and the command that shows it,
        turns a wrong-file failure into a one-look diagnosis.
        """
        from .environment import display_path
        if self.path is not None:
            return f"in {display_path(self.path)}"
        return "in the process environment, which supplies a partial record"

    def require_configured(self) -> None:
        if not (self.get("ACCESS_TOKEN") or self.get("REFRESH_TOKEN")):
            raise ProviderCredentialError(
                "not_configured",
                f"{self.provider.title()} account not connected {self.where()}. "
                "Run co env to see what that source holds and which values the shell overrides.",
                self.auth_command)


# One provider's record read from a file of its own for this process, such as
# a second Microsoft account picked with `co outlook --account` (#3100).
_RECORD_FILES: dict[str, Path] = {}


def select_record_file(provider: str, path: Path | None) -> None:
    """Read `provider`'s whole record from `path` for the rest of this process (None: back to normal)."""
    if path is None:
        _RECORD_FILES.pop(provider, None)
    else:
        _RECORD_FILES[provider] = Path(path).resolve()


def resolve_provider_credentials(provider: str) -> ProviderCredentials:
    """Chosen account file > process record > explicitly selected file > default global file; no merging."""
    keys = provider_keys(provider)
    if provider in _RECORD_FILES:
        # An account named on the command line is the one asked for, so it
        # wins over a record exported in the shell as well.
        values = read_env_file(_RECORD_FILES[provider], required=True)
        return ProviderCredentials(provider, {key: values[key] for key in keys if key in values},
                                   _RECORD_FILES[provider])
    inherited = process_environment()
    if any(key in inherited for key in keys):
        return ProviderCredentials(provider, {key: inherited[key] for key in keys if key in inherited})
    path = selected_env_file()
    values = read_env_file(path, required=explicit_env_file() is not None)
    return ProviderCredentials(provider, {key: values[key] for key in keys if key in values}, path)


def token_expiry(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return expiry.replace(tzinfo=timezone.utc) if expiry.tzinfo is None else expiry.astimezone(timezone.utc)


def _fresh(record: ProviderCredentials) -> bool:
    expiry = token_expiry(record.get("TOKEN_EXPIRES_AT"))
    return bool(record.get("ACCESS_TOKEN") and expiry and expiry > datetime.now(timezone.utc) + timedelta(minutes=5))


# Refresh tokens this process rotated, old -> new. A grant that rotates its
# refresh token on every refresh (Microsoft) leaves every other client of the
# same record holding the old one; with no EMAIL to compare, that looked like
# an account change to twelve co rem threads (2026-10-01).
_ROTATED: dict[str, str] = {}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:32]


def _rotations(path: Path) -> Path:
    """Rotations any co process made of this file's records, as token digests.

    Remembering only this process's own let a co command in another terminal
    fail 14 co rem threads at once (1.9.2b3 real run, 2026-10-11)."""
    return path.parent / ".token-rotations"


def _remember_rotation(path: Path | None, old: str, new: str) -> None:
    _ROTATED[old] = new
    if path is None:
        return
    log = _rotations(path)
    lines = log.read_text().splitlines()[-199:] if log.is_file() else []
    log.write_text("\n".join([*lines, f"{_digest(old)} {_digest(new)}"]) + "\n")
    log.chmod(0o600)


def _rotated_here(old: str | None, new: str | None, path: Path | None = None) -> bool:
    """`new` descends from `old` through refreshes made by co, here or in another process."""
    chain = {_digest(a): _digest(b) for a, b in _ROTATED.items()}
    if path is not None and _rotations(path).is_file():
        chain.update(tuple(line.split()) for line in _rotations(path).read_text().splitlines()
                     if len(line.split()) == 2)
    old, new, seen = old and _digest(old), new and _digest(new), set()
    while old and old not in seen:
        if old == new:
            return True
        seen.add(old)
        old = chain.get(old)
    return False


def _latest(record: ProviderCredentials) -> ProviderCredentials:
    if record.path is None:
        return record
    values = read_env_file(record.path, required=True)
    current = ProviderCredentials(record.provider, {key: values[key] for key in provider_keys(record.provider) if key in values}, record.path)
    if record.provider == "microsoft" and any(record.get(key) != current.get(key)
                                               for key in ("MAIL_READER", "PUBLIC_CLIENT_ID", "DIRECTORY_ID")):
        raise ProviderCredentialError("record_changed", "The Microsoft sign-in mode changed.", "co status")
    if current.values == record.values:
        return current
    old_email, new_email = record.get("EMAIL"), current.get("EMAIL")
    same_account = (old_email and new_email and old_email.casefold() == new_email.casefold())
    # A Notion grant is its bot: the same bot id is the same installation, rotated
    # by another process, even when the owner's email was withheld.
    old_bot, new_bot = record.get("BOT_ID"), current.get("BOT_ID")
    if old_bot and new_bot:
        same_account = old_bot == new_bot and (not (old_email and new_email) or same_account)
    same_grant = _rotated_here(record.get("REFRESH_TOKEN"), current.get("REFRESH_TOKEN"), record.path)
    if ((old_email and new_email) or (old_bot and new_bot)) and not same_account \
            or not (same_account or same_grant):
        raise ProviderCredentialError("record_changed", "The selected credential record changed during this operation.", "co status")
    return current


def _validated_values(record: ProviderCredentials, data: dict) -> dict[str, str]:
    try:
        access, expires = data["access_token"], data["expires_at"]
        expiry = token_expiry(expires)
        if not isinstance(access, str) or not access or not expiry or expiry <= datetime.now(timezone.utc):
            raise ValueError
        values = dict(record.values)
        mapping = {"access_token": "ACCESS_TOKEN", "refresh_token": "REFRESH_TOKEN",
                   "expires_at": "TOKEN_EXPIRES_AT", "scopes": "SCOPES",
                   f"{record.provider}_email": "EMAIL",
                   **{extra.lower(): extra for extra in PROVIDER_EXTRA_FIELDS.get(record.provider.upper(), ())}}
        for field_name, suffix in mapping.items():
            value = data.get(field_name)
            if value is None:
                continue
            if not isinstance(value, str) or (suffix in ("ACCESS_TOKEN", "REFRESH_TOKEN", "EMAIL", "BOT_ID")
                                              and not value):
                raise ValueError
            if suffix == "EMAIL" and record.get("EMAIL") and value.casefold() != record.get("EMAIL").casefold():
                raise ValueError
            if suffix == "BOT_ID" and record.get("BOT_ID") and value != record.get("BOT_ID"):
                raise ValueError     # a refresh answered for another installation
            values[f"{record.provider.upper()}_{suffix}"] = value
        return values
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ProviderCredentialError("invalid_response", "Authorization service returned invalid credentials; saved record kept.", "co status") from None


def _refresh_error(record: ProviderCredentials, response) -> None:
    try:
        payload = response.json()
        detail = payload.get("detail") if isinstance(payload, dict) else None
    except (TypeError, ValueError):
        detail = None
    if response.status_code == 403 and isinstance(detail, dict) and detail.get("error") == "scope_widened":
        raise ProviderCredentialError("permission_denied", "Microsoft returned more than read-only mail access, so the"
                                      " token was not used: this account approved broader OpenOnion access."
                                      " Remove that approval at https://myapps.microsoft.com, then sign in again.", "co auth microsoft --read-only")
    if response.status_code == 401 and isinstance(detail, dict) and detail.get("error") == "reauth_required":
        raise ProviderCredentialError("reauth_required", f"{record.provider.title()} authorization expired or was revoked.", record.auth_command)
    if response.status_code == 401:
        raise ProviderCredentialError("broker_auth_failed", "OpenOnion authentication failed while refreshing provider access.", "co auth")
    raise ProviderCredentialError("provider_unavailable", f"Authorization service could not refresh credentials (HTTP {response.status_code}).", "co status")


REFRESH_WAIT_SECONDS = 120


def _post_refresh(post, *args, **kwargs):
    # A failed handshake sent no token. A read/write error may mean the
    # provider already rotated it, so never replay that request.
    try:
        return post(*args, **kwargs)
    except httpx.ConnectError:
        return post(*args, **kwargs)


def refresh_credentials(record: ProviderCredentials, *, backend: str, api_key: str,
                        post=None) -> str:
    """Serialize the network refresh and atomic save; process overrides stay in memory."""
    post = post or httpx.post
    # Twenty mail workers can find a token expired together; each refresh holds the
    # lock for up to one 15-second request, and Gmail and Outlook share the file.
    # 30 seconds lost an organisation page in a real 1.9.1b5 first run.
    with env_lock(record.path, timeout=REFRESH_WAIT_SECONDS) if record.path is not None else nullcontext():
        latest = _latest(record)
        # Another CLI already refreshed this same account while we waited.
        if latest.values != record.values and _fresh(latest):
            record.values = latest.values
        else:
            refresh_token = latest.get("REFRESH_TOKEN")
            if not refresh_token:
                raise ProviderCredentialError(
                    "incomplete_record",
                    f"Local {record.provider.title()} refresh token missing {record.where()}: "
                    "the record is incomplete. Run co env to see which source supplies it.",
                    record.auth_command)
            try:
                if latest.provider == "microsoft" and latest.get("PUBLIC_CLIENT_ID"):
                    from .microsoft_reader import refresh
                    data = refresh(latest, post)
                else:
                    body = {"refresh_token": refresh_token}
                    if latest.provider == "microsoft" and latest.get("MAIL_READER"):
                        # Exactly the reader's scopes, not every scope ever approved (oo-api#313).
                        body["profile"] = "read-only"
                    response = _post_refresh(
                        post, f"{backend}/api/v1/oauth/{record.provider}/refresh",
                        headers={"Authorization": f"Bearer {api_key}"}, json=body, timeout=15.0,
                    )
                    if response.status_code != 200:
                        _refresh_error(record, response)
                    data = response.json()
                    if latest.provider == "microsoft" and latest.get("MAIL_READER") and data.get("scopes"):
                        # The broker may leave scopes out of a refresh, as it may the email
                        # and refresh token; the saved read-only scopes then stay as they are.
                        from .microsoft_reader import check_scopes
                        data["scopes"] = check_scopes(data["scopes"])
            except httpx.HTTPError:
                raise ProviderCredentialError("network_error", "Cannot reach the authorization service; saved credentials kept.", "co status") from None
            except ProviderCredentialError:
                raise
            except (TypeError, ValueError, AttributeError):
                data = None
            values = _validated_values(latest, data)
            rotated = values.get(f"{record.provider.upper()}_REFRESH_TOKEN")
            if rotated and rotated != refresh_token:
                _remember_rotation(record.path, refresh_token, rotated)
            if record.path:
                write_env_unlocked(record.path, values)
            record.values = values
        publish_values(record.values, managed=record.path is not None)
        return record.get("ACCESS_TOKEN")


def save_authorization(provider: str, path: Path, credentials: dict) -> None:
    """An explicit consent replaces the provider record, never another env file."""
    record = ProviderCredentials(provider, {}, Path(path).resolve())
    values = _validated_values(record, credentials)
    with env_lock(record.path):
        if provider.upper() == "NOTION":
            # NOTION_API_KEY (the manual way) and NOTION_VERSION share the prefix but are not the record's.
            write_env_unlocked(record.path, values, remove=set(provider_keys(provider)))
        else:
            write_env_unlocked(record.path, values, strip_prefix=f"{provider.upper()}_")
    publish_authorization(provider, values)
