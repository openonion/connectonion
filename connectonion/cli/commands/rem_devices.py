"""Manual Gmail discovery for the REM devices preview."""

import socket

import typer
from rich.markup import escape

from .rem_help import show, verbatim


def _scan(root):
    from google.auth.exceptions import GoogleAuthError
    from googleapiclient.errors import HttpError
    from httplib2 import HttpLib2Error

    from ...project import project_identity
    from ...rem import device_discovery
    from ...rem.files import RemError
    from ...rem.gmail_device_cards import GmailDeviceCards
    from ...useful_tools.gmail import Gmail

    keys = project_identity()
    if not keys:
        raise RemError("No local device identity. Run co init before scanning.")
    try:
        mailbox = GmailDeviceCards(Gmail())
        return device_discovery.scan(root, mailbox, keys, socket.gethostname().removesuffix(".local"))
    except HttpError as error:
        raise RemError(f"Gmail could not complete the device scan (HTTP {error.resp.status}). "
                       "Check co auth status, then retry.") from None
    except (GoogleAuthError, HttpLib2Error, OSError):
        raise RemError("The device scan could not finish. Check the connection and retry.") from None
    except ValueError as error:
        raise RemError("Gmail needs a connected account with draft access. Run co auth google.") from error


def _draw(result):
    local = result["local"]
    lines = [f"Your Gmail device card: {result['published']} · {local['name']}\n  {local['address']}"]
    for row in result["devices"]:
        status = "awaiting confirmation" if row["question"] else row["status"]
        lines.append(f"{row['name']} · {status} · {row['task']}\n  {row['address']}")
    if not result["devices"] and not result["deferred"]:
        lines.append("No other device cards found. Run this command on your other device, then scan here again.")
    if result["deferred"]:
        lines.append(f"{result['deferred']} additional device card(s) wait for space in the review queue.")
    if result["ignored"]:
        lines.append(f"Ignored {result['ignored']} invalid or different-account card(s).")
    return escape("\n".join(lines))


def add_devices_app(rem, factory, handle):
    name = "co rem devices"
    app = factory(help=name, no_args_is_help=False)
    app.info.cls = verbatim(name, app.info.cls)
    rem.add_typer(app, name="devices")

    @app.callback(invoke_without_command=True)
    def overview(ctx: typer.Context):
        if ctx.invoked_subcommand is None:
            show(name)

    @app.command("scan", cls=verbatim(name + " scan"))
    def scan(ctx: typer.Context):
        command = ["devices", "scan"]
        handle(ctx, lambda root: (_scan(root), command), [*command, "--help"], draw=_draw)
