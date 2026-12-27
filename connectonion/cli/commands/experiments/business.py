"""Small CRM, billing, issue-tracker and support API experiments."""

import json
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

import httpx
import typer

from .api import ExperimentError, emit, group, hosted, json_file, key, mutation, request, segment, text_file

hubspot_app = group(
    "hubspot",
    "HubSpot: search, read and update contacts and deals, and add notes.",
    "save HUBSPOT_TOKEN with co env set --secret",
    "contacts",
)
stripe_app = group(
    "stripe",
    "Stripe: read customers, invoices and subscriptions.",
    "save STRIPE_API_KEY with co env set --secret; a restricted read key is enough",
    "invoices",
)
confluence_app = group(
    "confluence",
    "Confluence Cloud: search, read, create and update pages.",
    "the same JIRA_URL, JIRA_EMAIL and JIRA_API_TOKEN as co jira",
    "spaces",
)
zendesk_app = group(
    "zendesk", "Zendesk: search and read tickets, reply, and change a ticket's status.", "save ZENDESK_URL, ZENDESK_EMAIL and ZENDESK_TOKEN", "tickets"
)


def hubspot(path: str, **kwargs):
    return request("https://api.hubapi.com/" + path, token=key("HUBSPOT_TOKEN"), **kwargs)


def atlassian(path: str, **kwargs):
    return request(
        hosted("JIRA_URL", "atlassian.net") + path,
        auth=httpx.BasicAuth(key("JIRA_EMAIL"), key("JIRA_API_TOKEN")),
        **kwargs,
    )


def zendesk(path: str, **kwargs):
    return request(
        hosted("ZENDESK_URL", "zendesk.com") + "/api/v2/" + path,
        auth=httpx.BasicAuth(key("ZENDESK_EMAIL") + "/token", key("ZENDESK_TOKEN")),
        **kwargs,
    )


@hubspot_app.command("contacts", epilog="Example: co hubspot contacts")
def contacts(after: Optional[str] = typer.Option(None, help="paging.next.after from the previous response")):
    """Read one page of CRM contacts, including paging data. Read-only."""
    emit(
        hubspot(
            "crm/v3/objects/contacts",
            params={"limit": 100, "after": after, "properties": "email,firstname,lastname,company"},
        )
    )


@hubspot_app.command("contact", epilog="Example: co hubspot contact <contact-id>")
def contact(identifier: str = typer.Argument(..., help="HubSpot contact ID")):
    """Read a contact by ID. Read-only."""
    emit(hubspot(f"crm/v3/objects/contacts/{segment(identifier)}"))


@hubspot_app.command("deals", epilog="Example: co hubspot deals")
def deals(after: Optional[str] = typer.Option(None, help="paging.next.after from the previous response")):
    """Read one page of deals, including paging data. Read-only."""
    emit(
        hubspot(
            "crm/v3/objects/deals",
            params={"limit": 100, "after": after, "properties": "dealname,dealstage,amount,closedate"},
        )
    )


