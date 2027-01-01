"""
Purpose: `co node` — email a signed node report, and learn peers from the mailbox
LLM-Note:
  Dependencies: imports from [network.co_node, project, trust_commands.trust_target, useful_tools send_email/get_emails/gmail/outlook] | imported by [cli/main.py] | tested by [tests/unit/test_co_node.py]
  Data flow: report and announce build a signed report and either print it or hand it to a mailbox send function | discover fetches inbox and Sent, then discover_messages() verifies and records peers
  State/Effects: announce sends one email | discover writes the selected .co/ contacts, whitelist, and nodes.json | report and --dry-run write nothing
  Integration: exposes handle_node_report, handle_node_announce, handle_node_discover | mailbox reads are injected in tests via fetch= | the trust decision stays in co_node, where From is not consulted
  Errors: a missing identity or a refused send exits 1 with the reason | a forged report is counted and does not abort the scan
"""

import os
from pathlib import Path

import typer
from rich.console import Console

from ...network.co_node import (
    NodeReportError,
    build_report,
    configured_secret,
    discover_messages,
    load_opt_in,
    render_email,
)
from ...project import project_co_dir, project_identity
from .trust_commands import trust_target

console = Console(highlight=False)
MAILBOXES = ("auto", "openonion", "gmail", "outlook")


def handle_node_report(co_dir=None, *, as_json=False, identity=None, **fields):
    """Print the signed report. Nothing is sent."""
    identity = identity or _identity(co_dir)
    report = build_report(identity, co_dir=_facts_dir(co_dir), **fields)
    if as_json:
        import json
        console.print_json(json.dumps(report))
        return report
    subject, body = render_email(report)
    console.print(subject, markup=False)
    console.print(body, markup=False)
    return {"subject": subject, "body": body, "report": report}


def handle_node_announce(
    co_dir=None,
    *,
    to=None,
    mailbox="auto",
    dry_run=False,
    prove=False,
    opt_in=False,
    send=None,
    identity=None,
):
    """Send the signed report to this user's own address, or print it with --dry-run."""
    identity = identity or _identity(co_dir)
    secret = _secret_for_announce(_facts_dir(co_dir)) if prove else ""
    report = build_report(
        identity, co_dir=_facts_dir(co_dir), opt_in=opt_in, owner_secret=secret or None,
    )
    subject, body = render_email(report)
    if dry_run:
        console.print(subject, markup=False)
        console.print(body, markup=False)
        console.print("Dry run: nothing sent.", markup=False)
        return {"sent": False, "subject": subject, "body": body, "report": report}
    kind = _mailbox(mailbox)
    recipient = to or _own_address(kind)
    result = (send or _send_for(kind))(recipient, subject, body)
    if not _sent(result):
        detail = result.get("error", result) if isinstance(result, dict) else result
        console.print(f"Node report not sent: {detail}", markup=False)
        raise typer.Exit(1)
    console.print(f"Sent [CO-NODE] report to {recipient} via {kind}.", markup=False)
    return {"sent": True, "to": recipient, "mailbox": kind, "subject": subject, "report": report}


def handle_node_discover(
    co_dir=None,
    *,
    mailbox="auto",
    accept_opt_in=(),
    secret_file=None,
    limit=50,
    fetch=None,
    identity=None,
):
    """Read [CO-NODE] mail and record verified peers. Forged reports are skipped."""
    if limit < 1 or limit > 200:
        raise typer.BadParameter("--limit must be from 1 to 200")
    directory = _trust_dir(co_dir)
    for item in accept_opt_in:
        from ...network.co_node import ADDRESS
        if not ADDRESS.fullmatch(item.lower()):
            console.print(f"{item!r} is not an agent address.", markup=False)
            raise typer.Exit(2)
    identity = identity or _identity(co_dir)
    if fetch is None:
        inbox, sent, kind = _fetch_mailbox(mailbox, limit)
    else:
        inbox, sent = fetch
        kind = mailbox
    try:
        secret = configured_secret(directory, secret_file)
        accepted = {item.lower() for item in accept_opt_in} | load_opt_in(directory)
    except NodeReportError as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(2) from exc
    findings = discover_messages(
        inbox, sent,
        co_dir=directory,
        owner_secret=secret or None,
        accept_opt_in=accepted,
        self_address=identity.get("address"),
    )
    _print_findings(findings, kind, directory)
    return {"mailbox": kind, "findings": findings, "co_dir": directory}


def _identity(co_dir):
    identity = project_identity(co_dir)
    if not identity:
        console.print("No agent identity. Run co init first.", markup=False)
        raise typer.Exit(1)
    return identity


def _facts_dir(co_dir):
    return Path(co_dir) if co_dir is not None else project_co_dir()


