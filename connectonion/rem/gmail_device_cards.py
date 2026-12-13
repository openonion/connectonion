"""Only Google's own mailbox and the unsent REM device cards it contains."""

import base64
from email.message import EmailMessage
import json
import re

from googleapiclient.errors import HttpError

from .device_discovery import MAX_CARD_BYTES
from .files import RemError

SUBJECT = "ConnectOnion REM device card (do not send)"
USERINFO = "https://www.googleapis.com/oauth2/v2/userinfo"
SUBJECT_ID = re.compile(r"[0-9]{1,64}")


def _body(draft):
    payload = draft.get("message", {}).get("payload", {})
    headers = {entry["name"].casefold(): entry["value"] for entry in payload.get("headers", [])}
    if (headers.get("subject") != SUBJECT or payload.get("mimeType") != "text/plain"
            or any(key in headers for key in ("to", "cc", "bcc", "resent-to", "resent-cc", "resent-bcc"))):
        return None
    data = payload.get("body", {}).get("data", "")
    if not isinstance(data, str) or len(data) > (MAX_CARD_BYTES + 2) // 3 * 4:
        return None
    try:
        return base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True).decode("utf-8")
    except (ValueError, UnicodeError):
        return None


class GmailDeviceCards:
    def __init__(self, gmail):
        gmail._require_draft_write_scope()
        self.gmail = gmail
        self.service = gmail._get_service()

    def account_id(self):
        return google_account_id(self.gmail, self.service)

    def cards(self):
        drafts = self.service.users().drafts()
        page = None
        while True:
            listing = drafts.list(userId="me", q='subject:"ConnectOnion REM device card"',
                                  maxResults=100, pageToken=page).execute()
            for row in listing.get("drafts", ()):
                try:
                    draft = drafts.get(userId="me", id=row["id"], format="full",
                                       fields="message(payload(mimeType,headers,body))").execute()
                except HttpError as error:
                    if error.resp.status == 404:
                        continue  # Deleted after the list call.
                    raise
                yield row["id"], _body(draft)
            page = listing.get("nextPageToken")
            if not page:
                return

    def save_card(self, draft_id, body):
        message = EmailMessage()
        message["Subject"] = SUBJECT
        message.set_content(body)
        drafts = self.service.users().drafts()
        payload = {"message": {"raw": self.gmail._encode_message(message)}}
        if draft_id:
            drafts.update(userId="me", id=draft_id, body=payload).execute()
        else:
            drafts.create(userId="me", body=payload).execute()


def google_account_id(gmail, service=None):
    service = service or gmail._get_service()
    # Both calls use the same OAuth grant. The email checks that the mailbox
    # is that login's own mailbox; the signed card carries only the stable ID.
    response, raw = service._http.request(USERINFO, redirections=0)
    if response.status != 200:
        raise RemError(f"Google account identity lookup failed (HTTP {response.status}). Run co auth google.")
    try:
        profile = json.loads(raw)
        subject, email = profile["id"], profile["email"]
    except (ValueError, KeyError, TypeError):
        raise RemError("Google did not return a stable account identity. Run co auth google.") from None
    if (not isinstance(subject, str) or not SUBJECT_ID.fullmatch(subject)
            or profile.get("verified_email") is not True or not isinstance(email, str)
            or email.casefold() != gmail.get_account_email()):
        raise RemError("Gmail must be the signed-in Google account's own mailbox with a verified account ID.")
    return "google:" + subject
