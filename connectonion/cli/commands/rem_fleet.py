"""Explicit owner commands for the two-device REM Markdown preview."""

import sys
from pathlib import Path
from typing import List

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
    for row in data["history"]:
        flags = ", ".join(label for label, present in (("current", row["current"]),
                                                        ("acknowledged", row["acknowledged"])) if present)
        lines.append(f"{row['kind']} {row['source']} r{row['number']} · {row['level']}" + (f" · {flags}" if flags else ""))
        lines.append(f"  {row['revision']}")
        lines.append(f"  Author {row['author']}")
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
                rebuild: bool = typer.Option(False, "--rebuild")):
        result(ctx, lambda root, keys: fleet.publish(root, keys, fleet_wire.read_file(file).decode("utf-8"),
                                                     level, version, reviewed, rebuild=rebuild))

    @app.command("export", cls=verbatim(name + " export"))
    def export(ctx: typer.Context, output: Path, revision: List[str] = typer.Option([], "--revision")):
        result(ctx, lambda root, keys: fleet.export(root, keys, output, revision))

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
