"""HTTP and input for the experimental connectors; provider responses stay raw."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
import typer

try:
    from typer._click.globals import get_current_context  # Typer 0.27 and later carry a Click of their own
except ImportError:
    from click import get_current_context


ISSUES = "https://github.com/openonion/connectonion/issues"
CONTACT = "aaron@openonion.ai"


class ExperimentError(ValueError):
    """A provider failure without response bodies, URLs or credentials."""

    def __init__(self, message: str, status: int = None):
        super().__init__(message)
        self.status = status


# What each HTTP status usually means for a person holding their own account,
# and what to try. The provider's own one-line reason follows when it sent one.
STATUS_HINTS = {
    400: "The provider rejected the request; check the IDs and input you gave.",
    401: "The saved credential was refused: it is wrong, expired or revoked.",
    403: "The account or credential lacks permission for this, or the API is not enabled for it.",
    404: "Not found: check the ID, or whether this account can see it.",
    409: "The provider reported a conflict with the item's current state.",
    422: "The provider rejected the input; check the fields you sent.",
    429: "The provider is rate limiting this account; wait a minute and run it again.",
}


def key(name: str) -> str:
    from ....environment import load_environment, setting

    load_environment()
    value = setting(name)
    if not value:
        raise ExperimentError(f"{name} is missing. Next: co env set {name} <value> --secret")
    return value


def _group_help() -> str:
    """'co <group> --help' for the command being run, so an error names where the setup line is."""
    context = get_current_context(silent=True)
    while context and context.parent and context.parent.parent:
        context = context.parent
    return f"co {context.info_name} --help" if context and context.parent else "co --help"


def provider_reason(response, secrets) -> str:
    """The provider's own short error message, never its whole body, with known secrets removed."""
    try:
        data = response.json()
    except ValueError:
        return ""
    candidates = []
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            candidates += [error.get("message"), error.get("code")]
        detail = data.get("detail")
        candidates += [data.get("message"), data.get("error_description"), data.get("err"),
                       detail.get("message") if isinstance(detail, dict) else detail,
                       data.get("description"), data.get("error_summary"), error if isinstance(error, str) else None]
        errors = data.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            candidates += [errors[0].get("message"), errors[0].get("detail"), errors[0].get("title")]
        details = data.get("details")  # Calendly and Typeform name the wrong field here, below a general message
        if isinstance(details, list) and details and isinstance(details[0], dict):
            candidates.insert(0, details[0].get("message") or details[0].get("description"))
    reason = next((str(value) for value in candidates if value), "")
    reason = " ".join(reason.split())[:300]
    for secret in secrets:
        if secret and len(secret) >= 4:
            reason = reason.replace(secret, "[redacted]")
    return reason


def _secrets(url, token, params, headers, auth, form) -> list:
    """Every credential-shaped value this request carried, to keep it out of an error line."""
    from urllib.parse import parse_qsl

    values = [token] + [value for _, value in parse_qsl(urlparse(url).query)]
    values += [str(value) for value in (params or {}).values() if value is not None]
    values += [part for value in (headers or {}).values() for part in (str(value), str(value).split(" ")[-1])]
    values += [str(value) for value in (form or {}).values()] if isinstance(form, dict) else []
    if auth is not None:
        values += [getattr(auth, "_auth_header", "")]
        raw = getattr(auth, "_auth_header", "")
        if raw.startswith("Basic "):
            import base64

            try:
                values += base64.b64decode(raw[6:]).decode("utf-8", "replace").split(":", 1)
            except ValueError:
                pass
    return [value for value in values if value]


def segment(value: str) -> str:
    return quote(value, safe="")


def document_id(value: str) -> str:
    """Google document URL or opaque ID; never use a supplied URL as a host."""
    if "://" not in value:
        return segment(value)
    parsed = urlparse(value)
    parts = parsed.path.split("/")
    if parsed.hostname != "docs.google.com" or "d" not in parts:
        raise ExperimentError("Use a docs.google.com document URL or its ID.")
    identifiers = parts[parts.index("d") + 1 :]
    if not identifiers or not identifiers[0] or identifiers[0] == "e":
        raise ExperimentError("Use the document's edit URL or ID, not a published Forms /d/e URL.")
    return segment(identifiers[0])


