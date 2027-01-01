"""
Purpose: Your own OneDrive by path, and OneDrive / SharePoint folders shared by link, for agents and `co onedrive` (#3679)
LLM-Note:
  Dependencies: imports from [base64, contextlib, mimetypes, pathlib, urllib.parse, httpx, useful_tools/outlook.Outlook] | imported by [useful_tools/__init__.py, cli/commands/onedrive_commands.py, cli/commands/experiments/microsoft.py (save_item)] | requires a Files.* scope from 'co auth microsoft' (the full sign-in reads files; changing your own needs Files.ReadWrite from 'co auth microsoft --excel') | tested by [tests/unit/test_onedrive.py, tests/unit/test_onedrive_own_files.py]
  Data flow: a share link → Graph /shares/u!<base64url>/driveItem → its drive and item ids; a path → /me/drive/root:/<path> → its item id | then list children, download through the item's pre-authenticated downloadUrl, or upload into the folder (one PUT up to 4 MB, an upload session in 5 MiB chunks above) | the *_onedrive methods return file_dict() dicts, the *_shared ones Graph's own
  State/Effects: uploads write one file and never replace one unless replace=True; downloads write one local file and refuse to overwrite; make_onedrive_folder() and move_in_onedrive() refuse a taken name; trash_in_onedrive() moves an item to OneDrive's recycle bin
  Errors: ValueError naming `co auth microsoft` when no file scope was granted; ValueError in words about the link or the path for what Graph refuses, a taken name, or an existing local file | ProviderCredentialError for an expired sign-in, or one that may only read

OneDrive tool: read, add and organise files in your own OneDrive, and read and
add files in a folder someone shared with you by link. The link form works from
a personal Microsoft account when the link itself grants access, which is how a
partner's SharePoint folder usually arrives.

Usage:
    from connectonion import Agent, OneDrive
    agent = Agent("files", tools=[OneDrive()])
"""

import base64
import mimetypes
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, unquote

import httpx

from .outlook import Outlook

# Any of these lets Graph resolve a share link. The full `co auth microsoft`
# sign-in asks for Files.Read.All, which only reads (#1887).
FILE_SCOPES = ("Files.ReadWrite", "Files.ReadWrite.All", "Files.Read", "Files.Read.All", "Sites.ReadWrite.All")
WRITE_SCOPES = ("Files.ReadWrite", "Files.ReadWrite.All", "Sites.ReadWrite.All")
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024
CHUNK = 16 * 320 * 1024          # 5 MiB; Graph wants a multiple of 320 KiB
TIMEOUT = 120
LINK_REFUSED = ("Microsoft refused (HTTP 403): this link does not let the signed-in account {what}. "
                "Ask its owner for a link that can edit, or sign in with the account it was shared with: "
                "co auth microsoft")
LINK_GONE = ("Microsoft found nothing at this link (HTTP 404): it may have expired, been removed, or be "
             "shared only with other people. Check the link, or sign in with the account it was shared "
             "with: co auth microsoft")

PATH_REFUSED = {
    400: "OneDrive does not accept this for {path} (HTTP 400): a name cannot hold any of \" * : < > ? / \\ |",
    403: "Microsoft refused (HTTP 403): this account may not do that with {path}.",
    404: "Microsoft found nothing at {path} (HTTP 404).",
    423: "{path} is locked (HTTP 423): it is open or checked out somewhere. Nothing was changed.",
    507: "Your OneDrive is full (HTTP 507); {path} was not saved.",
}


def share_id(link: str) -> str:
    """Graph's id for a sharing URL: u! and the URL in unpadded base64url."""
    return "u!" + base64.urlsafe_b64encode(link.strip().encode()).decode().rstrip("=")


def file_dict(item: dict, path: str = "") -> dict:
    """A Graph item in the shape GDrive uses, without its pre-authenticated download link."""
    return {
        **({"path": path} if path else {}),
        "id": item.get("id", ""),
        "name": item.get("name", ""),
        "type": "folder" if "folder" in item else item.get("file", {}).get("mimeType", ""),
        "modified": item.get("lastModifiedDateTime", ""),
        "size": item.get("size"),
        "link": item.get("webUrl", ""),
    }


