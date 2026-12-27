"""
Purpose: Authenticate with OpenOnion backend using Ed25519 signature-based authentication to obtain JWT for managed keys
LLM-Note:
  Dependencies: imports from [sys, time, yaml, requests, pathlib, rich.console, rich.progress, rich.panel, address] | imported by [cli/main.py via handle_auth(), cli/commands/init.py, cli/commands/create.py] | calls the configured backend /api/v1/auth | tested by [no direct test file]
  Data flow: receives co_dir: Path from caller → address.load(co_dir) reads Ed25519 keypair from .co/keys/ → creates auth message with timestamp → address.sign() creates signature → POST to /api/v1/auth with {public_key, message, signature, timestamp} → backend verifies signature → receives JWT token → saves OPENONION_API_KEY to the selected env file (global default) → displays balance and email status → returns success bool
  State/Effects: atomically modifies the selected env file (OPENONION_API_KEY and AGENT_EMAIL) | makes network POST requests to the configured backend | chmod 0o600 on .env files (Unix/Mac) | writes to stdout via rich.Console with progress spinner | updates ~/.co/keys.env with IS_EMAIL_ACTIVE
  Integration: exposes handle_auth() (co auth, co auth login), handle_auth_status() (read-only, no network, no writes), handle_auth_logout() (removes only OPENONION_API_KEY) for CLI and authenticate(co_dir, save_to_project) for programmatic use | called by init.py and create.py during project setup | relies on address module for Ed25519 keypair operations | uses requests for HTTP calls | displays Rich progress spinner during network call | backend creates account on first auth (no separate registration)
  Performance: network call to backend (2-5s) | signature generation is fast (<10ms) | file I/O for .env and keys.env | retries on network errors (up to 3 attempts with exponential backoff)
  Errors: fails if ~/.co/keys/ missing (no keypair) | fails if backend unreachable (network error) | fails if signature invalid (backend 401) | fails if timestamp expired (5min window) | prints error messages to console and returns False | backend 500 errors bubble up with error details
"""

import base64
import json
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlparse

import requests
import typer
from nacl.public import PrivateKey, SealedBox
from rich.console import Console

from ... import address
from ...backend import backend_url
from .project_cmd_lib import load_api_key, upsert_env

console = Console()
OAUTH_REQUEST_TIMEOUT_SECONDS = 15


def authenticate(co_dir: Path, save_to_project: bool = False, quiet: bool = False) -> bool:
    """Authenticate with OpenOnion API directly.

    Args:
        co_dir: Path to .co directory with keys
        save_to_project: Legacy compatibility argument; explicit co_dir/--env-file determines the sole destination
        quiet: If True, suppress verbose output (only show errors and minimal success)

    Returns:
        True if authentication successful, False otherwise
    """
    # Load agent keys - let it fail naturally if there's a problem
    addr_data = address.load(co_dir)
    if not addr_data:
        console.print("❌ No agent keys found!", style="red")
        return False

    public_key = addr_data["address"]

    # Create signed authentication message
    timestamp = int(time.time())
    message = f"ConnectOnion-Auth-{public_key}-{timestamp}"
    signature = address.sign(addr_data, message.encode()).hex()

    # Call the new unified auth endpoint
    auth_url = f"{backend_url()}/api/v1/auth"

    try:
        response = requests.post(auth_url, json={
            "public_key": public_key,
            "signature": signature,
            "message": message
        }, timeout=15)
    except requests.exceptions.RequestException:
        # First-run must survive a bad/offline network: a traceback wall here used to
        # abort `co init` before any scaffolding. One friendly line, keep going.
        console.print("⚠️  Could not reach the ConnectOnion backend — continuing offline.", style="yellow")
        console.print("   Run [bold]co auth[/bold] once you're online to activate co/* models and agent email.", style="yellow")
        return False

    if response.status_code == 200:
        data = response.json()
        token = data.get("token")

        # Extract agent email from server response FIRST (before saving to .env)
        user = data.get("user", {})
        email_info = user.get("email") if user else None

        # Get the agent email from the server response
        if email_info:
            agent_email = email_info.get("address", address.agent_email(public_key))
        else:
            agent_email = address.agent_email(public_key)

        from ...environment import (global_config_dir, explicit_env_file,
                                    selected_env_file, publish_values)
        # Direct SDK calls with a project co_dir remain explicit. The CLI picks
        # selected_identity_dir(), which defaults to the global identity.
        destination = selected_env_file()
        if explicit_env_file() is None and co_dir.resolve() != global_config_dir():
            destination = co_dir.parent / ".env"
        values = {"OPENONION_API_KEY": token, "AGENT_EMAIL": agent_email,
                  "IS_EMAIL_ACTIVE": "true", "AGENT_ADDRESS": public_key}
        upsert_env(destination, values)
        publish_values({key: str(value) for key, value in values.items() if value is not None})
        console.print(f"✓ Saved to {destination}", style="green")

        # Simple success message with balance
        balance = user.get('balance_usd', 0.0) if user else 0.0
        console.print(f"✓ Authenticated (Balance: ${balance:.2f})", style="green")

        return True
    else:
        # The backend answers errors in JSON; a gateway in front of it does not.
        # A 502 HTML page made `.json()` raise out of `co init` as a traceback,
        # stopping before the project's .env was written — half a project and a
        # stack trace where an explanation belongs. Seen for real on
        # 2026-08-03: the relay returned 502 for about twenty seconds and every
        # `co init` in that window died on JSONDecodeError.
        #
        # A backend blip is ordinary operation for something meant to run for
        # years, so report which status came back rather than the shape of the
        # reply this code hoped for.
        try:
            error_msg = response.json().get("detail", "Registration failed")
        except ValueError:
            error_msg = f"HTTP {response.status_code} (the reply was not JSON)"
        console.print(f"❌ Registration failed: {error_msg}", style="red")
        return False




