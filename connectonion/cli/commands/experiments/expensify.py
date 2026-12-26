"""Expensify (#4383): e-mail a receipt's picture to Expensify, and list what became of it.

Two documented ways in. Expensify reads a picture that comes to receipts@expensify.com from an address of the user's.
Its integration server exports expenses with the user's own key. Nothing here submits, approves or pays a report.
"""

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, mutation, request

expensify_app = group(
    "expensify",
    "Expensify: send in a receipt and see your expenses.",
    "add mails from your Gmail, so sign in with co auth google; the address has to be one that Expensify knows as "
    "yours. list needs a key from www.expensify.com/tools/integrations: save "
    "EXPENSIFY_USER_ID with co env set, and EXPENSIFY_USER_SECRET with co env set --secret",
    "add ./taxi.jpg --date 2026-12-20 --amount 42.50 --currency AUD",
    writes="add Sends a mail only with --yes. Never submits a report: the user looks at it in Expensify and does that.",
)

SERVER = "https://integrations.expensify.com/Integration-Server/ExpensifyIntegrations"
INBOX = "receipts@expensify.com"
MOST = 18_000_000  # Expensify takes a mail of 25 MB, and a file grows by a third inside a mail
# One JSON object on each line. A corrected value is kept beside the first one, as in Expensify's own example.
TEMPLATE = """<#list reports as report><#list report.transactionList as expense>\
<#if expense.modifiedMerchant?has_content><#assign shop = expense.modifiedMerchant><#else><#assign shop = expense.merchant!""></#if>\
<#if expense.modifiedCreated?has_content><#assign day = expense.modifiedCreated><#else><#assign day = expense.created></#if>\
<#if (expense.modifiedAmount!0) != 0><#assign cents = expense.modifiedAmount><#else><#assign cents = expense.amount></#if>\
{"date": "${day}", "shop": "${shop?json_string}", "cents": ${cents?c}, "currency": "${expense.currency!""}", \
"category": "${(expense.category!"")?json_string}", "comment": "${(expense.comment!"")?json_string}", \
"receipt": ${expense.receiptURL?has_content?string("true", "false")}, "report": "${report.name?json_string}", "state": "${report.status!""}"}
</#list></#list>"""


def _ask(job: dict, **extra) -> str:
    """One job for the integration server. It answers a refusal with HTTP 200 and a responseCode of its own."""
    keys = {"partnerUserID": key("EXPENSIFY_USER_ID"), "partnerUserSecret": key("EXPENSIFY_USER_SECRET")}
    text = request(SERVER, method="POST", raw=True, timeout=120,
                   form={"requestJobDescription": json.dumps({**job, "credentials": keys}), **extra})
    if text.lstrip().startswith("{") and "responseCode" in text.split("\n")[0]:
        refusal = json.loads(text)
        said = str(refusal.get("responseMessage"))[:200].replace(keys["partnerUserSecret"], "[redacted]")
        raise ExperimentError(f"Expensify refused (code {refusal.get('responseCode')}): {said}. Next: co expensify --help")
    return text


def _expenses(since: date) -> list:
    """Expenses from this day on. Expensify can only leave out whole reports, by the day each was begun, and a report
    begun on the 1st holds the taxi of the 20th. So it is asked for older reports too, and the days are compared here."""
    begun = max(since - timedelta(days=92), date.today() - timedelta(days=364))
    name = _ask({
        "type": "file", "onReceive": {"immediateResponse": ["returnRandomFileName"]},
        "inputSettings": {"type": "combinedReportData", "reportState": "OPEN,SUBMITTED,APPROVED,REIMBURSED,ARCHIVED",
                          "filters": {"startDate": begun.isoformat()}},
        "outputSettings": {"fileExtension": "txt"}}, template=TEMPLATE).strip()
    lines = _ask({"type": "download", "fileName": name, "fileSystem": "integrationServer"}).splitlines()
    try:
        found = [json.loads(line) for line in lines if line.strip()]
    except ValueError:
        raise ExperimentError("Expensify sent a list that cannot be read. Next: co expensify list --since <a later day>") from None
    return sorted((one for one in found if one["date"] >= since.isoformat()), key=lambda one: one["date"], reverse=True)


@expensify_app.command("list", epilog="Example: co expensify list --since 2026-12-01")
def list_(
    since: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], help="First day; 30 days ago when left out"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=500, help="Most expenses to show"),
):
    """List the expenses on your reports, newest first, with the shop, date and amount that Expensify holds. Read-only."""
    first = since.date() if since else date.today() - timedelta(days=30)
    if (date.today() - first).days > 364:
        raise ExperimentError("Expensify exports one year at most. Next: --since with a later day")
    found = _expenses(first)
    shown = [{**{name: value for name, value in one.items() if name != "cents"}, "amount": f"{one['cents'] / 100:.2f}"}
             for one in found[:limit]]
    emit({"expenses": shown, "found": len(found), "since": first.isoformat(),
          "note": "An expense that is on no report yet may be missing here. The user finds it in Expensify."})


