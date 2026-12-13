"""Manual and nightly device discovery and verification."""

import socket

import typer
from rich.markup import escape

from .rem_help import show, verbatim


def _identity():
    from ...project import project_identity
    from ...rem.files import RemError
    keys = project_identity()
    if not keys:
        raise RemError("No local device identity. Run co init before pairing.")
    return keys


def _with_mailbox(operation, outlook=False):
    from google.auth.exceptions import GoogleAuthError
    from googleapiclient.errors import HttpError
    from httplib2 import HttpLib2Error

    from ...rem.files import RemError
    from ...rem.gmail_device_cards import GmailDeviceCards
    from ...useful_tools.gmail import Gmail

    keys = _identity()
    if outlook:
        import httpx
        from ...rem.outlook_device_cards import OutlookDeviceCards
        from ...useful_tools.outlook import Outlook
        try:
            return operation(OutlookDeviceCards(Outlook()), keys)
        except (ValueError, httpx.HTTPError) as error:
            raise RemError("Outlook device scan needs a connection with draft access. Check co auth microsoft.") from error
    try:
        mailbox = GmailDeviceCards(Gmail())
        return operation(mailbox, keys)
    except HttpError as error:
        raise RemError(f"Gmail could not complete the device scan (HTTP {error.resp.status}). "
                       "Check co auth status, then retry.") from None
    except (GoogleAuthError, HttpLib2Error, OSError):
        raise RemError("The device scan could not finish. Check the connection and retry.") from None
    except ValueError as error:
        raise RemError("Gmail needs a connected account with draft access. Run co auth google.") from error


def _scan(root, outlook=False):
    from ...rem import device_discovery

    name = socket.gethostname().removesuffix(".local")
    return _with_mailbox(lambda mailbox, keys: device_discovery.scan(root, mailbox, keys, name), outlook)


def _check(root, peer, ssh_only, target=None, remote_co="co", outlook=False):
    import sys
    from ...rem import device_verify, device_ownership
    from ...rem.files import RemError
    if peer in device_ownership.state(root, _identity()["address"])["not_mine"]:
        raise RemError("This device key was revoked.")
    if outlook and ssh_only:
        raise RemError("Choose either --outlook or --ssh-only.")

    def run(mailbox, keys):
        account = device_verify.check_cards(mailbox, keys["address"], peer)
        return keys, account

    if ssh_only:
        keys, account = _identity(), None
        if not keys or not device_verify.ADDRESS.fullmatch(peer) or peer == keys["address"]:
            raise RemError("Use two distinct initialized devices and the full peer address.")
    else:
        keys, account = _with_mailbox(run, outlook)
    if target is None:
        return device_verify.respond(keys, peer, account, sys.stdin, sys.stdout)
    return device_verify.verify(keys, peer, account, target, remote_co)


def _draw(result):
    provider = result.get("provider", "Gmail")
    local = result["local"]
    lines = [f"Your {provider} device card: {result['published']} · {local['name']}\n  {local['address']}"]
    for row in result["devices"]:
        status = "awaiting confirmation" if row["question"] else row["status"]
        lines.append(f"{row['name']} · {status} · {row['task']}\n  {row['address']}")
    if not result["devices"] and not result["deferred"]:
        lines.append("No other device cards found. Run this command on your other device, then scan here again.")
    if result["deferred"]:
        lines.append(f"{result['deferred']} additional device card(s) wait for space in the review queue.")
    if result["ignored"]:
        lines.append(f"Ignored {result['ignored']} invalid or different-account card(s).")
    if result.get("nightly"):
        lines.append(f"Nightly {provider} discovery enabled at {result['nightly']} local time.")
    return escape("\n".join(lines))


def _default_only(ctx):
    from ...environment import explicit_env_file
    from ...rem.files import RemError
    if not ctx.obj["default_root"] or explicit_env_file() is not None:
        raise RemError("Nightly checks use the default notebook and global identity. Omit --root and --env-file.")


