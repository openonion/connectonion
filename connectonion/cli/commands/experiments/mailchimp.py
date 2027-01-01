"""Mailchimp (#4207) through its official mcapi program: draft, test and send one campaign to an audience that exists."""

import hashlib
import json
import os
import shutil
import subprocess
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation, text_file

mailchimp_app = group(
    "mailchimp",
    "Mailchimp: draft a campaign, test it on yourself, send it, and read opens and clicks.",
    "install Mailchimp's own program mcapi from https://github.com/mailchimp/mailchimp-marketing-cli and save an API "
    "key with co env set MCAPI_TOKEN <key> --secret",
    "audiences",
)

CAMPAIGN = typer.Argument(..., help="Campaign ID from co mailchimp campaigns")
SECONDS = 60


def _mcapi(*args: str, body: dict = None):
    """One mcapi call. Its own retries are off, because a lost answer to a send must not become a second send."""
    from ....environment import load_environment, setting

    program = shutil.which("mcapi")
    if not program:
        raise ExperimentError("mcapi, Mailchimp's own program, is not installed. Next: follow "
                              "https://github.com/mailchimp/mailchimp-marketing-cli#installation")
    load_environment()
    token = setting("MCAPI_TOKEN")
    command = [program, *args, "--format", "json", "--no-retry", *(["--json", "-"] if body else [])]
    try:
        result = subprocess.run(command, input=json.dumps(body) if body else "", capture_output=True, encoding="utf-8",
                                timeout=SECONDS, env={**os.environ, **({"MCAPI_TOKEN": token} if token else {})})
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"Mailchimp gave no answer in {SECONDS} seconds, and a change may have gone through. "
                              "Next: co mailchimp campaigns") from None
    if result.returncode:
        raise _refusal(result.stdout, result.stderr)
    return json.loads(result.stdout) if result.stdout.strip() else {}


def _refusal(output: str, stderr: str) -> ExperimentError:
    try:
        error = json.loads(output)["error"]
    except (ValueError, KeyError):
        return ExperimentError(f"mcapi failed: {(stderr or output).strip()[:300]}\nNext: mcapi --version (0.1.0 or later)")
    status, said = error.get("code"), error.get("message", "")
    fields = [f"{one.get('field')}: {one.get('message')}" for one in (error.get("details") or {}).get("errors") or []]
    said = " ".join([said, *fields])
    if status == 401:
        return ExperimentError(f"Mailchimp did not accept the API key: {said}\n"
                               "Next: co env set MCAPI_TOKEN <key> --secret", status)
    if error.get("reason") == "networkError":
        return ExperimentError(f"The connection to Mailchimp broke, and a change may have gone through: {said}\n"
                               "Next: co mailchimp campaigns")
    return ExperimentError(f"Mailchimp said: {said}\nNext: co mailchimp campaigns", status)


def _row(campaign: dict) -> dict:
    to, settings = campaign["recipients"], campaign["settings"]
    return {"id": campaign["id"], "status": campaign["status"], "type": campaign["type"],
            "subject": settings.get("subject_line"), "audience": to.get("list_name"),
            "segment": to.get("segment_text") or None, "people": to.get("recipient_count"),
            "from": f"{settings.get('from_name')} <{settings.get('reply_to')}>",
            "emails_sent": campaign.get("emails_sent"), "send_time": campaign.get("send_time") or None}


def _unsent(campaign_id: str) -> dict:
    campaign = _mcapi("campaigns", "get", "--campaign-id", campaign_id)
    if campaign["status"] != "save" or campaign["type"] not in ("regular", "plaintext"):
        raise ExperimentError(f"{campaign_id} is a {campaign['type']} campaign with status {campaign['status']}. Only an "
                              "unsent regular campaign works here. Next: co mailchimp campaigns --status save")
    return campaign