def handle_auth():
    """Authenticate the global identity, or the explicitly selected env's identity."""
    from ...project import selected_identity_dir
    from ...environment import global_config_dir
    co_dir = selected_identity_dir()
    if not address.load(co_dir):
        from .project_cmd_lib import ensure_global_config
        ensure_global_config()
        co_dir = global_config_dir()
    console.print(f"Using identity in {co_dir}", markup=False)
    if not authenticate(co_dir):
        console.print("Authentication did not complete. Next: co auth")
        raise typer.Exit(1)
    console.print("Next: co status")


_OAUTH_STATUS_TEXT = {
    "connected": "connected",
    "missing": "missing",
    "expired": "expired",
    "refresh available": "refresh available",
    "invalid expiry": "invalid expiry",
    "incomplete (tokens missing)": "incomplete (tokens missing)",
    "incomplete (scopes missing)": "incomplete (scopes missing)",
}


def _asana_token_state() -> str:
    """Where ASANA_ACCESS_TOKEN would be read from, as one of a few literals; never its value.

    Looked up in `co asana`'s order (process, the selected env file, then the
    encrypted store) from names alone: nothing is decrypted and Asana is not
    asked, so "present" means saved, not accepted; `co asana check` asks.
    """
    from ...environment import global_config_dir
    from ...secret_store import stored_names
    from .status_commands import _credential_sources
    for source, values in _credential_sources(supported_names={"ASANA_ACCESS_TOKEN"}):
        if values.get("ASANA_ACCESS_TOKEN"):
            return f"present ({source}; co asana check verifies it)"
    try:
        stored = "asana_access_token" in stored_names(global_config_dir())
    except OSError:
        return "unknown (the encrypted store cannot be listed)"
    return ("present (encrypted; co asana check verifies it)" if stored
            else "missing (co auth asana connects it)")


