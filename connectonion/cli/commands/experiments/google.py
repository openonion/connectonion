"""Google Workspace experiments using the saved Google account and Drive grant."""

from typing import Optional

import typer

from .api import ExperimentError, document_id, emit, google, group, json_file, mutation, segment, text_file

SETUP = "co auth google, the same sign-in as co gdrive (the API must be enabled in the OAuth project)"
gdocs_app = group("gdocs", "Google Docs: list, read, create, append and replace text.", SETUP, "list")
gslides_app = group("gslides", "Google Slides: read, create and replace template text.", SETUP, "list")
gforms_app = group("gforms", "Google Forms: read forms/responses, create and update a form.", SETUP, "list")
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
SLIDES = "https://slides.googleapis.com/v1/presentations"
FORMS = "https://forms.googleapis.com/v1/forms"
# Writes need full Drive access; an older read-only grant reads but cannot write.
WRITE = {"need": ("drive", "documents", "presentations", "forms.body"),
         "missing": "Your Google sign-in has read-only Drive access, so it cannot create or change files. "
                    "Next: co auth google."}
TASKS_SCOPE = {"need": ("tasks", "tasks.readonly"),
               "missing": "Your Google sign-in does not include Google Tasks (the tasks permission). "
                          "Next: co auth google --tasks"}
TASKS_WRITE = {"need": ("tasks",), "missing": TASKS_SCOPE["missing"]}


def register_listing(app: typer.Typer, name: str, mime: str):
    @app.command("list", epilog=f'Example: co {name} list --query "Quarterly"')
    def listing(
        query: str = typer.Option("", help="Title text; Drive matches word prefixes"),
        limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size"),
        page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous JSON response"),
    ):
        """List documents with full IDs and nextPageToken. Read-only."""
        escaped = query.replace("\\", "\\\\").replace("'", "\\'")
        where = f"trashed=false and mimeType='application/vnd.google-apps.{mime}'"
        if query:
            where += f" and name contains '{escaped}'"
        emit(
            google(
                "https://www.googleapis.com/drive/v3/files",
                params={
                    "q": where,
                    "pageSize": limit,
                    "pageToken": page_token,
                    "fields": "nextPageToken,files(id,name,webViewLink)",
                    "orderBy": "modifiedTime desc",
                },
            )
        )


def replace_text(command: str, url: str, kind: str, document: str, old: str, new: str, yes: bool):
    """Docs and Slides take the same request, and both answer 200 when nothing matched."""
    body = {"requests": [{"replaceAllText": {"containsText": {"text": old, "matchCase": True}, "replaceText": new}}]}
    if not mutation(yes, f"Replace Google {command[1:].title()} text", body, {kind: document}):
        return
    result = google(f"{url}/{document_id(document)}:batchUpdate", method="POST", body=body, **WRITE)
    replies = result.get("replies") if isinstance(result, dict) else None
    reply = replies[0] if isinstance(replies, list) and replies else None
    replacement = reply.get("replaceAllText") if isinstance(reply, dict) else None
    if not isinstance(replacement, dict):
        raise ExperimentError(f"Google could not confirm the replacement. Check before retrying: co {command} read {document}")
    if not replacement.get("occurrencesChanged"):
        raise ExperimentError(f"Nothing was changed: {old!r} is not in the {kind}. Capitals and spaces count. "
                              f"Next: co {command} read {document}")
    emit(result)


for _app, _name, _mime in (
    (gdocs_app, "gdocs", "document"),
    (gslides_app, "gslides", "presentation"),
    (gforms_app, "gforms", "form"),
):
    register_listing(_app, _name, _mime)


@gdocs_app.command("read", epilog="Example: co gdocs read <document-id-or-url>")
def docs_read(document: str = typer.Argument(..., help="Google Docs ID or URL")):
    """Read document content, including all tabs, as provider JSON. Read-only."""
    emit(google(f"{DOCS}/{document_id(document)}", params={"includeTabsContent": "true"}))


