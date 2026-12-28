"""
Purpose: OneDrive / SharePoint folders and files shared by link, for agents and `co onedrive` (#3679)
LLM-Note:
  Dependencies: imports from [base64, mimetypes, pathlib, urllib.parse, httpx, useful_tools/outlook.Outlook] | imported by [useful_tools/__init__.py, cli/commands/onedrive_commands.py, cli/commands/experiments/microsoft.py (save_item)] | requires a Files.* scope from 'co auth microsoft' (the full sign-in asks for OneDrive) | tested by [tests/unit/test_onedrive.py]
  Data flow: a share link → Graph /shares/u!<base64url>/driveItem → its drive and item ids → list children, download through the item's pre-authenticated downloadUrl, or upload into the folder (one PUT up to 4 MB, an upload session in 5 MiB chunks above)
  State/Effects: upload_to_shared() writes one file into the shared folder and never replaces one unless replace=True; download_shared() and save_item() write one local file and refuse to overwrite
  Errors: ValueError naming `co auth microsoft` when no file scope was granted; ValueError for a link to a file where a folder is needed, a name not in the folder, or an existing local file | Graph refusals surface as ProviderCredentialError like Outlook's (403: the link does not grant this)

OneDrive tool: read and add files in a folder someone shared with you by link.
It works from a personal Microsoft account when the link itself grants access,
which is how a partner's SharePoint folder usually arrives.

Usage:
    from connectonion import Agent, OneDrive
    agent = Agent("files", tools=[OneDrive()])
"""

import base64
import mimetypes
from pathlib import Path
from urllib.parse import quote

import httpx

from .outlook import Outlook

# Any of these lets Graph resolve a share link; Files.ReadWrite(.All) is what
# the full `co auth microsoft` sign-in asks for (#1887).
FILE_SCOPES = ("Files.ReadWrite", "Files.ReadWrite.All", "Files.Read", "Files.Read.All", "Sites.ReadWrite.All")
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024
CHUNK = 16 * 320 * 1024          # 5 MiB; Graph wants a multiple of 320 KiB
TIMEOUT = 120
LINK_REFUSED = ("Microsoft refused (HTTP 403): this link does not let the signed-in account {what}. "
                "Ask its owner for a link that can edit, or sign in with the account it was shared with: "
                "co auth microsoft")
LINK_GONE = ("Microsoft found nothing at this link (HTTP 404): it may have expired, been removed, or be "
             "shared only with other people. Check the link, or sign in with the account it was shared "
             "with: co auth microsoft")


def share_id(link: str) -> str:
    """Graph's id for a sharing URL: u! and the URL in unpadded base64url."""
    return "u!" + base64.urlsafe_b64encode(link.strip().encode()).decode().rstrip("=")


def save_item(item: dict, to: str = ".") -> str:
    """Save a Graph driveItem's bytes to a path, or under its own name in a folder. Returns the local path."""
    target = Path(to).expanduser()
    target = target / Path(item["name"]).name if target.is_dir() else target
    if target.exists():
        raise ValueError(f"{target} already exists; nothing was downloaded. Pass another --to path.")
    with httpx.stream("GET", item["@microsoft.graph.downloadUrl"], timeout=TIMEOUT,
                      follow_redirects=True) as response:
        if not response.is_success:
            # The address opens the file without a sign-in, so it stays out of the message.
            raise ValueError(f"Microsoft did not send the file (HTTP {response.status_code}); nothing was saved. "
                             "Try again.")
        with target.open("xb") as out:
            try:
                for chunk in response.iter_bytes():
                    out.write(chunk)
            except BaseException:
                # A download cut off part way must not leave half a file
                # behind: the next try would refuse it as already there.
                out.close()
                target.unlink(missing_ok=True)
                raise
    return str(target)