def handle_auth_status():
    """Report sign-in state without signing in, minting a key, or calling the network.

    Before this existed, `co auth status` fell through to handle_auth(), so on a
    fresh machine the command people run to *look* created an identity and an
    account. Everything here is read from files and the process environment;
    the balance needs a signed request, so it stays with co status.
    """
    from ...credentials import account_in_token
    from ...project import project_identity
    from .command_tips import print_tip
    from .status_commands import OAUTH_CONNECTIONS, _credential_rows, _credential_sources, _oauth_rows

    identity = project_identity()
    token_row = next(row for row in _credential_rows() if row["credential"] == "OPENONION_API_KEY")
    has_token = token_row["status"] != "missing"
    print(f"Identity: {identity['address'] if identity else 'none on this machine'}")
    print(f"OpenOnion token: {'present' if has_token else 'missing'}"
          + (f" ({token_row['source']})" if has_token else ""))
    if identity and has_token:
        token = next(values["OPENONION_API_KEY"] for _source, values in _credential_sources()
                     if values.get("OPENONION_API_KEY"))
        claimed = account_in_token(token)
        if claimed and claimed.casefold() != identity["address"].casefold():
            print(f"! The token is for {claimed}, not this identity; co auth login replaces it.")
    # Every word printed here is one of these literals, chosen by the row's
    # state: this command's point is that it only looks, and nothing read from
    # a credential file is echoed back — `co status` shows where each came from.
    states = {row["provider"]: row["status"] for row in _oauth_rows()}
    for provider, _prefix, _action in OAUTH_CONNECTIONS:
        label = next((text for status, text in _OAUTH_STATUS_TEXT.items()
                      if states.get(provider) == status), "unknown")
        print(f"{provider}: {label}")
    chat_apps = {}
    for _source, values in _credential_sources(supported_names={"FEISHU_APP_ID", "LARK_APP_ID"}):
        chat_apps = {**values, **chat_apps}
    for name, label in (("FEISHU_APP_ID", "Feishu app"), ("LARK_APP_ID", "Lark app")):
        print(f"{label}: {'configured' if chat_apps.get(name) else 'missing'}")
    print(f"Asana token: {_asana_token_state()}")
    if not (identity and has_token):
        print("Not signed in to OpenOnion.")
        print_tip("Next: co auth login")
    else:
        print_tip("Next: co status (balance; makes a signed request)")


def handle_auth_logout():
    """Forget the OpenOnion token; never the keypair, which is the account itself.

    Deleting agent.key would lose the address and its balance for good unless
    the recovery phrase is kept, so logout only removes the bearer token. The
    next `co auth login` signs with the same key and gets the same account.
    """
    from ...environment import display_path, process_environment, read_env_file, selected_env_file
    from ...env_file import upsert_env as remove_from_env
    from .command_tips import print_tip

    path = selected_env_file()
    if "OPENONION_API_KEY" not in read_env_file(path):
        print(f"Not signed in: no OpenOnion token in {display_path(path)}. Nothing changed.")
        print_tip("Next: co auth status")
        return
    typer.confirm(f"Remove the OpenOnion token from {display_path(path)}? "
                  "Your keypair stays, so co auth login restores the same account", abort=True)
    remove_from_env(path, {}, remove={"OPENONION_API_KEY"})
    print(f"✓ Removed OPENONION_API_KEY from {display_path(path)}. Keypair kept.")
    if "OPENONION_API_KEY" in process_environment():
        print("! Your shell still exports OPENONION_API_KEY, and process values win. "
              "Run: unset OPENONION_API_KEY")
    print_tip("Next: co auth login")


def _save_google_to_env(env_file: Path, credentials: dict) -> None:
    from ...provider_credentials import save_authorization
    save_authorization("google", env_file, credentials)


def _print_oauth_url(auth_url: str) -> None:
    """Print a copyable URL without Rich inserting terminal-width newlines."""
    console.print("    URL:", style="dim")
    console.print(auth_url, soft_wrap=True, markup=False, highlight=False)
    console.print()


def handle_google_auth(scopes: str | None = None):
    from .google_auth import handle_google_auth as local_auth
    return local_auth(scopes=scopes)


def _save_microsoft_to_env(env_file: Path, credentials: dict) -> None:
    from ...provider_credentials import save_authorization
    save_authorization("microsoft", env_file, credentials)


def _decrypt_microsoft_handoff(private_key: PrivateKey, ciphertext: str, provider: str = "microsoft") -> dict:
    """Open the one-time callback result that was sealed to this CLI."""
    try:
        plaintext = SealedBox(private_key).decrypt(
            base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        )
        credentials = json.loads(plaintext)
    except Exception as exc:
        raise ValueError("Microsoft OAuth handoff could not be decrypted") from exc

    required = {
        "access_token", "refresh_token", "expires_at",
        "scopes", f"{provider}_email",
    }
    if not required.issubset(credentials) or not all(
        isinstance(credentials[name], str)
        and (credentials[name] or (provider == "google" and name == "scopes"))
        for name in required
    ):
        raise ValueError("Microsoft OAuth handoff is incomplete")
    return credentials


