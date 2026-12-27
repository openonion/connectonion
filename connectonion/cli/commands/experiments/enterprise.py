"""Company systems: ClickUp (#4100), ServiceNow (#4098), Salesforce (#4097) and Google Analytics 4 (#4095)."""

from datetime import date, datetime, time, timedelta
from typing import List, Optional

import typer

from .api import (ExperimentError, cache_name, emit, group, hosted, json_file, key, mutation, request, segment,
                  text_file, with_cached_token)

clickup_app = group(
    "clickup",
    "ClickUp: your tasks, workspaces, spaces, lists and comments.",
    "save CLICKUP_TOKEN, a personal token starting pk_ (ClickUp Settings > Apps), with co env set --secret",
    "workspaces",
)
servicenow_app = group(
    "servicenow",
    "ServiceNow: incidents, changes, CMDB and knowledge articles.",
    "set SERVICENOW_URL (https://<instance>.service-now.com) and SERVICENOW_USER, and save SERVICENOW_PASSWORD "
    "with co env set --secret",
    "incidents",
)
salesforce_app = group(
    "salesforce",
    "Salesforce: SOQL queries, records and the fields they have.",
    "set SALESFORCE_URL (your My Domain address) and save SALESFORCE_CLIENT_ID and SALESFORCE_CLIENT_SECRET of an "
    "app with the client credentials flow enabled",
    'query "SELECT Id, Name FROM Account"',
)
ga4_app = group(
    "ga4",
    "Google Analytics 4: properties, reports, top pages and traffic sources.",
    "Google Application Default Credentials with analytics.readonly, the same kind co gsc uses: gcloud auth "
    "application-default login --scopes=https://www.googleapis.com/auth/analytics.readonly,"
    "https://www.googleapis.com/auth/webmasters.readonly,https://www.googleapis.com/auth/cloud-platform",
    "properties",
)


# -- ClickUp ------------------------------------------------------------------

def clickup(path: str, **kwargs):
    # A personal token is the whole Authorization header, without "Bearer".
    return request("https://api.clickup.com/api/v2/" + path, headers={"Authorization": key("CLICKUP_TOKEN")}, **kwargs)


@clickup_app.command("workspaces", epilog="Example: co clickup workspaces")
def clickup_workspaces():
    """Read the workspaces you belong to (the API calls them teams). Read-only."""
    emit(clickup("team"))


@clickup_app.command("spaces", epilog="Example: co clickup spaces <workspace-id>")
def clickup_spaces(workspace: str = typer.Argument(..., help="Workspace ID from workspaces")):
    """Read a workspace's spaces. Read-only."""
    emit(clickup(f"team/{segment(workspace)}/space"))


@clickup_app.command("lists", epilog="Example: co clickup lists <space-id>")
def clickup_lists(space: str = typer.Argument(..., help="Space ID from spaces")):
    """Read a space's lists: those in folders (under folders) and those outside (under lists). Read-only."""
    folders = clickup(f"space/{segment(space)}/folder")
    emit({**folders, **clickup(f"space/{segment(space)}/list")})


@clickup_app.command("tasks", epilog="Example: co clickup tasks <list-id> --closed")
def clickup_tasks(
    list_id: str = typer.Argument(..., help="List ID from lists"),
    closed: bool = typer.Option(False, "--closed", help="Include closed tasks"),
    page: int = typer.Option(0, min=0, help="Page number from 0; 100 tasks per page"),
):
    """Read one page of a list's tasks. Read-only."""
    emit(clickup(f"list/{segment(list_id)}/task", params={"include_closed": str(closed).lower(), "page": page}))


