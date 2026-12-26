"""TestFlight (#4287): builds, testers, notes and feedback, through the App Store Connect API."""

import re
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation, request, segment, text_file
from .apple_key import apple_token

appstore_app = group(
    "appstore",
    "TestFlight: test builds of your iPhone app, who tests them, the notes for testers, and their feedback.",
    "an App Store Connect API key. In your profile there choose Generate API Key and download the .p8 file. Save APPSTORE_KEY_ID with "
    "co env set, then run co appstore apps, which prints the command that saves the file. A key of the whole team also needs "
    "APPSTORE_ISSUER_ID",
    "builds com.example.app",
    writes="Adding a tester and changing notes only show a preview until --yes.",
)

API = "https://api.appstoreconnect.apple.com/v1"
APP = typer.Argument(..., help="Bundle ID, exact name or Apple ID of the app, from co appstore apps")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=200, help="How many, newest first")


def _apple(path: str, method: str = "GET", body=None, **params) -> dict:
    from ....environment import load_environment, setting

    load_environment()
    issuer = setting("APPSTORE_ISSUER_ID")
    who = {"iss": issuer} if issuer else {"sub": "user"}  # an individual key has no issuer
    token = apple_token("APPSTORE", {**who, "aud": "appstoreconnect-v1"})
    try:
        return request(f"{API}/{path}", token=token, method=method, body=body, params=params)
    except ExperimentError as error:
        if error.status == 401 and not issuer:
            raise ExperimentError(f"{error}\nIf this is a key of the whole team and not your own, it also needs the issuer ID "
                                  "from Users and Access > Integrations. Next: co env set APPSTORE_ISSUER_ID <id>",
                                  status=401) from None
        raise


def _app(wanted: str) -> dict:
    """The one app that is meant. Apple's filters may return more apps than the one with exactly this name."""
    if wanted.isdigit():
        return _apple(f"apps/{wanted}")["data"]
    field = "bundleId" if "." in wanted else "name"
    found = _apple("apps", **{f"filter[{field}]": wanted, "limit": 200})["data"]
    exact = [one for one in found if one["attributes"][field].casefold() == wanted.casefold()]
    if len(exact) != 1:
        raise ExperimentError(f"{len(exact)} apps of this account have the {'bundle ID' if '.' in wanted else 'name'} "
                              f"{wanted}. Next: co appstore apps")
    return exact[0]


def _related(answer: dict, one: dict, name: str) -> dict:
    """The attributes of what an item points to, from the answer's included list."""
    points = ((one.get("relationships") or {}).get(name) or {}).get("data") or {}
    return next((other["attributes"] for other in answer.get("included") or []
                 if (other["type"], other["id"]) == (points.get("type"), points.get("id"))), {})


def _more(answer: dict) -> int:
    """How many more there are than were asked for; 1 when Apple only says that there is another page."""
    total = ((answer.get("meta") or {}).get("paging") or {}).get("total")
    if total is None:
        return int(bool((answer.get("links") or {}).get("next")))
    return max(0, total - len(answer["data"]))


@appstore_app.command("apps", epilog="Example: co appstore apps")
def apps():
    """List your apps with bundle ID and Apple ID. Read-only."""
    answer = _apple("apps", sort="name", limit=200)
    emit({"apps": [{"name": one["attributes"]["name"], "bundle_id": one["attributes"]["bundleId"], "id": one["id"]}
                   for one in answer["data"]], "more": _more(answer)})


@appstore_app.command("builds", epilog="Example: co appstore builds com.example.app -n 5")
def builds(app: str = APP, limit: int = LIMIT):
    """List test builds: version, whether Apple has finished with each one, and until when it can be tested. Read-only."""
    answer = _apple("builds", **{"filter[app]": _app(app)["id"], "sort": "-uploadedDate", "limit": limit,
                                 "include": "preReleaseVersion,buildBetaDetail"})
    rows = []
    for one in answer["data"]:
        has, detail = one["attributes"], _related(answer, one, "buildBetaDetail")
        rows.append({"id": one["id"], "version": _related(answer, one, "preReleaseVersion").get("version"),
                     "build": has.get("version"), "uploaded": has.get("uploadedDate"), "expires": has.get("expirationDate"),
                     "expired": has.get("expired"), "processing": has.get("processingState"),
                     "for_team": detail.get("internalBuildState"), "for_others": detail.get("externalBuildState")})
    emit({"builds": rows, "more": _more(answer)})


