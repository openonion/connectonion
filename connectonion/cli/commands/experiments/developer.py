"""Hosting and code: Cloudflare (#4094) and GitLab, gitlab.com or self-hosted (#4096)."""

import re
from enum import Enum
from typing import Optional
from urllib.parse import urlparse

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group, key, mutation, request, segment, text_file

cloudflare_app = group(
    "cloudflare",
    "Cloudflare: zones, DNS records, and Workers and Pages deployments.",
    "save CLOUDFLARE_API_TOKEN, a user token with Zone:Read, DNS:Read (DNS:Edit to change records), "
    "Workers Scripts:Read and Cloudflare Pages:Read, with co env set --secret",
    "zones",
)
gitlab_app = group(
    "gitlab",
    "GitLab: projects, merge requests, issues and pipelines.",
    "save GITLAB_TOKEN, a personal access token with read_api (or api to write), with co env set --secret; "
    "set GITLAB_HOST for a self-hosted instance",
    "mr list my-group/my-project",
)
projects_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Your GitLab projects. Read-only.", epilog="Example: co gitlab projects list")
mr_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Merge requests: list, read, diff, comments; create and comment only with --yes.", epilog="Example: co gitlab mr list group/project")
issue_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Issues: list and read; create and comment only with --yes.", epilog="Example: co gitlab issue list group/project")
pipeline_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Pipelines: list, one pipeline's jobs, one job's log. Read-only.", epilog="Example: co gitlab pipeline list group/project")
for _name, _app in (("projects", projects_app), ("mr", mr_app), ("issue", issue_app), ("pipeline", pipeline_app)):
    gitlab_app.add_typer(_app, name=_name)

PROJECT = typer.Argument(..., help="Project path such as group/project, or its number")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size")
PAGE = typer.Option(1, min=1, help="Page number")
BODY_FILE = typer.Option(..., "--input-file", help="UTF-8 text file, or - for stdin")


# -- Cloudflare ---------------------------------------------------------------

def cloudflare(path: str, **kwargs):
    return request("https://api.cloudflare.com/client/v4/" + path, token=key("CLOUDFLARE_API_TOKEN"), **kwargs)


def _zone_id(zone: str) -> str:
    if re.fullmatch(r"[0-9a-f]{32}", zone):
        return zone
    found = cloudflare("zones", params={"name": zone})["result"]
    if not found:
        raise ExperimentError(f"This token sees no Cloudflare zone named {zone}. Next: co cloudflare zones")
    return found[0]["id"]


def _account_id(account: Optional[str]) -> str:
    if account:
        return segment(account)
    found = cloudflare("accounts")["result"]
    if len(found) != 1:
        seen = ", ".join(f"{a['name']} ({a['id']})" for a in found) or "none"
        raise ExperimentError(f"Choose an account with --account ID. This token sees: {seen}")
    return found[0]["id"]


@cloudflare_app.command("check", epilog="Example: co cloudflare check")
def cloudflare_check():
    """Check that the user token is active; Cloudflare does not list its permissions here. Read-only."""
    emit(cloudflare("user/tokens/verify"))


@cloudflare_app.command("zones", epilog="Example: co cloudflare zones  |  co cloudflare zones --page 2")
def cloudflare_zones(limit: int = typer.Option(50, "--limit", "-n", min=5, max=50, help="Page size"), page: int = PAGE):
    """Read the zones (domains) this token can see, with their status. Read-only."""
    emit(cloudflare("zones", params={"per_page": limit, "page": page}))


@cloudflare_app.command("dns", epilog="Example: co cloudflare dns example.com")
def cloudflare_dns(
    zone: str = typer.Argument(..., help="Domain name or zone ID"),
    limit: int = typer.Option(100, "--limit", "-n", min=5, max=1000, help="Page size"),
    page: int = PAGE,
):
    """Read one zone's DNS records. Read-only."""
    emit(cloudflare(f"zones/{_zone_id(zone)}/dns_records", params={"per_page": limit, "page": page}))