def _milliseconds(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


@clickup_app.command("mine", epilog="Example: co clickup mine <workspace-id> --today")
def clickup_mine(
    workspace: str = typer.Argument(..., help="Workspace ID from workspaces"),
    today: bool = typer.Option(False, "--today", help="Only tasks due today or overdue"),
    page: int = typer.Option(0, min=0, help="Page number from 0; 100 tasks per page"),
):
    """Read one page of the open tasks assigned to you, from every list. Read-only."""
    params = {"assignees[]": clickup("user")["user"]["id"], "subtasks": "true", "order_by": "due_date", "page": page}
    if today:
        params["due_date_lt"] = _milliseconds(datetime.combine(date.today() + timedelta(days=1), time()))
    emit(clickup(f"team/{segment(workspace)}/task", params=params))


@clickup_app.command("task", epilog="Example: co clickup task <task-id>")
def clickup_task(task: str = typer.Argument(..., help="Task ID")):
    """Read one task. Read-only."""
    emit(clickup(f"task/{segment(task)}"))


@clickup_app.command("comments", epilog="Example: co clickup comments <task-id>")
def clickup_comments(task: str = typer.Argument(..., help="Task ID")):
    """Read a task's latest comments, newest first. Read-only."""
    emit(clickup(f"task/{segment(task)}/comment"))


@clickup_app.command("create", epilog='Example: co clickup create <list-id> "Follow up" --due 2027-01-05 --yes')
def clickup_create(
    list_id: str = typer.Argument(..., help="List ID"),
    title: str = typer.Argument(..., help="Task name"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Description as a UTF-8 file, or - for stdin"),
    due: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], metavar="YYYY-MM-DD", help="Due date"),
    assignee: Optional[List[int]] = typer.Option(None, help="User ID from the members in workspaces; repeat for more"),
    yes: bool = typer.Option(False, help="Create the task; otherwise preview"),
):
    """Creates a task in a list only with --yes."""
    body = {"name": title}
    if input_file:
        body["description"] = text_file(input_file)
    if due:
        # ClickUp keeps a moment. Noon is the same date for teammates in nearly every time zone; midnight is not.
        body.update(due_date=_milliseconds(due.replace(hour=12)), due_date_time=False)
    if assignee:
        body["assignees"] = assignee
    if mutation(yes, "Create ClickUp task", body, {"list": list_id}):
        emit(clickup(f"list/{segment(list_id)}/task", method="POST", body=body))


@clickup_app.command("update", epilog='Example: co clickup update <task-id> --status "in progress" --yes')
def clickup_update(
    task: str = typer.Argument(..., help="Task ID"),
    status: Optional[str] = typer.Option(None, help="A status that exists in the task's list"),
    title: Optional[str] = typer.Option(None, help="New task name"),
    yes: bool = typer.Option(False, help="Change the task; otherwise preview"),
):
    """Changes a task's status or name only with --yes."""
    body = {name: value for name, value in (("status", status), ("name", title)) if value}
    if not body:
        raise typer.BadParameter("Give --status or --title.")
    if mutation(yes, "Update ClickUp task", body, {"task": task}):
        emit(clickup(f"task/{segment(task)}", method="PUT", body=body))


@clickup_app.command("comment", epilog="Example: co clickup comment <task-id> --input-file reply.txt --yes")
def clickup_comment(
    task: str = typer.Argument(..., help="Task ID"),
    input_file: str = typer.Option(..., "--input-file", help="UTF-8 text file, or - for stdin"),
    notify_all: bool = typer.Option(False, "--notify-all", help="Also notify the person posting the comment"),
    yes: bool = typer.Option(False, help="Post the comment; otherwise preview"),
):
    """Writes a comment on a task only with --yes. ClickUp notifies assignees and watchers."""
    body = {"comment_text": text_file(input_file), "notify_all": notify_all}
    if mutation(yes, "Comment on ClickUp task", body, {"task": task}):
        emit(clickup(f"task/{segment(task)}/comment", method="POST", body=body))


# -- ServiceNow -----------------------------------------------------------------

def servicenow(path: str, **kwargs):
    import httpx

    auth = httpx.BasicAuth(key("SERVICENOW_USER"), key("SERVICENOW_PASSWORD"))
    return request(f"{hosted('SERVICENOW_URL', 'service-now.com')}/api/now/table/{path}", auth=auth,
                   headers={"Accept": "application/json"}, **kwargs)