def _callback_fields(params: dict) -> dict:
    """What oo-api's handoff redirect carries: an error with its reason, or the sealed credentials."""
    error = params.get("error", [None])[0]
    if error:
        # oo-api's codes for why (#1887): "access_denied AADSTS65004".
        reason = params.get("reason", [None])[0]
        return {"error": error, **({"reason": reason[:120]} if reason else {})}
    ciphertext = params.get("ciphertext", [None])[0]
    return {"ciphertext": ciphertext} if ciphertext else {}


def _remote_session() -> bool:
    """No browser can open here for the person at the keyboard: SSH, or no display."""
    import os
    from ...useful_tools.browser_tools.chrome_finder import has_a_display
    return bool(os.environ.get("SSH_CONNECTION")) or not has_a_display()


def _pasted_callback(expected_state: str) -> dict:
    """Over SSH the handoff lands on 127.0.0.1 of the person's own computer, where
    nothing listens; the address it failed to load carries the same fields."""
    console.print("Sign in on any computer. Your browser then stops on a 127.0.0.1 address that does not"
                  " load; copy that whole address from the address bar and paste it here.", markup=False)
    import sys
    if sys.platform != "win32":
        # The terminal's own line editing keeps 1024 (macOS) or 4095 (Linux) characters,
        # less than the sealed credentials; readline reads the whole line.
        import readline  # noqa: F401
    params = parse_qs(urlparse(input("Address: ").strip()).query)
    fields = _callback_fields(params)
    if params.get("state", [None])[0] != expected_state or not fields:
        console.print("That address is not the one this sign-in ended on. Nothing was saved;"
                      " run the same co auth microsoft command again.", markup=False)
        raise typer.Exit(1)
    return fields


def _microsoft_callback_server(provider: str = "Microsoft"):
    """Bind a one-command loopback receiver; nothing is written by the backend."""
    result = {}
    expected_state = {"value": None}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            state = params.get("state", [None])[0]
            if parsed.path != "/callback" or state != expected_state["value"]:
                self.send_response(400)
                self.end_headers()
                return

            fields = _callback_fields(params)
            if not fields:
                self.send_response(400)
                self.end_headers()
                return
            result.update(fields)
            if "error" in fields:
                status = 400
                message = f"{provider} authorization was cancelled. You may close this tab.".encode()
            elif provider == "Google":
                # Only the CLI can decrypt and validate which permissions were granted.
                status = 200
                message = b"Google response received. Return to the terminal to check granted access."
            else:
                status = 200
                message = f"{provider} authorization complete. You may close this tab.".encode()

            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

        def log_message(self, format, *args):
            # Query parameters carry ciphertext; never put them in terminal logs.
            return

    server = HTTPServer(("127.0.0.1", 0), CallbackHandler)
    callback_url = f"http://127.0.0.1:{server.server_port}/callback"
    return server, callback_url, expected_state, result


class _Refused(Exception):
    """Microsoft sent the browser back without consent; the argument says why."""


# What each Microsoft sign-in asks for (#1887). The scope lists live in oo-api;
# the names here are for the sentences the user reads.
_MICROSOFT_FULL = "mail, calendar, contacts, OneNote, OneDrive, SharePoint, Teams chats and To Do"
_MICROSOFT_CORE = "mail, calendar, contacts and the people you work with"


def _print_admin_link(profile: str = "full") -> None:
    """The one link an organisation's admin opens once to approve every scope above
    for everyone (oo-api#310); after it, no user is asked for consent again.

    A permission added on its own has its own link, so approving it never widens
    what the standard link covers."""
    if profile in MICROSOFT_ADDED:
        asks = ("Microsoft asks an administrator" if profile == "transcripts"
                else "Some organisations need an administrator")
        console.print(f"   {asks} to approve {MICROSOFT_ADDED[profile][1]}. Send them this link once;"
                      f" then run co auth microsoft --{profile} again:", style="dim", markup=False)
        console.print(f"   {backend_url()}/api/v1/oauth/microsoft/admin-consent?profile={profile}",
                      markup=False, soft_wrap=True)
        return
    console.print("   If your organisation needs an administrator to approve OpenOnion, send them this"
                  " link once; then run co auth microsoft again:", style="dim", markup=False)
    console.print(f"   {backend_url()}/api/v1/oauth/microsoft/admin-consent", markup=False, soft_wrap=True)


