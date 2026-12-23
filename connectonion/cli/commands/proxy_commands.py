"""`co proxy` — lend this computer's internet connection to an authorized agent.

A browser on a server reaches the internet from a data-centre address. Sharing
this machine's connection makes it arrive from here instead, which is the whole
point of the Remote Browser product:

    browser on the host  ──▶  this machine  ──▶  the internet (your IP)

This machine dials the host and stays attached; nothing listens here, so it
works from behind any NAT. Every command ends by naming the next one, because
the caller is usually an agent whose entire world is what it types and what
comes back.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
import re
import secrets
import signal
import sys
import tempfile
import time
from pathlib import Path

USAGE = """co proxy — share this computer's internet connection. Read-only until share, which Starts lending it.

  co proxy share [to <address>]   lend your connection to one agent
  co proxy status                 what is shared right now
  co proxy stop [<address>]       stop lending
  co proxy diagnose [<address>]   why a share is not working (--help: what it checks)

<address> defaults to the one `co remote-browser config` remembered.

Options:
  --json          emit the complete stable JSON envelope
  --ttl SEC       stop sharing automatically after this long (default: 24h)

Start with: co proxy share to 0xHOST
Example:  co proxy share to 0xabc... --ttl 3600
Back: co --help"""

STATE_PATH = Path.home() / ".co" / "proxy-shares.json"


def _load() -> dict:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def _save(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=f".{STATE_PATH.name}.", dir=STATE_PATH.parent
    )
    path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        path.chmod(0o600)
        path.replace(STATE_PATH)
    finally:
        path.unlink(missing_ok=True)


def _emit(envelope: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(envelope, indent=2))
    else:
        print(envelope["summary"], flush=True)
        for tip in envelope.get("next_actions", []):
            print(f"  {tip}", flush=True)
    return 0 if envelope["ok"] else 1


def _share(address: str, as_json: bool, ttl: int | None) -> int:
    """Stay attached to the host until the operator stops it.

    This command holds the process open on purpose. The share is a socket this
    process dialled to the host: returning after printing "sharing" would
    close it the moment the shell got its prompt back, so the command would
    report success and leave nothing attached. Background it with `&` or a
    supervisor if you want the shell back; `--ttl` stops it on a timer.
    """
    from ...network.connect import _this_callers_identity
    from ...network.proxy_egress import DEFAULT_TTL, ProxyShare, ProxyShareRefused

    keys = _this_callers_identity()
    if keys is None:
        print("This computer has no identity to sign the grant with.", file=sys.stderr)
        print("Create one with: co init", file=sys.stderr)
        return 2
    ttl = ttl or DEFAULT_TTL

    def record(state: str, detail: str) -> None:
        """Every transition lands in the registry, so status/diagnose read
        what the share is doing rather than what it once printed."""
        if state == "error":
            print(f"  {detail}", file=sys.stderr, flush=True)
            return
        current = _load()
        if address in current:
            current[address].update(state=state, detail=detail, since=int(time.time()))
            _save(current)
        if as_json:
            print(json.dumps({"ok": True, "command": "share", "state": state, "detail": detail}), flush=True)
        elif state == "attached":
            print(
                f"Attached to {address}. Traffic that agent's browser sends now "
                "leaves from your address. Serving until you stop it.",
                flush=True,
            )
            print("  Check it is being used with: co proxy status", flush=True)
            print(f"  Stop lending with: co proxy stop {address}", flush=True)
        elif state == "reconnecting":
            print(f"Connection to {address} dropped: {detail}", flush=True)

    async def run() -> int:
        share = ProxyShare(address, keys=keys, ttl=ttl, on_state=record)
        stop = asyncio.Event()
        control_token = secrets.token_urlsafe(32)

        async def control(reader, writer):
            try:
                supplied = await asyncio.wait_for(reader.readline(), timeout=2)
                expected = (control_token + "\n").encode("ascii")
                if hmac.compare_digest(supplied, expected):
                    writer.write(b"OK\n")
                    await writer.drain()
                    stop.set()
                else:
                    writer.write(b"REFUSED\n")
                    await writer.drain()
            finally:
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()

        controller = await asyncio.start_server(control, "127.0.0.1", 0)
        control_host, control_port = controller.sockets[0].getsockname()[:2]
        state = _load()
        state[address] = {
            "state": "connecting",
            "detail": "",
            "since": int(time.time()),
            "expires_at": int(share.expires_at),
            "pid": os.getpid(),
            "control_host": control_host,
            "control_port": control_port,
            "control_token": control_token,
        }
        _save(state)
        # A supervisor stops this with SIGTERM, not Ctrl-C, and a share that
        # outlives its process in the registry is a share every later command
        # reports as live while nothing is attached.
        loop = asyncio.get_running_loop()
        for signal_name in ("SIGTERM", "SIGINT"):
            number = getattr(signal, signal_name, None)
            if number is not None:
                with contextlib.suppress(NotImplementedError):
                    loop.add_signal_handler(number, stop.set)
        serving = asyncio.create_task(share.serve(stop))
        try:
            await asyncio.wait_for(asyncio.shield(serving), timeout=ttl)
        except asyncio.TimeoutError:
            stop.set()
            await serving
        except ProxyShareRefused as refused:
            return _emit(
                {
                    "ok": False,
                    "code": "SHARE_REFUSED",
                    "command": "share",
                    "summary": f"{address} refused this computer's share: {refused}",
                    "next_actions": [
                        f"Check the host can be reached with: co remote-browser {address} sessions",
                        "Ask the host's admin to make this computer a contact.",
                    ],
                },
                as_json,
            )
        finally:
            controller.close()
            await controller.wait_closed()
            remaining = _load()
            remaining.pop(address, None)
            _save(remaining)
        return 0

    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        print(f"Stopped sharing with {address}.")
        print("  Lend it again with: co proxy share to " + address)
        return 0


def _alive(share: dict) -> bool:
    """Is the process behind this registry entry still there?

    The control socket answers REFUSED to anything but its own stop token,
    which is exactly the proof needed: something is listening, and it is not
    being stopped by the question.
    """

    async def probe() -> bool:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(share["control_host"], int(share["control_port"])),
                timeout=2,
            )
        except (KeyError, TypeError, ValueError, OSError, asyncio.TimeoutError):
            return False
        writer.write(b"probe\n")
        await writer.drain()
        reply = await asyncio.wait_for(reader.readline(), timeout=2)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        return reply == b"REFUSED\n"

    return asyncio.run(probe())


def _row(address: str, share: dict) -> dict:
    return {
        "address": address,
        "state": share.get("state", "unknown"),
        "detail": share.get("detail", ""),
        "alive": _alive(share),
    }


def _describe(row: dict) -> str:
    if not row["alive"]:
        return f"{row['address']}: recorded but its process is gone"
    if row["state"] == "attached":
        return f"{row['address']}: attached"
    return f"{row['address']}: {row['state']} ({row['detail'] or 'no detail'})"


def _status(as_json: bool) -> int:
    state = _load()
    if not state:
        return _emit(
            {
                "ok": True,
                "command": "status",
                "summary": "You are not sharing this computer's connection with anyone.",
                "result": {"shares": []},
                "next_actions": ["Lend it to an agent with: co proxy share to 0xHOST"],
            },
            as_json,
        )
    rows = [_row(a, s) for a, s in state.items()]
    return _emit(
        {
            "ok": True,
            "command": "status",
            "summary": f"Sharing with {len(state)} agent(s): "
            + "; ".join(_describe(row) for row in rows),
            "result": {"shares": rows},
            "next_actions": [
                f"Stop lending with: co proxy stop {next(iter(state))}",
                f"Investigate one with: co proxy diagnose {next(iter(state))}",
            ],
        },
        as_json,
    )


def _stop(address: str, as_json: bool) -> int:
    state = _load()
    if address not in state:
        return _emit(
            {
                "ok": False,
                "code": "SHARE_NOT_FOUND",
                "command": "stop",
                "summary": f"You are not sharing your connection with {address}.",
                "next_actions": ["See what is shared with: co proxy status"],
            },
            as_json,
        )
    share = state[address]

    async def stop_live_share() -> bool:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    share["control_host"], int(share["control_port"])
                ),
                timeout=2,
            )
            writer.write((share["control_token"] + "\n").encode("ascii"))
            await writer.drain()
            reply = await asyncio.wait_for(reader.readline(), timeout=2)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            return reply == b"OK\n"
        except (KeyError, TypeError, ValueError, OSError, asyncio.TimeoutError):
            return False

    if not asyncio.run(stop_live_share()):
        return _emit(
            {
                "ok": False,
                "code": "SHARE_STOP_FAILED",
                "command": "stop",
                "summary": (
                    f"The share for {address} is recorded but its service did not "
                    "accept the stop request."
                ),
                "next_actions": [
                    f"Inspect it with: co proxy diagnose {address}",
                ],
            },
            as_json,
        )
    deadline = time.monotonic() + 5
    while address in _load() and time.monotonic() < deadline:
        time.sleep(0.05)
    if address in _load():
        return _emit(
            {
                "ok": False,
                "code": "SHARE_STOP_TIMEOUT",
                "command": "stop",
                "summary": f"The share for {address} accepted stop but is still shutting down.",
                "next_actions": ["Retry: co proxy status"],
            },
            as_json,
        )
    return _emit(
        {
            "ok": True,
            "command": "stop",
            "summary": f"Stopped sharing your connection with {address}.",
            "next_actions": ["See what is still shared with: co proxy status"],
        },
        as_json,
    )


def _probe_reach(address: str) -> dict:
    """Ask the relay which endpoints the host announces, and try each from here."""
    import asyncio

    from ...backend import backend_ws_url
    from ...network.connect import probe_endpoints

    return asyncio.run(probe_endpoints(address, backend_ws_url()))


def _describe_reach(reach: dict) -> str:
    """The endpoints the relay lists, verbatim, with what each one did (#1387)."""
    if reach.get("relay_error"):
        return f"Could not ask the relay which endpoints the host announces: {reach['relay_error']}."
    if not reach["probes"]:
        return "The relay lists no direct endpoint for this host, so there is nothing to reach."
    lines = ["The host announces:"]
    lines += [f"  {p['endpoint']}  → {p['result']}" for p in reach["probes"]]
    if all(p["result"] == "connect timeout" for p in reach["probes"]):
        where = ", ".join(p["endpoint"].split("//", 1)[1] for p in reach["probes"])
        lines.append(
            f"Nothing answers at {where} from this network — usually a cloud firewall "
            "that allows only 22/80/443. A `co deploy --to` host answers on 443."
        )
    return "\n".join(lines)


def _diagnose(address: str, as_json: bool) -> int:
    share = _load().get(address)
    if share is None:
        return _emit(
            {
                "ok": False,
                "code": "SHARE_NOT_FOUND",
                "command": "diagnose",
                "summary": f"No share for {address}.",
                "next_actions": [f"Create one with: co proxy share to {address}"],
            },
            as_json,
        )
    row = _row(address, share)
    if not row["alive"]:
        return _emit(
            {
                "ok": False,
                "code": "SHARE_PROCESS_GONE",
                "command": "diagnose",
                "summary": f"The share for {address} is recorded but nothing is serving it.",
                "result": row,
                "next_actions": [f"Start it again with: co proxy share to {address}"],
            },
            as_json,
        )
    if row["state"] != "attached":
        reach = _probe_reach(address)
        return _emit(
            {
                "ok": False,
                "code": "SHARE_NOT_ATTACHED",
                "command": "diagnose",
                "summary": (
                    f"The share for {address} is {row['state']}: {row['detail'] or 'no detail'}. "
                    "It keeps retrying; the host has to be reachable directly, not through the relay.\n"
                    + _describe_reach(reach)
                ),
                "result": {**row, "endpoints": reach},
                "next_actions": [
                    f"Check the host answers with: co remote-browser {address} sessions",
                    f"Stop lending with: co proxy stop {address}",
                ],
            },
            as_json,
        )
    return _emit(
        {
            "ok": True,
            "command": "diagnose",
            "summary": f"The share for {address} is attached and serving.",
            "result": row,
            "next_actions": [
                "Use it with: co remote-browser start --proxy shared",
                f"Stop lending with: co proxy stop {address}",
            ],
        },
        as_json,
    )


DIAGNOSE_HELP = """co proxy diagnose <address> — why a share of this connection is not working.

It checks, in order, and stops at the first thing wrong:
  1. this machine has a share recorded for <address>   (else: co proxy share to <address>)
  2. the process serving that share is still running
  3. the share is attached to the host — if not, which of the host's endpoints
     answer from this network

<address> is the agent's 0x… address (co proxy status lists your shares). With
no address it uses the one `co remote-browser config` remembered.
Add --json for the stable JSON envelope."""

AGENT_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{64}$")


def _hex_digits(target: str) -> str:
    """How much of an address arrived, said in the unit the rule is given in."""
    body = target[2:] if target[:2].lower() == "0x" else target
    if body and all(char in "0123456789abcdefABCDEF" for char in body):
        return f"{len(body)}"
    return f"{len(target)} characters, not all hex"


def _print_page(text: str, stderr: bool = False) -> None:
    """A help page in co's look in a terminal, word for word and plain anywhere else (#1997)."""
    from .. import style

    style.console(stderr=stderr).print(style.markup(text), emoji=False)


def _diagnose_command(rest: list, as_json: bool, configured_address) -> int:
    """`diagnose` checks a share, so its help and its errors are about shares.

    It used to fall through the shared argument handling: with no address it
    answered "No remote browser configured" — true, but about a different
    command — and any word at all was looked up as if it were an address.
    """
    if rest[:1] in (["--help"], ["-h"], ["help"]):
        _print_page(DIAGNOSE_HELP)
        return 0
    target = rest[0] if rest else configured_address()
    if not target:
        print("Which share? Nothing is remembered to default to.\n", file=sys.stderr)
        _print_page(DIAGNOSE_HELP, stderr=True)
        return 2
    if not AGENT_ADDRESS.match(target):
        print(f"{target!r} is not an agent address — one looks like 0x followed by "
              "64 hex characters.", file=sys.stderr)
        print("See your shares with: co proxy status", file=sys.stderr)
        return 2
    return _diagnose(target, as_json)


def handle_proxy(args) -> int:
    args = list(args)
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]

    ttl = None
    if "--ttl" in args:
        index = args.index("--ttl")
        if index + 1 >= len(args):
            print("--ttl needs a value.", file=sys.stderr)
            print("Start with: co proxy share to 0xHOST", file=sys.stderr)
            return 2
        ttl = int(args[index + 1])
        del args[index : index + 2]

    if not args or args[0] in ("--help", "-h", "help"):
        _print_page(USAGE)
        return 0

    from .remote_browser_commands import NOT_CONFIGURED, configured_address

    verb, rest = args[0], args[1:]
    if verb == "status":
        return _status(as_json)
    if verb not in {"share", "stop", "diagnose"}:
        print(f"Unknown command: co proxy {verb}", file=sys.stderr)
        _print_page(USAGE, stderr=True)
        return 2

    if verb == "diagnose":
        return _diagnose_command(rest, as_json, configured_address)

    # `share to <address>` reads as English; `share <address>` also works, and
    # no address at all means the one `co remote-browser config` remembered.
    if rest[:1] == ["to"]:
        rest = rest[1:]
    target = rest[0] if rest else configured_address()
    if not target:
        print(NOT_CONFIGURED, file=sys.stderr)
        return 2
    if verb == "stop" and rest and not AGENT_ADDRESS.match(target):
        # Looked up as-is, any word answered "You are not sharing your
        # connection with notanaddress" — true, and no help at all.
        print(f"{target!r} is not an agent address — one looks like 0x followed by "
              "64 hex characters.", file=sys.stderr)
        print("See your shares with: co proxy status", file=sys.stderr)
        return 2
    if verb == "share" and not AGENT_ADDRESS.match(target):
        # A cut-off address used to be accepted: the share then retried a host
        # that can never answer, and the only symptom was CONNECTION_FAILED on
        # the other machine (#1536). The remembered address gets the same
        # check, because it fails the same way.
        print(f"{target!r} is not a complete agent address — one is 0x followed by "
              f"64 hex characters; this has {_hex_digits(target)}.", file=sys.stderr)
        print("Copy the host's whole address, then: co proxy share to 0x...", file=sys.stderr)
        return 2
    if verb == "share":
        return _share(target, as_json, ttl)
    return (_stop if verb == "stop" else _diagnose)(target, as_json)
