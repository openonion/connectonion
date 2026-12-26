"""Google Home (#4385), through Home MCP, the server Google runs for its users' own agents.

https://developers.home.google.com/mcp/home and https://developers.home.google.com/reference/home/mcp
"""

import base64
import hashlib
import json
import secrets
from datetime import datetime
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import typer

from .api import ExperimentError, cache_name, emit, forget_token, group, key, mutation, request, with_cached_token
from .hosted_mcp import HostedMcp, json_inputs

googlehome_app = group(
    "googlehome",
    "Google Home: your devices, their state and history, and one command to one device.",
    "Google lets in subscribers of Google Home Premium Advanced in the United States only so far; everywhere else use co "
    "hass. You need your own Google Cloud project; https://developers.home.google.com/mcp/home has the steps. Save its client as "
    "GOOGLEHOME_CLIENT_ID and GOOGLEHOME_CLIENT_SECRET (--secret) with co env set, then run co googlehome login",
    "devices",
)

SERVER = "https://home.googleapis.com/mcp"
CONSENT, TOKEN = "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/home.platform.v2"
BACK = "http://127.0.0.1:8989/oauth/callback"  # nothing listens here: the person copies the address from the browser
WHO = ("Google's server for agents is open to Google Home Premium Advanced subscribers in the United States only so far, "
       "and the Home API must be enabled in your Google Cloud project. Next: "
       "https://developers.home.google.com/mcp/home, or co hass --help, which works in every country")
NOTE = "This acts on a real device at once. Someone may be beside it. co googlehome state shows how it is now."
PAGE, MOST = 100, 500
NAME = typer.Argument(..., help="Device name as in co googlehome devices, or its ID")


def _saved(name: str) -> Optional[str]:
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


def _keep(name: str, value: str) -> None:
    from ....environment import global_config_dir
    from ....secret_store import MissingAgentKey, put

    try:
        put(global_config_dir(), name, value)
    except MissingAgentKey as error:
        raise ExperimentError(str(error)) from None


def _token(form: dict) -> dict:
    client = {"client_id": key("GOOGLEHOME_CLIENT_ID"), "client_secret": key("GOOGLEHOME_CLIENT_SECRET")}
    try:
        return request(TOKEN, method="POST", form={**form, **client})
    except ExperimentError as error:
        if error.status not in (400, 401):
            raise
        raise ExperimentError("Google refused the sign-in: it has ended (after 7 days while your app is in Testing), the "
                              "address was used before, or the client ID and secret do not match. "
                              "Next: co googlehome login") from None


def _run(work, retry: bool = True):
    """work(server), signed in. A 403 gets one plain line about who may use this."""
    refresh = _saved("GOOGLEHOME_REFRESH_TOKEN")
    if not refresh:
        raise ExperimentError("Google Home is not connected. Next: co googlehome login")
    try:
        return with_cached_token(
            cache_name("googlehome", refresh), lambda: _token({"grant_type": "refresh_token", "refresh_token": refresh}),
            lambda token: work(HostedMcp("Google Home", "co googlehome", SERVER, f"Bearer {token}")), retry)
    except ExperimentError as error:
        if error.status == 403 or "PERMISSION_DENIED" in str(error):
            said = str(error).splitlines()[0].replace(" Inspect provider state before retrying a write.", "")
            raise ExperimentError(f"{said}\n{WHO}", status=error.status) from None
        raise


def _pages(server: HostedMcp, tool: str, arguments: dict, field: str) -> tuple:
    """(items, whether there are more than MOST). Google answers in pages and may send fewer than asked."""
    found, page = [], None
    while True:
        answer = server.call(tool, {**arguments, "pageSize": PAGE, **({"pageToken": page} if page else {})})
        if not isinstance(answer, dict):
            raise ExperimentError(f"Google Home's answer to {tool} has an unknown shape. Next: co googlehome devices")
        items = answer.get(field) or []
        found += items.get(field) or [] if isinstance(items, dict) else items  # history nests entries in entries
        if not answer.get("nextPageToken") or answer["nextPageToken"] == page or len(found) >= MOST:
            return found[:MOST], bool(answer.get("nextPageToken")) or len(found) > MOST
        page = answer["nextPageToken"]