def _mark(campaign: dict) -> str:
    """Changes when what the reader sees changes: the content, the subject, the sender."""
    content = _mcapi("campaigns", "get-content", "--campaign-id", campaign["id"])
    seen = [content.get("html"), content.get("plain_text"),
            *(campaign["settings"].get(name) for name in ("subject_line", "preview_text", "from_name", "reply_to"))]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()


def _tests():
    """Mailchimp does not say whether a campaign had a test email, so co keeps its own note of each one it sent."""
    from ....environment import global_config_dir

    path = global_config_dir() / "mailchimp-tests.json"
    return path, json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


@mailchimp_app.command("audiences", epilog="Example: co mailchimp audiences")
def audiences(limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="How many audiences")):
    """List your audiences with the number of subscribed people and the default sender. Read-only."""
    found = _mcapi("lists", "list", "--count", str(limit))["lists"]
    emit([{"id": one["id"], "name": one["name"], "people": one["stats"]["member_count"],
           "from": f"{one['campaign_defaults']['from_name']} <{one['campaign_defaults']['from_email']}>"} for one in found])


@mailchimp_app.command("campaigns", epilog="Example: co mailchimp campaigns --status sent -n 5")
def campaigns(
    status: Optional[str] = typer.Option(None, help="Only save (drafts), schedule, sending, sent or paused"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=1000, help="How many, newest first"),
):
    """List campaigns, newest first, with status, subject, audience and how many people it reaches. Read-only."""
    if status and status not in ("save", "schedule", "sending", "sent", "paused"):
        raise ExperimentError(f"--status {status} is unknown. Next: co mailchimp campaigns --status save")
    found = _mcapi("campaigns", "list", "--count", str(limit), "--sort-field", "create_time", "--sort-dir", "DESC",
                   *(["--status", status] if status else []))
    emit([_row(one) for one in found["campaigns"]])


@mailchimp_app.command("draft", epilog='Example: co mailchimp draft --audience a1b2c3d4e5 --subject "January news" '
                                       '--input-file news.html --yes')
def draft(
    audience: str = typer.Option(..., help="Audience ID from co mailchimp audiences"),
    subject: str = typer.Option(..., help="Subject line"),
    input_file: str = typer.Option(..., help="The mail as an HTML file; - reads stdin"),
    preview_text: Optional[str] = typer.Option(None, help="The line that inboxes show after the subject"),
    yes: bool = typer.Option(False, help="Create the draft; otherwise preview"),
):
    """Make an unsent campaign for one audience from an HTML file, using that audience's default sender. Creates it only with --yes and sends nothing."""
    html = text_file(input_file)
    if "<" not in html or not subject.strip():
        raise ExperimentError("A campaign needs a subject and an HTML mail; a plain text or Markdown file would arrive as "
                              "one block. Next: co mailchimp draft --help")
    to = _mcapi("lists", "get", "--list-id", audience)
    sender = to["campaign_defaults"]
    body = {"type": "regular", "recipients": {"list_id": audience},
            "settings": {"subject_line": subject, "from_name": sender["from_name"], "reply_to": sender["from_email"],
                         **({"preview_text": preview_text} if preview_text else {})}}
    if not mutation(yes, "Create an unsent Mailchimp campaign", {**body, "html_characters": len(html)},
                    target={"audience": to["name"], "people": to["stats"]["member_count"]},
                    note="Nobody gets mail from this. The draft can be edited or deleted in Mailchimp."):
        return
    campaign = _mcapi("campaigns", "create", body=body)
    try:
        _mcapi("campaigns", "upsert-content", "--campaign-id", campaign["id"], body={"html": html})
    except ExperimentError as error:
        raise ExperimentError(f"Draft {campaign['id']} exists but is empty: its content was not saved. {error}") from None
    emit({"draft": campaign["id"], "sent": False, "next": f"co mailchimp test {campaign['id']} <your own address> --yes"})