def _phrase(text: str) -> str:
    """User text inside an encoded query: ^ would start another condition."""
    if "^" in text:
        raise typer.BadParameter("Search text cannot contain ^; use --query for an encoded query.")
    return text


def _rows(table: str, query: str, limit: int, offset: int) -> None:
    emit(servicenow(table, params={"sysparm_query": query, "sysparm_limit": limit, "sysparm_offset": offset,
                                   "sysparm_display_value": "true"}))


def _record(table: str, number: str) -> None:
    emit(servicenow(table, params={"sysparm_query": f"number={_phrase(number)}", "sysparm_limit": 1,
                                   "sysparm_display_value": "true"}))


SN_LIMIT = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size")
SN_OFFSET = typer.Option(0, min=0, help="Rows to skip, for the next page")
SN_QUERY = typer.Option("active=true", help="ServiceNow encoded query, such as active=true^priority=1")


@servicenow_app.command("incidents", epilog='Example: co servicenow incidents --query "active=true^priority=1"')
def servicenow_incidents(query: str = SN_QUERY, limit: int = SN_LIMIT, offset: int = SN_OFFSET):
    """Read incidents, newest first; active ones unless --query says otherwise. Read-only."""
    _rows("incident", f"{query}^ORDERBYDESCsys_created_on", limit, offset)


@servicenow_app.command("incident", epilog="Example: co servicenow incident INC0010001")
def servicenow_incident(number: str = typer.Argument(..., help="Incident number")):
    """Read one incident, including its sys_id. Read-only."""
    _record("incident", number)


@servicenow_app.command("changes", epilog="Example: co servicenow changes -n 50")
def servicenow_changes(query: str = SN_QUERY, limit: int = SN_LIMIT, offset: int = SN_OFFSET):
    """Read change requests, newest first; active ones unless --query says otherwise. Read-only."""
    _rows("change_request", f"{query}^ORDERBYDESCsys_created_on", limit, offset)


@servicenow_app.command("change", epilog="Example: co servicenow change CHG0030001")
def servicenow_change(number: str = typer.Argument(..., help="Change number")):
    """Read one change request. Read-only."""
    _record("change_request", number)


@servicenow_app.command("cmdb", epilog='Example: co servicenow cmdb "mail server"')
def servicenow_cmdb(text: str = typer.Argument(..., help="Text in the item's name"),
                    limit: int = SN_LIMIT, offset: int = SN_OFFSET):
    """Search configuration items by name. Read-only."""
    _rows("cmdb_ci", f"nameLIKE{_phrase(text)}", limit, offset)


@servicenow_app.command("kb", epilog='Example: co servicenow kb "reset password"')
def servicenow_kb(text: str = typer.Argument(..., help="Text in the article's title"),
                  limit: int = SN_LIMIT, offset: int = SN_OFFSET):
    """Search published knowledge articles by title; each row carries the article text. Read-only."""
    _rows("kb_knowledge", f"workflow_state=published^short_descriptionLIKE{_phrase(text)}", limit, offset)


@servicenow_app.command("create", epilog="Example: co servicenow create --input-file incident.json --yes")
def servicenow_create(
    input_file: str = typer.Option(..., "--input-file", help='JSON fields, such as {"short_description": "..."}; - reads stdin'),
    yes: bool = typer.Option(False, help="Create the incident; otherwise preview"),
):
    """Creates an incident from JSON fields only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Create ServiceNow incident", body):
        emit(servicenow("incident", method="POST", body=body))


@servicenow_app.command("update", epilog="Example: co servicenow update <sys_id> --input-file fields.json --yes")
def servicenow_update(
    sys_id: str = typer.Argument(..., help="The incident's sys_id from incident, not its number"),
    input_file: str = typer.Option(..., "--input-file", help='JSON fields; {"comments": "..."} is visible to the caller, '
                                                             '{"work_notes": "..."} is internal; - reads stdin'),
    yes: bool = typer.Option(False, help="Change the incident; otherwise preview"),
):
    """Changes an incident's fields, or adds a comment or work note, only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Update ServiceNow incident", body, {"incident": sys_id}):
        emit(servicenow(f"incident/{segment(sys_id)}", method="PATCH", body=body))


