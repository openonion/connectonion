"""`co auth all`: one guided pass over the sign-ins a new user needs."""

import typer

READY = {"connected", "refresh available"}
# Mail and calendar are what the first setup reads; the others are asked about but not suggested.
SUGGESTED = {"Google OAuth", "Microsoft OAuth"}


def _states() -> dict:
    from .status_commands import _oauth_rows
    return {row["provider"]: row["status"] for row in _oauth_rows()}


def _sign_in(provider: str) -> None:
    if provider == "Google OAuth":
        from .auth_commands import handle_google_auth
        handle_google_auth()
    elif provider == "Microsoft OAuth":
        from .auth_commands import handle_microsoft_auth
        handle_microsoft_auth()
    else:
        from .notion_auth import handle_notion_auth
        handle_notion_auth()


def _attempt(provider: str) -> str:
    """Run one sign-in. A refusal, a timeout or Ctrl-C ends this one only; the saved state decides the result."""
    try:
        _sign_in(provider)
    except (typer.Exit, typer.Abort, KeyboardInterrupt):
        return "not connected"
    return "connected now" if _states()[provider] in READY else "not connected"


def handle_auth_all() -> None:
    """OpenOnion first, then each service that is not connected yet, then a summary."""
    from .auth_commands import _interactive, handle_auth
    from .command_tips import print_tip
    from .project_cmd_lib import load_api_key
    from .status_commands import OAUTH_CONNECTIONS

    if not _interactive():
        print("co auth all asks which services to connect and opens a browser, so it needs a terminal.")
        print_tip("Next: co auth status")
        raise typer.Exit(2)
    if not load_api_key():
        print("OpenOnion comes first; the other sign-ins use it.")
        handle_auth()

    before = _states()
    results = {}
    for provider, _prefix, _action in OAUTH_CONNECTIONS:
        name = provider.removesuffix(" OAuth")
        if before[provider] in READY:
            results[provider] = "already connected"
        elif typer.confirm(f"Connect {name}?", default=provider in SUGGESTED):
            results[provider] = _attempt(provider)
        else:
            results[provider] = "skipped"

    print("\nOpenOnion: connected")
    for provider, _prefix, action in OAUTH_CONNECTIONS:
        retry = f"   ({action})" if results[provider] in ("skipped", "not connected") else ""
        print(f"{provider.removesuffix(' OAuth')}: {results[provider]}{retry}")
    print("Others: co auth slack, asana, feishu or lark")
    print_tip("Next: co rem init")
    if "not connected" in results.values():
        raise typer.Exit(1)
