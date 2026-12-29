"""`co auth all`: one guided pass over the sign-ins a new user needs."""

import typer

READY = {"connected", "refresh available"}
# Name, command to connect it alone, and what Enter answers: setup reads mail and calendar, so those are a yes.
SERVICES = (("Google", "co auth google", True), ("Microsoft", "co auth microsoft", True), ("Notion", "co auth notion", False))


def _states() -> dict:
    from .status_commands import _oauth_rows
    return {row["provider"].removesuffix(" OAuth"): row["status"] for row in _oauth_rows()}


def _sign_in(name: str) -> None:
    if name == "Google":
        from .auth_commands import handle_google_auth
        handle_google_auth()
    elif name == "Microsoft":
        from .auth_commands import handle_microsoft_auth
        handle_microsoft_auth()
    else:
        from .notion_auth import handle_notion_auth
        handle_notion_auth()


def _attempt(name: str) -> str:
    """Run one sign-in. A refusal, a timeout or Ctrl-C ends this one only; the saved state decides the result."""
    try:
        _sign_in(name)
    except (typer.Exit, typer.Abort, KeyboardInterrupt):
        return "not connected"
    return "connected now" if _states()[name] in READY else "not connected"


def handle_auth_all() -> None:
    """OpenOnion first, then each service that is not connected yet, then a summary."""
    from .auth_commands import _interactive, handle_auth
    from .command_tips import print_tip
    from .project_cmd_lib import load_api_key

    if not _interactive():
        print("co auth all asks which services to connect and opens a browser, so it needs a terminal.")
        print_tip("Next: co auth status")
        raise typer.Exit(2)
    if not load_api_key():
        print("OpenOnion comes first; the other sign-ins use it.")
        handle_auth()

    before = _states()
    results = {}
    for name, _command, suggested in SERVICES:
        if before[name] in READY:
            results[name] = "already connected"
        elif typer.confirm(f"Connect {name}?", default=suggested):
            results[name] = _attempt(name)
        else:
            results[name] = "skipped"

    print("\nOpenOnion: connected")
    for name, command, _suggested in SERVICES:
        retry = f"   ({command})" if results[name] in ("skipped", "not connected") else ""
        print(f"{name}: {results[name]}{retry}")
    print("Others: co auth slack, asana, feishu or lark")
    print_tip("Next: co rem init")
    if "not connected" in results.values():
        raise typer.Exit(1)