@hubspot_app.command("create", epilog="Example: co hubspot create --input-file contact.json --yes")
def contact_create(
    input_file: str = typer.Option(..., help="Contact JSON body with properties; - reads stdin"),
    yes: bool = typer.Option(False, help="Create a contact; otherwise preview"),
):
    """Creates a contact using HubSpot's official JSON body only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Create HubSpot contact", body):
        emit(hubspot("crm/v3/objects/contacts", method="POST", body=body))


class Record(str, Enum):
    contacts = "contacts"
    deals = "deals"


SHOWN = {"contacts": ["email", "firstname", "lastname", "company"],
         "deals": ["dealname", "dealstage", "amount", "closedate"]}
NOTE_TO = {"contacts": 202, "deals": 214}   # HubSpot's own association type IDs


@hubspot_app.command("search", epilog='Example: co hubspot search contacts "ada@example.com"')
def record_search(
    kind: Record = typer.Argument(..., help="What to search"),
    words: str = typer.Argument(..., help="A name, email address or other text on the record"),
    limit: int = typer.Option(20, min=1, max=200, help="Matches per page"),
    after: Optional[str] = typer.Option(None, help="paging.next.after from the previous response"),
):
    """Find contacts or deals. A record changed moments ago can take a while to appear. Read-only."""
    body = {"query": words, "limit": limit, "properties": SHOWN[kind.value], **({"after": after} if after else {})}
    emit(hubspot(f"crm/v3/objects/{kind.value}/search", method="POST", body=body))


def _property(text: str) -> tuple:
    name, equals, value = text.partition("=")
    if not name or not equals:
        raise ExperimentError(f"--set needs NAME=VALUE, not {text!r}. Nothing was changed.\n"
                              "Next: co hubspot update --help")
    return name, value


@hubspot_app.command("update", epilog="Example: co hubspot update deals <deal-id> --set amount=1200 --yes")
def record_update(
    kind: Record = typer.Argument(..., help="contacts or deals"),
    identifier: str = typer.Argument(..., help="Record ID from search"),
    changes: List[str] = typer.Option(..., "--set", metavar="NAME=VALUE",
                                      help="A HubSpot property name and its new value; repeat for more. "
                                           "An empty value clears the property"),
    yes: bool = typer.Option(False, help="Change the record; otherwise preview"),
):
    """Changes properties of one contact or deal only with --yes."""
    body = {"properties": dict(_property(change) for change in changes)}
    if mutation(yes, f"Update HubSpot {kind.value}", body, {kind.value: identifier}):
        emit(hubspot(f"crm/v3/objects/{kind.value}/{segment(identifier)}", method="PATCH", body=body))


@hubspot_app.command("note", epilog='Example: co hubspot note contacts <contact-id> "Asked for a quote" --yes')
def record_note(
    kind: Record = typer.Argument(..., help="contacts or deals"),
    identifier: str = typer.Argument(..., help="Record ID from search"),
    text: str = typer.Argument(..., help="Note text"),
    yes: bool = typer.Option(False, help="Add the note; otherwise preview"),
):
    """Creates a note on one contact's or deal's timeline, dated now, only with --yes."""
    body = {
        "properties": {"hs_timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "hs_note_body": text},
        "associations": [{"to": {"id": identifier}, "types": [
            {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTE_TO[kind.value]}]}],
    }
    if mutation(yes, "Add HubSpot note", body, {kind.value: identifier}):
        emit(hubspot("crm/v3/objects/notes", method="POST", body=body))


def register_stripe_list(kind: str):
    @stripe_app.command(kind, epilog=f"Example: co stripe {kind} --limit 10")
    def listing(
        limit: int = typer.Option(20, min=1, max=100, help="Page size"),
        after: Optional[str] = typer.Option(None, help="Last object ID from the previous page; starting_after"),
    ):
        """Read a Stripe object page; use has_more and after to continue. Read-only."""
        emit(
            request(
                "https://api.stripe.com/v1/" + kind,
                token=key("STRIPE_API_KEY"),
                params={"limit": limit, "starting_after": after},
            )
        )


for _kind in ("customers", "invoices", "subscriptions"):
    register_stripe_list(_kind)


@confluence_app.command("spaces", epilog="Example: co confluence spaces")
def spaces(cursor: Optional[str] = typer.Option(None, help="cursor from the previous _links.next URL")):
    """Read a page of Confluence spaces. Read-only."""
    emit(atlassian("/wiki/api/v2/spaces", params={"limit": 100, "cursor": cursor}))


@confluence_app.command("pages", epilog="Example: co confluence pages <space-id>")
def pages(
    space: str = typer.Argument(..., help="Space ID from spaces"),
    cursor: Optional[str] = typer.Option(None, help="cursor from the previous _links.next URL"),
):
    """Read a page of space pages. Read-only."""
    emit(atlassian(f"/wiki/api/v2/spaces/{segment(space)}/pages", params={"limit": 100, "cursor": cursor}))


@confluence_app.command("search", epilog='Example: co confluence search "travel policy" --space HR')
def page_search(
    words: str = typer.Argument(..., help="Words in the page title or text"),
    space: Optional[str] = typer.Option(None, help="Search only the space with this key, such as HR"),
    cursor: Optional[str] = typer.Option(None, help="cursor from the previous _links.next URL"),
):
    """Find pages by their words; content.id in a result is the page ID. Read-only."""
    # json.dumps, so a quote in the words cannot end the text and change the query.
    cql = f"type = page AND text ~ {json.dumps(words, ensure_ascii=False)}"
    if space:
        cql += f" AND space = {json.dumps(space, ensure_ascii=False)}"
    emit(atlassian("/wiki/rest/api/search", params={"cql": cql, "limit": 25, "cursor": cursor}))


@confluence_app.command("read", epilog="Example: co confluence read <page-id>")
def page_read(page: str = typer.Argument(..., help="Page ID from pages")):
    """Read a page including its storage-format HTML body. Read-only."""
    emit(atlassian(f"/wiki/api/v2/pages/{segment(page)}", params={"body-format": "storage"}))


@confluence_app.command(
    "create", epilog='Example: co confluence create <space-id> "Report" --input-file report.html --yes'
)
def page_create(
    space: str = typer.Argument(..., help="Space ID"),
    title: str = typer.Argument(..., help="Page title"),
    input_file: str = typer.Option(..., help="Confluence storage-format HTML file; - reads stdin"),
    yes: bool = typer.Option(False, help="Publish a page; otherwise preview"),
):
    """Publishes a Confluence page in the space only with --yes."""
    body = {
        "spaceId": space,
        "status": "current",
        "title": title,
        "body": {"representation": "storage", "value": text_file(input_file)},
    }
    if mutation(yes, "Create Confluence page", body):
        emit(atlassian("/wiki/api/v2/pages", method="POST", body=body))


@confluence_app.command(
    "update", epilog="Example: co confluence update <page-id> --input-file report.html --version 4 --yes"
)
def page_update(
    page: str = typer.Argument(..., help="Page ID"),
    input_file: str = typer.Option(..., help="Confluence storage-format HTML for the whole page; - reads stdin"),
    version: int = typer.Option(..., min=1, help="version.number from the read your text is based on"),
    title: Optional[str] = typer.Option(None, help="New title; omitted keeps the title"),
    yes: bool = typer.Option(False, help="Replace the page's text; otherwise preview"),
):
    """Changes a page's whole text only with --yes, and only if nobody has edited it since that version."""
    body = {"id": page, "status": "current", "version": {"number": version + 1},
            "body": {"representation": "storage", "value": text_file(input_file)}, **({"title": title} if title else {})}
    if not mutation(yes, "Update Confluence page", body, {"page": page}):
        return
    path = f"/wiki/api/v2/pages/{segment(page)}"
    now = atlassian(path)
    if now["version"]["number"] != version:
        raise ExperimentError(f"The page is at version {now['version']['number']}, not {version}: somebody edited it. "
                              f"Nothing was changed.\nNext: co confluence read {segment(page)}")
    emit(atlassian(path, method="PUT", body={"title": now["title"], **body}))


