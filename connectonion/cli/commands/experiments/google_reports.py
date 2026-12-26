"""One read-only Google sign-in for co ga4 and co gsc, kept in co's own encrypted store.

gcloud can make such a login too, but it insists on the cloud-platform permission, which is
control of every Google Cloud project the person has, and it overwrites the login other tools use.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

from .api import ExperimentError, json_file, request

PREFIX = "https://www.googleapis.com/auth/"
SCOPES = {PREFIX + "analytics.readonly", PREFIX + "webmasters.readonly"}
CONSENT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
SAVED = "GOOGLE_REPORTS_LOGIN"
AGAIN = "Nothing was saved. Next: co ga4 login --input-file <file>"


def saved_login():
    """The login made by co ga4 login, or None. A GOOGLE_APPLICATION_CREDENTIALS file goes first."""
    from google.oauth2.credentials import Credentials

    from ....environment import load_environment, setting

    load_environment()
    text = setting(SAVED)
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or not text:
        return None
    return Credentials.from_authorized_user_info(json.loads(text))


def access(scope: str) -> tuple:
    """An access token and the project to bill, from the saved login or Application Default Credentials."""
    import google.auth
    from google.auth.exceptions import GoogleAuthError, TransportError
    from google.auth.transport.requests import Request

    try:
        credentials = saved_login() or google.auth.default(scopes=[PREFIX + scope])[0]
        credentials.refresh(Request())
    except TransportError:
        raise ExperimentError("Google's sign-in service could not be reached. Next: check the network and run it again") from None
    except GoogleAuthError:
        raise ExperimentError(f"The Google sign-in with {scope} is missing or has ended (after 7 days while your app is "
                              "in Testing). Next: co ga4 login --help, or co ga4 --help for the gcloud way") from None
    return credentials.token, getattr(credentials, "quota_project_id", None)


def _client(path: str) -> dict:
    data = json_file(path)
    client = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(client, dict) or not client.get("client_id") or not client.get("client_secret"):
        raise ExperimentError("That file is not the OAuth client of a Desktop app. Next: create one at "
                              "https://console.cloud.google.com/apis/credentials (type: Desktop app) and download its JSON")
    return client


def _receiver(state: str, answer: dict) -> HTTPServer:
    """A one-time page on this computer that Google sends the browser back to."""

    class Back(BaseHTTPRequestHandler):
        def do_GET(self):
            query = {name: values[0] for name, values in parse_qs(urlparse(self.path).query).items()}
            ours = secrets.compare_digest(query.get("state", "").encode(), state.encode())
            if ours:
                answer.update(query)
            self.send_response(200 if ours else 400)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Google answered. Go back to the terminal." if ours else b"Unknown request.")

        def log_message(self, *args):  # the address holds the one-time code
            pass

    return HTTPServer(("127.0.0.1", 0), Back)


def _consent(client: dict, wait: int) -> dict:
    """Send the person to Google and return the token answer."""
    verifier, state, answer = secrets.token_urlsafe(64), secrets.token_urlsafe(24), {}
    proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with _receiver(state, answer) as server:
        back = f"http://127.0.0.1:{server.server_port}/"
        link = CONSENT + "?" + urlencode({
            "client_id": client["client_id"], "redirect_uri": back, "response_type": "code",
            "scope": " ".join(sorted(SCOPES)), "state": state, "code_challenge": proof, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent"})
        print(f"Approve both read-only permissions in a browser on this computer:\n{link}", flush=True)
        webbrowser.open(link)
        end = time.monotonic() + wait
        while not answer and time.monotonic() < end:
            server.timeout = 1
            server.handle_request()
    if not answer.get("code"):
        raise ExperimentError(f"Google was not approved ({answer.get('error', 'no answer in time')}). {AGAIN}")
    return request(TOKEN, method="POST", form={
        "client_id": client["client_id"], "client_secret": client["client_secret"], "code": answer["code"],
        "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": back})


def login(input_file: str, wait: int) -> Optional[int]:
    """Sign in, save it encrypted, and return in how many days it ends when Google says so."""
    from ....environment import global_config_dir
    from ....secret_store import MissingAgentKey, put, read_agent_key

    client = _client(input_file)
    try:
        read_agent_key(global_config_dir())  # refuse before the person has approved anything, not after
    except MissingAgentKey as error:
        raise ExperimentError(str(error)) from None
    answer = _consent(client, wait)
    missing = SCOPES - set(answer.get("scope", "").split())
    if missing or not answer.get("refresh_token"):
        names = ", ".join(sorted(scope.removeprefix(PREFIX) for scope in missing)) or "a sign-in that lasts"
        raise ExperimentError(f"Google did not grant {names}. {AGAIN}, and leave both boxes ticked")
    put(global_config_dir(), SAVED, json.dumps({
        "type": "authorized_user", "client_id": client["client_id"], "client_secret": client["client_secret"],
        "refresh_token": answer["refresh_token"]}))
    ends = answer.get("refresh_token_expires_in")
    return round(int(ends) / 86400) if ends else None
