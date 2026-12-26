"""HighLevel (#4231), which Zapier lists as LeadConnector: find a contact, see which deals wait, leave a note."""

import typer

from .api import ExperimentError, emit, group, key, mutation, request, segment

highlevel_app = group(
    "highlevel",
    "HighLevel (LeadConnector): find a contact, see the deals, add a note.",
    "in the sub-account, open Settings > Private Integrations and make a token with the scopes contacts.readonly, "
    "opportunities.readonly and, for note, notes.write. Save it with co env set HIGHLEVEL_TOKEN <token> --secret. "
    "The token belongs to that one sub-account",
    'contacts "Lee"',
)

API = "https://services.leadconnectorhq.com"
STATUSES = ("open", "won", "lost", "abandoned", "all")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=100, help="How many at most")


def _highlevel(path: str, scope: str, body: dict = None) -> dict:
    try:
        return request(f"{API}/{path}", token=key("HIGHLEVEL_TOKEN"), method="POST" if body else "GET", body=body,
                       headers={"Version": "v4"})
    except ExperimentError as error:
        if error.status != 401:
            raise
        # HighLevel answers 401 for a wrong token and for a good one without the permission; only its words differ.
        if "not authorized for this scope" in str(error):
            raise ExperimentError(f"The token works, but it may not do this: it needs the scope {scope}. Next: in "
                                  "HighLevel, Settings > Private Integrations, add it there. The token stays the same",
                                  status=401) from None
        raise ExperimentError("HighLevel did not accept the token. It has to be a Private Integration token of the "
                              "sub-account (one of the agency does not work), and an old one ends when it is rotated. "
                              "Next: co env set HIGHLEVEL_TOKEN <token> --secret", status=401) from None


def _person(contact: dict) -> dict:
    name = contact.get("contactName") or contact.get("name")
    full = " ".join(part for part in (contact.get("firstName"), contact.get("lastName")) if part)
    return {"id": contact.get("id"), "name": name or full or None, "company": contact.get("companyName"),
            "email": contact.get("email"), "phone": contact.get("phone"), "tags": contact.get("tags") or []}


def _found(name: str, total, rows: list) -> dict:
    """The rows, with the count of all matches, so that nobody takes the first page for everything."""
    more = {"note": f"Showing {len(rows)} of {total}. Next: --limit up to 100, or a narrower search"}
    return {name: rows, "total": total, **(more if (total or 0) > len(rows) else {})}


@highlevel_app.command("contacts", epilog='Example: co highlevel contacts "Lee"')
def contacts(words: str = typer.Argument(..., help="A name, email or phone number, 3 to 75 characters"), limit: int = LIMIT):
    """Find contacts: ID, name, company, email, phone, tags, and whether they are on Do Not Disturb. Read-only."""
    if not 3 <= len(words.strip()) <= 75:
        raise ExperimentError('HighLevel searches for 3 to 75 characters. Next: co highlevel contacts "lee@example.com"')
    answer = _highlevel("contacts/search", "contacts.readonly", {"query": words.strip(), "pageLimit": limit})
    emit(_found("contacts", answer.get("total"), [
        {**_person(one), "do_not_contact": one.get("dnd"), "last_activity": one.get("lastActivity")}
        for one in answer.get("contacts") or []]))


def _stages() -> dict:
    """Every stage by its ID, as (pipeline name, stage name)."""
    pipelines = _highlevel("opportunities/pipelines", "opportunities.readonly").get("pipelines") or []
    return {stage["id"]: (pipeline["name"], stage["name"]) for pipeline in pipelines for stage in pipeline.get("stages") or []}


@highlevel_app.command("deals", epilog='Example: co highlevel deals --stage "Proposal sent"')
def deals(
    stage: str = typer.Option(None, help="Only this stage, by its name; in every pipeline that has one"),
    status: str = typer.Option("open", help="open, won, lost, abandoned or all"),
    limit: int = LIMIT,
):
    """List deals, the newest first: value, pipeline, stage, since when it waits there, and the contact. Read-only."""
    if status not in STATUSES:
        raise ExperimentError(f"--status takes {', '.join(STATUSES)}. Next: co highlevel deals --status open")
    stages = _stages()
    wanted = [one for one, (_, name) in stages.items() if stage and name.strip().lower() == stage.strip().lower()]
    if stage and not wanted:
        names = ", ".join(dict.fromkeys(name for _, name in stages.values())) or "none yet"
        raise ExperimentError(f'No stage is called "{stage}". The stages are: {names}. Next: co highlevel deals --stage <name>')
    filters = [{"field": "pipeline_stage_id", "operator": "eq", "value": wanted}] if wanted else []
    filters += [{"field": "status", "operator": "eq", "value": status}] if status != "all" else []
    answer = _highlevel("opportunities/search", "opportunities.readonly", {"limit": limit, "filters": filters})
    emit(_found("deals", answer.get("total"), [_deal(one, stages) for one in answer.get("opportunities") or []]))


def _deal(one: dict, stages: dict) -> dict:
    pipeline, stage = stages.get(one.get("pipelineStageId"), (None, None))
    return {"id": one.get("id"), "name": one.get("name"), "value": one.get("monetaryValue"), "status": one.get("status"),
            "pipeline": pipeline, "stage": stage, "in_stage_since": one.get("lastStageChangeAt"),
            "contact": {**_person(one.get("contact") or {}), "id": one.get("contactId")}}


@highlevel_app.command("note", epilog='Example: co highlevel note sx6wyHhbFdRXh302LLNR "Asked for a March start" --yes')
def note(
    contact: str = typer.Argument(..., help="Contact ID from co highlevel contacts"),
    text: str = typer.Argument(..., help="The note, up to 65,000 characters"),
    yes: bool = typer.Option(False, help="Add it; otherwise preview"),
):
    """Writes a note on one contact with --yes. The whole team sees it, and a workflow may start from it."""
    if not text.strip() or len(text) > 65000:
        raise ExperimentError("A note needs 1 to 65,000 characters. Next: co highlevel note --help")
    try:
        person = _person(_highlevel(f"contacts/{segment(contact)}", "contacts.readonly")["contact"])
    except ExperimentError as error:
        if error.status != 404:
            raise
        raise ExperimentError(f"No contact has the ID {contact}. Next: co highlevel contacts <name>", status=404) from None
    if not mutation(yes, "Add a note to a HighLevel contact", {"body": text}, {"contact": person},
                    "HighLevel can start a workflow when a note is added, and a workflow can email or text the contact. "
                    "Everyone in the sub-account who sees the contact sees the note. co cannot remove it; HighLevel can."):
        return
    made = _highlevel("notes/", "notes.write",
                      {"body": text, "relations": [{"objectKey": "contact", "recordId": person["id"]}]})
    emit({"added": made.get("id"), "contact": person["name"]})
