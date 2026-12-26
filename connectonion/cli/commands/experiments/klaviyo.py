"""Klaviyo (#4378): read segments and campaign results, and leave a written mail as a draft. Nothing here can send one."""

from typing import Optional
from urllib.parse import parse_qs, urlparse

import typer

from .api import ExperimentError, emit, group, key, mutation, request, segment as path_part, text_file

klaviyo_app = group(
    "klaviyo",
    "Klaviyo: see segments and results, and leave a mail as a draft campaign.",
    "create a private API key at https://www.klaviyo.com/settings/account/api-keys with read access to Accounts, "
    "Campaigns, Metrics and Segments and, for draft, full access to Campaigns and Templates. Save it with "
    "co env set KLAVIYO_API_KEY <key> --secret",
    "segments",
)

API = "https://a.klaviyo.com/api"
REVISION = "2026-10-15"
TOTALS = ["recipients", "delivered", "opens_unique", "open_rate", "clicks_unique", "click_rate", "bounced",
          "unsubscribe_uniques", "spam_complaints"]
ORDERS = ["conversion_uniques", "conversion_value"]


def _klaviyo(path: str, body: dict = None, **params):
    headers = {"Authorization": f"Klaviyo-API-Key {key('KLAVIYO_API_KEY')}", "revision": REVISION,
               "Accept": "application/vnd.api+json"}
    try:
        return request(f"{API}/{path}", method="POST" if body else "GET", body=body, params=params, headers=headers)
    except ExperimentError as error:
        if error.status == 401:
            raise ExperimentError("Klaviyo did not accept the key. It has to be a private key, which starts with pk_. "
                                  "Next: co env set KLAVIYO_API_KEY <key> --secret", 401) from None
        raise


def _pages(path: str, limit: int, **params) -> list:
    """The first limit items. Klaviyo gives at most 10 segments at a time and a cursor inside a link."""
    found, cursor = [], None
    while True:
        answer = _klaviyo(path, **params, **({"page[cursor]": cursor} if cursor else {}))
        found += answer["data"]
        following = (answer.get("links") or {}).get("next")
        if not following or len(found) >= limit:
            return found[:limit]
        cursor = parse_qs(urlparse(following).query)["page[cursor]"][0]


def _order_metric() -> tuple:
    """(the metric a report has to name, whether it counts orders). A shop has one called Placed Order."""
    metrics = _pages("metrics", 1000)
    if not metrics:
        raise ExperimentError("This Klaviyo account has no metrics yet, so it has no results to read. "
                              "Next: co klaviyo segments")
    orders = next((one for one in metrics if one["attributes"]["name"] == "Placed Order"), None)
    return (orders or metrics[0])["id"], bool(orders)


@klaviyo_app.command("segments", epilog="Example: co klaviyo segments --limit 20")
def segments(limit: int = typer.Option(50, "--limit", "-n", min=1, max=500, help="How many, last changed first")):
    """List segments with their IDs, last changed first. co klaviyo draft shows how many people one holds. Read-only."""
    found = _pages("segments", limit, sort="-updated")
    emit([{"id": one["id"], "name": one["attributes"]["name"], "updated": one["attributes"]["updated"],
           "active": one["attributes"]["is_active"]} for one in found])


@klaviyo_app.command("report", epilog="Example: co klaviyo report --last 5")
def report(last: int = typer.Option(5, min=1, max=50, help="How many campaigns, newest first")):
    """Read how the newest email campaigns of the past year did: delivered, opened, clicked, unsubscribed, orders. Totals, no names. Read-only."""
    metric, orders = _order_metric()
    body = {"data": {"type": "campaign-values-report", "attributes": {
        "statistics": TOTALS + (ORDERS if orders else []), "timeframe": {"key": "last_365_days"},
        "conversion_metric_id": metric, "filter": 'equals(send_channel,"email")'}}}
    results = _klaviyo("campaign-values-reports", body)["data"]["attributes"]["results"]
    ids = {one["groupings"]["campaign_id"] for one in results}
    newest = [one for one in _pages("campaigns", 1000, sort="-created_at") if one["id"] in ids][:last]
    emit({"campaigns": [{"id": one["id"], "name": one["attributes"]["definition"]["name"],
                         "created": one["attributes"]["created_at"],
                         "results": [row["statistics"] for row in results if row["groupings"]["campaign_id"] == one["id"]]}
                        for one in newest],
          "note": "Rates are fractions: 0.25 is 25%. " + (
              "conversion_uniques is people who ordered and conversion_value the money, in the account's currency, that "
              "Klaviyo credits to the mail." if orders else "This account has no Placed Order metric, so orders are left out.")})


def _readers(segment: str) -> dict:
    try:
        answer = _klaviyo("segments/" + path_part(segment), **{"additional-fields[segment]": "profile_count"})
    except ExperimentError as error:
        if error.status == 404:
            raise ExperimentError(f"Klaviyo has no segment {segment}. Next: co klaviyo segments", 404) from None
        raise
    return answer["data"]["attributes"]


def _campaign(name: str, segment_id: str, details: dict) -> dict:
    return {"data": {"type": "campaign", "attributes": {
        "definition": {"name": name},
        "audiences": [{"temporary_id": "readers", "included": [segment_id]}],
        "messages": [{"audience_temporary_id": "readers", "name": name,
                      "variations": [{"definition": {"name": name, "details": {"channel": "email", **details}}}]}]}}}


@klaviyo_app.command("draft", epilog='Example: co klaviyo draft --segment Vw8TqR --subject "Back in stock" --input-file mail.html --yes')
def draft(
    segment: str = typer.Option(..., help="Segment ID from co klaviyo segments"),
    subject: str = typer.Option(..., help="Subject line, also the campaign's name"),
    input_file: str = typer.Option(..., help="The mail as an HTML file; - reads stdin"),
    preview_text: Optional[str] = typer.Option(None, help="The line that inboxes show after the subject"),
    yes: bool = typer.Option(False, help="Create the draft; otherwise preview"),
):
    """Leave a mail in Klaviyo as an unsent campaign for one segment, and print its link. Creates it only with --yes. co cannot send it: a person does that in Klaviyo."""
    html = text_file(input_file)
    if "<" not in html or not subject.strip():
        raise ExperimentError("A campaign needs a subject and an HTML mail; a plain text or Markdown file would arrive as "
                              "one block. Next: co klaviyo draft --help")
    readers = _readers(segment)
    sender = _klaviyo("accounts")["data"][0]["attributes"]["contact_information"]
    details = {"subject": subject, "from_label": sender["default_sender_name"], "from_email": sender["default_sender_email"],
               **({"preview_text": preview_text} if preview_text else {})}
    if not mutation(yes, "Create an unsent Klaviyo campaign", {**details, "html_characters": len(html)},
                    target={"segment": readers["name"], "people_in_it": readers["profile_count"]},
                    note="Nobody gets mail from this. It adds a template and a draft, which can be deleted in Klaviyo."):
        return
    template = _klaviyo("templates", {"data": {"type": "template", "attributes": {
        "name": subject, "editor_type": "CODE", "html": html}}})["data"]["id"]
    try:
        made = _klaviyo("campaigns", _campaign(subject, segment, {**details, "template_id": template}))["data"]["id"]
    except ExperimentError as error:
        raise ExperimentError(f"The mail is in Klaviyo as template {template}, but its campaign was not made. {error}",
                              error.status) from None
    emit({"draft": made, "sent": False, "open": f"https://www.klaviyo.com/campaign/{made}/wizard"})