def _find(server: HostedMcp, name: str) -> dict:
    found, _ = _pages(server, "list_home_resources", {"view": "VIEW_SUMMARY"}, "resources")
    hits = [one for one in found if name == one["id"] or name.lower() == (one.get("displayName") or "").lower()]
    if len(hits) != 1:
        several = "; ".join(f"{one['id']} ({one.get('type')})" for one in hits)
        raise ExperimentError(f"{len(hits)} devices are called {name}. "
                              + (f"Next: use an ID: {several}" if hits else "Next: co googlehome devices"))
    return hits[0]


def _commands(server: HostedMcp, device: dict) -> dict:
    """What this device can be told, by command name such as OnOff.On, from Google's own description of it."""
    arguments = {"view": "VIEW_FULL", "filter": {"resourceIds": [device["id"]]}}
    answer = server.call("list_home_resources", arguments)
    known = {one.get("id"): one for one in answer.get("resourceMetadata") or []}
    full = next((one for one in answer.get("resources") or [] if one["id"] == device["id"]), device)
    traits = (known.get(full.get("metadataId")) or {}).get("traits") or {}
    return {f"{trait}.{name.split('.')[-1]}": told for trait, about in traits.items()
            for name, told in (about.get("commands") or {}).items()}


def _wrong(told: dict, values: dict) -> str:
    """What is wrong with these parameters according to Google's description of the command, or nothing."""
    known = told.get("parameters") or {}
    wrong = [f"no parameter called {name}" for name in values if name not in known]
    wrong += [f"{name} is missing" for name, one in known.items() if one.get("required") and name not in values]
    for name, value in values.items():
        limits = ((known.get(name) or {}).get("numberParameter") or {}).get("allowedRange") or {}
        low, high = limits.get("min", value), limits.get("max", value)
        if isinstance(value, (int, float)) and not low <= value <= high:
            wrong.append(f"{name} must be from {low} to {high}")
    return "; ".join(wrong)


def _since(text: str) -> str:
    try:
        start = datetime.fromisoformat(datetime.now().date().isoformat() if text == "today" else text).astimezone()
    except ValueError:
        raise ExperimentError(f"{text} is not a time. Next: --since today, --since 2026-12-24 or "
                              "--since 2026-12-24T18:00") from None
    return start.isoformat(timespec="seconds")


@googlehome_app.command("login", epilog="Example: co googlehome login  |  co googlehome login '<address>'")
def login(address: Optional[str] = typer.Argument(
        None, help="The whole address your browser shows after you approve; omit to get the link")):
    """Print the link to sign in with Google, then finish with the address you land on. Writes a sign-in that renews itself to the encrypted store."""
    client = key("GOOGLEHOME_CLIENT_ID")
    if not address:
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
        _keep("GOOGLEHOME_SIGN_IN", f"{state} {verifier}")
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode({"client_id": client, "redirect_uri": BACK, "response_type": "code", "scope": SCOPE,
                           "state": state, "code_challenge": proof, "code_challenge_method": "S256",
                           "access_type": "offline", "prompt": "consent"})
        print(f"Open this and choose what the agent may use:\n{CONSENT}?{query}\nThe page you land on cannot load. That is "
              "expected: copy its whole address.\nNext: co googlehome login '<address>'")
        return
    query = {name: values[0] for name, values in parse_qs(urlparse(address).query).items()}
    state, _, verifier = (_saved("GOOGLEHOME_SIGN_IN") or "").partition(" ")
    if not query.get("code") or not state or query.get("state") != state:
        raise ExperimentError(f"That address does not finish the last sign-in ({query.get('error', 'no matching code')}). "
                              "Copy all of it, in quotes. Next: co googlehome login")
    answer = _token({"grant_type": "authorization_code", "code": query["code"], "redirect_uri": BACK,
                     "code_verifier": verifier})
    if not answer.get("refresh_token"):
        raise ExperimentError("Google returned no sign-in that lasts. Next: co googlehome login")
    _keep("GOOGLEHOME_REFRESH_TOKEN", answer["refresh_token"])
    forget_token(cache_name("googlehome", answer["refresh_token"]))
    print("Signed in. Next: co googlehome devices")