class OneDrive:
    """Files in OneDrive or SharePoint folders shared with you by link."""

    def __init__(self):
        # Outlook's credential record, token refresh and retries, composed so an
        # agent given OneDrive() is not also handed send() (as OneNote does).
        self._graph = Outlook.__new__(Outlook)
        credentials = self._graph._credentials
        scopes = credentials.get("SCOPES") or ""
        if not scopes:
            credentials.require_configured()
        if not set(scopes.replace(",", " ").split()) & set(FILE_SCOPES):
            raise ValueError("Missing Microsoft file scope: this sign-in did not ask for OneDrive.\n"
                             "Sign in again; the full sign-in asks for OneDrive and SharePoint:\n"
                             "  co auth microsoft")
        self._graph._access_token = None

    def _call(self, method: str, endpoint: str, **kwargs) -> dict:
        """One Graph call; a refused link is said in words about the link, not the sign-in."""
        from ..provider_credentials import ProviderCredentialError
        try:
            return self._graph._request(method, endpoint, timeout=TIMEOUT, **kwargs)
        except ProviderCredentialError as error:
            if getattr(error, "code", None) == "permission_denied":
                raise ValueError(LINK_REFUSED.format(what="add files to it" if method != "GET" else "open it")) from None
            if getattr(error, "status", None) == 404:
                raise ValueError(LINK_GONE) from None
            raise

    def shared_item(self, link: str) -> dict:
        """The file or folder a share link points at."""
        return self._call("GET", f"/shares/{share_id(link)}/driveItem")

    def list_shared(self, link: str) -> list[dict]:
        """What a shared folder holds, or the one file a file link points at."""
        item = self.shared_item(link)
        if "folder" not in item:
            return [item]
        drive = item["parentReference"]["driveId"]
        endpoint = f"/drives/{drive}/items/{item['id']}/children?$top=200"
        found = []
        while endpoint:
            page = self._call("GET", endpoint)
            found.extend(page.get("value", []))
            endpoint = (page.get("@odata.nextLink") or "").removeprefix(Outlook.GRAPH_API_URL) or None
        return found

    def download_shared(self, link: str, name: str = "", to: str = ".") -> str:
        """Save a shared file, or the file called `name` in a shared folder. Returns the local path."""
        items = self.list_shared(link)
        if name:
            items = [item for item in items if item.get("name") == name]
        files = [item for item in items if "file" in item]
        if len(files) != 1:
            raise ValueError(f"No file named {name!r} in that folder. See its files with: co onedrive ls <link>"
                             if name else "That link is to a folder; name the file: co onedrive get <link> <name>")
        return save_item(files[0], to)

    def upload_to_shared(self, path: str, link: str, replace: bool = False) -> dict:
        """Put a local file into a folder shared by link; an existing name is kept unless replace=True."""
        source = Path(path).expanduser()
        if not source.is_file():
            raise ValueError(f"No file at {path}")
        folder = self.shared_item(link)
        if "folder" not in folder:
            raise ValueError("That link is to a file, not a folder; ask for a link to the folder.")
        where = f"/drives/{folder['parentReference']['driveId']}/items/{folder['id']}:/{quote(source.name)}:"
        conflict = "replace" if replace else "fail"
        data = source.read_bytes()
        from ..provider_credentials import ProviderCredentialError
        try:
            if len(data) <= SIMPLE_UPLOAD_LIMIT:
                kind = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
                return self._call("PUT", f"{where}/content?@microsoft.graph.conflictBehavior={conflict}",
                                  content=data, headers={"Content-Type": kind})
            session = self._call("POST", f"{where}/createUploadSession",
                                 json={"item": {"@microsoft.graph.conflictBehavior": conflict}})
        except ProviderCredentialError as error:
            if getattr(error, "status", None) == 409:
                raise ValueError(f"The folder already has a file named {source.name}; nothing was replaced. "
                                 "To replace it, add --replace.") from None
            raise
        return self._chunks(session["uploadUrl"], data)

    @staticmethod
    def _chunks(upload_url: str, data: bytes) -> dict:
        """Send a large file in order; the upload URL carries its own authorisation."""
        for start in range(0, len(data), CHUNK):
            part = data[start:start + CHUNK]
            response = httpx.put(upload_url, content=part, timeout=TIMEOUT, headers={
                "Content-Range": f"bytes {start}-{start + len(part) - 1}/{len(data)}"})
            if response.status_code == 409:
                raise ValueError("The folder already has a file with this name; nothing was replaced. "
                                 "To replace it, add --replace.")
            response.raise_for_status()
        return response.json()