# -- Salesforce -----------------------------------------------------------------

def salesforce(path: str, retry: bool = True, **kwargs):
    host, client = hosted("SALESFORCE_URL", "salesforce.com"), key("SALESFORCE_CLIENT_ID")
    fetch = lambda: request(f"{host}/services/oauth2/token", method="POST", form={  # noqa: E731
        "grant_type": "client_credentials", "client_id": client, "client_secret": key("SALESFORCE_CLIENT_SECRET")})
    return with_cached_token(cache_name("salesforce", host + client), fetch, lambda token: request(
        f"{host}/services/data/v62.0/{path}", token=token, **kwargs), retry=retry)


@salesforce_app.command("query", epilog='Example: co salesforce query "SELECT Id, Name FROM Account ORDER BY Name" -n 50')
def salesforce_query(
    soql: str = typer.Argument(..., help="SOQL without a LIMIT; SOQL can only read"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=2000, help="Most rows to return"),
):
    """Run a SOQL query. Read-only."""
    emit(salesforce("query", params={"q": f"{soql.rstrip().rstrip(';')} LIMIT {limit}"}))


@salesforce_app.command("objects", epilog="Example: co salesforce objects")
def salesforce_objects():
    """Read the object types this login can use, such as Account, Contact, Opportunity and Case. Read-only."""
    emit(salesforce("sobjects"))


@salesforce_app.command("fields", epilog="Example: co salesforce fields Opportunity")
def salesforce_fields(kind: str = typer.Argument(..., help="Object type, such as Account, Contact, Opportunity or Case")):
    """Read an object type's field names, types and allowed values, for query, create and update. Read-only."""
    fields = []
    for field in salesforce(f"sobjects/{segment(kind)}/describe")["fields"]:
        row = {name: field[name] for name in ("name", "label", "type", "createable", "updateable")}
        row["required"] = field["createable"] and not field["nillable"] and not field["defaultedOnCreate"]
        if field["picklistValues"]:
            row["values"] = [value["value"] for value in field["picklistValues"] if value["active"]]
        if field["referenceTo"]:
            row["refers_to"] = field["referenceTo"]
        fields.append(row)
    emit({"object": kind, "fields": fields})


@salesforce_app.command("record", epilog="Example: co salesforce record Account <record-id>")
def salesforce_record(
    kind: str = typer.Argument(..., help="Object type, such as Account, Contact, Opportunity or Case"),
    record: str = typer.Argument(..., help="Record ID"),
):
    """Read one record with every field. Read-only."""
    emit(salesforce(f"sobjects/{segment(kind)}/{segment(record)}"))


@salesforce_app.command("create", epilog="Example: co salesforce create Contact --input-file contact.json --yes")
def salesforce_create(
    kind: str = typer.Argument(..., help="Object type, such as Contact"),
    input_file: str = typer.Option(..., "--input-file", help='JSON fields, such as {"LastName": "Lee"}; - reads stdin'),
    yes: bool = typer.Option(False, help="Create the record; otherwise preview"),
):
    """Creates a record only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Create Salesforce record", body, {"object": kind}):
        emit(salesforce(f"sobjects/{segment(kind)}", retry=False, method="POST", body=body))


@salesforce_app.command("update", epilog="Example: co salesforce update Opportunity <record-id> --input-file fields.json --yes")
def salesforce_update(
    kind: str = typer.Argument(..., help="Object type, such as Opportunity"),
    record: str = typer.Argument(..., help="Record ID"),
    input_file: str = typer.Option(..., "--input-file", help='JSON fields, such as {"StageName": "Prospecting"}; - reads stdin'),
    yes: bool = typer.Option(False, help="Change the record; otherwise preview"),
):
    """Changes a record's fields only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Update Salesforce record", body, {"object": kind, "record": record}):
        emit(salesforce(f"sobjects/{segment(kind)}/{segment(record)}", retry=False, method="PATCH", body=body))