@googlehome_app.command("devices", epilog="Example: co googlehome devices")
def devices():
    """List every device with its name, ID, type, place and traits. Read-only."""
    found, more = _run(lambda server: _pages(server, "list_home_resources", {"view": "VIEW_SUMMARY"}, "resources"))
    names = {one["id"]: one.get("displayName") for one in found}
    emit({"devices": [{"name": one.get("displayName"), "id": one["id"], "type": one.get("type"),
                       "in": [names[parent] for parent in one.get("parentIds") or [] if names.get(parent)],
                       "traits": one.get("supportedTraits")} for one in found if one["id"].startswith("device@")],
          "more": more})


@googlehome_app.command("state", epilog='Example: co googlehome state "Living room lamp"')
def state(name: str = typer.Argument(..., help="Part of a device name, or a room, such as Kitchen")):
    """Read the state of every device whose name or room fits, with the time Google saw it. Read-only."""
    answer = _run(lambda server: server.call("list_home_states", {"resourceSearch": {"resourceDisplayNames": [name]}}))
    found = answer.get("states") if isinstance(answer, dict) else None
    if not found:
        raise ExperimentError(f"No device or room fits {name}. Next: co googlehome devices")
    emit(found)


@googlehome_app.command("commands", epilog='Example: co googlehome commands "Living room lamp"')
def commands(device: str = NAME):
    """List what one device can be told, with each parameter and its limits as Google describes them. Read-only."""
    emit(_run(lambda server: _commands(server, _find(server, device))))


@googlehome_app.command("set", epilog="Example: co googlehome set \"Living room lamp\" OnOff.On --yes  |  "
                                      "co googlehome set Lamp LevelControl.MoveToLevel '{\"level\": 40}' --yes")
def set_device(device: str = NAME,
               command: str = typer.Argument(..., help="A command from co googlehome commands, such as OnOff.Off"),
               parameters: str = typer.Argument("{}", help="Its parameters as one JSON object"),
               yes: bool = typer.Option(False, help="Do it; otherwise preview")):
    """Give one device one command, such as switching a lamp on. Changes it only with --yes, then prints its state; otherwise previews."""
    values = json_inputs(parameters)

    def work(server):
        found = _find(server, device)
        known = _commands(server, found)
        if command not in known:
            raise ExperimentError(f"{device} does not know {command}, only: {', '.join(known) or 'nothing'}. "
                                  f"Next: co googlehome commands \"{device}\"")
        if wrong := _wrong(known[command], values):
            raise ExperimentError(f"{command}: {wrong}. Next: co googlehome commands \"{device}\"")
        action = {"id": found["id"], "type": found.get("type"), "command": command, "parameters": values}
        about = {"name": found.get("displayName"), **{field: known[command].get(field)
                                                      for field in ("description", "sensitivityLevel")}}
        if mutation(yes, f"{command} on {found.get('displayName')}", action, about, NOTE):
            _act(server, action)

    _run(work, retry=False)


def _act(server: HostedMcp, action: dict) -> None:
    answer = server.call("run_home_actions", {"homeActionRequests": [action]})
    told = (answer.get("homeActionResponses") or [{}])[0] if isinstance(answer, dict) else {}
    if error := told.get("error"):
        raise ExperimentError(f"Google Home did not do it: {error.get('message')} (code {error.get('code')}). Google blocks "
                              "some actions itself, such as unlocking a door. Next: co googlehome state")
    try:
        now = server.call("list_home_states", {"filter": {"resourceIds": [action["id"]]}, "freshness": "DEFAULT"})
    except (ExperimentError, httpx.HTTPError):
        now = None  # the command went through, so a failed look must not read as a failed command
    emit({"accepted": bool(told), "command": action["command"], "states": now.get("states") if isinstance(now, dict) else now})


@googlehome_app.command("events", epilog="Example: co googlehome events --since today")
def events(since: str = typer.Option("today", help="today, or a date with or without a time, such as 2026-12-24T18:00"),
           captions: bool = typer.Option(False, help="Include what cameras saw in words. This describes people")):
    """Read what happened in your homes since a time. What cameras saw is described only with --captions. Read-only."""
    start = _since(since)

    def work(server):
        for home in server.call("list_homes", {}).get("structures") or []:
            found, more = _pages(server, "list_home_history", {"structureId": home["structureId"], "startTime": start,
                                 "includeCameraCaptions": captions}, "entries")
            yield {"home": home.get("displayName"), "since": start, "events": found, "more": more}

    emit(_run(lambda server: list(work(server))))