class RecordType(str, Enum):
    A = "A"
    AAAA = "AAAA"
    CNAME = "CNAME"
    MX = "MX"
    NS = "NS"
    TXT = "TXT"


TTL = typer.Option(None, min=1, max=86400, help="Seconds other servers may keep it; 1 lets Cloudflare choose")
PROXIED = typer.Option(None, "--proxied/--no-proxied", help="Send web traffic through Cloudflare, or straight to the address")


@cloudflare_app.command("dns-add", epilog="Example: co cloudflare dns-add example.com A shop.example.com 203.0.113.10 --yes")
def cloudflare_dns_add(
    zone: str = typer.Argument(..., help="Domain name or zone ID"),
    kind: RecordType = typer.Argument(..., metavar="TYPE", help="A, AAAA, CNAME, MX, NS or TXT"),
    name: str = typer.Argument(..., help="Full record name, such as shop.example.com"),
    content: str = typer.Argument(..., help="Address, host name or text the record holds"),
    ttl: Optional[int] = TTL,
    proxied: Optional[bool] = PROXIED,
    priority: Optional[int] = typer.Option(None, min=0, max=65535, help="Mail server priority; an MX record needs one"),
    yes: bool = typer.Option(False, help="Add the record; otherwise preview"),
):
    """Creates one DNS record only with --yes. It leaves other records of the same name alone."""
    if kind is RecordType.MX and priority is None:
        raise typer.BadParameter("an MX record needs --priority, such as --priority 10")
    options = {"proxied": proxied, "priority": priority}
    body = {"type": kind.value, "name": name, "content": content, "ttl": ttl or 1,
            **{option: value for option, value in options.items() if value is not None}}
    if mutation(yes, "Add DNS record", body, {"zone": zone}):
        emit(cloudflare(f"zones/{_zone_id(zone)}/dns_records", method="POST", body=body))


@cloudflare_app.command("dns-change", epilog="Example: co cloudflare dns-change example.com <record-id> --content 203.0.113.20 --yes")
def cloudflare_dns_change(
    zone: str = typer.Argument(..., help="Domain name or zone ID"),
    record: str = typer.Argument(..., help="Record ID from dns"),
    content: Optional[str] = typer.Option(None, help="New address, host name or text"),
    ttl: Optional[int] = TTL,
    proxied: Optional[bool] = PROXIED,
    yes: bool = typer.Option(False, help="Change the record; otherwise preview"),
):
    """Changes one DNS record only with --yes. Prints what it was, so the change can be undone."""
    changes = {name: value for name, value in (("content", content), ("ttl", ttl), ("proxied", proxied))
               if value is not None}
    if not changes:
        raise typer.BadParameter("give --content, --ttl or --proxied/--no-proxied")
    path = f"zones/{_zone_id(zone)}/dns_records/{segment(record)}"
    was = cloudflare(path)["result"]   # a record ID says nothing, so the preview names the record too
    before = {name: was.get(name) for name in ("type", "name", "content", "ttl", "proxied")}
    body = {"type": was["type"], "name": was["name"], "ttl": was["ttl"], **changes}
    if mutation(yes, "Change DNS record", body, {"zone": zone, "record": record, "now": before}):
        emit({"before": before, **cloudflare(path, method="PATCH", body=body)})


@cloudflare_app.command("pages", epilog="Example: co cloudflare pages  |  co cloudflare pages my-site")
def cloudflare_pages(
    project: Optional[str] = typer.Argument(None, help="Pages project; omit to list the projects"),
    account: Optional[str] = typer.Option(None, help="Account ID; needed when the token sees several"),
    page: int = PAGE,
):
    """Read your Pages projects, or one project's deployments. Read-only."""
    path = f"accounts/{_account_id(account)}/pages/projects"
    emit(cloudflare(f"{path}/{segment(project)}/deployments" if project else path, params={"page": page}))


@cloudflare_app.command("workers", epilog="Example: co cloudflare workers  |  co cloudflare workers --account <account-id>")
def cloudflare_workers(account: Optional[str] = typer.Option(None, help="Account ID; needed when the token sees several")):
    """Read the Workers scripts in an account. Read-only."""
    emit(cloudflare(f"accounts/{_account_id(account)}/workers/scripts"))


