"""Read-only Jira CLI: authentication guidance, discovery and scoped live JSON reads."""

import json
import shlex
import sys
from typing import Optional, List
import typer

from rich.markup import escape

from ...environment import selected_command
from .. import style
from ..typer_groups import _OneSuggestion
from .command_tips import mark_next_step_named, selected_tip, tips_enabled


def _print(text: str) -> None:
    style.console().print(text, emoji=False)


def _error(text: str, **options) -> None:
    style.console(stderr=True).print(text, emoji=False, **options)


def _next(command: str) -> None:
    if tips_enabled():
        # Only rewrite the command prefix. User arguments may themselves
        # contain 'co ' (for example a directory named 'co notes').
        mark_next_step_named()
        _print(style.next_line(selected_command(command)))


def _error_next(recovery: str, as_json: bool) -> None:
    # A hard failure exits 2, also used by parser errors. Prevent the root
    # parser adding a second generic tip, including after a JSON-only result.
    mark_next_step_named()
    if not as_json:
        _error(style.next_line(selected_tip(recovery)))


def _jira():
    """Factory function — patchable in unit tests."""
    from ...useful_tools.jira import Jira
    return Jira()


class _UsageError(ValueError):
    """A wrong argument: exit 2, like the parser's own errors, before any credential is read."""


def _version(key: str, updated: str) -> str:
    """Changes and show agree on it: Jira bumps updated on every edit and every new comment."""
    import hashlib
    return hashlib.sha256(f"{key}\n{updated}".encode()).hexdigest()


def _person(value) -> dict:
    return value if isinstance(value, dict) else {}


def _live_item(issue: dict, site: str) -> dict:
    """The changes row for one live issue; never a stored adapter reference."""
    fields = issue.get("fields") or {}
    if not isinstance(fields, dict) or not isinstance(fields.get("updated"), str):
        raise ValueError("Jira returned invalid issue fields or update time; no item was emitted.")
    key = issue["key"]
    return {"id": key, "version": _version(key, fields["updated"]), "time": fields["updated"],
            "title": fields.get("summary") or "(untitled)", "project": key.rsplit("-", 1)[0],
            "status": (_person(fields.get("status"))).get("name"),
            "link": f"{site}/browse/{key}"}


def _comment(comment: dict, me: str) -> dict:
    from ...useful_tools.jira_adf import adf_to_text
    author = _person(comment.get("author"))
    return {"author": author.get("displayName"), "author_id": author.get("accountId"),
            "you": bool(me) and author.get("accountId") == me,
            "time": comment.get("created"), "text": adf_to_text(comment.get("body"))}


def _show_item(issue: dict, comments: list[dict], site: str, me: str) -> dict:
    """One issue now, in the shape REM reads from every source, with its comments and state.

    "you" and "assigned_to_you" compare account IDs, never display names: two people can share a name.
    """
    from ...useful_tools.jira_adf import adf_to_text
    item = _live_item(issue, site)
    fields = issue["fields"]
    author = _person(fields.get("creator") or fields.get("reporter"))
    assignee = _person(fields.get("assignee"))
    said = [_comment(c, me) for c in comments]
    text = [adf_to_text(fields.get("description")) or "(no description)"]
    if said:
        text += ["", "Comments (oldest first):"] + [
            f"- {c['time']} {c['author']}{' (you)' if c['you'] else ''}: {c['text']}" for c in said]
    return {"id": item["id"], "title": item["title"], "text": "\n".join(text),
            "author": author.get("displayName"), "author_id": author.get("accountId"),
            "time": item["time"], "link": item["link"], "source": f"jira:{item['id']}",
            "version": item["version"], "project": item["project"], "status": item["status"],
            "resolved_at": fields.get("resolutiondate"),
            "assignee": assignee.get("displayName"), "assignee_id": assignee.get("accountId"),
            "assigned_to_you": bool(me) and assignee.get("accountId") == me,
            "due": fields.get("duedate"), "comments": said}


def _check_arguments(*, since, project, issues, issue) -> None:
    """Every argument check happens here, before credentials load or the network is touched."""
    from datetime import datetime, timezone
    import re
    if project is not None and not re.fullmatch(r"[A-Z][A-Z0-9_]*", project):
        raise _UsageError("--project takes a Jira project key such as ALPHA (co jira projects lists them).")
    if issues and project is None:
        raise _UsageError("--issues narrows a project: add --project with the issues' project key.")
    for key in ([issue] if issue is not None else issues or []):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*-\d+", key) or (project and not key.startswith(project + "-")):
            raise _UsageError(f"{key} is not an issue key in {project}." if project
                              else f"{key} is not an issue key; use one such as ALPHA-1.")
    if since is not None:
        try:
            moment = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            raise _UsageError(f"--since takes a time with its zone, like 2026-11-01T09:00+11:00, not {since!r}.") from None
        if moment.utcoffset() is None or moment > datetime.now(timezone.utc):
            raise _UsageError("--since must include a timezone and not be in the future.")