def _groups(app_id: str) -> dict:
    return {one["id"]: one["attributes"] for one in _apple("betaGroups", **{"filter[app]": app_id, "limit": 200})["data"]}


@appstore_app.command("testers", epilog="Example: co appstore testers com.example.app")
def testers(app: str = APP, limit: int = typer.Option(100, "--limit", "-n", min=1, max=200, help="How many testers")):
    """List an app's tester groups and testers, with names and email addresses. Read-only."""
    app_id = _app(app)["id"]
    groups = _groups(app_id)
    answer = _apple("betaTesters", **{"filter[apps]": app_id, "limit": limit, "sort": "email", "include": "betaGroups",
                                      "limit[betaGroups]": 50})
    emit({"groups": [{"name": one["name"], "team_only": one.get("isInternalGroup")} for one in groups.values()],
          "testers": [{"email": one["attributes"].get("email"), "state": one["attributes"].get("state"),
                       "name": f"{one['attributes'].get('firstName') or ''} {one['attributes'].get('lastName') or ''}".strip(),
                       "groups": [groups[at]["name"] for at in _group_ids(one) if at in groups]}
                      for one in answer["data"]], "more": _more(answer)})


def _group_ids(tester: dict) -> list:
    pointed = ((tester.get("relationships") or {}).get("betaGroups") or {}).get("data") or []
    return [one["id"] for one in pointed]


def _one_group(app_id: str, wanted: str) -> tuple:
    groups = _groups(app_id)
    found = [at for at, one in groups.items() if one["name"].casefold() == wanted.casefold()]
    if len(found) != 1:
        names = ", ".join(one["name"] for one in groups.values()) or "none yet; make one in App Store Connect"
        raise ExperimentError(f"{len(found)} groups of this app are called {wanted}. It has: {names}. "
                              "Next: co appstore testers <app>")
    return found[0], groups[found[0]]


def _known(email: str) -> Optional[dict]:
    """Apple keeps one record for each address in the whole account, so a tester of another app is found here too."""
    found = _apple("betaTesters", **{"filter[email]": email, "include": "betaGroups", "limit": 200, "limit[betaGroups]": 50})
    return next((one for one in found["data"] if (one["attributes"].get("email") or "").casefold() == email.casefold()), None)


@appstore_app.command("add-tester", epilog='Example: co appstore add-tester com.example.app sam@example.com --group "Friends" --yes')
def add_tester(
    app: str = APP,
    email: str = typer.Argument(..., help="The tester's email address"),
    group_name: str = typer.Option(..., "--group", help="The app's tester group, from co appstore testers"),
    first: Optional[str] = typer.Option(None, "--first-name", help="First name, for someone new"),
    last: Optional[str] = typer.Option(None, "--last-name", help="Last name, for someone new"),
    yes: bool = typer.Option(False, "--yes", help="Add the tester; without this, only show what would happen"),
):
    """Add one person to a tester group. Sends the person an invitation by email, from Apple, only with --yes."""
    if not re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", email):
        raise ExperimentError(f"{email} is not an email address. Next: co appstore add-tester --help")
    group_id, chosen = _one_group(_app(app)["id"], group_name)
    known = _known(email)
    if known and group_id in _group_ids(known):
        emit({"already_in_group": email, "group": chosen["name"], "note": "Nothing was sent."})
        return
    if known:
        path, data = f"betaGroups/{segment(group_id)}/relationships/betaTesters", [{"type": "betaTesters", "id": known["id"]}]
    else:
        names = {name: value for name, value in (("firstName", first), ("lastName", last)) if value}
        path, data = "betaTesters", {"type": "betaTesters", "attributes": {"email": email, **names}, "relationships": {
            "betaGroups": {"data": [{"type": "betaGroups", "id": group_id}]}}}
    target = {"email": email, "group": chosen["name"], "team_only": chosen.get("isInternalGroup"), "app": app}
    if mutation(yes, "add a TestFlight tester", data, target, note=(
            "Apple sends this person an email that invites them to test, as soon as the group has a build they can use. The "
            "email cannot be taken back; the tester can be removed in App Store Connect.")):
        _apple(path, "POST", {"data": data})
        emit({"added": email, "group": chosen["name"], "note": "Apple sends the invitation."})


