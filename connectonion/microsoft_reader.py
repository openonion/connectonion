"""Microsoft mail-only consent for the broker and tenant-owned public clients."""

from datetime import datetime, timedelta, timezone
import time
from uuid import UUID

import httpx

from .provider_credentials import ProviderCredentialError

SCOPES = "User.Read Mail.Read Mail.Read.Shared offline_access"
RETRY = "co auth microsoft --read-only"


def check_scopes(scopes):
    granted = {s.removeprefix("https://graph.microsoft.com/") for s in scopes.replace(",", " ").split()}
    if not {"Mail.Read", "Mail.Read.Shared", "User.Read"} <= granted <= set(SCOPES.split()) | {"openid", "profile", "email"}:
        raise ProviderCredentialError("permission_denied", "Microsoft did not offer the requested read-only mail scopes.", RETRY)
    return " ".join(sorted(granted))


def _authority(tenant):
    return f"https://login.microsoftonline.com/{UUID(tenant)}/oauth2/v2.0"


def _credentials(token):
    try:
        expiry = datetime.now(timezone.utc) + timedelta(seconds=int(token["expires_in"]))
        data = {"access_token": token["access_token"], "expires_at": expiry.isoformat(),
                "scopes": check_scopes(token["scope"]), "mail_reader": "1"}
        if token.get("refresh_token"):
            data["refresh_token"] = token["refresh_token"]
        return data
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise ProviderCredentialError("invalid_response", "Invalid Microsoft read-only grant. Saved account unchanged.", RETRY) from exc


def _poll(authority, client_id, grant):
    deadline = time.monotonic() + grant["expires_in"]
    interval = max(1, grant["interval"])
    data = {"client_id": client_id, "device_code": grant["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}
    while time.monotonic() + interval < deadline:
        time.sleep(interval)
        reply = httpx.post(authority + "/token", data=data, timeout=15)
        result = reply.json()
        if reply.status_code == 200:
            return _credentials(result)
        if result.get("error") == "slow_down":
            interval += 5
        elif result.get("error") != "authorization_pending":
            break
    raise ValueError("Microsoft read-only sign-in expired or was declined.")


def authorize(app_id, tenant):
    """A tenant can approve its own public client without any broker access."""
    authority = _authority(tenant)
    client_id = str(UUID(app_id))
    response = httpx.post(authority + "/devicecode", data={"client_id": client_id, "scope": SCOPES}, timeout=15)
    if response.status_code != 200:
        raise ValueError("Enable public client flows on the Microsoft app and check its tenant.")
    grant = response.json()
    print(grant["message"], flush=True)
    credentials = _poll(authority, client_id, grant)
    if not credentials.get("refresh_token"):
        raise ValueError("Microsoft did not return offline access.")
    profile = httpx.get("https://graph.microsoft.com/v1.0/me", timeout=15,
                        headers={"Authorization": "Bearer " + credentials["access_token"]})
    if profile.status_code != 200:
        raise ValueError("Cannot confirm the Microsoft account.")
    user = profile.json()
    return dict(credentials, microsoft_email=user.get("mail") or user["userPrincipalName"],
                public_client_id=client_id, directory_id=str(UUID(tenant)))


def refresh(record, post):
    data = {"client_id": record.get("PUBLIC_CLIENT_ID"), "grant_type": "refresh_token",
            "refresh_token": record.get("REFRESH_TOKEN"), "scope": SCOPES}
    response = post(_authority(record.get("DIRECTORY_ID")) + "/token", data=data, timeout=15)
    if response.status_code != 200:
        raise ProviderCredentialError("reauth_required", "Could not refresh Microsoft read-only mail.", record.auth_command)
    return _credentials(response.json())
