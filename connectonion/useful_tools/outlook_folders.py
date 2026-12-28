"""Read-only Graph folder traversal for one delegated or personal mailbox. Outlook's own methods make the changes."""

from itertools import islice
import re
from urllib.parse import quote

from ..provider_credentials import ProviderCredentialError

IMMUTABLE = {"Prefer": 'IdType="ImmutableId"'}
METADATA = "internetMessageId,webLink,parentFolderId,hasAttachments"
# Graph's names for the folders Outlook made; they stay the same in every display language.
WELL_KNOWN = ("inbox", "sentitems", "drafts", "archive", "deleteditems", "junkemail", "outbox",
              "conversationhistory", "clutter", "scheduled", "syncissues")


def segment(value):
    if not value or value in {".", ".."}:
        raise ValueError("Supply a non-empty Outlook ID.")
    return quote(value, safe="@=")


class UnknownFolder(ValueError):
    """No folder has this path."""


class Mailbox:
    def __init__(self, client, address):
        self.client = client
        self.root = "/me"
        own = (client._credentials.get("EMAIL") or "").casefold()
        if address is not None and address.casefold() != own:
            if not re.fullmatch(r"[^@\s/?#]+@[^@\s/?#]+", address):
                raise ValueError("--mailbox needs a Microsoft 365 mailbox address.")
            if not client._credentials.scopes.intersection({"Mail.Read.Shared", "Mail.ReadWrite.Shared"}):
                # Replacing this sign-in with a read-only one would cost its send
                # and calendar rights, and a personal account has no shared
                # mailboxes to read (#3860). Add the work account beside it.
                raise ValueError(
                    f"--mailbox {address} needs Mail.Read.Shared, which this sign-in does not have. "
                    "Shared mailboxes need a work or school account. Next: co auth microsoft --read-only --add, "
                    "then co outlook --account <that account> inbox --mailbox " + address)
            self.root = f"/users/{segment(address)}"

    def pages(self, path, params=None):
        """Keep the opaque query intact and authorize only Graph requests."""
        seen = set()
        while path:
            if path in seen:
                raise ValueError("Microsoft Graph repeated a page. Retry this window.")
            seen.add(path)
            result = self.client._request("GET", path, headers=IMMUTABLE, **({"params": params} if params else {}))
            yield from result["value"]
            link = result.get("@odata.nextLink")
            if not link:
                break
            if not link.startswith(self.client.GRAPH_API_URL + "/"):
                raise ValueError("Invalid Microsoft Graph paging URL.")
            path = link.removeprefix(self.client.GRAPH_API_URL)
            params = None

    def children(self, parent):
        path = self.root + "/mailFolders"
        if parent:
            path += f"/{segment(parent)}/childFolders"
        return self.pages(path, {"$select": "id,displayName,childFolderCount,totalItemCount"})

    def folders(self, parent=None, prefix=""):
        for row in self.children(parent):
            path = prefix + row["displayName"]
            yield {**row, "path": path}
            if row.get("childFolderCount"):
                yield from self.folders(row["id"], path + "/")

    def named(self, parent, name):
        """IDs of the folders directly in `parent` with this name; Outlook ignores its case."""
        return [r["id"] for r in self.children(parent) if r["displayName"].casefold() == name.casefold()]

    def is_outlooks_own(self, folder):
        """Whether a resolved folder came with the mailbox. By ID, because its name is translated."""
        for name in WELL_KNOWN:
            try:
                own = self.client._request("GET", f"{self.root}/mailFolders/{name}",
                                           params={"$select": "id"}, headers=IMMUTABLE)
            except ProviderCredentialError as error:
                if error.status != 404:
                    raise
                continue  # Not every mailbox has all of them.
            if folder in (name, own["id"]):
                return True
        return False

    def resolve(self, folder):
        parts = folder.split("/")
        if not all(parts):
            raise ValueError("Use a path from co outlook folders.")
        parent = None
        if parts[0].casefold() == "inbox":
            parent = "inbox"  # A delegate can have access only to Inbox.
            parts.pop(0)
        for part in parts:
            matches = self.named(parent, part)
            if len(matches) != 1:
                raise UnknownFolder(f"Unknown or ambiguous folder: {folder}. Check co outlook folders.")
            parent = matches[0]
        return parent

    def messages(self, folder, start, end, unread, limit):
        if limit is not None and limit < 1:
            raise ValueError("--last must be positive.")
        params = {"$top": min(100, limit or 100), "$orderby": "receivedDateTime desc",
                  "$select": "id,from,toRecipients,subject,receivedDateTime,bodyPreview,isRead," + METADATA}
        if start or unread:
            params["$filter"] = f"receivedDateTime ge {start or '1970-01-01T00:00:00Z'}"
            if end:
                params["$filter"] += f" and receivedDateTime lt {end}"
            if unread:
                params["$filter"] += " and isRead eq false"
        path = self.root + f"/mailFolders/{segment(self.resolve(folder))}/messages"
        messages = list(islice(self.pages(path, params), limit))
        rows = self.client._email_dicts(messages)
        for row, msg in zip(rows, messages):
            row["to"] = [self.client._recipient(r) for r in msg.get("toRecipients", [])]
            row["folderPath"] = folder
        return sorted(rows, key=lambda row: row["date"]) if start else rows

    def message_path(self, message_id):
        return f"{self.root}/messages/{segment(message_id)}"
