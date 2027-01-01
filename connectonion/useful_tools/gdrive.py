"""
Purpose: Google Drive integration tool for listing, searching, downloading, and uploading files via the Drive API
LLM-Note:
  Dependencies: imports from [hashlib, io, mimetypes, os, time, pathlib, requests, google.auth.transport.requests, googleapiclient.discovery, googleapiclient.http, google.oauth2.credentials] | imported by [useful_tools/__init__.py] | requires OAuth tokens from 'co auth google' | tested by [tests/unit/test_gdrive.py]
  Data flow: Agent calls GDrive methods → _get_service() validates the ambient OpenOnion account and refreshes the access token via oo-api once per instance → Drive v3 API → returns file dicts or confirmations | list_files()/search_files() page through files().list() with 'trashed = false' | download() streams a binary file's media with one Range GET into NAME.part (resumed on a rerun, size- and md5-checked, renamed when complete) and uses export_media() in memory for Google-native docs | upload() sends the file in UPLOAD_CHUNK pieces through one resumable session, asking Drive what it holds after a drop
  State/Effects: reads GOOGLE_* env vars for OAuth tokens | makes HTTP calls to the Drive API | creates new local files on download (never overwrites: a taken name gets a -N suffix; agents stay inside the project unless allow_external_downloads) and remote files on upload | token refresh atomically saves the selected credential record
  Integration: exposes GDrive class with list_files(), search_files(), download(), upload(), make_folder(), move(), share(), unshare(), access(), verify(), delete() | private metadata/byte helpers let the Gmail CLI stage a Drive file without writing it locally | used as agent tool via Agent(tools=[GDrive()])
  Performance: network I/O per API call | listings page at 100/request | downloads stream in chunks
  Errors: raises DriveDownloadError when a download stays stalled or arrives wrong, DriveUploadError when an upload stays stuck, ValueError if OAuth not configured, if the Drive scope is missing, on unknown file ids, and on Google-native types with no export format | HttpError from the Drive API propagates

Google Drive tool for managing files.

Usage:
    from connectonion import Agent, GDrive

    drive = GDrive()
    agent = Agent("assistant", tools=[drive])

    # Agent can now use:
    # - list_files(last)
    # - search_files(query, last)
    # - download(file_id, dest)
    # - upload(path, name)
    # - make_folder(name, folder)
    # - move(file_id, folder, name)
    # - delete(file_id)

Example:
    from connectonion import Agent, GDrive

    agent = Agent(
        name="drive-assistant",
        system_prompt="You are a Google Drive assistant.",
        tools=[GDrive()]
    )

    agent.input("What did I change in Drive this week?")
"""

import hashlib
import io
import mimetypes
import os
import time
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import httplib2
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from ..backend import backend_url
from ..project import project_root
from ..credentials import require_ambient_api_key
from ..provider_credentials import resolve_provider_credentials, refresh_credentials, token_expiry

# Everything under this prefix is a Google-native doc: it has no bytes of its
# own, so it must be exported to a real format rather than downloaded.
NATIVE_PREFIX = "application/vnd.google-apps."