def _clean(path: str) -> str:
    """'/Documents/2026/' as 'Documents/2026'; the top of the drive is ''."""
    if "://" in path:
        raise ValueError("That is a link; this takes a path in your own OneDrive, like Documents/report.pdf.")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise ValueError(f"{path}: write the path from the top of your OneDrive, without '..'.")
    return "/".join(parts)


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def _root(path: str) -> str:
    """Graph's address for a path from the top of the drive."""
    return f"/me/drive/root:/{quote(path)}" if path else "/me/drive/root"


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
    """Files in your own OneDrive, and in OneDrive or SharePoint folders shared with you by link."""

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

    def _call(self, method: str, endpoint: str, path: str | None = None, **kwargs) -> dict:
        """One Graph call; a refusal is said in words about the link, or about `path` in the owner's own drive."""
        from ..provider_credentials import ProviderCredentialError
        if path is not None and method != "GET" and not self._graph._credentials.scopes & set(WRITE_SCOPES):
            raise ProviderCredentialError(
                "permission_denied", "Your Microsoft sign-in may read your OneDrive but not change it. Add write "
                "access to your own files (Files.ReadWrite); --excel is the option that asks for it.",
                "co auth microsoft --excel")
        try:
            return self._graph._request(method, endpoint, timeout=TIMEOUT, **kwargs)
        except ProviderCredentialError as error:
            if path is not None:
                status = 403 if error.code == "permission_denied" else error.status
                if status in (None, 409):  # an expired sign-in; a taken name, which _creating explains
                    raise
                said = PATH_REFUSED.get(status, "Microsoft could not do this with {path} (HTTP {status}).")
                raise ValueError(said.format(path=path or "the top of your OneDrive", status=status)) from None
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
        return list(self._pages(f"{self._at(item)}/children?$top=200"))

    def _pages(self, endpoint: str | None, path: str | None = None):
        """Every item of a listing, page after page."""
        while endpoint:
            page = self._call("GET", endpoint, path=path)
            yield from page.get("value", [])
            endpoint = (page.get("@odata.nextLink") or "").removeprefix(Outlook.GRAPH_API_URL) or None

    @staticmethod
    def _at(item: dict, path: str | None = None) -> str:
        """Graph's address for an item by id: in the drive a link points into, or in the owner's own."""
        drive = "/me/drive" if path is not None else f"/drives/{item['parentReference']['driveId']}"
        return f"{drive}/items/{item['id']}"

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
        source = self._local(path)
        folder = self.shared_item(link)
        if "folder" not in folder:
            raise ValueError("That link is to a file, not a folder; ask for a link to the folder.")
        return self._upload(source, folder, replace)

    @staticmethod
    def _local(path: str) -> Path:
        source = Path(path).expanduser()
        if not source.is_file():
            raise ValueError(f"No file at {path}")
        return source

    @contextmanager
    def _creating(self, path: str | None, name: str, hint: str = ""):
        """Say what already has the name when Graph refuses to create it a second time."""
        from ..provider_credentials import ProviderCredentialError
        try:
            yield
        except ProviderCredentialError as error:
            if getattr(error, "status", None) != 409:
                raise
            if path is None:
                raise ValueError(f"The folder already has a file named {name}; nothing was replaced. {hint}") from None
            there = self._call("GET", _root(path), path=path)
            if "folder" in there:
                raise ValueError(f"{path} is already there, and is a folder; nothing was changed.") from None
            raise ValueError(f"{path} is already there: a file last changed "
                             f"{there.get('lastModifiedDateTime', '')[:10]}; nothing was changed. {hint}".strip()) from None

    def _upload(self, source: Path, folder: dict, replace: bool, path: str | None = None) -> dict:
        """Send a file into a folder; `path` is where it will be when that is the owner's own drive."""
        where = f"{self._at(folder, path)}:/{quote(source.name)}:"
        conflict = "replace" if replace else "fail"
        data = source.read_bytes()
        with self._creating(path, source.name, "To replace it, add --replace."):
            if len(data) <= SIMPLE_UPLOAD_LIMIT:
                kind = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
                return self._call("PUT", f"{where}/content?@microsoft.graph.conflictBehavior={conflict}", path=path,
                                  content=data, headers={"Content-Type": kind})
            session = self._call("POST", f"{where}/createUploadSession", path=path,
                                 json={"item": {"@microsoft.graph.conflictBehavior": conflict}})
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

    def _folder(self, path: str) -> dict:
        """The folder at a path in the owner's own drive."""
        item = self._call("GET", _root(path), path=path)
        if "folder" not in item:
            raise ValueError(f"{path} is a file, not a folder.")
        return item

    def list_onedrive(self, folder: str = "/") -> list[dict]:
        """List a folder of your own OneDrive, or the one file a path names.

        Args:
            folder: Path from the top of the drive, like "Documents/2026"; "/" is the top

        Returns:
            File dicts; `path` is what the other OneDrive tools take
        """
        path = _clean(folder)
        item = self._call("GET", _root(path), path=path)
        if "folder" not in item:
            return [file_dict(item, path)]
        return [file_dict(child, _join(path, child["name"]))
                for child in self._pages(f"{self._at(item, path)}/children?$top=200", path=path)]

    def search_onedrive(self, words: str, last: int = 20) -> list[dict]:
        """Search your own OneDrive by file name and content.

        Args:
            words: What to look for
            last: At most this many results

        Returns:
            File dicts; `path` is what the other OneDrive tools take
        """
        from ..provider_credentials import ProviderCredentialError
        if not words.strip():
            raise ValueError("Say what to look for.")
        # OData writes a quote inside a string twice.
        query = quote(words.replace("'", "''"), safe="")
        found = []
        for item in self._pages(f"/me/drive/root/search(q='{query}')?$top={min(last, 200)}", path=""):
            if "path" not in item.get("parentReference", {}):
                # Search results often leave out which folder they are in; the item itself says.
                try:
                    item = self._graph._request("GET", self._at(item, ""), timeout=TIMEOUT)
                except ProviderCredentialError as error:
                    if error.status == 404:  # deleted since the search index saw it
                        continue
                    raise
            folder = unquote(item["parentReference"].get("path", "").partition("root:")[2]).strip("/")
            found.append(file_dict(item, _join(folder, item["name"])))
            if len(found) == last:
                break
        return found

    def download_from_onedrive(self, path: str, to: str = ".") -> str:
        """Save a file from your own OneDrive on this machine. Never overwrites a local file.

        Args:
            path: Path in OneDrive, like "Documents/2026/report.pdf"
            to: Local folder or file path to save to

        Returns:
            The local path
        """
        path = _clean(path)
        item = self._call("GET", _root(path), path=path)
        if "file" not in item:
            raise ValueError(f"{path or 'The top of your OneDrive'} is a folder, not a file; get its files one by one.")
        return save_item(item, to)

    def upload_to_onedrive(self, path: str, folder: str = "/", replace: bool = False) -> dict:
        """Put a local file into a folder of your own OneDrive.

        Args:
            path: Local file
            folder: OneDrive folder that is already there, like "Documents/2026"; "/" is the top
            replace: Replace a file of the same name; otherwise a taken name is refused

        Returns:
            File dict for the uploaded file
        """
        source = self._local(path)
        inside = _clean(folder)
        target = _join(inside, source.name)
        return file_dict(self._upload(source, self._folder(inside), replace, path=target), target)

    def make_onedrive_folder(self, path: str) -> dict:
        """Create one folder in your own OneDrive. Refuses a name that is taken.

        Args:
            path: The new folder, like "Documents/2026"; Documents must already be there

        Returns:
            File dict for the new folder
        """
        path = _clean(path)
        if not path:
            raise ValueError("A new folder needs a name, like Documents/2026.")
        parent, _, name = path.rpartition("/")
        inside = self._folder(parent)
        with self._creating(path, name):
            made = self._call("POST", f"{self._at(inside, parent)}/children", path=path, json={
                "name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"})
        return file_dict(made, path)

    def move_in_onedrive(self, path: str, folder: str = None, name: str = None) -> dict:
        """Move a file or folder of your own OneDrive into another folder, rename it, or both.

        Args:
            path: What to move, like "Documents/draft.pdf"
            folder: Folder to move it into, already there; "/" is the top
            name: New name

        Returns:
            File dict after the change
        """
        path = _clean(path)
        if not path:
            raise ValueError("The top of your OneDrive cannot be moved; name a file or folder in it.")
        if not folder and not name:
            raise ValueError("Give a folder to move it to, a new name, or both.")
        if name and "/" in name:
            raise ValueError(f"{name} is a path, not a name; the folder to move to goes in --to.")
        item = self._call("GET", _root(path), path=path)
        parent = path.rpartition("/")[0]
        change = {"@microsoft.graph.conflictBehavior": "fail", **({"name": name} if name else {})}
        if folder:
            parent = _clean(folder)
            if f"{parent}/".startswith(f"{path}/"):
                raise ValueError(f"{path} cannot go inside itself.")
            change["parentReference"] = {"id": self._folder(parent)["id"]}
        target = _join(parent, name or item["name"])
        with self._creating(target, target):
            moved = self._call("PATCH", self._at(item, path), path=path, json=change)
        return file_dict(moved, target)

    def trash_in_onedrive(self, path: str) -> str:
        """Move a file, or a folder and all it holds, to your OneDrive's recycle bin, where it can be restored.

        Args:
            path: What to remove, like "Documents/old.pdf"

        Returns:
            The path that was removed
        """
        path = _clean(path)
        if not path:
            raise ValueError("The top of your OneDrive cannot be removed; name a file or folder in it.")
        self._call("DELETE", _root(path), path=path)
        return path