# -- Google Analytics 4 -----------------------------------------------------------

def _analytics_login() -> tuple:
    """An access token and the project to bill, from Application Default Credentials."""
    import google.auth
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import Request

    try:
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/analytics.readonly"])
        credentials.refresh(Request())
    except GoogleAuthError:
        raise ExperimentError("Google Application Default Credentials with analytics.readonly are missing or expired. "
                              "Next: co ga4 --help, which has the gcloud command") from None
    return credentials.token, getattr(credentials, "quota_project_id", None)


def ga4(url: str, **kwargs):
    token, project = _analytics_login()
    return request(url, token=token, headers={"x-goog-user-project": project} if project else {}, **kwargs)


def _report(property_id: str, metrics: str, dimensions: str, since: str, until: str, limit: int, offset: int = 0) -> None:
    number = property_id.removeprefix("properties/")
    if not number.isdigit():
        raise typer.BadParameter("A GA4 property ID is a number, from co ga4 properties. G-XXXX is a measurement ID.")
    names = lambda text: [{"name": name.strip()} for name in text.split(",") if name.strip()]  # noqa: E731
    first = names(metrics)[0]["name"]
    emit(ga4(f"https://analyticsdata.googleapis.com/v1beta/properties/{number}:runReport", method="POST", body={
        "dateRanges": [{"startDate": since, "endDate": until}], "metrics": names(metrics),
        "dimensions": names(dimensions), "limit": limit, "offset": offset,
        "orderBys": [{"metric": {"metricName": first}, "desc": True}]}))


PROPERTY = typer.Argument(..., help="Property number from properties")
SINCE = typer.Option("28daysAgo", help="First day: YYYY-MM-DD, NdaysAgo, yesterday or today")
UNTIL = typer.Option("yesterday", help="Last day, in the same forms")
ROWS = typer.Option(25, "--limit", "-n", min=1, max=10000, help="Rows to return")


@ga4_app.command("properties", epilog="Example: co ga4 properties")
def ga4_properties(page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous response")):
    """Read the accounts and GA4 properties you can see. Read-only."""
    emit(ga4("https://analyticsadmin.googleapis.com/v1beta/accountSummaries",
             params={"pageSize": 200, "pageToken": page_token}))


@ga4_app.command("report", epilog="Example: co ga4 report 123456789 --metrics sessions,totalUsers --dimensions date")
def ga4_report(
    property_id: str = PROPERTY,
    metrics: str = typer.Option("sessions,totalUsers", help="Comma-separated GA4 metric names; rows sort by the first"),
    dimensions: str = typer.Option("date", help="Comma-separated GA4 dimension names"),
    since: str = SINCE, until: str = UNTIL, limit: int = ROWS,
    offset: int = typer.Option(0, min=0, help="Rows to skip, for the next page"),
):
    """Run one report. Read-only."""
    _report(property_id, metrics, dimensions, since, until, limit, offset)


@ga4_app.command("pages", epilog="Example: co ga4 pages 123456789 --since 7daysAgo -n 10")
def ga4_pages(property_id: str = PROPERTY, since: str = SINCE, until: str = UNTIL, limit: int = ROWS):
    """Read the most viewed pages, with users. Read-only."""
    _report(property_id, "screenPageViews,totalUsers", "pagePath", since, until, limit)


@ga4_app.command("sources", epilog="Example: co ga4 sources 123456789")
def ga4_sources(property_id: str = PROPERTY, since: str = SINCE, until: str = UNTIL, limit: int = ROWS):
    """Read sessions by source and medium. Read-only."""
    _report(property_id, "sessions,totalUsers", "sessionSource,sessionMedium", since, until, limit)
