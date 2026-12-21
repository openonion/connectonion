"""Google consent with an encrypted one-time handoff to the local CLI."""

from time import monotonic
from urllib.parse import parse_qs, urlparse
import webbrowser

import requests
import typer
from nacl.public import PrivateKey

from ...backend import backend_url
from .project_cmd_lib import load_api_key

# Keep the existing broker menu, but use an explicit list so Google does not
# combine prior grants. Narrower alternatives are available through --scopes.
DEFAULT_SCOPES = (
    "gmail.send", "gmail.readonly", "gmail.modify", "calendar", "drive",
    "youtube", "contacts", "contacts.other.readonly",
)
ALLOWED_SCOPES = DEFAULT_SCOPES + (
    "calendar.readonly", "drive.readonly", "youtube.readonly", "youtube.upload", "contacts.readonly",
)
PREFIX = "https://www.googleapis.com/auth/"


def _selection(scopes: str | None) -> list[str]:
    if scopes is None:
        return list(DEFAULT_SCOPES)
    selected = [scope.strip() for scope in scopes.split(",")]
    if any(scope not in ALLOWED_SCOPES for scope in selected):
        print("Unsupported Google scopes. Choose from: " + ", ".join(ALLOWED_SCOPES))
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
        print("Choose which permissions to grant on Google’s consent page.")
        print("A successful connection replaces the local Google login for this environment.")
        _print_oauth_url(auth_url)
        webbrowser.open(auth_url)
        deadline = monotonic() + 300
        while not result and monotonic() < deadline:
            server.timeout = 1
            server.handle_request()
        if "ciphertext" not in result:
            raise ValueError("Google authorization cancelled or timed out")
        credentials = _decrypt_microsoft_handoff(private_key, result["ciphertext"], provider="google")
        if not credentials["scopes"]:
            print("No Google tool permissions granted. Existing connection unchanged.")
            raise typer.Exit(1)
        granted = set(credentials["scopes"].split(","))
        if not granted.issubset(selected):
            print("Google returned permissions outside the request. Existing connection unchanged.")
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