@gdocs_app.command("create", epilog='Example: co gdocs create "Weekly report" --yes')
def docs_create(
    title: str = typer.Argument(..., help="Document title"),
    yes: bool = typer.Option(False, help="Create the document; otherwise preview"),
):
    """Creates an empty document only with --yes; returns its documentId."""
    body = {"title": title}
    if mutation(yes, "Create Google Doc", body):
        emit(google(DOCS, method="POST", body=body, **WRITE))


@gdocs_app.command("append", epilog="Example: co gdocs append <document-id> --input-file report.txt --yes")
def docs_append(
    document: str = typer.Argument(..., help="Google Docs ID or URL"),
    input_file: str = typer.Option(..., help="UTF-8 text file, or - for stdin"),
    yes: bool = typer.Option(False, help="Append text; otherwise preview"),
):
    """Changes a document by appending plain text to its first tab, only with --yes."""
    body = {"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": text_file(input_file)}}]}
    if mutation(yes, "Append to Google Doc", body, {"document": document}):
        emit(google(f"{DOCS}/{document_id(document)}:batchUpdate", method="POST", body=body, **WRITE))


@gdocs_app.command("replace", epilog='Example: co gdocs replace <document-id> "{{NAME}}" "Alice" --yes')
def docs_replace(
    document: str = typer.Argument(..., help="Google Docs ID or URL"),
    old: str = typer.Argument(..., help="Exact text to find; capitals count"),
    new: str = typer.Argument(..., help='Replacement text; "" deletes the match'),
    yes: bool = typer.Option(False, help="Replace every match; otherwise preview"),
):
    """Changes every match in every tab, only with --yes. Prints occurrencesChanged; exits 1 if nothing matched."""
    replace_text("gdocs", DOCS, "document", document, old, new, yes)


def values_body(input_file: str) -> dict:
    values = json_file(input_file)
    if not isinstance(values, list) or any(not isinstance(row, list) for row in values):
        raise typer.BadParameter('Input must be a JSON array of rows, for example [["Alice", 10]].')
    return {"values": values, "majorDimension": "ROWS"}


@gslides_app.command("read", epilog="Example: co gslides read <presentation-id-or-url>")
def slides_read(document: str = typer.Argument(..., help="Presentation ID or URL")):
    """Read slides, elements and speaker notes as provider JSON. Read-only."""
    emit(google(f"{SLIDES}/{document_id(document)}"))


@gslides_app.command("create", epilog='Example: co gslides create "Quarterly update" --yes')
def slides_create(
    title: str = typer.Argument(..., help="Presentation title"),
    yes: bool = typer.Option(False, help="Create the presentation; otherwise preview"),
):
    """Creates an empty presentation only with --yes."""
    body = {"title": title}
    if mutation(yes, "Create Google Slides", body):
        emit(google(SLIDES, method="POST", body=body, **WRITE))


@gslides_app.command("replace", epilog='Example: co gslides replace <presentation-id> "{{NAME}}" "Alice" --yes')
def slides_replace(
    document: str = typer.Argument(..., help="Presentation ID or URL"),
    old: str = typer.Argument(..., help="Exact placeholder text"),
    new: str = typer.Argument(..., help="Replacement text"),
    yes: bool = typer.Option(False, help="Replace matching text; otherwise preview"),
):
    """Changes matching text in every slide, case-sensitively, only with --yes. Exits 1 if nothing matched."""
    replace_text("gslides", SLIDES, "presentation", document, old, new, yes)


@gforms_app.command("read", epilog="Example: co gforms read <form-id-or-url>")
def forms_read(document: str = typer.Argument(..., help="Form ID or edit URL; not its published /d/e URL")):
    """Read questions, settings and form metadata. Read-only."""
    emit(google(f"{FORMS}/{document_id(document)}"))


@gforms_app.command("responses", epilog="Example: co gforms responses <form-id>")
def forms_responses(
    document: str = typer.Argument(..., help="Form ID or edit URL"),
    page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous response"),
):
    """Read one page of submitted answers, preserving nextPageToken. Read-only."""
    emit(google(f"{FORMS}/{document_id(document)}/responses", params={"pageSize": 100, "pageToken": page_token}))