@zendesk_app.command("tickets", epilog="Example: co zendesk tickets")
def tickets(after: Optional[str] = typer.Option(None, help="meta.after_cursor from the previous page")):
    """Read a page of tickets using cursor pagination. Read-only."""
    emit(zendesk("tickets.json", params={"page[size]": 100, "page[after]": after}))


@zendesk_app.command("search", epilog='Example: co zendesk search "refund status:open"')
def ticket_search(
    words: str = typer.Argument(..., help="Words, or Zendesk search terms such as status:open requester:ada@example.com"),
    page: int = typer.Option(1, min=1, max=10, help="Page number while next_page is set; Zendesk stops at 1000 results"),
):
    """Find tickets, newest change first. A new ticket can take a few minutes to appear. Read-only."""
    emit(zendesk("search.json", params={"query": f"type:ticket {words}", "sort_by": "updated_at", "sort_order": "desc",
                                        "page": page}))


class Status(str, Enum):
    open = "open"
    pending = "pending"
    hold = "hold"
    solved = "solved"


@zendesk_app.command("status", epilog="Example: co zendesk status <ticket-id> solved --yes")
def ticket_status(
    ticket: str = typer.Argument(..., help="Ticket ID"),
    status: Status = typer.Argument(..., help="New status"),
    yes: bool = typer.Option(False, help="Change the status; otherwise preview"),
):
    """Changes one ticket's status only with --yes."""
    body = {"ticket": {"status": status.value}}
    if mutation(yes, "Change Zendesk ticket status", body, {"ticket": ticket},
                note="Your Zendesk may email the customer when a ticket's status changes, depending on its triggers."):
        emit(zendesk(f"tickets/{segment(ticket)}.json", method="PUT", body=body))


@zendesk_app.command("read", epilog="Example: co zendesk read <ticket-id>")
def ticket_read(ticket: str = typer.Argument(..., help="Ticket ID")):
    """Read a support ticket by ID. Read-only."""
    emit(zendesk(f"tickets/{segment(ticket)}.json"))


@zendesk_app.command("comments", epilog="Example: co zendesk comments <ticket-id>")
def ticket_comments(
    ticket: str = typer.Argument(..., help="Ticket ID"),
    after: Optional[str] = typer.Option(None, help="meta.after_cursor from the previous page"),
):
    """Read a page of ticket comments. Read-only."""
    emit(zendesk(f"tickets/{segment(ticket)}/comments.json", params={"page[size]": 100, "page[after]": after}))


@zendesk_app.command("reply", epilog="Example: co zendesk reply <ticket-id> --input-file reply.txt --yes")
def ticket_reply(
    ticket: str = typer.Argument(..., help="Ticket ID"),
    input_file: str = typer.Option(..., help="UTF-8 reply file; - reads stdin"),
    public: bool = typer.Option(False, help="Make the reply public; default is an internal note"),
    yes: bool = typer.Option(False, help="Post the reply; otherwise preview"),
):
    """Creates an internal ticket note, or Sends a public reply with --public, only with --yes."""
    body = {"ticket": {"comment": {"body": text_file(input_file), "public": public}}}
    if mutation(yes, "Reply to Zendesk ticket", body, {"ticket": ticket, "public": public}):
        emit(zendesk(f"tickets/{segment(ticket)}.json", method="PUT", body=body))
