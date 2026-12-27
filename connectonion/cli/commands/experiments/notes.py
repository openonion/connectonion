"""Token-based Notion and Airtable experiments."""

from typing import Optional

import typer

from .api import emit, group, json_file, key, mutation, request, segment

airtable_app = group(
    "airtable",
    "Airtable: bases, schema and record reads/writes.",
    "save AIRTABLE_TOKEN with co env set --secret; grant access to the chosen base",
    "bases",
)


def airtable(path: str, **kwargs):
    return request("https://api.airtable.com/v0/" + path, token=key("AIRTABLE_TOKEN"), **kwargs)


def paragraphs(text: str) -> list:
    return [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": text[start : start + 2000]}}]},
        }
        for start in range(0, len(text), 2000)
    ]


@airtable_app.command("bases", epilog="Example: co airtable bases")
def bases(offset: Optional[str] = typer.Option(None, help="offset from the previous response")):
    """Read one page of bases available to your personal access token. Read-only."""
    emit(airtable("meta/bases", params={"offset": offset}))


@airtable_app.command("tables", epilog="Example: co airtable tables <base-id>")
def tables(base: str = typer.Argument(..., help="Base ID from bases; needs schema.bases:read")):
    """Read a base's table schema. Read-only."""
    emit(airtable(f"meta/bases/{segment(base)}/tables"))


@airtable_app.command("records", epilog="Example: co airtable records <base-id> <table-id>")
def records(
    base: str = typer.Argument(..., help="Base ID"),
    table: str = typer.Argument(..., help="Table ID or exact name"),
    offset: Optional[str] = typer.Option(None, help="offset from the previous response"),
    formula: Optional[str] = typer.Option(None, help="Optional Airtable filterByFormula expression"),
):
    """Read up to 100 records, preserving the next offset. Read-only."""
    emit(
        airtable(
            f"{segment(base)}/{segment(table)}", params={"pageSize": 100, "offset": offset, "filterByFormula": formula}
        )
    )


@airtable_app.command(
    "create", epilog="Example: co airtable create <base-id> <table-id> --input-file records.json --yes"
)
def create_records(
    base: str = typer.Argument(..., help="Base ID"),
    table: str = typer.Argument(..., help="Table ID or exact name"),
    input_file: str = typer.Option(..., help='Airtable JSON body: {"records":[{"fields":{...}}]}; - reads stdin'),
    yes: bool = typer.Option(False, help="Create records; otherwise preview"),
):
    """Creates records using Airtable's request body only with --yes (up to 10 records)."""
    body = json_file(input_file)
    if mutation(yes, "Create Airtable records", body, {"base": base, "table": table}):
        emit(airtable(f"{segment(base)}/{segment(table)}", method="POST", body=body))


@airtable_app.command(
    "update", epilog="Example: co airtable update <base-id> <table-id> --input-file records.json --yes"
)
def update_records(
    base: str = typer.Argument(..., help="Base ID"),
    table: str = typer.Argument(..., help="Table ID or exact name"),
    input_file: str = typer.Option(..., help="JSON records with id and fields; - reads stdin"),
    yes: bool = typer.Option(False, help="Patch records; otherwise preview"),
):
    """Changes record fields using Airtable's request body only with --yes (up to 10 records)."""
    body = json_file(input_file)
    if mutation(yes, "Update Airtable records", body, {"base": base, "table": table}):
        emit(airtable(f"{segment(base)}/{segment(table)}", method="PATCH", body=body))