@gforms_app.command("create", epilog='Example: co gforms create "Customer feedback" --yes')
def forms_create(
    title: str = typer.Argument(..., help="Form title"),
    yes: bool = typer.Option(False, help="Create an unpublished form; otherwise preview"),
):
    """Creates an unpublished empty form only with --yes; add questions with update."""
    body = {"info": {"title": title}}
    if mutation(yes, "Create Google Form", body):
        emit(google(FORMS, method="POST", params={"unpublished": "true"}, body=body, **WRITE))


@gforms_app.command("update", epilog="Example: co gforms update <form-id> --input-file questions.json --yes")
def forms_update(
    document: str = typer.Argument(..., help="Form ID or edit URL"),
    input_file: str = typer.Option(..., help="Forms batchUpdate JSON body; - reads stdin"),
    yes: bool = typer.Option(False, help="Apply the requests; otherwise preview"),
):
    """Changes form questions/settings using the official batchUpdate body, only with --yes."""
    body = json_file(input_file)
    if mutation(yes, "Update Google Form", body, {"form": document}):
        emit(google(f"{FORMS}/{document_id(document)}:batchUpdate", method="POST", body=body, **WRITE))


TASKS = "https://tasks.googleapis.com/tasks/v1"
gtasks_app = group(
    "gtasks",
    "Google Tasks: task lists, tasks, create and complete.",
    "co auth google, then co auth google --tasks once to add the tasks permission",
    "lists",
)


@gtasks_app.command("lists", epilog="Example: co gtasks lists")
def tasks_lists(page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous JSON response")):
    """Read your Google Tasks lists with full IDs. Read-only."""
    emit(google(f"{TASKS}/users/@me/lists", params={"maxResults": 100, "pageToken": page_token}, **TASKS_SCOPE))


@gtasks_app.command("tasks", epilog="Example: co gtasks tasks <list-id>  |  co gtasks tasks @default --completed")
def tasks_tasks(
    task_list: str = typer.Argument("@default", help="List ID from lists; @default is your default list"),
    completed: bool = typer.Option(False, "--completed", help="Include completed tasks"),
    page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous JSON response"),
):
    """Read one page of tasks in a list. Read-only."""
    params = {"maxResults": 100, "pageToken": page_token, "showCompleted": str(completed).lower(),
              "showHidden": str(completed).lower()}
    emit(google(f"{TASKS}/lists/{segment(task_list)}/tasks", params=params, **TASKS_SCOPE))


@gtasks_app.command("create", epilog='Example: co gtasks create "Call the plumber" --due 2027-01-05 --yes')
def tasks_create(
    title: str = typer.Argument(..., help="Task title"),
    task_list: str = typer.Option("@default", "--list", help="List ID from lists"),
    due: Optional[str] = typer.Option(None, help="Due date, YYYY-MM-DD"),
    notes: Optional[str] = typer.Option(None, help="Task notes"),
    yes: bool = typer.Option(False, help="Create the task; otherwise preview"),
):
    """Creates a task in a Google Tasks list only with --yes."""
    body = {"title": title}
    if due:
        body["due"] = f"{due}T00:00:00.000Z"
    if notes:
        body["notes"] = notes
    if mutation(yes, "Create Google task", body, {"list": task_list}):
        emit(google(f"{TASKS}/lists/{segment(task_list)}/tasks", method="POST", body=body, **TASKS_WRITE))


@gtasks_app.command("complete", epilog="Example: co gtasks complete <task-id> --list <list-id> --yes")
def tasks_complete(
    task: str = typer.Argument(..., help="Task ID from tasks"),
    task_list: str = typer.Option("@default", "--list", help="List ID from lists"),
    yes: bool = typer.Option(False, help="Mark the task completed; otherwise preview"),
):
    """Changes a task to completed only with --yes."""
    body = {"status": "completed"}
    if mutation(yes, "Complete Google task", body, {"list": task_list, "task": task}):
        emit(google(f"{TASKS}/lists/{segment(task_list)}/tasks/{segment(task)}", method="PATCH", body=body,
                    **TASKS_WRITE))
