"""co canva (#4263): find, create and export Canva designs, through Canva's REST API and the user's own app."""

import base64
import hashlib
import secrets
import time
from enum import Enum
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, with_cached_token
from .download import download

API = "https://api.canva.com/rest/v1/"
TOKEN = "https://api.canva.com/auth/v1/oauth/token"
APPROVE = "https://www.canva.com/api/oauth/authorize"
BACK = "http://127.0.0.1:3001/oauth/redirect"  # the address in Canva's own examples; nothing needs to answer there
SCOPES = "design:meta:read design:content:read design:content:write"
Kind = Enum("Kind", {kind: kind for kind in ("presentation", "doc")}, type=str)
ENDINGS = ("png", "jpg", "pdf", "pptx", "gif")

canva_app = group(
    "canva",
    "Canva: find a design, have Canva make a presentation or a document, save a design as a file.",
    "create an app at https://www.canva.com/developers/apps (Anyone on Canva; it can stay a draft), tick "
    f"{SCOPES.replace(' ', ', ')}, add the redirect URL {BACK}, save CANVA_CLIENT_ID and CANVA_CLIENT_SECRET with "
    "co env set, then co canva connect",
    'search "launch poster"',
    writes="create Creates a design with --yes and uses AI credits; export writes files on this computer.",
)


def _saved(name: str) -> Optional[str]:
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


def _keep(name: str, value: str) -> None:
    from ....environment import global_config_dir
    from ....secret_store import put

    put(global_config_dir(), name, value)


def _token(**form) -> dict:
    """Ask for tokens and save the next refresh token, because Canva accepts each one once."""
    try:
        answer = request(TOKEN, method="POST", form=form,
                         auth=httpx.BasicAuth(key("CANVA_CLIENT_ID"), key("CANVA_CLIENT_SECRET")))
    except ExperimentError as error:
        said = {400: "Canva did not accept this sign-in: it was used already, or it has ended. Next: co canva connect",
                401: "Canva refused CANVA_CLIENT_ID or CANVA_CLIENT_SECRET. Next: copy both again from your app at "
                     "https://www.canva.com/developers/apps"}.get(error.status)
        raise ExperimentError(said or str(error), status=error.status) from None
    if not answer.get("refresh_token"):
        raise ExperimentError("Canva returned no sign-in that can be renewed. Next: co canva connect")
    _keep("CANVA_REFRESH_TOKEN", answer["refresh_token"])
    return answer


def _renew() -> dict:
    """One command at a time, so that two running at once do not use the same refresh token."""
    from ....env_file import env_lock
    from ....environment import global_config_dir

    with env_lock(global_config_dir() / "canva-sign-in"):
        refresh = _saved("CANVA_REFRESH_TOKEN")
        if not refresh:
            raise ExperimentError("Canva is not connected. Next: co canva connect")
        return _token(grant_type="refresh_token", refresh_token=refresh)


def _canva(path: str, **kwargs) -> dict:
    return with_cached_token(cache_name("canva", key("CANVA_CLIENT_ID")), _renew,
                             lambda token: request(API + path, token=token, **kwargs), retry=True)


def _finished(path: str, body: dict, wait: int, later: str) -> dict:
    """Start one job and look every 2 seconds until it ends."""
    job = _canva(path, method="POST", body=body)["job"]
    ends = time.monotonic() + wait
    while job["status"] == "in_progress":
        if time.monotonic() > ends:
            raise ExperimentError(f"Canva is still working after {wait} seconds and goes on without us. Next: {later}")
        time.sleep(2)
        job = _canva(f"{path}/{segment(job['id'])}")["job"]
    if job["status"] != "success":
        error = job.get("error") or {}
        raise ExperimentError(f"Canva could not do it: {error.get('message')} ({error.get('code')}). Next: change the "
                              "request, or open the design at canva.com")
    return job


def _design(found: dict) -> dict:
    return {"id": found["id"], "title": found.get("title"), "pages": found.get("page_count"),
            "edit": found["urls"]["edit_url"]}