def _print_read_only_admin_link() -> None:
    """The admin link that names only the mail reader's scopes (connectonion#3738)."""
    console.print("If your organisation needs an administrator's approval, send them this link."
                  " It approves reading mail only, nothing that sends or changes mail:", markup=False)
    console.print(f"   {backend_url()}/api/v1/oauth/microsoft/admin-consent?profile=read-only",
                  markup=False, soft_wrap=True)
    console.print("Next: co auth microsoft --read-only", markup=False)


def _interactive() -> bool:
    import sys
    return sys.stdin.isatty() and sys.stdout.isatty()


def handle_microsoft_auth(core: bool = False, *, read_only=False, app_id=None, tenant=None, add=False):
    """Connect a Microsoft account with explicit consent for the requested operations."""
    if read_only and app_id:
        import httpx
        from ...microsoft_reader import authorize
        try:
            credentials = authorize(app_id, tenant)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            console.print("Microsoft read-only sign-in failed. Check the public client, tenant and delegated mail consent.")
            raise typer.Exit(1) from None
    else:
        credentials = _microsoft_broker(core, read_only)
    _finish_microsoft(credentials, add=add)


def _microsoft_broker(core, read_only):
    """Use the broker profile selected by the caller. Never widen read-only consent."""

    # Check if user is authenticated with OpenOnion first
    api_key = load_api_key()
    if not api_key:
        console.print("\n❌ [bold red]Not authenticated with OpenOnion[/bold red]")
        console.print("\n[cyan]Authenticate first:[/cyan]")
        console.print("  [bold]co auth[/bold]     Get your OpenOnion API key\n")
        raise typer.Exit(1)

    profile = "read-only" if read_only else "core" if core else "full"
    while True:
        try:
            return _authorize_microsoft(api_key, profile)
        except _Refused as refused:
            if read_only:
                if str(refused) == "scope_widened":
                    # oo-api refused a token Microsoft widened with an earlier, broader approval.
                    console.print("Microsoft granted more than read-only mail, because this account already approved"
                                  " broader OpenOnion access; nothing was saved. Remove that approval at"
                                  " https://myapps.microsoft.com, then run co auth microsoft --read-only.", markup=False)
                    raise typer.Exit(1)
                console.print("Microsoft read-only sign-in was refused. No account changes made.")
                _print_read_only_admin_link()
                raise typer.Exit(1)
            if profile == "core":
                console.print(f"\n❌ Microsoft authorization was cancelled ({refused}).", style="red")
                _print_admin_link()
                raise typer.Exit(1)
            # Microsoft's consent is all or nothing, and some organisations block
            # this much; the core set is what worked before 1.8.9 (#1887).
            console.print(f"\n❌ Microsoft did not grant {_MICROSOFT_FULL} ({refused}).", style="red")
            console.print("   Cancelled, or your organisation blocks apps from asking for this much.", style="dim")
            _print_admin_link()
            if _interactive() and typer.confirm(f"Sign in with {_MICROSOFT_CORE} only?", default=True):
                profile = "core"
                continue
            console.print(f"Next: co auth microsoft --core   ({_MICROSOFT_CORE} only)", markup=False)
            raise typer.Exit(1)


def _finish_microsoft(credentials, add=False):
    console.print("\n💾 Saving credentials...", style="cyan")

    from ...environment import selected_env_file
    from ...microsoft_accounts import AccountError, default_email, saved_path_for
    try:
        env_file = saved_path_for(credentials["microsoft_email"], add=True) if add else selected_env_file()
    except AccountError as error:
        print(error)
        raise typer.Exit(1) from None
    _save_microsoft_to_env(env_file, credentials)
    console.print(f"   ✓ Saved to {env_file}", style="green")
    if env_file != selected_env_file():
        email = credentials["microsoft_email"]
        console.print(f"\n✅ Added {email} beside your default account {default_email()}.", markup=False)
        print(f"Next: co outlook --account {email} inbox   (or make it the default: "
              f"co outlook accounts default {email})")
        return

    # Success message
    console.print("\n✅ [bold green]Microsoft account connected![/bold green]")
    console.print(f"   Email: {credentials['microsoft_email']}", style="green")
    from ...environment import selected_command
    if credentials.get("mail_reader"):
        console.print("Read-only mail connected. Sending and mailbox writes are disabled.")
        console.print(f"Next: {selected_command('co outlook folders')}", markup=False)
        return
    console.print("\n📧 You can now use Microsoft tools in your agents:")
    console.print("   [dim]from connectonion import Outlook, MicrosoftCalendar[/dim]")
    console.print("   [dim]agent = Agent('assistant', tools=[Outlook()])[/dim]\n")

    console.print(f"Next: {selected_command('co outlook inbox')}", markup=False)


