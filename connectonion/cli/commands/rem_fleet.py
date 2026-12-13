"""Explicit owner commands for the two-device REM Markdown preview."""

import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import List, Optional

import typer

from ...network.connect import _this_callers_identity
from ...rem import fleet, fleet_wire
from ...rem.files import RemError
from .rem_help import show, verbatim


def _keys():
    keys = _this_callers_identity()
    if not keys:
        raise RemError("Run from a project with the local paired ConnectOnion identity")
    return keys


def _draw(data):
    return "\n".join(f"{key.replace('_', ' ').capitalize()}: {value}" for key, value in data.items())


def _status_draw(data):
    lines = [_draw({key: data[key] for key in ("page", "local", "peer", "publisher", "publish_due", "reviewed",
                                              "input_fingerprint", "synthesis")})]
    if assessment := data["assessment"]:
        lines.append(f"Last assessment: {assessment['outcome']} ({assessment['fingerprint']})")
        if reason := assessment.get("reason"):
            lines.append(f"  Reason: {reason}")
    for row in data["history"]:
        flags = ", ".join(label for label, present in (("current", row["current"]),
                                                        ("acknowledged", row["acknowledged"])) if present)
        lines.append(f"{row['kind']} {row['source']} r{row['number']} · {row['level']}" + (f" · {flags}" if flags else ""))
        lines.append(f"  {row['revision']}")
        lines.append(f"  Author {row['author']}")
        provenance = f"  Version {row['version']}"
        if source_revision := row.get("source_revision"):
            provenance += f" · Source revision {source_revision}"
        lines.append(provenance)
        citations = row.get("refs") or row["inputs"]
        for citation in citations:
            lines.append(f"  Cites {citation}")
    return "\n".join(lines)


