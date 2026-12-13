"""Signed cards in the connected Microsoft user's own Drafts only."""

import re
from urllib.parse import quote

from .files import RemError

SUBJECT = "ConnectOnion REM device card (do not send)"
FOLDER = "/me/mailFolders/drafts/messages"


class OutlookDeviceCards:
    def __init__(self, outlook):
        outlook._require_scope("Mail.ReadWrite")
        self.outlook = outlook
        self.etags = {}

    def account_id(self):
        account = self.outlook._request("GET", "/me?$select=id").get("id")
        if not isinstance(account, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,128}", account):
            raise RemError("Microsoft did not supply a stable account ID.")
        return "microsoft:" + account

    def cards(self):
        path = (FOLDER + f"?$filter=subject eq '{SUBJECT}'"
                "&$select=id,subject,isDraft,toRecipients,ccRecipients,bccRecipients,body&$top=100")
        while path:
            result = self.outlook._request("GET", path, headers={"Prefer": 'outlook.body-content-type="text"'})
            for row in result.get("value", []):
                body = row.get("body") or {}
                valid = (row.get("subject") == SUBJECT and row.get("isDraft") is True
                         and all(row.get(k) == [] for k in ("toRecipients", "ccRecipients", "bccRecipients"))
                         and body.get("contentType", "").lower() == "text")
                if valid and row.get("@odata.etag"):
                    self.etags[row["id"]] = row["@odata.etag"]
                yield row["id"], body.get("content", "").strip() if valid else None
            link = result.get("@odata.nextLink", "")
            if link and not link.startswith(self.outlook.GRAPH_API_URL + FOLDER + "?"):
                raise RemError("Unexpected Outlook draft page. Retry the device scan.")
            path = link.removeprefix(self.outlook.GRAPH_API_URL)

    def save_card(self, draft_id, body):
        data = {"subject": SUBJECT, "body": {"contentType": "Text", "content": body}}
        self.outlook._request("POST", "/me/messages", json=data)
        # Never remove a draft the owner may have edited while this scan was running.
        if draft_id and draft_id in self.etags:
            self.outlook._request("DELETE", "/me/messages/" + quote(draft_id, safe=""),
                                  headers={"If-Match": self.etags[draft_id]})