@appstore_app.command("notes", epilog="Example: co appstore notes BUILD_ID --input-file notes.txt --yes")
def notes(
    build_id: str = typer.Argument(..., help="Build ID from co appstore builds"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="New text, or - for stdin; without it, read the notes"),
    language: Optional[str] = typer.Option(None, "--language", help="Such as en-US; needed when the build has none or several"),
    yes: bool = typer.Option(False, "--yes", help="Save the new text; without this, only show it"),
):
    """Read what testers see under What to Test for a build, or with --input-file and --yes change it. Writes one language."""
    there = {one["attributes"]["locale"]: one for one in _apple(f"builds/{segment(build_id)}/betaBuildLocalizations")["data"]}
    if input_file is None:
        emit({"notes": {name: one["attributes"].get("whatsNew") for name, one in there.items()}})
        return
    text = text_file(input_file).strip()
    if not text:
        raise ExperimentError(f"--input-file {input_file} is empty. Next: co appstore notes --help")
    if language is None and len(there) != 1:
        raise ExperimentError(f"Say which language with --language. The build has notes in: {', '.join(there) or 'none'}. "
                              "Next: co appstore notes --help")
    language = language or next(iter(there))
    old = there.get(language)
    if not mutation(yes, "change the notes for testers", text, {"build": build_id, "language": language}, note=(
            f"Testers see this text in TestFlight. It replaces: {old['attributes'].get('whatsNew')!r}" if old else
            "Testers see this text in TestFlight. There is none in this language yet.")):
        return
    if old:
        _apple(f"betaBuildLocalizations/{segment(old['id'])}", "PATCH", {"data": {
            "type": "betaBuildLocalizations", "id": old["id"], "attributes": {"whatsNew": text}}})
    else:
        _apple("betaBuildLocalizations", "POST", {"data": {
            "type": "betaBuildLocalizations", "attributes": {"locale": language, "whatsNew": text},
            "relationships": {"build": {"data": {"type": "builds", "id": build_id}}}}})
    emit({"saved": language, "build": build_id})


@appstore_app.command("feedback", epilog="Example: co appstore feedback com.example.app -n 10")
def feedback(app: str = APP, limit: int = LIMIT):
    """List what testers sent, newest first: comments with links to their screenshots, and crashes. Leaves out who sent it. Read-only."""
    app_id, rows, more = _app(app)["id"], [], 0
    for kind, path in (("screenshot", "betaFeedbackScreenshotSubmissions"), ("crash", "betaFeedbackCrashSubmissions")):
        answer = _apple(f"apps/{app_id}/{path}", sort="-createdDate", limit=limit, include="build")
        more += _more(answer)
        for one in answer["data"]:
            has = one["attributes"]
            rows.append({"kind": kind, "id": one["id"], "sent": has["createdDate"], "comment": has.get("comment"),
                         "build": _related(answer, one, "build").get("version"), "device": has.get("deviceModel"),
                         "os": has.get("osVersion"),
                         **({"screenshots": [picture["url"] for picture in has.get("screenshots") or []]}
                            if kind == "screenshot" else {})})
    rows.sort(key=lambda row: row["sent"], reverse=True)
    emit({"feedback": rows[:limit], "more": more + max(0, len(rows) - limit)})


@appstore_app.command("crash-log", epilog="Example: co appstore crash-log CRASH_ID > crash.txt")
def crash_log(crash_id: str = typer.Argument(..., help="ID of a crash from co appstore feedback")):
    """Print the log of one crash as plain text. Read-only."""
    print(_apple(f"betaFeedbackCrashSubmissions/{segment(crash_id)}/crashLog")["data"]["attributes"]["logText"])