@mailchimp_app.command("test", epilog="Example: co mailchimp test c0123abcde you@example.com --yes")
def test_email(
    campaign_id: str = CAMPAIGN,
    address: str = typer.Argument(..., help="Your own address, or your user's"),
    yes: bool = typer.Option(False, help="Send the test email; otherwise preview"),
):
    """Mail an unsent campaign to one address to look at it. Sends that one email only with --yes; the audience gets nothing."""
    if address.count("@") != 1 or not all(address.split("@")) or any(bad in address for bad in " ,;"):
        raise ExperimentError(f"{address} is not one email address. Next: co mailchimp test --help")
    campaign = _unsent(campaign_id)
    body = {"test_emails": [address], "send_type": "plaintext" if campaign["type"] == "plaintext" else "html"}
    if not mutation(yes, "Send one test email", body, target=_row(campaign),
                    note="Only this address gets it. co mailchimp send accepts the campaign afterwards, until its content, "
                         "subject or sender changes."):
        return
    mark = _mark(campaign)
    _mcapi("campaigns", "create-action-test", "--campaign-id", campaign_id, body=body)
    path, notes = _tests()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**notes, campaign_id: {"mark": mark, "to": address}}), encoding="utf-8")
    emit({"tested": campaign_id, "to": address, "next": f"Look at the mail, then: co mailchimp send {campaign_id}"})


@mailchimp_app.command("send", epilog="Example: co mailchimp send c0123abcde  |  co mailchimp send c0123abcde --yes")
def send(campaign_id: str = CAMPAIGN, yes: bool = typer.Option(False, help="Send to everybody; otherwise preview")):
    """Show the subject, the audience and how many people would get a campaign. Sends it to all of them only with --yes, at once, and that cannot be called back. Needs a test email first."""
    campaign = _unsent(campaign_id)
    tested = _tests()[1].get(campaign_id)
    if not tested or tested["mark"] != _mark(campaign):
        why = "changed after its last test email" if tested else "has had no test email from co"
        raise ExperimentError(f"{campaign_id} {why}, so nothing was sent. "
                              f"Next: co mailchimp test {campaign_id} <your own address> --yes")
    checklist = _mcapi("campaigns", "list-send-checklist", "--campaign-id", campaign_id)
    if not checklist["is_ready"]:
        errors = " ".join(one["details"] for one in checklist["items"] if one["type"] == "error")
        raise ExperimentError(f"Mailchimp says {campaign_id} is not ready: {errors} Next: fix it in Mailchimp")
    row = _row(campaign)
    if not mutation(yes, f"Send this campaign to {row['people']} people now", {"campaign_id": campaign_id},
                    target={**row, "test_email_went_to": tested["to"]},
                    note=f"Real mail to {row['people']} people, all at once. It cannot be called back or corrected. "
                         "Check the test email, the audience and this number, and judge whether your user should see them first."):
        return
    _mcapi("campaigns", "create-action-send", "--campaign-id", campaign_id)
    emit({"sent": campaign_id, "people": row["people"], "next": f"co mailchimp report {campaign_id}"})


@mailchimp_app.command("report", epilog="Example: co mailchimp report c0123abcde")
def report(campaign_id: str = CAMPAIGN):
    """Read how a sent campaign did: sent, opened, clicked, bounced and unsubscribed, as totals without names. Read-only."""
    try:
        found = _mcapi("reports", "get", "--campaign-id", campaign_id)
    except ExperimentError as error:
        if error.status != 404:
            raise
        raise ExperimentError(f"No report for {campaign_id}: only a sent campaign has one. "
                              "Next: co mailchimp campaigns --status sent", 404) from None
    emit({"id": campaign_id, "subject": found["subject_line"], "audience": found["list_name"], "send_time": found["send_time"],
          **{name: found[name] for name in ("emails_sent", "unsubscribed", "opens", "clicks", "bounces")},
          "note": "open_rate and click_rate are fractions: 0.25 is 25%. Some mail programs open every mail by "
                  "themselves; where Mailchimp gives a proxy_excluded number, it leaves those out."})
