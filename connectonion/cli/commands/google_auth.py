"""Google consent with an encrypted one-time handoff to the local CLI."""

import sys
from time import monotonic
from urllib.parse import parse_qs, urlparse
import webbrowser

import requests
import typer
from nacl.public import PrivateKey

from ...backend import backend_url
from .project_cmd_lib import load_api_key

PERMISSIONS = {
    "gmail.readonly": "Gmail · Read messages and settings",
    "gmail.send": "Gmail · Send email",
    "gmail.modify": "Gmail · Read, send, label, archive and trash messages",
    "calendar.readonly": "Calendar · Read calendars and events",
    "calendar": "Calendar · Read, edit, share and delete calendars",
    "drive.readonly": "Drive · View and download all files",
    "drive": "Drive · Read, edit and delete all files",
    "youtube.readonly": "YouTube · View your account",
    "youtube.upload": "YouTube · Manage your videos, including uploads",
    "youtube": "YouTube · Manage your account",
    "contacts.readonly": "Contacts · View your contacts",
    "contacts": "Contacts · Read, edit and delete contacts",
    "contacts.other.readonly": "Contacts · View automatically saved contacts",
}
PREFIX = "https://www.googleapis.com/auth/"


def _pick_scopes() -> list[str]:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Choose permissions in a terminal or pass --scopes, e.g. co auth google --scopes gmail.readonly")
        raise typer.Exit(2)
    import questionary

    print("Google shares your email and basic profile for identification.")
    print("Select everything you want to keep. A successful login replaces the current Google connection.")
    print("Choose nothing to exit. Google may warn about unverified permissions.")
    choices = [questionary.Choice(label, value=name) for name, label in PERMISSIONS.items()]
    return questionary.checkbox(
        "Choose optional Google permissions",
        choices=choices,
        instruction="Arrows move, Space toggles, Enter continues, Ctrl-C cancels.",
    ).ask() or []


def _selection(scopes: str | None) -> list[str]:
    if scopes is None:
        selected = _pick_scopes()
        if not selected:
            print("No Google permissions selected. Existing connection unchanged.")
            raise typer.Exit(0)
    else:
        selected = [scope.strip() for scope in scopes.split(",")]
    if any(scope not in PERMISSIONS for scope in selected):
        print("Unsupported Google scopes. Choose from: " + ", ".join(PERMISSIONS))
        raise typer.Exit(2)
    return list(dict.fromkeys(selected))


def _check_consent(auth_url: str, selected: list[str]) -> str:
    parsed = urlparse(auth_url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    expected = {PREFIX + name for name in [*selected, "userinfo.email", "userinfo.profile"]}
    if (parsed.scheme != "https" or parsed.netloc != "accounts.google.com"
            or len(query.get("scope", [])) != 1 or set(query["scope"][0].split()) != expected
            or query.get("include_granted_scopes") != ["false"]
            or len(query.get("state", [])) != 1 or not query["state"][0]):
        raise ValueError("Unexpected Google consent request")
    return query["state"][0]


def handle_google_auth(scopes: str | None = None):
    from .auth_commands import (_microsoft_callback_server, _decrypt_microsoft_handoff,
                                _save_google_to_env, _print_oauth_url)
    selected = _selection(scopes)
    api_key = load_api_key()
    if not api_key:
        print("OpenOnion account not connected. Next: co auth")
        raise typer.Exit(1)
    private_key = PrivateKey.generate()
    server, callback_url, expected, result = _microsoft_callback_server(provider="Google")
    try:
        params = {"handoff_public_key": bytes(private_key.public_key).hex(), "handoff_url": callback_url}
        params["scopes"] = ",".join(selected)
        response = requests.get(f"{backend_url()}/api/v1/oauth/google/init", params=params,
                                headers={"Authorization": f"Bearer {api_key}"}, timeout=15)
        if response.status_code != 200:
            raise ValueError("Google authorization service needs the current CLI handoff support")
        auth_url = response.json()["auth_url"]
        expected["value"] = _check_consent(auth_url, selected)
        print("Requested Google permissions: " + ", ".join(selected))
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
        granted = set(credentials["scopes"].split(","))
        if not granted.issubset(selected):
            print("Google returned permissions outside your selection. Existing connection unchanged.")
            raise typer.Exit(1)
        from ...environment import selected_env_file
        path = selected_env_file()
        _save_google_to_env(path, credentials)
        print("Google connected. Granted: " + ", ".join(sorted(granted)))
        if missing := set(selected) - granted:
            print("Not granted: " + ", ".join(sorted(missing)))
        print("Next: co status")
    except (requests.RequestException, ValueError, KeyError, TypeError):
        print("Google authorization did not complete; existing credentials were kept. Next: co auth google")
        raise typer.Exit(1) from None
    finally:
        server.server_close()
