"""
Purpose: `co credit <kind>` — free credit for proving a GitHub, Gmail or Outlook account
LLM-Note:
  Dependencies: imports from [requests, typer, webbrowser, ...backend.backend_url, .transfer_commands._require_token, .auth_commands._remote_session/_print_oauth_url] | imported by [cli/main.py] | backend endpoint [GET /api/v1/promo/connect/{kind}/start] | tested by [tests/unit/test_co_credit.py]
  Data flow: handle_credit(kind) → GET start → {auth_url, amount_usd} → browser (or the address alone over SSH) → the provider → oo-api adds the credit → the dashboard page says how it went
  State/Effects: writes nothing locally; the provider's answer goes to oo-api, never to this machine
  Errors: exit 2 on an unknown kind | exit 1 when not signed in, refused, or offline
"""

import webbrowser

import requests
import typer
from rich.console import Console

from ...backend import backend_url
from .auth_commands import _print_oauth_url, _remote_session
from .command_tips import print_tip
from .email_commands import _err
from .transfer_commands import _require_token

console = Console()
ACCOUNTS = {"github": "GitHub", "gmail": "Gmail", "outlook": "Outlook"}
REPO = "https://github.com/openonion/connectonion"


def handle_credit(kind: str) -> None:
    if kind not in ACCOUNTS:
        print(f"Unknown account: {kind}. Use one of: {', '.join(ACCOUNTS)}.")
        print_tip("Next: co credit github")
        raise typer.Exit(2)

    token = _require_token()
    try:
        response = requests.get(f"{backend_url()}/api/v1/promo/connect/{kind}/start",
                                headers={"Authorization": f"Bearer {token}"}, timeout=15)
    except requests.RequestException:
        print("Could not reach the ConnectOnion backend. Nothing was started.")
        print_tip(f"Next: co credit {kind}")
        raise typer.Exit(1) from None
    if not response.ok:
        print(f"Free credit for {ACCOUNTS[kind]} is not available: {_err(response)}")
        print_tip("Next: co status")
        raise typer.Exit(1)

    start = response.json()
    print(f"${start['amount_usd']:g} of credit for signing in with {ACCOUNTS[kind]}, once per account. "
          "It only shows who you are; co gets no access to that account.")
    if _remote_session():
        print("Open this address in a browser on any computer:")
    else:
        print("Opening your browser:")
        webbrowser.open(start["auth_url"])
    _print_oauth_url(start["auth_url"])
    print("The page you land on says whether the credit was added.")
    if kind == "github":
        print(f"If you like ConnectOnion, a star helps other people find it: {REPO}")
    print_tip("Next: co status")