def handle_jira_live(*, since=None, project=None, issues=None, issue=None, as_json=False):
    """Live CLI source boundary; under --json only stdout is data and Next goes to stderr."""
    from datetime import datetime, timezone
    try:
        _check_arguments(since=since, project=project, issues=issues, issue=issue)
        until = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        client = _jira()
        if issue is not None:
            row = client.show_issue(issue, project_key=project)
            me = client.verify_connection().get("accountId", "")
            result = _show_item(row, client.issue_comments(issue), client._base, me)
            next_command = "co jira changes --since " + until
        else:
            moment = datetime.fromisoformat(since.replace("Z", "+00:00"))
            rows = client.changed_issues(project, since, issue_keys=issues or None)
            items = [_live_item(row, client._base) for row in rows]
            result = {"since": moment.isoformat(), "until": until,
                      "scope": {"project": project, "issues": issues or [],
                                "involved": "you" if project is None else None},
                      "items": items}
            next_command = f"co jira show {items[0]['id']}" if items else "co jira projects"
    except _UsageError as exc:
        mark_next_step_named()
        _error(f"✗ {exc}", markup=False)
        _error(f"Next: {selected_command('co jira --help')}", markup=False)
        raise SystemExit(2)
    except ValueError as exc:
        mark_next_step_named()
        _error(f"✗ {exc}", markup=False)
        _, recovery = _failure_details(exc)
        _error(f"Next: {selected_command(recovery)}", markup=False)
        raise SystemExit(1)
    mark_next_step_named()
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        _error(f"Next: {selected_command(next_command + ' --json')}", markup=False)
        return
    if issue is not None:
        _print_issue(result)
    else:
        _print_changes(result, project)
    _next(next_command)


def _print_issue(item: dict) -> None:
    head = [f"{item['id']}  {escape(item['title'])}",
            f"  {escape(item['status'] or 'no status')} · assignee {escape(item['assignee'] or 'none')}"
            f"{' (you)' if item['assigned_to_you'] else ''} · updated {item['time']}",
            f"  {item['link']}", ""]
    for line in head + [escape(item["text"])]:
        _print(line)


def _print_changes(result: dict, project) -> None:
    items = result["items"]
    scope = f"in {project}" if project else "you are involved in"
    _print(f"{style.count(len(items))} {'issue' if len(items) == 1 else 'issues'} {scope} changed since {result['since']}")
    for item in items:
        _print(f"  {style.muted(item['time'])}  {item['id']:<12}  {escape(item['status'] or '')}  {escape(item['title'])}")


def _failure_details(exc: Exception) -> tuple[str, str]:
    """Classify typed failures and name one executable recovery command."""
    from ...useful_tools.jira import JiraConfigError, JiraAuthError, JiraPermissionError

    if isinstance(exc, OSError):
        return "local_error", "co jira --help"
    if isinstance(exc, JiraAuthError):
        return "reauth_required", "co jira verify"
    if isinstance(exc, JiraPermissionError):
        return "permission_denied", "co jira --help"
    if isinstance(exc, JiraConfigError):
        return "invalid_configuration", "co jira verify --help"
    return "read_failed", "co jira --help"

def _handle_error(exc: Exception, as_json: bool, *, scope: dict | None = None) -> None:
    msg = str(exc).strip()
    code, recovery = _failure_details(exc)
    result = {"error": msg, "exit_code": 1, "source": "jira", "scope": scope or {},
              "error_code": code, "recovery_action": selected_tip(recovery)}
    if as_json:
        print(json.dumps(result))
    else:
        # With no scope the line read `Jira command failed (scope: {}).`, which says
        # nothing to a person; the reason on the next line already says what failed.
        if result['scope']:
            _error(f"Jira command failed (scope: {json.dumps(result['scope'])}).", markup=False)
        _error(style.error(msg))
    _error_next(recovery, as_json)
    sys.exit(1)


