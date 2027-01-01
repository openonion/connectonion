"""Meta (#4232): what people answered in the lead forms of Facebook and Instagram ads. Read-only."""

import json
from datetime import datetime, timezone
from typing import Optional

import typer

from ..mail_window import parse_since
from .api import ExperimentError, emit, group, key, request

meta_app = group(
    "meta",
    "Meta: read what people answered in your Facebook lead ads.",
    "make an app at https://developers.facebook.com/apps, and in Meta's Graph API Explorer a User access token for it with "
    "leads_retrieval, pages_manage_ads, pages_read_engagement, pages_show_list and ads_management. Save it with "
    "co env set META_TOKEN <token> --secret. How to make it last 60 days: docs/cli/meta.md",
    "leads 1234567890 --since 1d",
    writes="Read-only.",
)

API = "https://graph.facebook.com/v27.0"
NEEDED = ("leads_retrieval", "pages_manage_ads", "pages_read_engagement", "pages_show_list", "ads_management")


def _meta(path: str, token: str, **params) -> dict:
    try:
        return request(f"{API}/{path}", token=token, params=params)
    except ExperimentError as error:
        if error.status not in (400, 401, 403):
            raise
        raise ExperimentError(_why(str(error)), status=error.status) from None


def _why(said: str) -> str:
    """Meta answers a missing permission and a wrong ID with much the same words, so ask it what the token may do."""
    try:
        granted = request(f"{API}/me/permissions", token=key("META_TOKEN")).get("data") or []
    except ExperimentError:
        return "Meta did not accept the token: it is wrong, or it has ended. Next: co env set META_TOKEN <new token> --secret"
    allowed = {one["permission"] for one in granted if one.get("status") == "granted"}
    if missing := [name for name in NEEDED if name not in allowed]:
        return (f"The token may not do this: it lacks {', '.join(missing)}. Next: make a new token with "
                f"{'them' if len(missing) > 1 else 'it'} in Meta's Graph API Explorer, then co env set META_TOKEN <token> --secret")
    reason = said.partition("The provider said: ")[2].partition("\n")[0] or "no reason given"
    return (f'Meta refused: "{reason}" ' "The token has every permission, so check the ID with co meta lead-forms. If the ID is "
            "right, this person may not see the leads. Next: Leads Access Manager, in the settings of Meta Business Suite")


def _rows(path: str, token: str, limit: int, **params) -> tuple:
    """(the first limit rows, whether Meta has more). The cursor is used and not Meta's next link, which can hold the token."""
    rows, after = [], None
    while True:
        answer = _meta(path, token, limit=min(100, limit), after=after, **params)
        rows += answer.get("data") or []
        paging = answer.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after") if paging.get("next") else None
        if not after or len(rows) >= limit:
            return rows[:limit], bool(after) or len(rows) > limit


@meta_app.command("lead-forms", epilog="Example: co meta lead-forms")
def lead_forms():
    """List the lead forms of every Page you manage: ID, name, status, and how many leads each has. Read-only."""
    pages, _ = _rows("me/accounts", key("META_TOKEN"), 500, fields="id,name,access_token")
    if not pages:
        raise ExperimentError("This token sees no Page. When you make it, Meta asks which Pages it may use: choose yours. "
                              "Next: make a new token in Meta's Graph API Explorer")
    found, problems = [], []
    for page in pages:
        try:
            forms, more = _rows(f"{page['id']}/leadgen_forms", page["access_token"], 500,
                                fields="id,name,status,leads_count,expired_leads_count,created_time")
        except ExperimentError as error:  # one Page that refuses should not hide the others
            problems.append({"page": page["name"], "problem": str(error)})
            continue
        found += [{"page": page["name"], **form} for form in forms]
        problems += [{"page": page["name"], "problem": "It has more than 500 forms; these are the first 500."}] if more else []
    if problems and not found:
        raise ExperimentError(problems[0]["problem"])
    emit({"forms": found, **({"problems": problems} if problems else {})})


def _answers(lead: dict, only: list) -> dict:
    given = {one["name"]: one.get("values") or [] for one in lead.get("field_data") or []}
    return {name: values[0] if len(values) == 1 else values for name, values in given.items() if not only or name in only}


def _window(since: Optional[str]) -> dict:
    if not since:
        return {}
    try:
        start = parse_since(since)
    except (ValueError, OverflowError) as error:
        raise ExperimentError(f"{error} Next: co meta leads FORM_ID --since 1d") from None
    if start > datetime.now(timezone.utc):
        raise ExperimentError("--since is in the future. Next: co meta leads FORM_ID --since 1d")
    return {"filtering": json.dumps([{"field": "time_created", "operator": "GREATER_THAN", "value": int(start.timestamp())}])}


@meta_app.command("leads", epilog="Example: co meta leads 1234567890 --since 1d --only full_name,phone_number")
def leads(
    form: str = typer.Argument(..., help="Form ID from co meta lead-forms"),
    since: Optional[str] = typer.Option(None, help="Only newer ones: 1d, 2w, 1m (30 days), or a date like 2026-12-01"),
    only: Optional[str] = typer.Option(None, help="Only these answers, by name, with commas: full_name,phone_number"),
    test: bool = typer.Option(False, "--test", help="Read the form's test lead, made with Meta's testing tool"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="How many at most"),
):
    """Print the answers people gave in one form, with the time and the ad. These are strangers' personal data, and co keeps no copy. Read-only."""
    if not form.isdigit():
        raise ExperimentError("A form ID is a number. Next: co meta lead-forms")
    if test and since:
        raise ExperimentError("A form has one test lead at a time, so --test goes without --since.")
    names = [name.strip() for name in (only or "").split(",") if name.strip()]
    rows, more = _rows(f"{form}/{'test_leads' if test else 'leads'}", key("META_TOKEN"), limit,
                       fields="id,created_time,ad_name,field_data", **_window(since))
    asked = {one["name"] for row in rows for one in row.get("field_data") or []}
    if rows and (unknown := [name for name in names if name not in asked]):
        raise ExperimentError(f"No lead here has an answer called {', '.join(unknown)}. The names are: "
                              f"{', '.join(sorted(asked))}. Next: co meta leads {form} --only <name>")
    found = [{"id": row.get("id"), "created": row.get("created_time"), "ad": row.get("ad_name"),
              "answers": _answers(row, names)} for row in rows]
    note = {"note": f"There are more than these {len(found)}. Next: a shorter --since, or --limit up to 1000"}
    emit({"leads": found, **(note if more else {})})