def _night_report(result):
    config = result.get("config")
    lines = []
    if config is not None:
        if not config["enabled"]:
            return "Nightly device checks are off."
        job = result["job"]
        active = job.get("loaded", job["installed"])
        state = "scheduled" if active else "job unavailable"
        lines.append(f"Daily at {config['time']} local time · {state}")
        if not active:
            lines.append("Repeat scan --nightly or verify --nightly to reinstall the job.")
        lines.append(f"Gmail discovery: {'on' if config['gmail'] else 'off'} · {len(config['peers'])} saved route(s)")
        if config.get("outlook"):
            lines.append("Outlook discovery: on")
        result = result["last"]
        if not result:
            return "\n".join([*lines, "No checks recorded yet. Run co rem devices nightly run."])
    lines.append(f"{result['at']} · {'scheduled' if result['scheduled'] else 'manual'}")
    if result.get("reason"):
        lines.append(result["reason"])
    gmail = result.get("gmail")
    if gmail and gmail["ok"]:
        lines.append(f"Gmail · {gmail['discovered']} discovered · {gmail['awaiting_approval']} awaiting approval")
    elif gmail:
        lines.append(f"Gmail · {gmail['reason']} · retry with co rem devices scan")
    outlook = result.get("outlook")
    if outlook:
        lines.append(f"Outlook · {outlook['discovered']} discovered · {outlook['awaiting_approval']} awaiting approval"
                     if outlook["ok"] else f"Outlook · {outlook['reason']} · retry with co rem devices scan --outlook")
    for row in result.get("peers", []):
        if not row["ok"]:
            lines.append(f"{row['peer']} · {row['reason']} · retry with co rem devices nightly run")
            continue
        account = "Google matched" if row["same_google_account"] else "SSH only · Google unchecked"
        if row.get("same_microsoft_account"):
            account = "Microsoft matched"
        lines.append(f"{row['peer']} · sealed ping both ways · {account}")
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
    def scan(ctx: typer.Context, nightly: bool = typer.Option(False, "--nightly"),
             outlook: bool = typer.Option(False, "--outlook")):
        def operation(root):
            from ...rem import device_night
            if nightly:
                _default_only(ctx)
            result = _scan(root, outlook)
            result["provider"] = "Outlook" if outlook else "Gmail"
            if nightly:
                result["nightly"] = device_night.enable(result["local"]["address"], outlook=outlook)
            return result, command

        command = ["devices", "scan"]
        handle(ctx, operation, [*command, "--help"], draw=_draw)

    @app.command("verify", cls=verbatim(name + " verify"))
    def verify(ctx: typer.Context, address: str, ssh: str = typer.Option(..., "--ssh"),
               ssh_only: bool = typer.Option(False, "--ssh-only"),
               outlook: bool = typer.Option(False, "--outlook"),
               remote_co: str = typer.Option("co", "--remote-co"),
               nightly: bool = typer.Option(False, "--nightly")):
        def operation(root):
            from ...rem import device_night
            if nightly:
                _default_only(ctx)
            result = _check(root, address, ssh_only, ssh, remote_co, outlook)
            if nightly:
                route = {"peer": address, "ssh": ssh, "ssh_only": ssh_only, "remote_co": remote_co, "outlook": outlook}
                result["nightly"] = device_night.enable(result["local"], route)
            return result, ["devices", "nightly", "status"] if nightly else ["devices", "verify", "--help"]

        def draw(result):
            status = "Google account unchecked" if ssh_only else "Matching verified Google accounts"
            if outlook:
                status = "Matching verified Microsoft accounts"
            return (f"{status} · sealed ping succeeded both ways\n"
                    f"Local  {result['local']}\nPeer   {result['peer']}\nNo admin access granted."
                    + (f"\nNightly verification enabled at {result['nightly']} local time." if nightly else ""))

        handle(ctx, operation,
               ["devices", "verify", "--help"], draw=draw)

    @app.command("respond", cls=verbatim(name + " respond"))
    def respond(ctx: typer.Context, address: str, ssh_only: bool = typer.Option(False, "--ssh-only"),
                outlook: bool = typer.Option(False, "--outlook")):
        """Answer one device check on SSH standard input and output."""
        _check(ctx.obj["root"], address, ssh_only, outlook=outlook)

    def add_decision(action):
        @app.command(action, cls=verbatim(name + " " + action))
        def decide(ctx: typer.Context, address: str):
            from ...rem import device_ownership

            def operation(root):
                result = device_ownership.decide(root, _identity()["address"], address, action)
                return result, ["devices", "scan"]

            handle(ctx, operation, ["devices", action, "--help"],
                   draw=lambda data: f"{data['peer']} · {data['decision']}")

    for action in ("mine", "not-mine", "pin"):
        add_decision(action)

    @app.command("invite", cls=verbatim(name + " invite"))
    def invite(ctx: typer.Context):
        from ...rem import device_invite

        def operation(root):
            _default_only(ctx)
            return device_invite.issue(root, _identity()), ["devices", "join", "--help"]

        handle(ctx, operation, ["devices", "invite", "--help"],
               draw=lambda data: f"Private · single use · expires in 15 minutes\n{data['link']}\n{data['code']}")

    @app.command("join", cls=verbatim(name + " join"))
    def join(ctx: typer.Context, code: str, ssh: str = typer.Option(..., "--ssh")):
        import getpass
        from ...rem import device_invite

        def operation(root):
            value = getpass.getpass("Device invitation: ") if code == "-" else code
            return device_invite.join(root, _identity(), value, ssh), ["devices", "--help"]

        handle(ctx, operation, ["devices", "join", "--help"],
               draw=lambda data: f"Paired with {data['peer']}")

    @app.command("accept-invite", cls=verbatim(name + " accept-invite"))
    def accept(ctx: typer.Context):
        import sys
        from ...rem import device_invite
        _default_only(ctx)
        device_invite.accept(ctx.obj["root"], _identity(), sys.stdin, sys.stdout)

    @app.command("nightly", cls=verbatim(name + " nightly"))
    def nightly(ctx: typer.Context, action: str = typer.Argument("status"),
                scheduled: bool = typer.Option(False, "--scheduled", hidden=True)):
        def operation(root):
            from ...project import project_identity
            from ...rem import device_night
            from ...rem.files import RemError

            _default_only(ctx)
            if action == "status":
                return device_night.status(), ["devices", "nightly", "--help"]
            if action == "disable":
                return device_night.disable(), ["devices", "nightly", "status"]
            if action != "run":
                raise RemError("Choose status, run or disable.")
            keys = project_identity()
            result = device_night.run(keys and keys["address"], scheduled=scheduled)
            return result, ["devices", "nightly", "status"], not result["ok"]

        handle(ctx, operation, ["devices", "nightly", "--help"],
               draw=None if action == "disable" else _night_report)