def handle_jira_verify(*, as_json: bool = False) -> None:
    """Verify Jira credentials and report the authorised account.

    JSON output: {"account": site_url, "account_id": ..., "display_name": ...}.
    Token and email are never included in any output.
    """
    from ...useful_tools.jira import JiraConfigError, JiraAuthError, JiraPermissionError
    try:
        info = _jira().verify_connection()
    except (JiraConfigError, JiraAuthError, JiraPermissionError, ValueError) as exc:
        _handle_error(exc, as_json)
        return
    if as_json:
        print(json.dumps({
            "account": info.get("site_url", ""),
            "account_id": info.get("accountId", ""),
            "display_name": info.get("displayName", ""),
        }))
        return
    _print(f"{style.ok('Connected to:')} {escape(info.get('site_url', ''))} "
                          f"({escape(info.get('displayName', ''))})")
    _next("co jira projects")


def handle_jira_projects(*, as_json: bool = False) -> None:
    """List all accessible Jira projects.

    JSON output: {"projects": [{"key": ..., "name": ...}, ...]}.
    Empty result: {"projects": []}.
    Errors: exit 1; JSON includes error, exit_code, source, scope, error_code and recovery_action.
    """
    from ...useful_tools.jira import JiraConfigError, JiraAuthError, JiraPermissionError
    try:
        projects = _jira().project_items()
    except (JiraConfigError, JiraAuthError, JiraPermissionError, ValueError) as exc:
        _handle_error(exc, as_json)
        return
    if as_json:
        print(json.dumps({"projects": projects}))
        return
    if not projects:
        _print("No accessible Jira projects found. Check the selected account's project access.")
        _next("co jira verify")
        return
    _print(f"Jira projects: {style.count(len(projects))}")
    for project in projects:
        _print(f"{escape(project.get('key', '')):<12}  {escape(str(project.get('name') or ''))}")
    _print("Read a selected issue in a listed project:")
    _next("co jira show --help")


def handle_jira_issues(
    project_key: str,
    issue_keys: list[str],
    *,
    as_json: bool = False,
) -> None:
    """Fetch Jira issues scoped to the given project and issue keys.

    Scope validation (empty set, key prefix, JQL injection) is enforced by the tool layer.
    JSON output: {"issues": [{"key": ..., "fields": {...}}, ...]}.
    """
    from ...useful_tools.jira import JiraConfigError, JiraAuthError, JiraPermissionError
    try:
        issues = _jira().issue_items(project_key, set(issue_keys))
    except (JiraConfigError, JiraAuthError, JiraPermissionError, ValueError) as exc:
        _handle_error(exc, as_json, scope={"projects": [project_key], "issues": sorted(set(issue_keys))})
        return
    if as_json:
        print(json.dumps({"issues": issues}))
        return
    if not issues:
        _print(f"No accessible matching issues found in {escape(project_key)}.")
        _next("co jira issues --help")
        return
    _print(f"Issues in {escape(project_key)}: {style.count(len(issues))}")
    for issue in issues:
        key = issue.get("key", "")
        summary = str((issue.get("fields") or {}).get("summary") or "(no summary)")
        _print(f"{escape(key):<16}  {escape(summary)}")
    _next(shlex.join(["co", "jira", "show", issue_keys[0], "--project", project_key]))




jira_app = typer.Typer(
    cls=_OneSuggestion,
    help="Read-only Jira Cloud access: verify credentials, list projects, read issues and their comments, or list live changes. No source copies are stored. "
         "Set JIRA_URL and JIRA_EMAIL with co env set; follow co jira verify --help for hidden token setup.",
    epilog="Example: co jira verify",
)

@jira_app.command("changes", epilog="Example: co jira changes --since 2026-11-01T00:00:00Z  |  "
                                    "co jira changes --project ALPHA --since 2026-11-01T00:00:00Z --json")
def _jira_changes(
    since: str = typer.Option(..., "--since", help="Read changes since an ISO time with its zone"),
    project: Optional[str] = typer.Option(None, "--project", help="Read every issue in this project instead of yours"),
    issues: Optional[List[str]] = typer.Option(None, "--issues", help="With --project: only this issue key; repeat as needed"),
    as_json: bool = typer.Option(False, "--json", help="Print since, until, scope and items as JSON"),
):
    """Read-only: list Jira issues changed since a time, oldest first; writes no files.

    Without --project it reads the issues you are involved in (assignee,
    reporter or watcher) in every project your token can read. With
    --project it reads every issue in that project instead; repeated
    --issues narrows that project to named issues. A new comment changes
    an issue too. Each item has id, version, time, title, project, status
    and link. Pass until as the next --since and keep one item per
    id/version: an issue changed while it was read can appear twice.
    Deleted or inaccessible issues are not listed. Exit 0 includes empty
    results; exit 1 means reading failed (no partial list), exit 2 means a
    wrong argument. Under --json, Next goes to stderr.
    Next: co jira show ALPHA-1
    """
    handle_jira_live(since=since, project=project, issues=issues, as_json=as_json)


