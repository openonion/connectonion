"""`co lark work` and `co feishu work`: calendar, tasks, documents and Base through the official lark-cli (#351).

lark-cli owns the login and the API; each command here is one call to it. These act as you, unlike
the rest of `co lark`, which acts as your bot.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime, time
from typing import Optional

import typer

from .api import ExperimentError, group, mutation, text_file
from .native import run

PROFILE = typer.Option(None, "--profile", help="lark-cli profile; needed only when several fit")
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")
DAY_START, DAY_END = time(0, 0), time(23, 59, 59)


def _profile(brand: str) -> str:
    """The lark-cli profile of this brand: the active one, or the only one. Never another brand's."""
    executable = shutil.which("lark-cli")
    if not executable:
        raise ExperimentError("Install the official lark-cli first: npm install -g @larksuite/cli")
    listed = subprocess.run([executable, "profile", "list"], capture_output=True, text=True, timeout=30)
    if listed.returncode:
        raise ExperimentError(f"lark-cli could not list its profiles: {listed.stderr.strip()[:300]}")
    fits = [p for p in json.loads(listed.stdout) if p["brand"] == brand]
    active = [p for p in fits if p.get("active")]
    if not fits:
        raise ExperimentError(f"lark-cli has no {brand} profile. Add one with lark-cli config init, "
                              "then lark-cli auth login.")
    if not active and len(fits) > 1:
        raise ExperimentError(f"lark-cli has several {brand} profiles. Add --profile with one of: "
                              + ", ".join(p["name"] for p in fits))
    return (active or fits)[0]["name"]