def _trust_dir(co_dir) -> Path:
    directory = Path(co_dir) if co_dir is not None else project_co_dir()
    if not directory.is_dir():
        console.print(f"No agent here — {directory} does not exist.", markup=False)
        console.print("Run this from a project, or pass --co-dir or --global.", markup=False)
        raise typer.Exit(1)
    return directory


def _secret_for_announce(co_dir: Path) -> str:
    try:
        secret = configured_secret(co_dir)
    except NodeReportError as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(2) from exc
    if not secret:
        console.print(
            "No shared secret. Write .co/node_secret or set CO_NODE_SECRET, then retry.",
            markup=False,
        )
        raise typer.Exit(2)
    return secret


def _mailbox(kind: str) -> str:
    if kind not in MAILBOXES:
        raise typer.BadParameter("--mailbox must be auto, openonion, gmail, or outlook")
    if kind != "auto":
        return kind
    if os.environ.get("OPENONION_API_KEY") and os.environ.get("AGENT_EMAIL"):
        return "openonion"
    for name in ("gmail", "outlook"):
        try:
            _client(name)
            return name
        except ValueError:
            continue
    return "openonion"


def _client(kind: str):
    if kind == "gmail":
        from ...useful_tools.gmail import Gmail
        return Gmail()
    if kind == "outlook":
        from ...useful_tools.outlook import Outlook
        return Outlook()
    raise ValueError(kind)


def _own_address(kind: str) -> str:
    if kind == "openonion":
        email = os.environ.get("AGENT_EMAIL", "").strip()
        if not email:
            console.print("AGENT_EMAIL is not set. Run co auth, or pass --to.", markup=False)
            raise typer.Exit(1)
        return email
    try:
        client = _client(kind)
    except ValueError as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(1) from exc
    if kind == "gmail":
        return client.get_account_email()
    return client.get_my_email()


def _send_for(kind: str):
    def send(to: str, subject: str, body: str):
        if kind == "openonion":
            from ...useful_tools.send_email import send_email
            return send_email(to, subject, body)
        try:
            client = _client(kind)
        except ValueError as exc:
            return {"success": False, "error": str(exc)}
        confirmation = client.send(to, subject, body)
        return {"success": True, "message_id": confirmation}

    return send


def _sent(result) -> bool:
    if isinstance(result, dict):
        return bool(result.get("success"))
    return bool(result)


def _fetch_mailbox(kind: str, limit: int):
    selected = _mailbox(kind)
    try:
        inbox, sent = _readers[selected](limit)
    except Exception as exc:
        console.print(f"Could not read the {selected} mailbox: {exc}", markup=False)
        raise typer.Exit(1) from exc
    return inbox, sent, selected


def _read_openonion(limit: int):
    from ...useful_tools.get_emails import get_emails, get_sent
    inbox = [_message(item, item.get("message") or item.get("body") or "") for item in get_emails(last=limit)]
    sent = [_message(item, item.get("body") or item.get("message") or "") for item in get_sent(last=limit)]
    return inbox, sent


def _read_gmail(limit: int):
    client = _client("gmail")
    inbox = _search(client, 'subject:"[CO-NODE]" -in:sent', limit)
    sent = _search(client, 'subject:"[CO-NODE]" in:sent', limit)
    return inbox, sent


def _read_outlook(limit: int):
    client = _client("outlook")
    inbox = [_with_body(client, row) for row in client.list_search("[CO-NODE]", max_results=limit)]
    sent = [
        _with_body(client, row)
        for row in client.list_sent(last=limit)
        if "[CO-NODE]" in str(row.get("subject") or "")
    ]
    return inbox, sent


def _search(client, query: str, limit: int):
    return [_with_body(client, row) for row in client.list_search(query, max_results=limit)]


def _with_body(client, row: dict) -> dict:
    rendered = client.get_email_body(row["id"])
    return _message(row, rendered)


def _message(row: dict, body: str) -> dict:
    return {"subject": row.get("subject") or "", "body": body}


_readers = {
    "openonion": _read_openonion,
    "gmail": _read_gmail,
    "outlook": _read_outlook,
}


def _print_findings(findings, kind, directory: Path) -> None:
    if not findings:
        console.print(f"No [CO-NODE] reports in the {kind} mailbox.", markup=False)
        return
    counts = {}
    for finding in findings:
        counts[finding["level"]] = counts.get(finding["level"], 0) + 1
        if finding["address"]:
            line = f"{finding['level']}: {finding['address']} ({finding['reason']})"
        else:
            line = f"{finding['level']}: {finding['reason']}"
        console.print(line, markup=False)
    console.print(
        "Recorded in " + str(directory) + ": "
        + ", ".join(f"{count} {level}" for level, count in sorted(counts.items())),
        markup=False,
    )


def resolve_trust_dir(co_dir, global_):
    """The .co directory trust_target selects, for the CLI flags."""
    return trust_target(co_dir, global_)