def _sent_file() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "expensify-sent.json"


def _sent() -> dict:
    """Pictures already mailed from this computer, by fingerprint: Expensify cannot list one that is on no report."""
    path = _sent_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _receipt(path: str) -> tuple[Path, str]:
    """The file and its fingerprint, when it is one that Expensify can read."""
    from PIL import Image, UnidentifiedImageError

    file = Path(path).expanduser()
    if not file.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    content = file.read_bytes()
    if len(content) > MOST:
        raise ExperimentError(f"{path} is larger than 18 MB, too much for a mail to Expensify. Next: save a smaller copy")
    if not content.startswith(b"%PDF-"):
        try:
            with Image.open(file) as picture:
                kind, size = picture.format, picture.size
        except (UnidentifiedImageError, OSError):
            kind, size = None, (0, 0)
        if kind not in ("JPEG", "PNG", "GIF", "TIFF"):
            raise ExperimentError(f"{path} is not a JPG, PNG, GIF, TIFF or PDF. An iPhone's HEIC photo has to become a JPG "
                                  "first, on a Mac with: sips -s format jpeg IMG.heic --out IMG.jpg. Next: use that file")
        if min(size) < 160:
            raise ExperimentError(f"{path} is {size[0]} x {size[1]} pixels; Expensify needs at least 160 x 160. Next: use "
                                  "the original photo")
    return file, hashlib.sha256(content).hexdigest()


def _same(fingerprint: str, day: Optional[date], cents: Optional[int]) -> list:
    """Why this receipt may be in Expensify already. Same day and same amount is Expensify's own rule for it."""
    sent = _sent().get(fingerprint)
    found = [f"This file was mailed to Expensify on {sent['mailed'][:10]}."] if sent else []
    if day and cents:
        found += [f"Expensify has {one['shop'] or 'an expense'} on {one['date']} for the same amount."
                  for one in _expenses(day) if one["date"] == day.isoformat() and abs(one["cents"]) == cents]
    return found


def _mail(path: Path) -> None:
    """A lost answer does not prove that the mail stayed here, so an error points to co gmail sent."""
    from ..gmail_commands import _gmail
    from ..google_errors import google_errors

    google_errors("co gmail sent")(_gmail(send=True).send)(INBOX, "Receipt", "", attachments=[str(path)])


@expensify_app.command("add", epilog='Example: co expensify add ./taxi.jpg --date 2026-12-20 --amount 42.50 --currency AUD --yes')
def add(
    file: str = typer.Argument(..., help="The receipt: JPG, PNG, GIF, TIFF or PDF"),
    day: Optional[datetime] = typer.Option(None, "--date", formats=["%Y-%m-%d"], help="The date you read on the receipt"),
    amount: Optional[float] = typer.Option(None, min=0.01, help="The total you read on it"),
    currency: Optional[str] = typer.Option(None, help="Its currency, such as AUD"),
    note: Optional[str] = typer.Option(None, help="What it was for; Expensify drops notes in mails, so the user types it in"),
    again: bool = typer.Option(False, "--again", help="Send it although it looks like one that is there already"),
    yes: bool = typer.Option(False, help="Send it; otherwise preview"),
):
    """Sends the picture to Expensify by mail, with --yes. Expensify reads it and makes the expense. co never submits it."""
    path, fingerprint = _receipt(file)
    read = {"date": day.date().isoformat() if day else None, "amount": amount, "currency": currency}
    unclear = [name for name, value in read.items() if value is None]
    from ....environment import load_environment, setting
    from ....provider_credentials import resolve_provider_credentials

    load_environment()
    can_look = bool(setting("EXPENSIFY_USER_ID") and setting("EXPENSIFY_USER_SECRET"))
    same = _same(fingerprint, day.date() if day and can_look else None, round(amount * 100) if amount else None)
    if same and not again:
        raise ExperimentError(" ".join(same) + " Next: leave it, or repeat the command with --again if it is another purchase")
    target = {"file": str(path), "to": INBOX, "from": resolve_provider_credentials("google").get("EMAIL"), "you_read": read, "unclear": unclear, "same": same,
              "looked_in_expensify": can_look and not {"date", "amount"} & set(unclear)}
    told = ("Expensify takes mail only from an address that it knows as the user's. It reads the shop, date and amount "
            "by itself, so compare them later with co expensify list. What you cannot read, it may misread too: ask the "
            "user for a better photo, and never guess.")
    if mutation(yes, "Mail this receipt to Expensify", {}, target, told):
        _mail(path)
        _sent_file().parent.mkdir(parents=True, exist_ok=True)
        _sent_file().write_text(json.dumps({**_sent(), fingerprint: {"mailed": datetime.now(timezone.utc).isoformat()}}),
                                encoding="utf-8")
        emit({"mailed": str(path), "to": INBOX, "you_read": read,
              "for_the_user": [f"Type this note into the expense: {note}"] * bool(note) + ["Look at the report and submit it."]})