def oauth_token(provider: str) -> str:
    from ....backend import backend_url
    from ....credentials import require_ambient_api_key
    from ....environment import load_environment
    from ....provider_credentials import refresh_credentials, resolve_provider_credentials, token_expiry

    load_environment()
    record = resolve_provider_credentials(provider)
    record.require_configured()
    token = record.get("ACCESS_TOKEN")
    expiry = token_expiry(record.get("TOKEN_EXPIRES_AT"))
    if token and (expiry is None or expiry > datetime.now(timezone.utc) + timedelta(minutes=5)):
        return token
    return refresh_credentials(record, backend=backend_url(), api_key=require_ambient_api_key())


def request(url: str, *, token: str = None, method: str = "GET", body=None, params=None, headers=None, auth=None,
            form=None, files=None, raw: bool = False, timeout: float = 30, whole: bool = False):
    """One request, no automatic mutation retries or provider-body error dumps.

    form sends an urlencoded body (OAuth token endpoints, Reddit), or multipart
    fields next to files (OctoPrint uploads, ElevenLabs samples); raw returns the
    response text instead of JSON (Teams transcripts come as WebVTT), and whole
    returns the response itself (ElevenLabs answers with a sound file).
    """
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    params = {name: value for name, value in (params or {}).items() if value is not None}
    extra = {"data": form, "files": files} if files or form is not None else {"json": body}
    response = httpx.request(method, url, headers=headers, params=params, auth=auth, timeout=timeout, **extra)
    if not response.is_success:
        status = response.status_code
        hint = STATUS_HINTS.get(status, "Check account access, granted permissions and API enablement.")
        wait = response.headers.get("retry-after")
        if status == 429 and wait:
            hint = f"The provider is rate limiting this account. It says when to try again (seconds, or a date): {wait}."
        reason = provider_reason(response, _secrets(url, token, params, headers, auth, form))
        said = f" The provider said: {reason}" if reason else ""
        retry = "" if method == "GET" else " Inspect provider state before retrying a write."
        raise ExperimentError(
            f"Experimental API request failed (HTTP {status}). {hint}{said}{retry}\nNext: {_group_help()}",
            status=status,
        )
    if whole:
        return response
    if raw:
        return response.text
    if response.content:
        return response.json()
    created = response.headers.get("x-restli-id")  # LinkedIn answers 201 with no body, only this
    return {"status": response.status_code, **({"id": created} if created else {})}


def _token_cache():
    from ....environment import global_config_dir

    path = global_config_dir() / "experimental-tokens.json"
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return path, {}


def _save_token_cache(path, saved) -> None:
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(saved, handle)
    os.chmod(path, 0o600)  # an older file keeps its mode through O_CREAT


def cache_name(provider: str, client_id: str) -> str:
    """One cache entry per credential, so switching accounts never reuses the old account's token."""
    import hashlib

    return f"{provider}:{hashlib.sha256(client_id.encode()).hexdigest()[:12]}"


def forget_token(name: str) -> None:
    path, saved = _token_cache()
    entry = saved.pop(name, None)
    if entry is not None:
        if entry.get("refresh_token"):   # a new access token is asked for with it
            saved[name] = {"refresh_token": entry["refresh_token"]}
        _save_token_cache(path, saved)


def with_cached_token(name: str, fetch, call, retry: bool):
    """call(token); on 401 the cached token is dropped, and a read runs once more with a new one."""
    try:
        return call(cached_token(name, fetch))
    except ExperimentError as error:
        if error.status != 401:
            raise
        forget_token(name)
        if not retry:
            raise
        return call(cached_token(name, fetch))


def cached_token(name: str, fetch) -> str:
    """A client-credentials token kept until shortly before it expires.

    Some providers cap how often a token may be issued (Guesty allows a few a
    day), so asking for a fresh one on every command would lock the account
    out. fetch() returns the provider's token JSON with access_token and
    expires_in. The cache is one 0600 file in co's global folder.
    """
    import time

    path, saved = _token_cache()
    entry = saved.get(name) or {}
    if entry.get("access_token") and entry.get("expires_at", 0) > time.time() + 300:
        return entry["access_token"]
    answer = fetch()
    if not answer.get("access_token"):
        raise ExperimentError(f"{name}: the token endpoint returned no access_token. Check the client ID and secret.")
    saved[name] = {"access_token": answer["access_token"],
                   "expires_at": time.time() + float(answer.get("expires_in") or 3600)}
    if answer.get("refresh_token"):
        saved[name]["refresh_token"] = answer["refresh_token"]
    _save_token_cache(path, saved)
    return answer["access_token"]