# What each native type becomes on download, and the extension to give it.
EXPORT_FORMATS = {
    "application/vnd.google-apps.document": ("text/markdown", ".md"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.drawing": ("application/pdf", ".pdf"),
}

# Drive returns only id/name/mimeType/kind unless asked; and in a list request
# the file fields have to be nested under files(...).
FILE_FIELDS = "id, name, mimeType, modifiedTime, size, webViewLink"
# Checksums and ownership ride along on every listing, so an agent can prove a
# local file is already on Drive without reaching into private methods, and
# can tell its own copy from one somebody shared (#3574).
# driveId is there only for a file in a shared drive, which nobody owns.
CHECK_FIELDS = "md5Checksum, sha256Checksum, ownedByMe, driveId"
LIST_FIELDS = f"nextPageToken, files({FILE_FIELDS}, {CHECK_FIELDS})"
# What `--type` accepts besides a full MIME type.
TYPE_SHORTHANDS = {"video": "video/", "image": "image/", "audio": "audio/", "pdf": "application/pdf",
                   "folder": "application/vnd.google-apps.folder",
                   "doc": "application/vnd.google-apps.document",
                   "sheet": "application/vnd.google-apps.spreadsheet",
                   "slides": "application/vnd.google-apps.presentation"}
SHARE_ROLES = ("reader", "commenter", "writer")

# A binary download is one streamed GET of the file's media, resumed with
# Range from what the .part file already holds (#3002).
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
# Bytes are read and written this many at a time. A read waits for a whole
# chunk, so what a stall or a dropped connection loses is at most one chunk.
READ_CHUNK = 256 * 1024
STALL_SECONDS = 60       # no byte from Drive for this long counts as a stall
STALL_RETRIES = 5        # reconnects, from the bytes already on disk, before giving up
PROGRESS_SECONDS = 5     # how often a progress line is reported
# Bytes sent per request of an upload; Drive wants a multiple of 256 KB. A
# dropped connection costs at most one chunk (#4075).
UPLOAD_CHUNK = 8 * 1024 * 1024
RETRY_WAIT_SECONDS = 30  # longest pause before an upload tries again


class DriveDownloadError(Exception):
    """A download that stalled or arrived wrong; the message says what is on disk and what to do."""


class DriveUploadError(Exception):
    """An upload that stayed stuck; the message says how much Drive has and what to do."""


class GDrive:
    """Google Drive tool for listing, searching, downloading, and uploading files."""

    @property
    def _credentials(self):
        if not hasattr(self, "_credential_record"):
            self._credential_record = resolve_provider_credentials("google")
        return self._credential_record

    @_credentials.setter
    def _credentials(self, value):
        self._credential_record = value

    def __init__(self, allow_external_downloads: bool = False):
        """Initialize the Drive tool.

        Validates that Google OAuth is configured with the Drive scope.
        Raises ValueError if it is missing.

        Args:
            allow_external_downloads: Let download() write outside the project.
                Off for agents, whose destination comes from a model; the CLI
                turns it on because there the user typed the path (#1753).
        """
        from .google_scopes import granted_scopes
        self._credentials = resolve_provider_credentials("google")
        scopes = self._credentials.scopes
        if not scopes:
            self._credentials.require_configured()
        if scopes and not scopes.intersection({"drive", "drive.readonly"}):
            raise ValueError(
                "Missing 'drive' scope.\n"
                f"Current scopes: {scopes}\n"
                "Please authorize Google Drive access:\n"
                "  co auth google"
            )

        self._service = None
        self._download_root = project_root().resolve()
        self._allow_external_downloads = allow_external_downloads

    def _get_service(self):
        """Get the Drive API service, refreshing the access token once per instance.

        Same contract as the Gmail tool: an access token lives an hour, so a
        cached one is almost always stale by the next run — refresh up front
        rather than doing expiry arithmetic that can silently skip.
        """
        if self._service:
            return self._service

        self._credentials.require_configured()
        access_token = self._credentials.get("ACCESS_TOKEN")
        expiry = token_expiry(self._credentials.get("TOKEN_EXPIRES_AT"))
        if self._credentials.get("REFRESH_TOKEN") or not access_token or (expiry and expiry <= datetime.now(timezone.utc) + timedelta(minutes=5)):
            access_token = self._refresh_via_backend(None)

        creds = Credentials(
            token=access_token,
            expiry=self._token_expiry(),
            refresh_handler=self._refresh_handler,
            scopes=self._credentials.scopes or None
        )

        self._google_credentials = creds
        self._service = build('drive', 'v3', credentials=creds)
        return self._service

    def _token_expiry(self) -> datetime | None:
        expiry = token_expiry(self._credentials.get("TOKEN_EXPIRES_AT"))
        return expiry.replace(tzinfo=None) if expiry else None

    def _refresh_handler(self, request, scopes=None):
        token = self._credentials.get("REFRESH_TOKEN")
        if not token:
            raise ValueError("Local Google refresh token missing. Run: co auth google")
        return self._refresh_via_backend(token), self._token_expiry()

    def _refresh_via_backend(self, refresh_token: str | None) -> str:
        # The argument is retained for callers; it must belong to this record.
        from ..provider_credentials import ProviderCredentialError
        api_key = require_ambient_api_key()
        if refresh_token and refresh_token != self._credentials.get("REFRESH_TOKEN"):
            raise ProviderCredentialError("record_changed", "Refresh token differs from the selected account.", "co status")
        return refresh_credentials(self._credentials, backend=backend_url(),
                                   api_key=api_key)

    @staticmethod
    def _file_dict(item: dict) -> dict:
        """Normalize a Drive file resource to the CLI/agent file shape."""
        return {
            "id": item.get("id", ""),
            "name": item.get("name", ""),
            "type": item.get("mimeType", ""),
            "modified": item.get("modifiedTime", ""),
            # Folders, shortcuts and native docs report no size.
            "size": int(item["size"]) if item.get("size") else 0,
            "link": item.get("webViewLink", ""),
            # Only where Drive sent them: native docs have no bytes to hash.
            **({"md5": item["md5Checksum"]} if item.get("md5Checksum") else {}),
            **({"sha256": item["sha256Checksum"]} if item.get("sha256Checksum") else {}),
            **({"owned_by_me": bool(item["ownedByMe"])} if "ownedByMe" in item else {}),
            **({"shared_drive": item["driveId"]} if item.get("driveId") else {}),
        }

    def _list(self, query: str, last) -> list:
        """Page through files().list() until `last` files are collected; `last=None` is every file."""
        service = self._get_service()
        files = []
        page_token = None

        while last is None or len(files) < last:
            result = service.files().list(
                q=query,
                orderBy="modifiedTime desc",
                pageSize=100 if last is None else min(last - len(files), 100),
                fields=LIST_FIELDS,
                pageToken=page_token,
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
            ).execute()

            files.extend(self._file_dict(item) for item in result.get("files", []))
            page_token = result.get("nextPageToken")
            if not page_token:
                break

        return files if last is None else files[:last]

    # === Listing ===

    def list_files(self, last=20, *, kind: str | None = None, folder: str | None = None,
                   mine: bool = False) -> list:
        """List Drive files as dicts (id, name, type, modified, size, link, md5 where Drive has one).

        Args:
            last: Number of files to retrieve (default: 20); None for every file
            kind: video, image, audio, pdf, folder, doc, sheet, slides, or a MIME type
            folder: Only files directly in this folder id
            mine: Only files this account owns (a shared copy is not a backup)

        Returns:
            List of file dicts, most recently modified first
        """
        if last is not None and last < 1:
            return []
        return self._list(_query(kind=kind, folder=folder, mine=mine), last)

    def search_files(self, query: str, last: int = 20) -> list:
        """Find Drive files by name.

        Drive matches `name contains` on token prefixes, not arbitrary
        substrings: on "HelloWorld", 'Hello' matches and 'World' does not.

        Args:
            query: Text to look for in file names
            last: Number of matches to return (default: 20)

        Returns:
            List of file dicts, most recently modified first
        """
        needle = query.strip()
        if not needle or last < 1:
            return []

        # A quote or backslash in the name would otherwise break out of the
        # query literal and make Drive reject the whole request.
        escaped = needle.replace("\\", "\\\\").replace("'", "\\'")
        return self._list(f"name contains '{escaped}' and trashed = false", last)

    def format_files(self, files: list) -> str:
        """Format file dicts into a readable list."""
        if not files:
            return "No files found."

        output = [f"Found {len(files)} file(s):\n"]
        for i, item in enumerate(files, 1):
            output.append(f"{i}. {item['name']}")
            output.append(f"   Type: {item['type']}")
            output.append(f"   Modified: {item['modified']}")
            output.append(f"   ID: {item['id']}\n")

        return "\n".join(output)

    def list_recent(self, last: int = 20) -> str:
        """List recent Drive files as readable text (agent-facing counterpart of list_files)."""
        return self.format_files(self.list_files(last=last))

    def search(self, query: str, last: int = 20) -> str:
        """Search Drive by file name and return readable text."""
        files = self.search_files(query, last=last)
        if not files:
            return f"No files found matching: {query}"
        return self.format_files(files)

    # === Transfer ===

    def get_account_email(self) -> str:
        """Return the account confirmed by the selected Drive credentials."""
        cached = getattr(self, "_account_email", None)
        if cached:
            return cached
        result = self._get_service().about().get(fields="user(emailAddress)").execute()
        address = result.get("user", {}).get("emailAddress")
        if not isinstance(address, str) or not address.strip():
            raise ValueError("Drive did not confirm the authenticated account; run co auth google.")
        self._account_email = address.strip().casefold()
        return self._account_email

    def _get_meta(self, file_id: str) -> dict:
        """Resolve at most 20 shortcuts, rejecting cycles and trashed targets."""
        seen = set()
        service = self._get_service()
        for _ in range(20):
            if file_id in seen:
                raise ValueError("Drive shortcut cycle; select the target file directly.")
            seen.add(file_id)
            item = service.files().get(fileId=file_id, fields=f"{FILE_FIELDS}, {CHECK_FIELDS}, shortcutDetails, trashed",
                                       supportsAllDrives=True).execute()
            if item.get("trashed"):
                raise ValueError("Drive file or shortcut is in the trash; restore it before attaching.")
            if "shortcutDetails" not in item:
                return item
            file_id = item["shortcutDetails"].get("targetId")
            if not isinstance(file_id, str) or not file_id:
                raise ValueError("Drive shortcut target is missing or inaccessible.")
        raise ValueError("Drive shortcut chain exceeds 20 entries; select the target directly.")

    def get_info(self, file_id: str) -> dict:
        """Inspect a resolved file without downloading it or changing sharing."""
        item = self._get_meta(file_id)
        export = EXPORT_FORMATS.get(item.get("mimeType"))
        return {**self._file_dict(item), "raw_size":int(item["size"]) if item.get("size") is not None else None,
                "export_type":export[0] if export else None, "export_suffix":export[1] if export else None,
                "export_size":None, "sharing":"unchanged; recipient access unverified"}

    def _get_file(self, file_id: str) -> dict:
        """Get one Drive file's normalized metadata without downloading it."""
        return self._file_dict(self._get_meta(file_id))

    def _read_file(self, file_id: str, max_bytes: int | None = None) -> dict:
        """Read a Drive file for another provider, exporting native docs.

        This is the in-memory counterpart of download(). It never writes a
        local file and can fail before or during download when `max_bytes` is
        exceeded.
        """
        item = self._get_meta(file_id)
        name, mime = item["name"], item["mimeType"]
        if max_bytes is not None and item.get("size") and int(item["size"]) > max_bytes:
            raise ValueError(f"Drive file exceeds the {max_bytes}-byte attachment limit.")

        service = self._get_service()
        if mime.startswith(NATIVE_PREFIX):
            if mime not in EXPORT_FORMATS:
                raise ValueError(
                    f"'{name}' is a {mime.replace(NATIVE_PREFIX, '')} — Drive has "
                    "no export format for it, so it cannot be downloaded or attached."
                )
            mime, suffix = EXPORT_FORMATS[mime]
            request = service.files().export_media(fileId=item["id"], mimeType=mime)
            name = f"{name}{suffix}"
        else:
            request = service.files().get_media(fileId=item["id"], supportsAllDrives=True)

        buffer = io.BytesIO()
        # The library default is a 100 MB chunk, which would defeat the
        # attachment limit for sizeless Google-native exports. Keep memory
        # bounded to at most roughly one small chunk beyond max_bytes.
        chunk_size = min(1024 * 1024, max_bytes + 1) if max_bytes is not None else 1024 * 1024
        downloader = MediaIoBaseDownload(buffer, request, chunksize=chunk_size)
        done = False
        while not done:
            _, done = downloader.next_chunk()
            if max_bytes is not None and buffer.tell() > max_bytes:
                raise ValueError(f"Drive file exceeds the {max_bytes}-byte attachment limit.")

        return {
            "id": item["id"],
            "name": name,
            "type": mime,
            "size": len(buffer.getvalue()),
            "link": item.get("webViewLink", ""),
            "data": buffer.getvalue(),
            "original_type": item["mimeType"],
            "export_type": mime if item["mimeType"].startswith(NATIVE_PREFIX) else None,
        }

    def download(self, file_id: str, dest: str = ".", progress=None) -> str:
        """Download a Drive file, exporting Google-native docs to a real format.

        Args:
            file_id: Drive file id
            dest: Destination directory, or a full file path (default: cwd).
                An existing file is never replaced; the new one gets a -N suffix.
            progress: optional callable given one status line at a time
                (bytes, rate, ETA, stalls) while a file streams.

        A file with bytes of its own streams into "<name>.part" and is renamed
        when its size and md5 match Drive's. Running the same download again
        resumes from what the .part file already holds.

        Returns:
            Confirmation with the path written
        """
        item = self._get_meta(file_id)
        if item["mimeType"].startswith(NATIVE_PREFIX):
            exported = self._read_file(file_id)
            return f"Downloaded to {self._write_new(self._target(dest, exported['name']), exported['data'])}"
        return f"Downloaded to {self._stream(item, self._target(dest, item['name']), progress)}"

    def _target(self, dest: str, name: str) -> Path:
        """The path a download should take: dest itself, or a safe form of name inside it."""
        path = Path(dest).expanduser()
        if path.is_dir():
            # The name is chosen by whoever shared the file, and Drive allows
            # '/' in names: keep the last segment only, so "../../.zshrc"
            # cannot climb out of the folder the user picked (#1753).
            name = os.path.basename(str(name).replace("\\", "/"))
            # Control characters can forge CLI output (including ANSI escapes).
            name = "".join("_" if ord(c) < 32 or ord(c) == 127 else c for c in name)
            path = path / (name if name not in {"", ".", ".."} else "download")

        if not self._allow_external_downloads:
            try:
                path.parent.resolve().relative_to(self._download_root)
            except ValueError:
                raise PermissionError(f"Download directory is outside the project: {dest}") from None
        return path

    @staticmethod
    def _write_new(path: Path, data: bytes) -> Path:
        """Write data to the first free name: path, then path-1, path-2 ..."""
        # Never replace what is already there — a same-named file, or a symlink
        # planted at the name, gets a "-N" suffix instead of being written through.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        attempt = 0
        while True:
            candidate = path if attempt == 0 else path.parent / f"{path.stem}-{attempt}{path.suffix}"
            try:
                descriptor = os.open(candidate, flags, 0o600)
                break
            except FileExistsError:
                attempt += 1
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
        except Exception:
            candidate.unlink(missing_ok=True)
            raise
        return candidate

    def _stream(self, item: dict, path: Path, progress=None) -> Path:
        """Stream a binary file into <final>.part, resuming what it holds, then rename it to final."""
        final = _free_name(path)
        part = _PartFile(final.with_name(final.name + ".part"))
        total = int(item["size"])
        say = progress or (lambda line: None)
        if part.size > total:
            part.reset()
        if part.size:
            say(f"resuming {part.path.name}: {_human(part.size)} of {_human(total)} already on disk")
        meter = _Meter(total, part.size, say)
        with self._media_session() as session, part:
            self._fill(session, item["id"], part, total, meter, say)
        _check(part, item, total)
        if os.path.lexists(final):  # appeared while we downloaded: never replace it
            final = _free_name(final)
        os.rename(part.path, final)
        say(f"done: {_human(total)} in {meter.elapsed()}")
        return final

    def _fill(self, session, file_id: str, part: "_PartFile", total: int, meter: "_Meter", say) -> None:
        """Fetch until part holds total bytes, reconnecting from what is on disk; give up after STALL_RETRIES."""
        stalls = 0
        while part.size < total:
            before, why = part.size, "the stream ended early"
            try:
                self._fetch(session, file_id, part, meter)
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as error:
                timed_out = "timed out" in str(error).lower()
                why = f"no data from Drive for {STALL_SECONDS} s" if timed_out else "the connection dropped"
            where = f"at {_human(part.size)} of {_human(total)}"
            if part.size > before:
                stalls = 0
                if part.size < total:
                    say(f"{why} {where}; resuming from there")
                continue
            stalls += 1
            if stalls > STALL_RETRIES:
                raise DriveDownloadError(
                    f"Stuck: {why} {where}, {stalls} times in a row. The partial download is kept at "
                    f"{part.path}; run the same command again to resume from there.")
            say(f"stalled: {why} {where}; reconnecting from there (attempt {stalls} of {STALL_RETRIES})")

    def _media_session(self):
        """An HTTP session that signs requests with this instance's Google credentials."""
        from google.auth.transport.requests import AuthorizedSession
        self._get_service()
        return AuthorizedSession(self._google_credentials)

    @staticmethod
    def _fetch(session, file_id: str, part: "_PartFile", meter: "_Meter") -> None:
        """One streamed GET of the file's bytes from part.size onward, appended to part as they arrive."""
        headers = {"Range": f"bytes={part.size}-"} if part.size else {}
        with session.get(f"{DRIVE_FILES_URL}/{file_id}", params={"alt": "media", "supportsAllDrives": "true"},
                         headers=headers, stream=True, timeout=(30, STALL_SECONDS)) as response:
            response.raise_for_status()
            if part.size and response.status_code != 206:
                part.reset()  # the server sent the whole file, not the rest of it
            for chunk in response.iter_content(READ_CHUNK):
                part.append(chunk)
                meter.update(part.size)

    def upload(self, path: str, name: str = None, progress=None, folder: str = None,
               keep_both: bool = False) -> dict:
        """Upload a local file to Drive.

        Args:
            path: Local file path
            name: Name to give it in Drive (default: the file's own name)
            progress: optional callable given one status line at a time
                (bytes, rate, ETA, retries) while a large file is sent
            folder: id of the Drive folder to put it in (default: the top of My Drive)
            keep_both: allow a second file of the same name in that folder

        The file goes up in UPLOAD_CHUNK pieces. After a dropped connection or a
        Drive server error, Drive is asked what it already holds and the upload
        carries on from there. A new call starts a new upload.

        Returns:
            File dict for the created file, with the md5 Drive computed

        Raises:
            FileExistsError: `folder` already holds a file of that name
        """
        local = Path(path).expanduser()
        if not local.is_file():
            raise ValueError(f"File not found: {path}")

        name = name or local.name
        # Drive allows two files of one name, so a rerun would leave two (#4506).
        same_name = [] if keep_both or not folder else self._list(_named(name, folder), None)
        if same_name:
            raise FileExistsError(f"{name} is already in that folder: {', '.join(f['id'] for f in same_name)}")

        say = progress or (lambda line: None)
        with self._media_session() as session, local.open("rb") as handle:
            start = partial(self._start_upload, session, name, local, folder)
            return self._file_dict(self._send(session, start, handle, local.stat().st_size, say))

    @staticmethod
    def _start_upload(session, name: str, local: Path, folder: str | None):
        """Open a resumable upload; its Location header is where the bytes go."""
        kind = mimetypes.guess_type(local.name)[0] or "application/octet-stream"
        return session.post(
            DRIVE_UPLOAD_URL, json={"name": name, **({"parents": [folder]} if folder else {})},
            timeout=(30, STALL_SECONDS),
            params={"uploadType": "resumable", "supportsAllDrives": "true",
                    "fields": f"{FILE_FIELDS}, {CHECK_FIELDS}"},
            headers={"X-Upload-Content-Type": kind, "X-Upload-Content-Length": str(local.stat().st_size)})

    @staticmethod
    def _send(session, start, handle, total: int, say) -> dict:
        """Send every chunk, continuing from what Drive holds; give up after STALL_RETRIES failures in a row."""
        meter, url, held, stalls, ask = _Meter(total, 0, say), None, 0, 0, False
        while True:
            try:
                response = _put_chunk(session, url, handle, held, total, ask) if url else start()
                why = _transient(response)
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                why = "the connection dropped"
            if why:
                stalls, ask = stalls + 1, True  # Drive may have kept part of that chunk: ask before sending more
                where = f"at {_human(held)} of {_human(total)}"
                if stalls > STALL_RETRIES:
                    raise DriveUploadError(
                        f"Stuck: {why} {where}, {stalls} times in a row. The upload was not confirmed; check whether "
                        "the file is on Drive before you run it again, because a new run starts from the beginning.")
                say(f"{why} {where}; retrying from what Drive has (attempt {stalls} of {STALL_RETRIES})")
                time.sleep(min(2 ** stalls, RETRY_WAIT_SECONDS))
                continue
            if url is None:
                url = response.headers["Location"]
                ask = False
                continue
            if response.status_code != 308:
                break
            before, held = held, _held(response)
            ask = False
            if held > before:
                stalls = 0
            meter.update(held)
        if total > UPLOAD_CHUNK:
            say(f"done: {_human(total)} in {meter.elapsed()}")
        return response.json()

    def share(self, file_id: str, email: str, role: str = "reader", notify: bool = True) -> dict:
        """Give one person access to a file or folder (#3735). Drive emails them unless `notify` is False.

        Args:
            file_id: Drive file or folder id
            email: The person's Google account address
            role: reader, commenter or writer
            notify: Let Drive send its sharing email

        Returns:
            {"id", "role", "email"} of the permission Drive created
        """
        if role not in SHARE_ROLES:
            raise ValueError(f"role must be one of {', '.join(SHARE_ROLES)}")
        address = email.strip()
        if "@" not in address or any(ch.isspace() for ch in address):
            raise ValueError(f"{email!r} is not an email address")
        created = self._get_service().permissions().create(
            fileId=file_id, body={"type": "user", "role": role, "emailAddress": address},
            sendNotificationEmail=notify, supportsAllDrives=True,
            fields="id, role, emailAddress").execute()
        return {"id": created.get("id", ""), "role": created.get("role", role),
                "email": created.get("emailAddress", address)}

    def unshare(self, file_id: str, email: str) -> dict:
        """Take back the access one person or group was given to a file or folder.

        Args:
            file_id: Drive file or folder id
            email: The address it was shared with

        Returns:
            {"id", "role", "email"} of the permission that was removed
        """
        address = email.strip()
        entry = next((p for p in self.access(file_id) if p["who"].lower() == address.lower()), None)
        if not entry:
            raise ValueError(f"{address} is not on the access list of {file_id}")
        if entry["role"] == "owner":
            raise ValueError(f"{address} owns {file_id}; an owner's access cannot be taken back")
        self._get_service().permissions().delete(
            fileId=file_id, permissionId=entry["id"], supportsAllDrives=True).execute()
        return {"id": entry["id"], "role": entry["role"], "email": entry["who"]}

    def access(self, file_id: str) -> list:
        """Who can open a file or folder: one dict per permission (#3735). Read-only."""
        service, people, page_token = self._get_service(), [], None
        while True:  # Drive answers 100 at a time for a file in a shared drive
            result = service.permissions().list(
                fileId=file_id, supportsAllDrives=True, pageToken=page_token,
                fields="nextPageToken, permissions(id, type, role, emailAddress, domain, displayName)").execute()
            people.extend(result.get("permissions", []))
            page_token = result.get("nextPageToken")
            if not page_token:
                break
        return [{"type": p.get("type", ""), "role": p.get("role", ""),
                 "who": p.get("emailAddress") or p.get("domain") or ("anyone with the link" if p.get("type") == "anyone" else ""),
                 "name": p.get("displayName", ""), "id": p.get("id", "")}
                for p in people]

    def verify(self, paths: list, folder: str | None = None) -> list:
        """Whether each local file already has a byte-identical copy on Drive (#3574). Read-only.

        `on_drive`: a file of the same size and md5 that this account owns, or
        that is in the shared drive `folder` names (nobody owns a file there).
        `shared_copy`: the same bytes, but in a file somebody else owns, which
        disappears when they delete it, so it is not a backup. `differs`: a
        file of that name with other bytes. `missing`: no file of that name.
        """
        import hashlib

        results = []
        for raw in paths:
            local = Path(raw).expanduser()
            digest = hashlib.md5()
            with local.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            md5, size = digest.hexdigest(), local.stat().st_size
            same_name = self._list(_named(local.name, folder), None)
            same = [f for f in same_name if f.get("md5") == md5 and f["size"] == size]
            owned = [f for f in same if f.get("owned_by_me") or (folder and f.get("shared_drive"))]
            status = ("on_drive" if owned else "shared_copy" if same
                      else "differs" if same_name else "missing")
            match = (owned or same or same_name or [{}])[0]
            results.append({"path": str(local), "size": size, "md5": md5, "status": status,
                            **({"drive_id": match["id"]} if match else {})})
        return results

    def make_folder(self, name: str, folder: str = "root") -> dict:
        """Create a folder in Drive. Refuses a name that is already a folder in the same place.

        Drive itself would accept a second folder of the same name, so a
        command that is run twice would quietly leave two.

        Args:
            name: Name of the new folder
            folder: Folder id to create it in (default: the top of My Drive)

        Returns:
            File dict for the created folder
        """
        if not name.strip():
            raise ValueError("a folder needs a name")
        mime = TYPE_SHORTHANDS["folder"]
        same = [f for f in self._list(_query(kind="folder", folder=folder), None) if f["name"] == name]
        if same:
            raise ValueError(f"a folder called {name!r} is already there: {same[0]['id']}")
        created = self._get_service().files().create(
            body={"name": name, "mimeType": mime, "parents": [folder]},
            fields=FILE_FIELDS, supportsAllDrives=True).execute()
        return self._file_dict(created)

    def move(self, file_id: str, folder: str = None, name: str = None) -> dict:
        """Move a Drive file or folder into another folder, rename it, or both.

        Args:
            file_id: Drive file or folder id
            folder: Folder id to move it into ("root" is the top of My Drive)
            name: New name

        Returns:
            File dict after the change
        """
        if not folder and not name:
            raise ValueError("give a folder to move it to, a new name, or both")
        files = self._get_service().files()
        change = {"body": {"name": name} if name else {}}
        if folder:
            now = files.get(fileId=file_id, fields="parents", supportsAllDrives=True).execute()
            change.update(addParents=folder, removeParents=",".join(now.get("parents", [])))
        return self._file_dict(files.update(
            fileId=file_id, fields=FILE_FIELDS, supportsAllDrives=True, **change).execute())

    def delete(self, file_id: str) -> str:
        """Move a Drive file to the trash.

        Trashing rather than deleting outright — an agent calling this by
        mistake should be recoverable from the Drive UI.

        Args:
            file_id: Drive file id

        Returns:
            Confirmation message
        """
        service = self._get_service()
        service.files().update(
            fileId=file_id,
            body={"trashed": True},
            supportsAllDrives=True,
        ).execute()
        return f"Moved to trash: {file_id}"


def _quoted_id(file_id: str) -> str:
    """A folder id inside a Drive query literal; ids are letters, digits, - and _."""
    if not file_id or not all(ch.isalnum() or ch in "-_" for ch in file_id):
        raise ValueError(f"{file_id!r} is not a Drive folder id")
    return file_id


def _named(name: str, folder: str | None) -> str:
    """The files().list() query for files of exactly this name, in `folder` when given."""
    escaped = name.replace("\\", "\\\\").replace("'", "\\'")
    return f"name = '{escaped}' and {_query(folder=folder)}"


def _query(*, kind: str | None = None, folder: str | None = None, mine: bool = False) -> str:
    """The files().list() query for `co gdrive list` filters (#3574)."""
    parts = ["trashed = false"]
    if kind:
        mime = TYPE_SHORTHANDS.get(kind.lower(), kind)
        if "'" in mime or "\\" in mime:
            raise ValueError(f"{kind!r} is not a file type")
        parts.append(f"mimeType contains '{mime}'" if mime.endswith("/") else f"mimeType = '{mime}'")
    if folder:
        parts.append(f"'{_quoted_id(folder)}' in parents")
    if mine:
        parts.append("'me' in owners")
    return " and ".join(parts)


def _free_name(path: Path) -> Path:
    """The first of path, path-1, path-2 ... with nothing at it and no symlink at its .part.

    A download's .part file sits beside this name, so running the same
    download again finds the same name and resumes its .part.
    """
    attempt = 0
    while True:
        candidate = path if attempt == 0 else path.parent / f"{path.stem}-{attempt}{path.suffix}"
        if not os.path.lexists(candidate) and not os.path.islink(candidate.with_name(candidate.name + ".part")):
            return candidate
        attempt += 1


class _PartFile:
    """The .part file a download appends to, with its size and the md5 of what it holds."""

    def __init__(self, path: Path):
        self.path = path
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        self._handle = os.fdopen(os.open(path, flags, 0o600), "r+b")
        self.digest, self.size = hashlib.md5(), 0
        for block in iter(lambda: self._handle.read(READ_CHUNK), b""):
            self.digest.update(block)
            self.size += len(block)

    def append(self, chunk: bytes) -> None:
        self._handle.write(chunk)
        self.digest.update(chunk)
        self.size += len(chunk)

    def reset(self) -> None:
        self._handle.seek(0)
        self._handle.truncate()
        self.digest, self.size = hashlib.md5(), 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._handle.close()


class _Meter:
    """Reports bytes, rate and time left every PROGRESS_SECONDS while a file is on its way."""

    def __init__(self, total: int, start: int, say):
        self.total, self.start, self.say = total, start, say
        self.began = self.last = time.monotonic()

    def update(self, done: int) -> None:
        now = time.monotonic()
        if now - self.last < PROGRESS_SECONDS:
            return
        self.last = now
        rate = (done - self.start) / max(now - self.began, 1e-9)
        left = f"{(self.total - done) / rate:.0f} s left" if rate else "time left unknown"
        self.say(f"{_human(done)} of {_human(self.total)} ({done * 100 // max(self.total, 1)}%), "
                 f"{_human(rate)}/s, {left}")

    def elapsed(self) -> str:
        return f"{time.monotonic() - self.began:.0f} s"


def _check(part: _PartFile, item: dict, total: int) -> None:
    """Size and md5 must match Drive's before the .part becomes the file; a mismatch removes it."""
    expected = item.get("md5Checksum")
    if part.size == total and (not expected or part.digest.hexdigest() == expected):
        return
    part.path.unlink()
    raise DriveDownloadError(
        f"The download of {item['name']} did not match Drive ({_human(part.size)} of {_human(total)}"
        f"{', md5 differs' if part.size == total else ''}); the partial file was removed. "
        "Run the same command again to download it afresh.")


def _put_chunk(session, url: str, handle, held: int, total: int, ask: bool):
    """Send the next chunk, or only ask what Drive holds; an empty file has nothing to send but the question."""
    span, chunk = f"bytes */{total}", b""
    if not ask and total:
        handle.seek(held)
        chunk = handle.read(UPLOAD_CHUNK)
        span = f"bytes {held}-{held + len(chunk) - 1}/{total}"
    return session.put(url, data=chunk, headers={"Content-Range": span}, allow_redirects=False,
                       timeout=(30, STALL_SECONDS))


def _held(response) -> int:
    """How many bytes Drive has, from a 308's Range header (bytes=0-N); no header means none."""
    kept = response.headers.get("Range")
    return int(kept.rsplit("-", 1)[1]) + 1 if kept else 0


def _transient(response) -> str:
    """Why Drive refused, when trying again can help; empty when it did not refuse. Any other refusal raises."""
    if response.status_code < 400:
        return ""
    if response.status_code >= 500 or response.status_code == 429 or b"ateLimitExceeded" in response.content:
        return f"Drive answered HTTP {response.status_code}"
    raise HttpError(httplib2.Response({"status": response.status_code, "reason": response.reason}), response.content)


def _human(count: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024