@cloudflare_app.command("deployments", epilog="Example: co cloudflare deployments my-worker")
def cloudflare_deployments(
    worker: str = typer.Argument(..., help="Worker name from workers"),
    account: Optional[str] = typer.Option(None, help="Account ID; needed when the token sees several"),
):
    """Read a Worker's recent deployments, newest first. Read-only."""
    emit(cloudflare(f"accounts/{_account_id(account)}/workers/scripts/{segment(worker)}/deployments"))


# -- GitLab -------------------------------------------------------------------

class State(str, Enum):
    opened = "opened"
    closed = "closed"
    merged = "merged"
    all = "all"


class IssueState(str, Enum):
    opened = "opened"
    closed = "closed"
    all = "all"


def _gitlab_host() -> str:
    """gitlab.com, or the HTTPS instance the owner named; the token goes nowhere else."""
    from ....environment import load_environment, setting

    load_environment()
    value = (setting("GITLAB_HOST") or "https://gitlab.com").rstrip("/")
    value = value if "://" in value else "https://" + value
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise ExperimentError("GITLAB_HOST must be an HTTPS address such as https://gitlab.example.com.")
    return value


def gitlab(path: str, **kwargs):
    return request(f"{_gitlab_host()}/api/v4/{path}", token=key("GITLAB_TOKEN"), **kwargs)


def _in(project: str, rest: str = "") -> str:
    return f"projects/{segment(project)}{rest}"


@projects_app.command("list", epilog="Example: co gitlab projects list --search api")
def projects_list(
    search: Optional[str] = typer.Option(None, help="Text in the project name or path"),
    limit: int = LIMIT,
    page: int = PAGE,
):
    """Read the projects you are a member of, most recently active first. Read-only."""
    emit(gitlab("projects", params={"membership": "true", "simple": "true", "order_by": "last_activity_at",
                                    "search": search, "per_page": limit, "page": page}))


@projects_app.command("get", epilog="Example: co gitlab projects get my-group/my-project")
def projects_get(project: str = PROJECT):
    """Read one project. Read-only."""
    emit(gitlab(_in(project)))


@mr_app.command("list", epilog="Example: co gitlab mr list my-group/my-project --state merged")
def mr_list(project: str = PROJECT, state: State = typer.Option(State.opened, help="Which merge requests"),
            limit: int = LIMIT, page: int = PAGE):
    """Read a project's merge requests. Read-only."""
    emit(gitlab(_in(project, "/merge_requests"), params={"state": state.value, "per_page": limit, "page": page}))