def _moment(value: Optional[str], day: Optional[time] = None) -> Optional[str]:
    """'2027-01-05 14:00' with this computer's time zone unless one is given; a date alone means `day` on it."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter(f'Give a time as "2027-01-05 14:00", not {value!r}.')
    if len(value) == 10:
        if day is None:
            raise typer.BadParameter(f'Give the hour too, as "{value} 14:00".')
        moment = datetime.combine(moment, day)
    return moment.astimezone().isoformat(timespec="seconds")


def _base(link: str, table: Optional[str]) -> tuple[str, Optional[str]]:
    """The Base token and table named by a link copied from the browser, or by a bare token."""
    if "/wiki/" in link:
        raise typer.BadParameter("This is a wiki link. Find the Base behind it with: "
                                 "lark-cli base +url-resolve --url LINK, then give its token.")
    found = re.search(r"/base/(\w+)", link)
    if not found and not re.fullmatch(r"\w+", link):
        raise typer.BadParameter("Give a Base link (…/base/…) or its token.")
    in_link = re.search(r"[?&]table=(\w+)", link)
    return found[1] if found else link, table or (in_link[1] if in_link else None)


def work_group(name: str) -> typer.Typer:
    """The `work` commands for one brand: "lark" or "feishu"."""
    brand, co = name.capitalize(), f"co {name} work"
    app = group(
        f"{name} work",
        f"{brand} calendar, tasks, documents and Base as you, through lark-cli.",
        "npm install -g @larksuite/cli, then lark-cli config init and lark-cli auth login; lark-cli keeps the login",
        "calendar",
    )

    def call(*command: str, profile: Optional[str], me: bool = True, **flags) -> None:
        """One lark-cli call; flags that are None are left out. me asks for your own identity, not the bot's."""
        args = [*command, "--profile", profile or _profile(name), *(["--as", "user"] if me else [])]
        for flag, value in {**flags, "format": "json"}.items():
            if value is not None:
                args += [f"--{flag.replace('_', '-')}", str(value)]
        run("lark-cli", args)

    @app.command("people", epilog=f'Example: {co} people "Alice"')
    def people(query: str = typer.Argument(..., help="Name or email"), profile: Optional[str] = PROFILE):
        """Search colleagues, with the open_id (ou_…) that --invite and --assign take. Read-only."""
        call("contact", "+search-user", query=query, profile=profile)

    @app.command("calendar", epilog=f"Example: {co} calendar --from 2027-01-04 --to 2027-01-08")
    def calendar(start: Optional[str] = typer.Option(None, "--from", help="First day; omitted means today"),
                 end: Optional[str] = typer.Option(None, "--to", help="Last day, included; omitted means the first day"),
                 profile: Optional[str] = PROFILE):
        """Read your calendar events, today's unless dates are given. Read-only."""
        start = start or datetime.now().date().isoformat()
        call("calendar", "+agenda", start=_moment(start, DAY_START), end=_moment(end or start[:10], DAY_END),
             profile=profile)

    @app.command("event-create", epilog=f'Example: {co} event-create "Q1 review" '
                                        '--start "2027-01-05 14:00" --end "2027-01-05 15:00"')
    def event_create(
        title: str = typer.Argument(..., help="Event title"),
        start: str = typer.Option(..., "--start", help='"2027-01-05 14:00", in this computer\'s time zone'),
        end: str = typer.Option(..., "--end", help='"2027-01-05 15:00"'),
        invite: Optional[list[str]] = typer.Option(None, "--invite", help="open_id from people, or a group's chat id "
                                                                          "(oc_…); repeat for more"),
        input_file: Optional[str] = typer.Option(None, "--input-file", help="Description, Markdown, as a UTF-8 file, "
                                                                            "or - for stdin"),
        yes: bool = YES, profile: Optional[str] = PROFILE,
    ):
        """Creates an event in your calendar only with --yes."""
        event = {"summary": title, "start": _moment(start), "end": _moment(end)}
        if datetime.fromisoformat(event["end"]) <= datetime.fromisoformat(event["start"]):
            raise typer.BadParameter("--end has to be after --start.")
        if invite:
            event["attendee_ids"] = ",".join(invite)
        if input_file:
            event["description"] = text_file(input_file)
        if mutation(yes, f"Create {brand} event", event,
                    note=f"lark-cli adds a {brand} meeting link and lets guests change the event."
                         + (" The people invited are notified." if invite else "")):
            call("calendar", "+create", **event, profile=profile)

    @app.command("tasks", epilog=f"Example: {co} tasks")
    def tasks(done: bool = typer.Option(False, "--done", help="Finished tasks instead of open ones"),
              search: Optional[str] = typer.Option(None, "--search", help="Words in the title"),
              page: Optional[str] = typer.Option(None, "--page-token", help="Next page, from the previous response"),
              profile: Optional[str] = PROFILE):
        """Read the tasks assigned to you. Read-only."""
        call("task", "+get-my-tasks", f"--complete={str(done).lower()}", query=search, page_token=page, profile=profile)

    @app.command("task-create", epilog=f'Example: {co} task-create "Send the contract" --due 2027-01-05')
    def task_create(title: str = typer.Argument(..., help="Task title"),
                    due: Optional[str] = typer.Option(None, "--due", help='Deadline: 2027-01-05, or "2027-01-05 18:00"'),
                    assign: Optional[str] = typer.Option(None, "--assign", help="open_id from people"),
                    input_file: Optional[str] = typer.Option(None, "--input-file", help="Details as a UTF-8 file, "
                                                                                        "or - for stdin"),
                    yes: bool = YES, profile: Optional[str] = PROFILE):
        """Creates a task only with --yes."""
        item = {"summary": title, "assignee": assign, "description": text_file(input_file) if input_file else None}
        item = {name: value for name, value in item.items() if value is not None}
        preview = {**item, "due": due} if due else item
        if due and len(due) == 10:
            # An all-day deadline. Noon UTC is that same date from Los Angeles to Sydney; lark-cli's own
            # --due sends local midnight, which east of Greenwich is still the day before in UTC.
            noon = datetime.fromisoformat(_moment(f"{due} 12:00+00:00"))
            item["data"] = json.dumps({"due": {"timestamp": str(int(noon.timestamp() * 1000)), "is_all_day": True}})
        elif due:
            item["due"] = _moment(due)
        if mutation(yes, f"Create {brand} task", preview, note="The person assigned is notified." if assign else None):
            call("task", "+create", **item, profile=profile)

    @app.command("task-done", epilog=f"Example: {co} task-done TASK_GUID --yes")
    def task_done(task: str = typer.Argument(..., help="Task guid or link from tasks"),
                  yes: bool = YES, profile: Optional[str] = PROFILE):
        """Changes a task to finished only with --yes."""
        if mutation(yes, f"Finish {brand} task", {"task": task}):
            call("task", "+complete", task_id=task, profile=profile)

    @app.command("docs", epilog=f'Example: {co} docs "launch plan"')
    def docs(query: str = typer.Argument(..., help="Words to look for"),
             limit: int = typer.Option(15, "--limit", "-n", min=1, max=20, help="Page size"),
             page: Optional[str] = typer.Option(None, "--page-token", help="Next page, from the previous response"),
             profile: Optional[str] = PROFILE):
        """Search the documents, wiki pages and sheets you can open. Read-only."""
        call("docs", "+search", query=query, page_size=limit, page_token=page, profile=profile)

    @app.command("doc", epilog=f"Example: {co} doc https://example.larksuite.com/docx/DOC_ID")
    def doc(document: str = typer.Argument(..., help="Document or wiki link, or its token"),
            profile: Optional[str] = PROFILE):
        """Read one document as Markdown; as the bot when you are not signed in. Read-only."""
        call("docs", "+fetch", doc=document, doc_format="markdown", profile=profile, me=False)

    @app.command("base", epilog=f'Example: {co} base "https://example.larksuite.com/base/TOKEN?table=TABLE_ID"')
    def base(link: str = typer.Argument(..., help="Base link, or its token"),
             table: Optional[str] = typer.Option(None, "--table", help="Table name or ID; omitted uses the link's"),
             tables: bool = typer.Option(False, "--tables", help="List the tables instead"),
             limit: int = typer.Option(100, "--limit", "-n", min=1, max=100, help="Page size"),
             offset: int = typer.Option(0, "--offset", min=0, help="Rows to skip"),
             profile: Optional[str] = PROFILE):
        """Read a Base table's records, or the list of tables when none is named. Read-only."""
        token, table = _base(link, table)
        if tables or not table:
            call("base", "+table-list", base_token=token, limit=limit, offset=offset, profile=profile, me=False)
        else:
            call("base", "+record-list", base_token=token, table_id=table, limit=limit, offset=offset,
                 profile=profile, me=False)

    @app.command("base-add", epilog=f"Example: {co} base-add LINK --table Leads "
                                    """--record '{"Name": "Acme", "Stage": "New"}'""")
    def base_add(link: str = typer.Argument(..., help="Base link, or its token"),
                 record: str = typer.Option(..., "--record", help="Field names and values, as a JSON object"),
                 table: Optional[str] = typer.Option(None, "--table", help="Table name or ID; omitted uses the link's"),
                 yes: bool = YES, profile: Optional[str] = PROFILE):
        """Creates one record in a Base table only with --yes."""
        token, table = _base(link, table)
        if not table:
            raise typer.BadParameter("Name the table with --table.")
        try:
            fields = json.loads(record)
        except ValueError:
            fields = None
        if not isinstance(fields, dict) or not fields:
            raise typer.BadParameter("""--record takes a JSON object, as '{"Name": "Acme"}'.""")
        if mutation(yes, f"Create {brand} Base record", fields, target={"base": token, "table": table}):
            call("base", "+record-upsert", base_token=token, table_id=table,
                 json=json.dumps(fields, ensure_ascii=False), profile=profile, me=False)

    return app
