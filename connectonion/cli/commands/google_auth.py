"""Google consent with an encrypted one-time handoff to the local CLI."""

import os
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlparse
import webbrowser

import requests
import typer
from nacl.public import PrivateKey

from ...backend import backend_url
from .project_cmd_lib import load_api_key

ALLOWED_SCOPES = {"gmail.send", "gmail.readonly", "gmail.modify", "calendar", "calendar.readonly",
                  "drive", "drive.readonly", "youtube", "youtube.readonly", "youtube.upload",
                  "contacts", "contacts.readonly", "contacts.other.readonly",
                  "tasks", "meetings.space.readonly"}
# Permissions the normal sign-in leaves out, each added alone: scope, its name, the command it unlocks.
ADDED = {"tasks": ("tasks", "Google Tasks", "co gtasks lists"),
         "meet": ("meetings.space.readonly", "Google Meet records and transcripts", "co meet records")}


def handle_google_add(name: str) -> None:
    """Add one permission to the saved Google sign-in by asking for what it has plus that one.

    Google issues a token for exactly the list asked for, so asking for the new
    permission alone would leave Gmail with a token that cannot read mail.
    Nothing is saved unless the same account grants the whole list.
    """
    from ...environment import load_environment
    from ...provider_credentials import resolve_provider_credentials

    scope, label, command = ADDED[name]
    load_environment()
    record = resolve_provider_credentials("google")
    email = record.get("EMAIL")
    if not record.get("REFRESH_TOKEN") or not email or not record.scopes:
        print(f"Connect your Google account first; --{name} adds one permission to it. Next: co auth google")
        raise typer.Exit(1)
    if record.path is None:
        print("The Google sign-in comes from shell variables, so there is nothing saved to add to. Next: co env")
        raise typer.Exit(1)
    if scope in record.scopes:
        print(f"{label} is already approved for {email}. Next: {command}")
        return
    print(f"Adding {label} ({scope}) to {email}. Google lists your other permissions again; leave them ticked.")
    handle_google_auth(",".join(sorted(record.scopes | {scope})), adding=name, email=email)


def _check_added(credentials: dict, wanted: str, name: str, email: str) -> None:
    """Refuse an approval that would leave the saved sign-in with another account or fewer permissions."""
    unchanged = f"Your Google sign-in for {email} is unchanged. Next: co auth google --{name}"
    if credentials["google_email"].casefold() != email.casefold():
        print(f"You approved as {credentials['google_email']}, but the saved Google sign-in is {email}. {unchanged}")
        raise typer.Exit(1)
    missing = set(wanted.split(",")) - set(credentials["scopes"].split(","))
    if missing:
        print(f"Google did not grant {', '.join(sorted(missing))}. {unchanged}, and leave every box ticked")
        raise typer.Exit(1)


def handle_google_auth(scopes: str | None = None, *, adding: str | None = None, email: str | None = None):
    from .auth_commands import (_microsoft_callback_server, _decrypt_microsoft_handoff,
                                _save_google_to_env, _print_oauth_url)
    if scopes is not None and (not scopes or any(s not in ALLOWED_SCOPES for s in scopes.split(","))):
        print("Unsupported Google scopes. Next: co auth --help")
        raise typer.Exit(2)
    api_key = load_api_key()
    if not api_key:
        print("OpenOnion account not connected. Next: co auth")
        raise typer.Exit(1)
    private_key = PrivateKey.generate()
    server, callback_url, expected, result = _microsoft_callback_server(provider="Google")
    try:
        params = {"handoff_public_key": bytes(private_key.public_key).hex(), "handoff_url": callback_url}
        if scopes is not None:
            params["scopes"] = scopes
        response = requests.get(f"{backend_url()}/api/v1/oauth/google/init", params=params,
                                headers={"Authorization": f"Bearer {api_key}"}, timeout=15)
        if response.status_code != 200:
            raise ValueError("Google authorization service needs the current CLI handoff support")
        auth_url = response.json()["auth_url"]
        parsed = urlparse(auth_url)
        if parsed.scheme != "https" or parsed.hostname != "accounts.google.com":
            raise ValueError("Unexpected Google consent URL")
        expected["value"] = parse_qs(parsed.query).get("state", [None])[0]
        if not expected["value"]:
            raise ValueError("Google authorization state missing")
        print("Opening Google consent. Credentials will be saved only on this computer.")
        _print_oauth_url(auth_url)
        webbrowser.open(auth_url)
        deadline = monotonic() + 300
        while not result and monotonic() < deadline:
            server.timeout = 1
            server.handle_request()
        if "ciphertext" not in result:
            raise ValueError("Google authorization cancelled or timed out")
        credentials = _decrypt_microsoft_handoff(private_key, result["ciphertext"], provider="google")
        if adding:
            _check_added(credentials, scopes, adding, email)
        from ...environment import selected_env_file
        path = selected_env_file()
        _save_google_to_env(path, credentials)
        if adding:
            print(f"{ADDED[adding][1]} added for {email}. Next: {ADDED[adding][2]}")
            return
        print("Google connected. Actual granted scopes saved locally. Next: co status")
    except (requests.RequestException, ValueError, KeyError, TypeError):
        print("Google authorization did not complete; existing credentials were kept. "
              f"Next: co auth google{f' --{adding}' if adding else ''}")
        raise typer.Exit(1) from None
    finally:
        server.server_close()