@jira_app.command("show", epilog="Example: co jira show ALPHA-1  |  co jira show ALPHA-1 --json")
def _jira_show(
    issue: str = typer.Argument(..., help="One issue key, e.g. ALPHA-1"),
    project: Optional[str] = typer.Option(None, "--project", help="Reject an issue outside this project"),
    as_json: bool = typer.Option(False, "--json", help="Print the issue as the JSON item REM reads"),
):
    """Read-only: read one Jira issue live, with its comments; writes no files.

    text is the description, then every comment oldest first with its
    author and time, "(you)" after your own. --json also gives status,
    assignee, assigned_to_you, due, resolved_at, comments (each with
    author_id) and version. Citations jira:ALPHA-1 resolve with co jira
    show ALPHA-1; the version can differ from the one cited. A deleted or
    inaccessible issue fails honestly; no stored snapshot is substituted.
    Attachments and the change history are not read. Exit 0 on success,
    1 on source failure, 2 on a wrong argument.
    Next: co jira changes --since 2026-11-01T00:00:00Z
    """
    handle_jira_live(issue=issue, project=project, as_json=as_json)


@jira_app.command("verify", epilog="Example:  co jira verify --json")
def _jira_verify(
    as_json: bool = typer.Option(False, "--json", help="Output connection info as JSON"),
):
    """Read-only check of Jira access; display the authorised account and site.

    Configure the saved account (replace the example site and account email):

    \b
      co env set JIRA_URL https://your-team.atlassian.net
      co env set JIRA_EMAIL you@example.com
      read -rsp "Jira API token: " JIRA_API_TOKEN; echo
      co env set JIRA_API_TOKEN "$JIRA_API_TOKEN" --secret
      unset JIRA_API_TOKEN
      co jira verify

    JIRA_URL is the HTTPS site root, not an issue URL or page content.
    For https://your-team.atlassian.net/browse/DEMO-1 use only
    https://your-team.atlassian.net. The email is your Atlassian account email.
    Token input is hidden and saved encrypted; never put its literal value in a command argument.
    To fix an invalid URL, repeat only the JIRA_URL command above, then verify.

    After success, run co jira changes --since <time> for the issues you are
    involved in, or co jira projects to pick one project.
    Next: co jira projects
    Exit 0 confirms connectivity, not access to every project; exit 1 reports
    configuration, authentication, permission or provider failure with recovery.
    """
    handle_jira_verify(as_json=as_json)


@jira_app.command("projects", epilog="Example:  co jira projects --json")
def _jira_projects(
    as_json: bool = typer.Option(False, "--json", help="Output project list as JSON"),
):
    """Read-only listing of accessible Jira project keys and names.

    Run co jira verify first. Copy a listed key into --project for changes,
    or use it with known issue keys in issues. Empty means no accessible
    projects were returned, not that authentication necessarily failed.
    --json returns a projects array, empty or populated. Exit 1 reports a
    failed read; follow its recovery command before trusting the result.
    """
    handle_jira_projects(as_json=as_json)


@jira_app.command("issues", epilog="Example:  co jira issues ALPHA ALPHA-1 ALPHA-2 --json")
def _jira_issues(
    project_key: str = typer.Argument(..., help="Jira project key, e.g. ALPHA"),
    issue_keys: list[str] = typer.Argument(..., help="One or more issue keys, e.g. ALPHA-1 ALPHA-2"),
    as_json: bool = typer.Option(False, "--json", help="Output issues as JSON"),
):
    """Read-only fetch of known issue keys within PROJECT_KEY.

    Discover PROJECT_KEY with co jira projects; copy ISSUE_KEYS from your Jira
    project (for example ALPHA-1). All keys must belong to the selected project.
    This prints keys and summaries, or the returned issue fields with --json.
    It writes no local source files. Any missing requested key fails the read;
    the key may be absent, deleted or inaccessible to the selected account.
    Use changes to list updates or show to read one issue live.
    Exit 1 reports a failed read; argument errors exit 2.
    """
    handle_jira_issues(project_key, issue_keys, as_json=as_json)