def add_fleet_app(rem, factory, handle):
    name = "co rem fleet"
    app = factory(help=name, no_args_is_help=False)
    app.info.cls = verbatim(name, app.info.cls)
    rem.add_typer(app, name="fleet")

    def result(ctx, operation, draw=_draw):
        handle(ctx, lambda root: (operation(root, _keys()), ["fleet", "status"]), ["fleet", "--help"], draw=draw)

    @app.callback(invoke_without_command=True)
    def overview(ctx: typer.Context):
        if ctx.invoked_subcommand is None:
            show(name)

    @app.command("pair", cls=verbatim(name + " pair"))
    def pair(ctx: typer.Context, peer: str, page: str = typer.Option(..., "--page"),
             publisher: str = typer.Option(..., "--publisher")):
        result(ctx, lambda root, keys: fleet.pair(root, keys, peer, page, publisher))

    @app.command("add", cls=verbatim(name + " add"))
    def add(ctx: typer.Context, file: Path, source: str = typer.Option(..., "--source"),
            refs: List[str] = typer.Option(..., "--ref"), source_revision: str = typer.Option(..., "--source-revision"),
            version: str = typer.Option(..., "--version"), level: str = typer.Option("sensitive", "--level"),
            correction: bool = typer.Option(False, "--correction")):
        result(ctx, lambda root, keys: fleet.add(root, keys, source, fleet_wire.read_file(file).decode("utf-8"),
                                                 level, refs, source_revision, version, correction=correction))

    @app.command("status", cls=verbatim(name + " status"))
    def status(ctx: typer.Context):
        result(ctx, fleet.status, draw=_status_draw)

    @app.command("publish", cls=verbatim(name + " publish"))
    def publish(ctx: typer.Context, file: Path, reviewed: str = typer.Option(..., "--reviewed"),
                version: str = typer.Option(..., "--version"), level: str = typer.Option("sensitive", "--level"),
                rebuild: bool = typer.Option(False, "--rebuild"),
                no_change: Optional[str] = typer.Option(None, "--no-change")):
        result(ctx, lambda root, keys: fleet.publish(root, keys, fleet_wire.read_file(file).decode("utf-8"),
                                                     level, version, reviewed, rebuild=rebuild,
                                                     no_change=no_change))

    @app.command("export", cls=verbatim(name + " export"))
    def export(ctx: typer.Context, output: Path, revision: List[str] = typer.Option([], "--revision")):
        result(ctx, lambda root, keys: fleet.export(root, keys, output, revision))

    @app.command("send", cls=verbatim(name + " send"))
    def send(ctx: typer.Context, revision: List[str] = typer.Option([], "--revision")):
        from .send_commands import handle_send

        def deliver(root, keys):
            with TemporaryDirectory(prefix="co-rem-fleet-") as directory:
                path = Path(directory) / "rem-fleet.bundle"
                report = fleet.export(root, keys, path, revision)
                if report["exported"]:
                    with redirect_stdout(sys.stderr):
                        code = handle_send(report["peer"], [str(path)], None)
                    if code:
                        raise RemError("Fleet transport failed. Retry with fleet send")
                return {"sent": report["exported"], "withheld": report["withheld"], "peer": report["peer"]}
        result(ctx, deliver)

    @app.command("apply", cls=verbatim(name + " apply"))
    def apply(ctx: typer.Context, file: Path, ack: Path = typer.Option(..., "--ack"),
              local_file: bool = typer.Option(False, "--local-file")):
        result(ctx, lambda root, keys: fleet.apply(root, keys, file, ack, local_file=local_file))

    @app.command("ack", cls=verbatim(name + " ack"))
    def acknowledge(ctx: typer.Context, file: Path, local_file: bool = typer.Option(False, "--local-file")):
        result(ctx, lambda root, keys: fleet.acknowledge(root, keys, file, local_file=local_file))

    @app.command("show", cls=verbatim(name + " show"))
    def read_markdown(ctx: typer.Context, revision: str = typer.Argument("")):
        def read(root, keys):
            body = fleet.markdown(root, keys, revision)
            if ctx.obj["json"]:
                return body
            sys.stdout.buffer.write(body.encode("utf-8"))
            raise typer.Exit()
        result(ctx, read)

    @app.command("collector", cls=verbatim(name + " collector"))
    def collector(ctx: typer.Context, action: str = typer.Argument("status"),
                  peer: Optional[str] = typer.Option(None, "--peer"),
                  initial: Optional[str] = typer.Option(None, "--initial"),
                  file: Optional[Path] = typer.Option(None, "--file")):
        from ...rem import mail_collector

        def execute(root, keys):
            if action == "status":
                return mail_collector.status(root)
            if action == "bind" and peer and initial:
                return mail_collector.bind(root, keys, peer, initial)
            if action == "grant" and file:
                return mail_collector.transfer(root, keys, file)
            if action == "accept" and file:
                return mail_collector.accept(root, keys, file)
            raise RemError("Check the action and arguments with co rem fleet collector --help")
        result(ctx, execute)

    @app.command("briefing", cls=verbatim(name + " briefing"))
    def briefing(ctx: typer.Context, action: str = typer.Argument("status"),
                 peer: Optional[str] = typer.Option(None, "--peer"),
                 topic: List[str] = typer.Option([], "--topic")):
        from ...rem import briefings
        from ...rem.files import maintenance_lock

        def execute(root, keys):
            if action == "status":
                return {"recipients": briefings.status(root)}
            if action == "propose" and peer and topic:
                return briefings.propose(root, keys, peer, topic)
            if action == "stop" and peer:
                return briefings.stop(root, peer)
            if action == "inbox":
                return {"received": briefings.inbox(root)}
            if action in ("follow", "unfollow") and peer:
                return briefings.follow(root, keys, peer, action == "follow")
            if action == "run":
                with maintenance_lock(root):
                    return briefings.exchange(root, keys)
            raise RemError("Check the action and arguments with co rem fleet briefing --help")
        result(ctx, execute)
