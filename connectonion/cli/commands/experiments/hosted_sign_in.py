"""Sign in to a maker's hosted MCP server that lets any program register itself, so there is no key to copy.

https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization
"""

import base64
import hashlib
import json
import secrets
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

from .api import ExperimentError, request, with_cached_token
from .hosted_mcp import HostedMcp

BACK = "http://127.0.0.1:3001/callback"  # nothing needs to answer there: its address brings the code


class HostedSignIn:
    def __init__(self, maker: str, command: str, url: str):
        self.maker, self.command, self.url = maker, command, url
        name = maker.upper().replace(" ", "_")
        # Two records, so that a second connect leaves a working sign-in alone until it is finished.
        self.signed_in, self.started = f"{name}_SIGN_IN", f"{name}_SIGN_IN_STARTED"

    def _saved(self, name: str) -> dict:
        from ....environment import load_environment, setting

        load_environment()
        return json.loads(setting(name) or "{}")

    def _keep(self, name: str, sign_in: dict) -> None:
        from ....environment import global_config_dir
        from ....secret_store import SecretStoreError, put

        try:
            put(global_config_dir(), name, json.dumps(sign_in))
        except SecretStoreError as error:  # a computer where co was never set up; the message says what to run
            raise ExperimentError(str(error)) from None

    def _described(self, site: str, kind: str) -> Optional[dict]:
        """The site's public description of its sign-in, at one of the two places the standards name."""
        parsed = urlparse(self._public(site))
        for path in dict.fromkeys((parsed.path.rstrip("/"), "")):
            try:
                return request(f"https://{parsed.netloc}/.well-known/{kind}{path}")
            except ExperimentError as error:
                if error.status != 404:
                    raise
        return None

    def _public(self, url: str) -> str:
        """The maker may name another company's sign-in site, but never plain http or a machine in the home network."""
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or "." not in host or ":" in host or host.rpartition(".")[2].isdigit() \
                or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa")):
            raise ExperimentError(f"{self.maker}'s sign-in points to an address that is not a public https site, so it "
                                  "was stopped. Next: write to aaron@openonion.ai")
        return url

    def connect(self, address: Optional[str]) -> None:
        if address:
            return self._finish(address)
        place = self._described(self.url, "oauth-protected-resource") or {}
        origin = "https://" + urlparse(self.url).netloc
        login = self._described((place.get("authorization_servers") or [origin])[0], "oauth-authorization-server") or {}
        if missing := {"registration_endpoint", "authorization_endpoint", "token_endpoint"} - set(login):
            raise ExperimentError(f"{self.maker} does not say how a new program signs in ({', '.join(sorted(missing))} is "
                                  "missing). Next: write to aaron@openonion.ai")
        program = request(self._public(login["registration_endpoint"]), method="POST", body={
            "client_name": "co (ConnectOnion)", "redirect_uris": [BACK], "response_types": ["code"],
            "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": "none"})
        state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(64)
        self._keep(self.started, {"token_url": self._public(login["token_endpoint"]), "client_id": program["client_id"],
                                  "state": state, "verifier": verifier})
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = {"response_type": "code", "client_id": program["client_id"], "redirect_uri": BACK, "state": state,
                 "code_challenge": proof, "code_challenge_method": "S256", "resource": self.url}
        if place.get("scopes_supported"):
            query["scope"] = " ".join(place["scopes_supported"])
        page = self._public(login["authorization_endpoint"])
        print("Open this and approve. The page after it cannot load, which is expected: copy its whole address.\n"
              f"{page}{'&' if urlparse(page).query else '?'}{urlencode(query)}\nNext: {self.command} connect '<address>'")

    def _finish(self, address: str) -> None:
        given = {name: values[0] for name, values in parse_qs(urlparse(address).query).items()}
        sign_in = self._saved(self.started)
        if not given.get("code") or not sign_in.get("state") or given.get("state") != sign_in["state"]:
            raise ExperimentError(f"That address does not finish the last sign-in. Next: {self.command} connect, open the "
                                  "new link, and copy the whole address in quotes")
        with_cached_token(self._cache(sign_in), lambda: self._token(
            sign_in, grant_type="authorization_code", code=given["code"], redirect_uri=BACK,
            code_verifier=sign_in["verifier"]), lambda token: None, retry=False)
        print(f"{self.maker} is connected. Next: {self.command} --help")

    def _token(self, sign_in: dict, **form) -> dict:
        """Ask for tokens, and save the next refresh token when the maker sends one."""
        try:
            answer = request(sign_in["token_url"], method="POST",
                             form={**form, "client_id": sign_in["client_id"], "resource": self.url})
        except ExperimentError as error:
            if error.status not in (400, 401):
                raise
            raise ExperimentError(f"{self.maker} did not accept this sign-in: it was used already, or it has ended. "
                                  f"Next: {self.command} connect") from None
        kept = {name: sign_in[name] for name in ("token_url", "client_id")}
        self._keep(self.signed_in, {**kept, "refresh": answer.get("refresh_token") or sign_in.get("refresh")})
        return answer

    def _renew(self) -> dict:
        """One command at a time, so that two running at once do not use the same refresh token."""
        from ....env_file import env_lock
        from ....environment import global_config_dir

        with env_lock(global_config_dir() / f"{self.signed_in.lower()}-lock"):
            sign_in = self._saved(self.signed_in)
            if not sign_in.get("refresh"):
                raise ExperimentError(f"{self.maker} is not connected, or the sign-in has ended. Next: {self.command} connect")
            return self._token(sign_in, grant_type="refresh_token", refresh_token=sign_in["refresh"])

    def _cache(self, sign_in: dict) -> str:
        return f"{self.signed_in}:{sign_in.get('client_id')}"

    def server(self) -> HostedMcp:
        """The maker's MCP server, with a token that is renewed when it has ended."""
        try:
            return with_cached_token(self._cache(self._saved(self.signed_in)), self._renew, lambda token: HostedMcp(
                self.maker, self.command, self.url, f"Bearer {token}"), retry=True)
        except ExperimentError as error:
            if error.status != 401:
                raise
            raise ExperimentError(f"{self.maker} refused the sign-in, also after renewing it. "
                                  f"Next: {self.command} connect", status=401) from None