def _authorize_microsoft(api_key: str, profile: str) -> dict:
    """One Microsoft sign-in for `profile` (read-only, core, full or one of MICROSOFT_ADDED). Raises _Refused when not granted."""
    api_url = f"{backend_url()}/api/v1/oauth"
    headers = {"Authorization": f"Bearer {api_key}"}

    read_only = profile == "read-only"
    console.print("🔑 Initializing Microsoft OAuth...", style="cyan")

    handoff_private_key = PrivateKey.generate()
    callback_server, callback_url, expected_state, callback_result = (
        _microsoft_callback_server()
    )
    try:
        response = requests.get(
            f"{api_url}/microsoft/init",
            headers=headers,
            params={
                "handoff_public_key": bytes(handoff_private_key.public_key).hex(),
                "handoff_url": callback_url,
                "profile": profile,
            },
            timeout=OAUTH_REQUEST_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            if read_only:
                console.print("Read-only sign-in unavailable. Use co auth microsoft --read-only --app-id APP_ID --tenant TENANT_ID.")
                raise typer.Exit(1)
            console.print(f"\n❌ Failed to initialize OAuth (HTTP {response.status_code}). Next: co auth microsoft", style="red")
            raise typer.Exit(1)

        auth_url = response.json()['auth_url']
        if read_only:
            from ...microsoft_reader import check_scopes
            scopes = parse_qs(urlparse(auth_url).query).get("scope", [])
            try:
                check_scopes(" ".join(scopes))
            except ValueError:
                console.print("No read-only consent offered. Use co auth microsoft --read-only --app-id APP_ID --tenant TENANT_ID.")
                raise typer.Exit(1) from None
        state = parse_qs(urlparse(auth_url).query).get("state", [None])[0]
        if not state:
            console.print("\n❌ OAuth response did not contain a state", style="red")
            raise typer.Exit(1)
        expected_state["value"] = state

        if _remote_session() and _interactive():
            console.print("\n🌐 Open this address in a browser on any computer:")
            _print_oauth_url(auth_url)
            if not read_only:
                _print_admin_link(profile)
            callback_result.update(_pasted_callback(state))
        else:
            # Open browser
            console.print("\n🌐 Opening browser for Microsoft authentication...")
            _print_oauth_url(auth_url)

            webbrowser.open(auth_url)

            console.print("⏳ Waiting for authorization...", style="yellow")
            console.print("   (Complete the authorization in your browser)", style="dim")
            if not read_only:
                _print_admin_link(profile)

            deadline = monotonic() + 300
            while not callback_result and monotonic() < deadline:
                callback_server.timeout = min(1, max(0, deadline - monotonic()))
                callback_server.handle_request()
        if callback_result.get("error"):
            raise _Refused(callback_result.get("reason") or callback_result["error"])
        if "ciphertext" not in callback_result:
            console.print("\n❌ Authorization timed out", style="red")
            if read_only:
                console.print("Retry with co auth microsoft --read-only.")
                raise typer.Exit(1)
            _print_admin_link(profile)
            console.print("Please try again with: [bold]co auth microsoft[/bold]\n")
            raise typer.Exit(1)
        try:
            credentials = _decrypt_microsoft_handoff(
                handoff_private_key,
                callback_result["ciphertext"],
            )
            if read_only:
                credentials["scopes"] = check_scopes(credentials["scopes"])
                credentials["mail_reader"] = "1"
        except ValueError:
            console.print("\n❌ Microsoft OAuth handoff was invalid", style="red")
            raise typer.Exit(1)
        console.print("✓ Authorization successful!", style="green")
    except requests.RequestException:
        console.print("Microsoft authorization service is unavailable. Next: co status")
        raise typer.Exit(1) from None
    finally:
        callback_server.server_close()
    return credentials


# Permissions the normal sign-in leaves out, each added alone: scope, its name, the command it unlocks.
# Transcripts need an administrator, which would fail the whole consent for most work accounts;
# Excel's API needs write access to files even to read a cell, which the normal sign-in never asks for.
MICROSOFT_ADDED = {
    "transcripts": ("OnlineMeetingTranscript.Read.All", "Teams transcripts", "co teams-meeting recent"),
    "excel": ("Files.ReadWrite", "Excel workbooks", "co excel sheets <file-id>"),
}


def handle_microsoft_add(name: str) -> None:
    """Add one permission to the saved Microsoft sign-in, and nothing else.

    This asks Microsoft for that permission alone. Nothing is saved
    until the new approval has been exchanged for a token that still covers
    everything the account approved before, so a refusal, a wrong account or a
    failed exchange leaves the working sign-in exactly as it was.
    """
    scope, label, command = MICROSOFT_ADDED[name]
    from ...env_file import env_lock, write_env_unlocked
    from ...environment import load_environment
    from ...provider_credentials import ProviderCredentialError, ProviderCredentials, refresh_credentials, \
        resolve_provider_credentials

    load_environment()
    api_key = load_api_key()
    if not api_key:
        print("OpenOnion account not connected. Next: co auth")
        raise typer.Exit(1)
    record = resolve_provider_credentials("microsoft")
    email = record.get("EMAIL")
    if not record.get("REFRESH_TOKEN") or not email:
        print(f"Connect your Microsoft account first; --{name} adds one permission to it. Next: co auth microsoft")
        raise typer.Exit(1)
    if record.get("MAIL_READER") or record.get("PUBLIC_CLIENT_ID"):
        print("This Microsoft sign-in is the read-only mail reader, which never takes more permissions. "
              f"Next: co auth microsoft, then co auth microsoft --{name}")
        raise typer.Exit(1)
    if record.path is None:
        print("The Microsoft sign-in comes from shell variables, so there is nothing saved to add to. Next: co env")
        raise typer.Exit(1)
    saved = [item for item in (record.get("SCOPES") or "").split(",") if item]
    if scope in saved:
        print(f"{label} are already approved for {email}. Next: {command}")
        return

    console.print(f"Adding {label} ({scope}) to {email}. "
                  "Your other Microsoft permissions stay as they are.", markup=False)
    unchanged = f"Your Microsoft sign-in for {email} is unchanged."
    try:
        granted = _authorize_microsoft(api_key, name)
    except _Refused as refused:
        console.print(f"\n❌ Microsoft did not grant {label} ({refused}). {unchanged}", style="red",
                      markup=False)
        _print_admin_link(name)
        raise typer.Exit(1) from None
    if granted["microsoft_email"].casefold() != email.casefold():
        print(f"You approved as {granted['microsoft_email']}, but the saved Microsoft sign-in is {email}. "
              f"{unchanged} Next: co auth microsoft --{name}, and pick {email}")
        raise typer.Exit(1)
    if scope not in granted["scopes"].split(","):
        print(f"Microsoft answered without granting {scope}. {unchanged}")
        _print_admin_link(name)
        raise typer.Exit(1)

    # The new approval's own access token covers that permission alone; refreshed
    # (.default) it covers everything this account approved. Do that before
    # saving, so Outlook never meets a token without mail.
    trial = ProviderCredentials("microsoft", {**record.values, "MICROSOFT_REFRESH_TOKEN": granted["refresh_token"],
                                              "MICROSOFT_ACCESS_TOKEN": "", "MICROSOFT_TOKEN_EXPIRES_AT": ""}, None)
    try:
        refresh_credentials(trial, backend=backend_url(), api_key=api_key)
    except ProviderCredentialError as error:
        print(f"The new approval could not be used ({error.code}). {unchanged}")
        raise typer.Exit(1) from None
    updates = {key: value for key, value in trial.values.items() if key.startswith("MICROSOFT_")}
    updates["MICROSOFT_SCOPES"] = ",".join(saved + [scope])
    with env_lock(record.path):
        write_env_unlocked(record.path, updates)
    console.print(f"\n✅ {label} approved for {email}.", style="green", markup=False)
    print(f"Next: {command}")