@mr_app.command("get", epilog="Example: co gitlab mr get my-group/my-project 42")
def mr_get(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the ! in GitLab")):
    """Read one merge request. Read-only."""
    emit(gitlab(_in(project, f"/merge_requests/{number}")))


@mr_app.command("diff", epilog="Example: co gitlab mr diff my-group/my-project 42")
def mr_diff(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the ! in GitLab"),
            limit: int = LIMIT, page: int = PAGE):
    """Read a merge request's changed files and their diffs, one page of files. Read-only."""
    emit(gitlab(_in(project, f"/merge_requests/{number}/diffs"), params={"per_page": limit, "page": page}))


@mr_app.command("comments", epilog="Example: co gitlab mr comments my-group/my-project 42")
def mr_comments(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the ! in GitLab"),
                limit: int = LIMIT, page: int = PAGE):
    """Read a merge request's comments, newest first. Read-only."""
    emit(gitlab(_in(project, f"/merge_requests/{number}/notes"), params={"per_page": limit, "page": page}))


@mr_app.command("comment", epilog="Example: co gitlab mr comment my-group/my-project 42 --input-file review.md --yes")
def mr_comment(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the ! in GitLab"),
               input_file: str = BODY_FILE, yes: bool = typer.Option(False, help="Post the comment; otherwise preview")):
    """Writes a comment on a merge request only with --yes."""
    body = {"body": text_file(input_file)}
    if mutation(yes, "Comment on GitLab merge request", body, {"project": project, "merge_request": number}):
        emit(gitlab(_in(project, f"/merge_requests/{number}/notes"), method="POST", body=body))


@mr_app.command("create", epilog='Example: co gitlab mr create my-group/my-project fix-login "Fix login" --target main --yes')
def mr_create(
    project: str = PROJECT,
    source: str = typer.Argument(..., help="Branch with the changes, already pushed"),
    title: str = typer.Argument(..., help="Merge request title"),
    target: str = typer.Option("main", help="Branch to merge into"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Description as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Open the merge request; otherwise preview"),
):
    """Creates a merge request from a pushed branch only with --yes. Does not merge anything."""
    body = {"source_branch": source, "target_branch": target, "title": title}
    if input_file:
        body["description"] = text_file(input_file)
    if mutation(yes, "Create GitLab merge request", body, {"project": project}):
        emit(gitlab(_in(project, "/merge_requests"), method="POST", body=body))


@issue_app.command("list", epilog="Example: co gitlab issue list my-group/my-project --state all")
def issue_list(project: str = PROJECT, state: IssueState = typer.Option(IssueState.opened, help="Which issues"),
               limit: int = LIMIT, page: int = PAGE):
    """Read a project's issues. Read-only."""
    wanted = None if state is IssueState.all else state.value
    emit(gitlab(_in(project, "/issues"), params={"state": wanted, "per_page": limit, "page": page}))


@issue_app.command("get", epilog="Example: co gitlab issue get my-group/my-project 7")
def issue_get(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the # in GitLab")):
    """Read one issue. Read-only."""
    emit(gitlab(_in(project, f"/issues/{number}")))


@issue_app.command("create", epilog='Example: co gitlab issue create my-group/my-project "Login fails" --input-file bug.md --yes')
def issue_create(
    project: str = PROJECT,
    title: str = typer.Argument(..., help="Issue title"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Description as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the issue; otherwise preview"),
):
    """Creates an issue only with --yes."""
    body = {"title": title}
    if input_file:
        body["description"] = text_file(input_file)
    if mutation(yes, "Create GitLab issue", body, {"project": project}):
        emit(gitlab(_in(project, "/issues"), method="POST", body=body))


@issue_app.command("comment", epilog="Example: co gitlab issue comment my-group/my-project 7 --input-file reply.md --yes")
def issue_comment(project: str = PROJECT, number: int = typer.Argument(..., help="Number after the # in GitLab"),
                  input_file: str = BODY_FILE,
                  yes: bool = typer.Option(False, help="Post the comment; otherwise preview")):
    """Writes a comment on an issue only with --yes."""
    body = {"body": text_file(input_file)}
    if mutation(yes, "Comment on GitLab issue", body, {"project": project, "issue": number}):
        emit(gitlab(_in(project, f"/issues/{number}/notes"), method="POST", body=body))


@pipeline_app.command("list", epilog="Example: co gitlab pipeline list my-group/my-project --ref main")
def pipeline_list(project: str = PROJECT, ref: Optional[str] = typer.Option(None, help="Only this branch or tag"),
                  limit: int = LIMIT, page: int = PAGE):
    """Read a project's pipelines, newest first. Read-only."""
    emit(gitlab(_in(project, "/pipelines"), params={"ref": ref, "per_page": limit, "page": page}))


@pipeline_app.command("status", epilog="Example: co gitlab pipeline status my-group/my-project 1234")
def pipeline_status(project: str = PROJECT, pipeline: int = typer.Argument(..., help="Pipeline ID from list")):
    """Read a pipeline's jobs, up to 100, with each job's status and ID. Read-only."""
    emit(gitlab(_in(project, f"/pipelines/{pipeline}/jobs"), params={"per_page": 100}))


@pipeline_app.command("logs", epilog="Example: co gitlab pipeline logs my-group/my-project 98765")
def pipeline_logs(project: str = PROJECT, job: int = typer.Argument(..., help="Job ID from status")):
    """Print one job's log as plain text, not JSON. Read-only."""
    print(gitlab(_in(project, f"/jobs/{job}/trace"), raw=True))