def with_refresh_token(name: str, first, exchange, call, retry: bool):
    """call(token) for a sign-in that hands out refresh tokens.

    A provider may replace the refresh token whenever it is used, and the old
    one then stops working, so the newest is kept in the token cache. first()
    gives the one to start with; exchange(refresh_token) returns the token JSON.
    """
    def fetch():
        saved = (_token_cache()[1].get(name) or {}).get("refresh_token") or first()
        return {"refresh_token": saved, **exchange(saved)}
    return with_cached_token(name, fetch, call, retry)


def require_scopes(provider: str, any_of: tuple, missing: str) -> None:
    """Stop before the request when the saved sign-in lists its permissions and none of these is there.

    A record with no saved scope list (older sign-ins) is let through; the
    provider then answers for itself.
    """
    from ....provider_credentials import resolve_provider_credentials

    scopes = resolve_provider_credentials(provider).scopes
    if scopes and not scopes.intersection(any_of):
        # A missing scope co can ask for names the command; one it can't, the issues page.
        raise ExperimentError(missing if "Next:" in missing else f"{missing} Report it if you need this: {ISSUES}")


def google(url: str, *, need: tuple = None, missing: str = "", **kwargs):
    if need:
        require_scopes("google", need, missing)
    return request(url, token=oauth_token("google"), **kwargs)


def graph(path: str, *, need: tuple = None, missing: str = "", **kwargs):
    if need:
        require_scopes("microsoft", need, missing)
    return request("https://graph.microsoft.com/v1.0/" + path, token=oauth_token("microsoft"), **kwargs)


def hosted(name: str, suffix: str) -> str:
    """Limit account-specific API hosts to the provider's own HTTPS domain."""
    value = key(name).rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith("." + suffix):
        raise ExperimentError(f"{name} must be an HTTPS {suffix} account URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
        raise ExperimentError(f"{name} must be a base URL without credentials, path or query.")
    return value


def own_server(name: str) -> str:
    """The address of a server the user runs. Plain http only inside a home network, so a key never crosses
    the internet unencrypted."""
    import ipaddress

    value = key(name).rstrip("/")
    parsed = urlparse(value)
    host = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        raise ExperimentError(f"{name} must be an address such as http://192.168.1.20:8123, without a login or query. "
                              f"Next: co env set {name} <address>")
    try:
        at_home = not ipaddress.ip_address(host).is_global
    except ValueError:
        at_home = "." not in host or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))
    if parsed.scheme == "http" and not at_home:
        raise ExperimentError(f"{name} is a public address, so it must start with https://. "
                              f"Next: co env set {name} https://<address>")
    return value


def text_file(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    try:
        return Path(path).expanduser().read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ExperimentError(f"--input-file {path}: no such file. Next: check the path, or use - to read stdin")
    except (OSError, UnicodeDecodeError) as error:
        raise ExperimentError(f"--input-file {path}: cannot read it as UTF-8 text ({type(error).__name__}).")


def json_file(path: str):
    text = text_file(path)
    try:
        return json.loads(text)
    except ValueError as error:
        raise ExperimentError(f"--input-file {path} is not valid JSON: {error}. Next: {_group_help()}")


def emit(data) -> None:
    print(json.dumps(data, ensure_ascii=False))


def mutation(yes: bool, operation: str, body, target: dict = None, note: str = None) -> bool:
    """Print what --yes would do, naming the item it acts on, and return whether to do it.

    note tells the agent what happens in the real world and how to stop or undo it, so it can judge
    whether to ask its user first.
    """
    if not yes:
        preview = {"preview": operation}
        if target:
            preview["target"] = target
        if note:
            preview["note"] = note
        emit({**preview, "body": body, "next": "Repeat the same command with --yes to apply."})
    return yes


def group(name: str, description: str, setup: str, example: str,
          writes: str = "Read-only unless a write is explicitly confirmed with --yes.") -> typer.Typer:
    from ...typer_groups import _OneSuggestion

    return typer.Typer(
        cls=_OneSuggestion,
        no_args_is_help=True,
        help=f"Experimental: {description} Problems? Write to {CONTACT} or open {ISSUES}. "
        f"{writes} Setup: {setup}. Provider JSON is returned unchanged; listings may include a next-page cursor.",
        short_help=f"Experimental: {description}",
        epilog=f"Example: co {name} {example}",
    )