@canva_app.command("connect", epilog="Example: co canva connect  |  co canva connect '<address>'")
def connect(address: Optional[str] = typer.Argument(
        None, help="The whole address your browser shows after you approve, in quotes; omit to get the link")):
    """Print the link to sign in, then finish with the address you land on. Writes a sign-in that renews itself to the encrypted store."""
    if not address:
        state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(64)
        _keep("CANVA_SIGN_IN", f"{state} {verifier}")
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode({"response_type": "code", "client_id": key("CANVA_CLIENT_ID"), "redirect_uri": BACK,
                           "scope": SCOPES, "state": state, "code_challenge": proof, "code_challenge_method": "S256"})
        print("Open this and approve. The page after it cannot load, which is expected: copy its whole address.\n"
              f"{APPROVE}?{query}\nNext: co canva connect '<address>'")
        return
    given = {name: values[0] for name, values in parse_qs(urlparse(address).query).items()}
    state, _, verifier = (_saved("CANVA_SIGN_IN") or "").partition(" ")
    if not given.get("code") or not state or given.get("state") != state:
        reason = f" Canva said: {given['error']}." if given.get("error") else ""
        raise ExperimentError(f"That address does not finish the last sign-in.{reason} Next: co canva connect, open the "
                              "new link, and copy the whole address in quotes")
    _token(grant_type="authorization_code", code=given["code"], code_verifier=verifier, redirect_uri=BACK)
    print("Canva is connected, and the sign-in renews itself. Next: co canva search")


@canva_app.command("search", epilog='Example: co canva search "launch poster"')
def search(
    words: Optional[str] = typer.Argument(None, help="Words to look for; omit for all designs"),
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="How many designs"),
    after: Optional[str] = typer.Option(None, help="next from the answer before, for more"),
):
    """List your designs and those shared with you: ID, title, pages and a link to edit. next is there when there are more. Read-only."""
    found = _canva("designs", params={"query": words, "limit": limit, "continuation": after})
    emit({"designs": [_design(one) for one in found["items"]], "next": found.get("continuation")})


@canva_app.command("create", epilog='Example: co canva create "Five slides on our launch, dark background" --yes')
def create(
    brief: str = typer.Argument(..., help="What it is about, the words it must have, how it should look; up to 5,000 characters"),
    kind: Kind = typer.Option(Kind.presentation, "--type", help="Canva's API makes these two from words, and no posters"),
    wait: int = typer.Option(300, min=10, max=1800, help="Seconds to wait for Canva"),
    yes: bool = typer.Option(False, help="Create it; otherwise preview"),
):
    """Creates a presentation or a document from your words, with Canva's AI, in your own Canva. Prints its ID and link."""
    if not brief.strip() or len(brief) > 5000:
        raise ExperimentError(f"The brief has {len(brief)} characters; Canva takes 1 to 5,000. Next: co canva create --help")
    body = {"brief": brief, "design_type": {"type": "preset", "name": kind.value}}
    if not mutation(yes, f"Create a Canva {kind.value}", body,
                    note="Uses the AI credits of the user's Canva plan. Running it twice makes two. co cannot delete a "
                         "design: do that at canva.com."):
        return
    job = _finished("generations", body, wait, "co canva search, in a minute. Do not repeat create: it uses credits again")
    emit(_design(job["result"]["design"]))


@canva_app.command("export", epilog="Example: co canva export DAFVztcvd9z --output poster.png")
def export(
    design: str = typer.Argument(..., help="Design ID from co canva search"),
    output: Path = typer.Option(..., "--output", "-o", help=f"File to write; its ending decides the format: {', '.join(ENDINGS)}"),
    yes: bool = typer.Option(False, help="Replace files that are already there"),
):
    """Save a design as a file and print its path. More than one file becomes poster-1.png, poster-2.png. Read-only in Canva; a file already here is kept unless --yes."""
    output = output.expanduser()
    kind = output.suffix.lower().lstrip(".").replace("jpeg", "jpg")
    if kind not in ENDINGS:
        raise ExperimentError(f"{output} must end in {', '.join('.' + one for one in ENDINGS)}. Next: --output poster.png")
    links = _finished("exports", {"design_id": design, "format": {"type": kind}}, 300, "run the same command again")["urls"]
    paths = [output] if len(links) == 1 else [
        output.with_stem(f"{output.stem}-{page}") for page in range(1, len(links) + 1)]
    if (there := [str(path) for path in paths if path.exists()]) and not yes:
        raise ExperimentError(f"{', '.join(there)} already here, so nothing was saved. Next: add --yes to replace, or "
                              "choose another --output")
    output.parent.mkdir(parents=True, exist_ok=True)
    for link, path in zip(links, paths):
        download(link, path, "Canva", "run the same command again")
        emit({"saved": str(path), "bytes": path.stat().st_size})
