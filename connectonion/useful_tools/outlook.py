"""
Purpose: Outlook integration tool for email and contact management via Microsoft Graph API
LLM-Note:
  Dependencies: imports from [os, html, httpx] | imported by [useful_tools/__init__.py] | requires OAuth tokens from 'co auth microsoft' | tested by [tests/unit/test_outlook.py]
  Data flow: Agent calls Outlook methods → _get_access_token() uses a cached Microsoft access token while its expiry is valid or unknown, preemptively refreshing near expiry via oo-api and refreshing after a Graph 401 → HTTP calls to Graph API (https://graph.microsoft.com/v1.0) → returns email/contact data or confirmations | download_attachments() decodes Graph fileAttachment bytes into a caller-selected project directory without overwriting existing paths | send()/reply() with attachments share _encoded_attachments() (validate, size-check, base64) and place fileAttachments on the sent message — reply() puts them on the reply action's message so Graph still threads it | send()/reply() with send_at never use the one-shot sendMail / reply actions (they delivered at once, #1198): send() creates a draft carrying PidTagDeferredSendTime (SystemTime 0x3FEF) and PidTagDeferredDeliveryTime (0x000F) and submits it; reply() does createReply → POST attachments → PATCH the same two properties → send, so Exchange holds the exact draft until then (needs Mail.ReadWrite) | reply() escapes bodies (html.escape) and converts to HTML <p> paragraphs (blank-line splits, \n → <br>) since Graph renders the comment as HTML | send(draft=True)/reply(draft=True) only create the message in Drafts (createReply keeps the thread) and return its webLink; get_drafts() lists Drafts minus deferred sends; send_draft() sends one now or PATCHes the deferred-send time first; delete_draft() and send_draft() read isDraft first and refuse any received or sent message (#2729) | get_scheduled(), get_drafts() and contacts page through Graph collections
  State/Effects: reads MICROSOFT_* env vars for OAuth tokens/scopes | makes HTTP calls to Microsoft Graph API | can modify mailbox state (mark read, archive, move, trash, folders, send emails), create contacts, and write downloaded attachments inside the project boundary | token refresh atomically saves the selected credential record
  Integration: exposes Outlook class with email methods plus add_contact(), list_contacts(), search_contacts() | structured list methods feed cli/commands/outlook_commands.py | used as agent tool via Agent(tools=[Outlook()]) | reply(email_id, body, send_at, *, attachments, cc, bcc) keeps send_at third positional for pre-attachment callers, so attachments/cc/bcc are keyword-only; cc/bcc are set on the reply action's message (or PATCHed onto the deferred reply draft) so a copied third person still gets a threaded reply (#1247)
  Performance: network I/O per API call | batch fetching for list operations | email body fetched separately
  Errors: raises ValueError if OAuth not configured | HTTP errors from Graph API propagate | deferred drafts cannot be deleted via API (Exchange 403) — cancel via Outlook's own Cancel Send | returns error strings for display to user

Outlook tool for reading and managing Outlook emails via Microsoft Graph API.

Usage:
    from connectonion import Agent, Outlook

    outlook = Outlook()
    agent = Agent("assistant", tools=[outlook])

    # Agent can now use:
    # - read_inbox(last, unread)
    # - get_sent_emails(max_results)
    # - search_emails(query, max_results, folder=..., unread=...)
    # - get_email_body(email_id), get_email_thread(email_id)
    # - list_attachments(email_id)
    # - send(to, subject, body, cc, bcc, attachments, send_at)
    # - reply(email_id, body, send_at, *, attachments, cc, bcc)
    # - forward(email_id, to, body, *, cc, bcc, attachments, draft)
    # - get_scheduled(max_results)
    # - add_contact(name, email)
    # - list_contacts(max_results)
    # - search_contacts(query, max_results)
    # - mark_read(email_id)
    # - archive_email(email_id), move_email(email_id, folder), trash_email(email_id)
    # - create_folder(path), rename_folder(path, new_name), delete_folder(path)

Example:
    from connectonion import Agent, Outlook

    outlook = Outlook()
    agent = Agent(
        name="outlook-assistant",
        system_prompt="You are an Outlook assistant.",
        tools=[outlook]
    )

    agent.input("Show me my recent emails")
    agent.input("Send an email to alice@example.com saying hello")
"""

import html
import os
import re
import time
from datetime import datetime, timedelta, timezone
from itertools import islice
from pathlib import Path

import httpx

from ..backend import backend_url
from ..credentials import require_ambient_api_key
from ..provider_credentials import resolve_provider_credentials, refresh_credentials, token_expiry
from ..project import project_root
from ._attachment_files import path_of_open_file
from .mail_forward import forward_subject
from .outlook_folders import IMMUTABLE, METADATA, Mailbox, UnknownFolder, segment

MESSAGE = "id,conversationId,from,toRecipients,ccRecipients,subject,receivedDateTime,isRead,isDraft,body," + METADATA

# Zero-width and combining-grapheme padding: shows as nothing, prints as garbage.
_INVISIBLE = re.compile("[\u034f\u00ad\u180e\u200b-\u200f\u2060-\u2064\ufeff]")
# In a file name the sender chose, these can forge a line of CLI output (including ANSI escapes).
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

OUTLOOK_ATTACHMENT_LIMIT = 25_000_000   # Exchange takes a mail of 35 MB, and base64 adds a third
ONE_REQUEST = 3_000_000                 # what Graph takes with the message itself; more goes to a draft in parts
UPLOAD_PART = 10 * 320 * 1024           # Graph wants multiples of 320 KiB, under 4 MB

# httpx waits 5 s unless told otherwise, and Graph takes longer over a mail with
# attachments: the send was reported as failed while the mail was on its way.
# Connecting stays short, so a listener soon notices that the network is gone.
TIMEOUT = httpx.Timeout(60, connect=10)


class Outlook:
    """Outlook tool for managing email and contacts via Microsoft Graph API."""

    GRAPH_API_URL = "https://graph.microsoft.com/v1.0"

    @property
    def _credentials(self):
        if not hasattr(self, "_credential_record"):
            self._credential_record = resolve_provider_credentials("microsoft")
        return self._credential_record

    @_credentials.setter
    def _credentials(self, value):
        self._credential_record = value

    def __init__(self, allow_external_attachments: bool = False):
        """Initialize Outlook tool.

        Validates that Microsoft OAuth is configured.
        Raises ValueError if credentials are missing.
        """
        self._credentials = resolve_provider_credentials("microsoft")
        scopes = self._credentials.get("SCOPES") or ""
        if not scopes:
            self._credentials.require_configured()
        granted_scopes = set(scopes.replace(",", " ").split())
        has_outlook_scope = any(
            scope.startswith(("Mail.", "Contacts."))
            for scope in granted_scopes
        )
        if scopes and not has_outlook_scope:
            raise ValueError(
                "Missing Microsoft Mail scopes or Contacts scope.\n"
                f"Current scopes: {scopes}\n"
                "Please authorize Microsoft access:\n"
                "  co auth microsoft"
            )

        self._access_token = None
        self._attachment_root = project_root().resolve()
        self._allow_external_attachments = allow_external_attachments

    def _require_scope(self, required_scope: str) -> None:
        """Raise a re-consent hint when an operation's OAuth scope is absent."""
        scopes = self._credentials.scopes
        if scopes and required_scope not in scopes:
            raise ValueError(
                f"Missing Microsoft {required_scope} scope.\n"
                "Reconnect Microsoft access to grant it:\n"
                "  co auth microsoft"
            )

    def _get_access_token(self) -> str:
        """Return a usable Microsoft access token.

        Refresh only when a parseable expiry is within five minutes. Older
        credential files may have no expiry (or a malformed one); use their
        access token first and let Graph's 401 response trigger one refresh.
        This keeps a working Microsoft token independent of the refresh broker
        until a refresh is actually necessary.
        """
        access_token = self._access_token or self._credentials.get("ACCESS_TOKEN")
        refresh_token = self._credentials.get("REFRESH_TOKEN")
        expires_at = self._parse_token_expiry(
            self._credentials.get("TOKEN_EXPIRES_AT")
        )

        if not access_token:
            self._credentials.require_configured()
            self._access_token = self._refresh_via_backend(refresh_token)
            return self._access_token

        if expires_at is not None:
            refresh_at = expires_at - timedelta(minutes=5)
            if datetime.now(timezone.utc) >= refresh_at:
                if not refresh_token:
                    # A plain ValueError here was rendered by the CLI as
                    # "invalid input; check the command arguments" (#1313
                    # family): nothing about the arguments is wrong, the saved
                    # record is missing its refresh half. Say that, and name
                    # the command that completes the record.
                    from ..provider_credentials import ProviderCredentialError
                    raise ProviderCredentialError(
                        "incomplete_record",
                        "Microsoft access token is expiring and the saved record has no refresh token.",
                        self._credentials.auth_command,
                    )
                access_token = self._refresh_via_backend(refresh_token)

        self._access_token = access_token
        return self._access_token

    @staticmethod
    def _parse_token_expiry(value: str | None) -> datetime | None:
        """Parse a token expiry as UTC, returning ``None`` for legacy values."""
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _refresh_via_backend(self, refresh_token: str) -> str:
        from ..provider_credentials import ProviderCredentialError
        api_key = "" if self._credentials.get("PUBLIC_CLIENT_ID") else require_ambient_api_key()
        if refresh_token and refresh_token != self._credentials.get("REFRESH_TOKEN"):
            raise ProviderCredentialError("record_changed", "Refresh token differs from the selected account.", "co status")
        return refresh_credentials(self._credentials, backend=backend_url(),
                                   api_key=api_key, post=httpx.post)

    def _request(self, method: str, endpoint: str, **kwargs) -> dict | bytes:
        """Make authenticated request to Microsoft Graph API."""
        kwargs.setdefault("timeout", TIMEOUT)
        if method not in ("GET", "HEAD"):
            scopes = self._credentials.scopes
            if self._credentials.get("MAIL_READER") or (
                "Mail.Read" in scopes and not scopes & {"Mail.Send", "Mail.ReadWrite", "Contacts.ReadWrite"}
            ):
                raise ValueError("Read-only Microsoft sign-in. Run co auth microsoft for write or send access.")
        token = self._get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            **kwargs.pop("headers", {}),
        }

        url = f"{self.GRAPH_API_URL}{endpoint}"
        response = httpx.request(method, url, headers=headers, **kwargs)
        # Graph throttles per mailbox and says how long to wait. Several co rem
        # investigations reading one mailbox at once drew 429 on 2026-09-23 and
        # the run died on a request that would have succeeded seconds later.
        #
        # Only what is safe to repeat. 429 means Graph refused the request, so
        # any method may be sent again. 503/504 mean the gateway gave up waiting
        # — the mailbox may already have done it — so only a read is repeated.
        # Retrying POST /sendMail on a 504 delivered the same mail twice.
        retryable = (429,) if method.upper() not in ("GET", "HEAD") else (429, 503, 504)
        for _ in range(3):
            if response.status_code not in retryable:
                break
            try:
                wait = float(response.headers.get("Retry-After", 5))
            except ValueError:
                wait = 5.0
            time.sleep(min(max(wait, 1.0), 30.0))
            response = httpx.request(method, url, headers=headers, **kwargs)

        if response.status_code == 401:
            # Token might have expired, try refreshing
            refresh_token = self._credentials.get("REFRESH_TOKEN")
            if refresh_token:
                self._access_token = None
                token = self._refresh_via_backend(refresh_token)
                self._access_token = token
                headers["Authorization"] = f"Bearer {token}"
                response = httpx.request(method, url, headers=headers, **kwargs)

        from ..provider_credentials import ProviderCredentialError
        if response.status_code in (401, 403):
            raise ProviderCredentialError("permission_denied" if response.status_code == 403 else "reauth_required",
                "Microsoft permission denied for this operation." if response.status_code == 403 else "Microsoft authorization expired.",
                self._credentials.auth_command)
        if response.status_code not in [200, 201, 202, 204]:
            raise ProviderCredentialError("provider_unavailable",
                f"Microsoft Graph API error (HTTP {response.status_code}).", "co outlook inbox",
                status=response.status_code)

        if endpoint.endswith("/$value"):
            return response.content
        # 202 (sendMail) and 204 come back with an empty body
        if response.status_code == 204 or not response.text:
            return {}
        return response.json()

    @staticmethod
    def _visible(text: str) -> str:
        """The preview a person can read. Marketing mail pads its preheader with
        invisible characters so a client shows only the subject; printed as-is
        they make a preview line of nothing (#3860)."""
        return " ".join(_INVISIBLE.sub("", text or "").split())

    def _email_dicts(self, messages: list) -> list:
        """Convert raw Graph messages into plain email dicts."""
        return [{
            'id': msg['id'],
            **{key: msg[key] for key in METADATA.split(",") if key in msg},
            'from': msg.get('from', {}).get('emailAddress', {}).get('address', 'Unknown'),
            'from_name': msg.get('from', {}).get('emailAddress', {}).get('name', ''),
            'subject': msg.get('subject', 'No Subject'),
            'date': msg.get('receivedDateTime', 'Unknown'),
            'snippet': self._visible(msg.get('bodyPreview', ''))[:100],
            'unread': not msg.get('isRead', True)
        } for msg in messages]

    def _format_dicts(self, emails: list) -> str:
        """Format email dicts (from _email_dicts) into a readable list."""
        if not emails:
            return "No emails found."

        output = [f"Found {len(emails)} email(s):\n"]
        for i, email in enumerate(emails, 1):
            status = "[UNREAD]" if email['unread'] else ""
            from_display = f"{email['from_name']} <{email['from']}>" if email['from_name'] else email['from']
            output.append(f"{i}. {status} From: {from_display}")
            output.append(f"   Subject: {email['subject']}")
            output.append(f"   Date: {email['date']}")
            if email['snippet']:
                output.append(f"   Preview: {email['snippet']}...")
            output.append(f"   ID: {email['id']}\n")

        return "\n".join(output)

    def _format_emails(self, messages: list, max_results: int = 10) -> str:
        """Helper to format raw Graph messages as a readable list."""
        if not messages:
            return "No emails found."
        return self._format_dicts(self._email_dicts(messages[:max_results]))

    # === Reading ===

    def list_folders(self, *, mailbox: str | None = None) -> list[dict]:
        """List Outlook folder paths, including subfolders, in a delegated mailbox or your own."""
        return list(Mailbox(self, mailbox).folders())

    def list_inbox(self, last: int = 10, unread: bool = False) -> list:
        """Fetch inbox emails as dicts (id, from, from_name, subject, date, snippet, unread).

        Programmatic counterpart of read_inbox() — used by the CLI.

        Args:
            last: Number of emails to retrieve (default: 10)
            unread: Only get unread emails (default: False)

        Returns:
            List of email dicts, newest first
        """
        endpoint = "/me/mailFolders/inbox/messages"
        params = {
            "$top": last,
            "$orderby": "receivedDateTime desc",
            "$select": "id,from,subject,receivedDateTime,bodyPreview,isRead," + METADATA
        }

        if unread:
            # Graph requires $orderby properties to also appear in $filter,
            # first and in the same order (else 400 InefficientFilter on
            # Exchange work/school tenants).
            params["$filter"] = "receivedDateTime ge 1970-01-01T00:00:00Z and isRead eq false"

        result = self._request("GET", endpoint, params=params, headers={"Prefer": 'IdType="ImmutableId"'})
        return self._email_dicts(result.get('value', []))

    def read_inbox(self, last: int = 10, unread: bool = False) -> str:
        """Read emails from inbox.

        Args:
            last: Number of emails to retrieve (default: 10)
            unread: Only get unread emails (default: False)

        Returns:
            Formatted string with email list
        """
        return self._format_dicts(self.list_inbox(last=last, unread=unread))

    def list_sent(self, last: int = 10) -> list:
        """Sent messages as dicts (id, subject, date, to, snippet).

        Same job as list_inbox, for the Sent Items folder. `from` is empty:
        these are messages this mailbox sent.
        """
        endpoint = "/me/mailFolders/sentitems/messages"
        params = {
            "$top": last,
            "$orderby": "sentDateTime desc",
            "$select": "id,subject,sentDateTime,bodyPreview,toRecipients",
        }
        result = self._request(
            "GET", endpoint, params=params, headers={"Prefer": 'IdType="ImmutableId"'}
        )
        rows = []
        for msg in result.get("value", []):
            recipients = [
                item.get("emailAddress", {}).get("address", "")
                for item in msg.get("toRecipients", [])
            ]
            rows.append({
                "id": msg["id"],
                "from": "",
                "subject": msg.get("subject", "No Subject"),
                "date": msg.get("sentDateTime", "Unknown"),
                "to": ", ".join(address for address in recipients if address),
                "snippet": (msg.get("bodyPreview") or "")[:100],
                "unread": False,
            })
        return rows

    def get_sent_emails(self, max_results: int = 10) -> str:
        """Get emails you sent.

        Args:
            max_results: Number of emails to retrieve (default: 10)

        Returns:
            Formatted string with sent email list
        """
        endpoint = "/me/mailFolders/sentitems/messages"
        params = {
            "$top": max_results,
            "$orderby": "sentDateTime desc",
            "$select": "id,toRecipients,subject,sentDateTime,bodyPreview"
        }

        result = self._request("GET", endpoint, params=params, headers={"Prefer": 'IdType="ImmutableId"'})
        messages = result.get('value', [])

        if not messages:
            return "No sent emails found."

        output = [f"Found {len(messages)} sent email(s):\n"]
        for i, msg in enumerate(messages[:max_results], 1):
            to_list = msg.get('toRecipients', [])
            to_emails = [r.get('emailAddress', {}).get('address', '') for r in to_list]
            output.append(f"{i}. To: {', '.join(to_emails)}")
            output.append(f"   Subject: {msg.get('subject', 'No Subject')}")
            output.append(f"   Date: {msg.get('sentDateTime', 'Unknown')}")
            output.append(f"   ID: {msg['id']}\n")

        return "\n".join(output)

    # === Search ===

    def list_search(self, query: str, max_results: int = 10, *, folder: str = None, unread: bool = False) -> list:
        """Search emails and return them as dicts (same shape as list_inbox), newest first.

        Programmatic counterpart of search_emails() — used by the CLI.
        """
        mailbox = Mailbox(self, None)
        place = f"/mailFolders/{segment(mailbox.resolve(folder))}" if folder else ""
        params = {
            "$top": 250 if unread else max_results,
            # The query is itself quoted, so a phrase inside it must be escaped:
            # unescaped, Graph answered 400 to every quoted lead REM sent.
            "$search": '"' + query.replace('"', '\\"') + '"',
            "$select": "id,from,subject,receivedDateTime,bodyPreview,isRead," + METADATA
        }

        found = mailbox.pages(f"{mailbox.root}{place}/messages", params)
        if unread:
            # Graph refuses $filter beside $search, and its search has no word for unread.
            found = (message for message in found if not message.get("isRead", True))
        return self._email_dicts(list(islice(found, max_results)))

    def search_emails(self, query: str, max_results: int = 10, *, folder: str = None, unread: bool = False) -> str:
        """Search emails.

        Args:
            query: Search query (searches subject and body)
            max_results: Number of results to return (default: 10)
            folder: Only in this folder, not its subfolders; a path from
                list_folders(), e.g. "Inbox/Quotes"
            unread: Only unread emails. Microsoft searches the newest 1,000
                matches, so an unread one older than those is not found.

        Returns:
            Formatted string with matching emails
        """
        emails = self.list_search(query, max_results, folder=folder, unread=unread)
        if not emails:
            return f"No emails found matching query: {query}"
        return self._format_dicts(emails)

    # === Contacts ===

    @staticmethod
    def _contact_dict(contact: dict) -> dict:
        """Normalize a Graph contact to the CLI/agent contact shape."""
        addresses = [
            item.get("address", "")
            for item in contact.get("emailAddresses", [])
            if item.get("address")
        ]
        return {
            "id": contact.get("id", ""),
            "name": contact.get("displayName", ""),
            "email": ", ".join(addresses),
        }

    def _iter_contacts(self):
        """Yield normalized contacts from every Graph contacts page."""
        endpoint = (
            "/me/contacts"
            "?$select=id,displayName,emailAddresses"
            "&$orderby=displayName&$top=100"
        )
        while endpoint:
            result = self._request("GET", endpoint)
            for contact in result.get("value", []):
                yield self._contact_dict(contact)
            next_link = result.get("@odata.nextLink")
            endpoint = next_link.replace(self.GRAPH_API_URL, "") if next_link else None

    def add_contact(self, name: str, email: str) -> dict:
        """Create an Outlook contact with a display name and email address."""
        self._require_scope("Contacts.ReadWrite")
        data = {
            "displayName": name,
            "emailAddresses": [{"name": name, "address": email}],
        }
        return self._contact_dict(self._request("POST", "/me/contacts", json=data))

    def list_contacts(self, max_results: int = 25) -> list:
        """List Outlook contacts as dicts containing id, name, and email."""
        self._require_scope("Contacts.ReadWrite")
        if max_results < 1:
            return []
        contacts = []
        for contact in self._iter_contacts():
            contacts.append(contact)
            if len(contacts) >= max_results:
                break
        return contacts

    def search_contacts(self, query: str, max_results: int = 25) -> list:
        """Find Outlook contacts by a case-insensitive name/email substring.

        Graph's $filter on contacts only does startswith on displayName, so
        matching a substring of either name or email means paging client-side.
        """
        self._require_scope("Contacts.ReadWrite")
        needle = query.strip().casefold()
        if not needle or max_results < 1:
            return []
        matches = []
        for contact in self._iter_contacts():
            searchable = f"{contact['name']} {contact['email']}".casefold()
            if needle in searchable:
                matches.append(contact)
            if len(matches) >= max_results:
                break
        return matches

    # === Content ===

    def get_message(self, email_id: str, *, mailbox: str | None = None) -> dict:
        """Read the Graph message with immutable ID, body, recipients and Outlook link."""
        endpoint = Mailbox(self, mailbox).message_path(email_id)
        return self._request("GET", endpoint, params={"$select": MESSAGE}, headers=IMMUTABLE)

    def list_thread(self, email_id: str, *, mailbox: str | None = None) -> list[dict]:
        """Every message of an email's conversation, oldest first, in the shape get_message() returns.

        Sent and deleted mail count; drafts do not. A message the owner sent to
        themselves is in two folders and is returned once.
        """
        message = self.get_message(email_id, mailbox=mailbox)
        reader = Mailbox(self, mailbox)
        conversation = message["conversationId"].replace("'", "''")
        # Sorted below: Graph can refuse $orderby with this filter (InefficientFilter).
        found = reader.pages(f"{reader.root}/messages", {
            "$filter": f"conversationId eq '{conversation}'", "$top": 50, "$select": MESSAGE})
        thread = [message, *(row for row in found if not row.get("isDraft"))]
        once = {row.get("internetMessageId") or row["id"]: row for row in reversed(thread)}
        return sorted(once.values(), key=lambda row: row.get("receivedDateTime", ""))

    def get_email_thread(self, email_id: str, *, mailbox: str | None = None) -> str:
        """Get the whole conversation an email belongs to, oldest first.

        Args:
            email_id: Outlook message ID of any email in the conversation

        Returns:
            Every email with its ID, headers, attachment names and full content
        """
        thread = self.list_thread(email_id, mailbox=mailbox)
        return "\n\n".join(
            f"=== Email {number} of {len(thread)} ===\nID: {message['id']}\n"
            + self._as_text(message, self._file_names(message, mailbox))
            for number, message in enumerate(thread, 1))

    def _file_names(self, message: dict, mailbox: str | None) -> list[str]:
        """What is attached to a message, without the logos and pictures inside its text."""
        if not message.get("hasAttachments"):
            return []
        return [row["filename"] for row in self.list_attachments(message["id"], mailbox=mailbox) if not row["inline"]]

    def get_email_body(self, email_id: str, *, mailbox: str | None = None, attachments: bool = False) -> str:
        """Get full email body.

        Args:
            email_id: Outlook message ID
            attachments: Also name the attached files, which takes one more request

        Returns:
            Full email content with headers
        """
        message = self.get_message(email_id, mailbox=mailbox)
        return self._as_text(message, self._file_names(message, mailbox) if attachments else [])

    @staticmethod
    def _as_text(message: dict, files: list[str]) -> str:
        """A Graph message as headers and readable text."""
        from_email = message.get('from', {}).get('emailAddress', {})
        from_addr = f"{from_email.get('name', '')} <{from_email.get('address', '')}>"

        to_addrs, cc_addrs = (', '.join(r.get('emailAddress', {}).get('address', '') for r in message.get(field) or [])
                              for field in ('toRecipients', 'ccRecipients'))

        body_content = message.get('body', {}).get('content', 'No body')
        body_type = message.get('body', {}).get('contentType', 'text')

        # Strip HTML if present
        if body_type == 'html':
            import re
            from html import unescape
            body_content = re.sub(r'<style[^>]*>.*?</style>', '', body_content, flags=re.DOTALL | re.IGNORECASE)
            # Keep the address before the tags go. Stripping <a href="..."> as
            # markup leaves the words and loses the link, and a URL carrying a
            # per-recipient token is not one the reader can reconstruct.
            def anchor_as_text(match) -> str:
                url = match.group(1)
                text = re.sub(r'<[^>]+>', '', match.group(2)).strip()
                # Clients often use the URL as its own link text; printing it
                # twice reads as two different links.
                if not text or unescape(text) == unescape(url):
                    return url
                # Written as entities, not as `<url>`: the tag stripper below
                # only knows how to spare a `scheme://` address, so a mailto:,
                # a tel: or a relative link would be eaten back out again.
                return f"{text} &lt;{url}&gt;"

            body_content = re.sub(
                r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                anchor_as_text,
                body_content,
                flags=re.DOTALL | re.IGNORECASE,
            )
            # Mail tables and paragraphs carry meaning: joining their cells
            # turned event time, cancellation reason and follow-up into one line.
            body_content = re.sub(r'<br\b[^>]*>|</?(?:p|div|li|tr|td|th|h[1-6]|blockquote)\b[^>]*>',
                                  '\n', body_content, flags=re.IGNORECASE)
            # Outlook event cards put the name and role in adjacent spans.
            body_content = re.sub(r'<span\b[^>]*>\s*(Organizer|Guest)\s*</span>',
                                  r'\n\1', body_content, flags=re.IGNORECASE)
            # Everything that is markup, but not the `<scheme://…>` the step
            # above just wrote — `<[^>]+>` cannot tell those apart and ate the
            # very addresses it was meant to preserve.
            body_content = re.sub(r'<(?![a-zA-Z][a-zA-Z0-9+.-]*://)[^>]+>', '',
                                  body_content)
            body_content = unescape(body_content)
            body_content = re.sub(r'[^\S\n]+', ' ', body_content)
            body_content = re.sub(r' *\n *', '\n', body_content)
            body_content = re.sub(r'\n+', '\n', body_content).strip()

        output = [
            f"From: {from_addr}",
            f"To: {to_addrs}",
            *([f"Cc: {cc_addrs}"] if cc_addrs else []),
            f"Subject: {message.get('subject', 'No Subject')}",
            f"Date: {message.get('receivedDateTime', 'Unknown')}",
            *([f"Attachments: {', '.join(files)}"] if files else []),
            "\n--- Email Body ---\n",
            body_content
        ]

        return "\n".join(output)

    def list_attachments(self, email_id: str, *, mailbox: str | None = None) -> list[dict]:
        """List attachment names, MIME types and byte sizes without fetching file content.

        `inline` marks the pictures inside the text, like a signature's logo.
        """
        endpoint = Mailbox(self, mailbox).message_path(email_id) + "/attachments"
        params = {"$select": "id,name,contentType,size,isInline"}
        rows = []
        while endpoint:
            result = self._request("GET", endpoint, params=params)
            rows.extend({"id": row["id"], "filename": _CONTROL.sub("_", row.get("name") or ""),
                         "mime_type": row.get("contentType", "application/octet-stream"),
                         "size": row.get("size"), "inline": bool(row.get("isInline"))} for row in result.get("value", []))
            endpoint = result.get("@odata.nextLink", "").replace(self.GRAPH_API_URL, "")
            params = None
        return rows

    def download_attachments(self, email_id: str, out_dir: str = ".",
                             include_inline: bool = False, *, mailbox: str | None = None) -> list[str]:
        """Save files and attached emails to disk.

        Args:
            email_id: Outlook message ID
            out_dir: Directory to write the files into
            include_inline: Also save attachments Graph marks ``isInline`` —
                embedded signature images and logos. Off by default: a mail
                with one real PDF and a corporate signature otherwise saves
                four decorative PNGs beside it (#924).

        Returns:
            List of saved file paths
        """
        import base64

        destination = Path(out_dir).expanduser().resolve()
        if not self._allow_external_attachments:
            try:
                destination.relative_to(self._attachment_root)
            except ValueError:
                raise PermissionError(f"Download directory is outside the project: {out_dir}") from None
        destination.mkdir(parents=True, exist_ok=True)

        reader = Mailbox(self, mailbox)
        path = reader.message_path(email_id) + "/attachments"
        attachments = reader.pages(path)

        saved = []
        for attachment in attachments:
            content = attachment.get("contentBytes")
            if attachment.get("isInline") and not include_inline:
                # Embedded signature images and logos, not documents (#924).
                continue
            raw_name = str(attachment.get("name", ""))
            if attachment.get("@odata.type") == "#microsoft.graph.itemAttachment":
                # An attached email is named by its subject, and "RE:" or "FW:" is
                # in most of them: a colon Windows refuses in a file name.
                raw_name = re.sub(r'[:*?"<>|]', "_", raw_name)
            # The name is sender-controlled: keep the last path segment only, so
            # "../../.ssh/authorized_keys" cannot escape the chosen directory.
            name = _CONTROL.sub("_", os.path.basename(raw_name.replace("\\", "/")))
            if name in {"", ".", ".."}:
                name = "attachment"
            if attachment.get("@odata.type") == "#microsoft.graph.itemAttachment":
                data = self._request("GET", f"{path}/{segment(attachment['id'])}/$value", headers=IMMUTABLE)
                if data.startswith((b"BEGIN:VCARD", b"BEGIN:VCALENDAR")):
                    continue
                if name.lower().endswith((".msg", ".eml")):
                    name = name[:-4]
                name = (name or "message") + ".eml"
            elif content:
                data = base64.b64decode(content, validate=True)
            else:
                continue
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
            )
            original = destination / name
            stem = original.stem
            suffix = original.suffix
            attempt = 0
            while True:
                candidate = original if attempt == 0 else destination / f"{stem}-{attempt}{suffix}"
                try:
                    descriptor_number = os.open(candidate, flags, 0o600)
                    break
                except FileExistsError:
                    attempt += 1
            try:
                with os.fdopen(descriptor_number, "wb") as handle:
                    handle.write(data)
            except Exception:
                candidate.unlink(missing_ok=True)
                raise
            saved.append(str(candidate))
        return saved

    # === Sending ===

    def _open_attachments(self, attachments: list, stack) -> list[tuple[str, object]]:
        """Open and validate every attachment before any contents are read."""
        import stat

        opened = []
        total = 0
        for given in attachments:
            path = Path(given).expanduser()
            if not path.is_file():
                raise ValueError(f"Attachment not found: {given}")
            resolved = path.resolve()
            if not self._allow_external_attachments:
                try:
                    resolved.relative_to(self._attachment_root)
                except ValueError:
                    raise PermissionError(f"Attachment is outside the project: {given}") from None

            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            if os.name != "nt":
                # Prevent a path swapped to a FIFO from blocking before fstat()
                # can enforce the regular-file boundary below.
                flags |= getattr(os, "O_NONBLOCK", 0)
            try:
                descriptor_number = os.open(resolved, flags)
            except OSError as exc:
                raise PermissionError(f"Attachment changed while opening: {given}") from exc
            handle = stack.enter_context(os.fdopen(descriptor_number, "rb"))
            descriptor = os.fstat(handle.fileno())
            if not stat.S_ISREG(descriptor.st_mode):
                raise PermissionError(f"Attachment is not a regular file: {given}")
            if not self._allow_external_attachments:
                try:
                    path_of_open_file(handle).relative_to(self._attachment_root)
                except (ValueError, OSError):
                    raise PermissionError(f"Attachment is outside the project: {given}") from None

            total += descriptor.st_size
            if total > OUTLOOK_ATTACHMENT_LIMIT:
                raise ValueError("Attachments exceed Outlook's 25MB send limit.")
            opened.append((path.name, handle))
        return opened

    @staticmethod
    def _file_attachment(filename: str, content: bytes) -> dict:
        """Build a Graph fileAttachment from already-authorized bytes."""
        import base64
        import mimetypes

        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

        return {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": filename,
            "contentType": content_type,
            "contentBytes": base64.b64encode(content).decode(),
        }

    def _encoded_attachments(self, attachments: list) -> list[dict]:
        """Validate and encode every attachment before any Graph call.

        Reading happens under the open descriptors _open_attachments checked,
        so a file swapped after validation cannot smuggle its contents in.
        """
        from contextlib import ExitStack

        with ExitStack() as stack:
            opened = self._open_attachments(attachments, stack)
            remaining = OUTLOOK_ATTACHMENT_LIMIT
            encoded = []
            for filename, handle in opened:
                payload = handle.read(remaining + 1)
                if len(payload) > remaining:
                    raise ValueError("Attachments exceed Outlook's 25MB send limit.")
                remaining -= len(payload)
                encoded.append(self._file_attachment(filename, payload))
        return encoded

    @staticmethod
    def _too_big_for_one_request(encoded: list) -> bool:
        return sum(len(attachment["contentBytes"]) for attachment in encoded) * 3 // 4 > ONE_REQUEST

    def _attach(self, draft_id: str, encoded: list) -> None:
        """Put the files on a draft. If one fails the draft goes too: nobody should find half a mail and send it."""
        try:
            for attachment in encoded:
                if self._too_big_for_one_request([attachment]):
                    self._upload(draft_id, attachment)
                else:   # PATCH does not take attachments; the attachments collection does
                    self._request("POST", f"/me/messages/{draft_id}/attachments", json=attachment)
        except BaseException:   # Ctrl-C too
            self._request("DELETE", f"/me/messages/{draft_id}")
            raise

    def _upload(self, draft_id: str, attachment: dict) -> None:
        """One file over 3 MB, in parts. The upload address carries its own permission, so no token goes with it."""
        import base64

        content = base64.b64decode(attachment["contentBytes"])
        item = {"attachmentType": "file", "name": attachment["name"], "size": len(content),
                "contentType": attachment["contentType"]}
        address = self._request("POST", f"/me/messages/{draft_id}/attachments/createUploadSession",
                                json={"AttachmentItem": item})["uploadUrl"]
        for start in range(0, len(content), UPLOAD_PART):
            part = content[start:start + UPLOAD_PART]
            response = httpx.request("PUT", address, content=part, timeout=TIMEOUT, headers={
                "Content-Type": "application/octet-stream",
                "Content-Range": f"bytes {start}-{start + len(part) - 1}/{len(content)}"})
            if response.status_code not in (200, 201, 202):
                raise ValueError(f"Outlook did not take {attachment['name']} (HTTP {response.status_code}). "
                                 "Nothing was sent.")

    def _draft_with(self, message: dict, encoded: list) -> dict:
        """A new draft that holds `message` and the files that do not fit in one request with it."""
        self._require_scope("Mail.ReadWrite")
        draft = self._request("POST", "/me/messages", json=message)
        if not draft.get("id"):
            raise ValueError("Microsoft Graph draft response did not include an id")
        self._attach(draft["id"], encoded)
        return draft

    @staticmethod
    def _attachment_suffix(attachments: list) -> str:
        """Name the attached files in a send/reply confirmation message."""
        if not attachments:
            return ""
        names = ", ".join(os.path.basename(os.path.expanduser(p)) for p in attachments)
        return f" with attachment(s): {names}"

    def send(self, to: str, subject: str, body: str, cc: str = None, bcc: str = None,
             attachments: list = None, send_at: str = None, html: str = None,
             draft: bool = False) -> str:
        """Send email via Microsoft Graph API, immediately or at a scheduled time,
        or save it to Drafts for the owner to finish and send.

        Args:
            to: Recipient email address
            subject: Email subject
            body: Email body (plain text)
            cc: Optional CC recipients (comma-separated)
            bcc: Optional BCC recipients (comma-separated)
            attachments: Optional list of local file paths to attach (images,
                screenshots, PDFs, etc., 25MB in total; over 3MB needs Mail.ReadWrite)
            send_at: Optional UTC ISO time (e.g. "2026-07-06T15:30:00Z") to
                schedule delivery — Exchange holds the email until then
            html: Optional HTML body, sent instead of the plain one (Graph takes one body)
            draft: Save the message in the Drafts folder instead of sending it,
                and return a link that opens it in Outlook (needs Mail.ReadWrite)

        Returns:
            Confirmation message
        """
        if draft and send_at:
            raise ValueError("A draft is not sent, so it cannot be scheduled: pass draft or send_at, not both")
        message = {
            "subject": subject,
            "body": {"contentType": "HTML", "content": html} if html else {
                "contentType": "Text",
                "content": body
            },
            "toRecipients": [
                {"emailAddress": {"address": addr.strip()}}
                for addr in to.split(',')
            ]
        }

        if cc:
            message["ccRecipients"] = [
                {"emailAddress": {"address": addr.strip()}}
                for addr in cc.split(',')
            ]

        if bcc:
            message["bccRecipients"] = [
                {"emailAddress": {"address": addr.strip()}}
                for addr in bcc.split(',')
            ]

        encoded = self._encoded_attachments(attachments) if attachments else []
        in_parts = encoded if self._too_big_for_one_request(encoded) else []
        if encoded and not in_parts:
            message["attachments"] = encoded

        suffix = self._attachment_suffix(attachments)

        if draft:
            self._require_scope("Mail.ReadWrite")
            # Graph leaves From empty on a created message until it is sent, and
            # Outlook lists such a draft as "(No sender)".
            message["from"] = {"emailAddress": {"address": self.get_my_email().split(":", 1)[-1].strip()}}
            saved = self._draft_with(message, in_parts)
            return f"Draft saved for {to}{suffix}, not sent. Open it in Outlook: {saved.get('webLink')}"

        if send_at:
            self._require_scope("Mail.ReadWrite")
            # PidTagDeferredSendTime — Exchange holds delivery until this time.
            # Draft creation requires Mail.ReadWrite; see the scope check above.
            message["singleValueExtendedProperties"] = self._deferred(send_at)

        if send_at or in_parts:
            # A deferred-send property belongs on a draft.  Calling sendMail
            # creates and sends the message in one operation, so Exchange can
            # deliver it immediately while also retaining the deferred copy.
            # Creating the draft leaves Exchange responsible for delivering it
            # at the requested time and keeps it visible to get_scheduled().
            draft_id = self._draft_with(message, in_parts)["id"]
            self._request("POST", f"/me/messages/{draft_id}/send")
            return (f"Email scheduled for {send_at} to {to}{suffix}" if send_at
                    else f"Email sent successfully to {to}{suffix}")

        self._request("POST", "/me/sendMail", json={"message": message})
        return f"Email sent successfully to {to}{suffix}"

    @staticmethod
    def _recipients(value: str | None) -> list[dict]:
        """Comma-separated addresses as Graph recipient objects; empty for None."""
        if not value:
            return []
        return [{"emailAddress": {"address": addr.strip()}}
                for addr in value.split(",") if addr.strip()]

    def reply(self, email_id: str, body: str, send_at: str = None, *,
              attachments: list = None, cc: str = None, bcc: str = None,
              reply_all: bool = False, draft: bool = False, return_receipt: bool = False,
              to: str = None, subject: str = None) -> str | dict:
        """Reply to an email, immediately or at a scheduled time, or save the
        reply to Drafts in the same thread for the owner to finish and send.
        A reply to an email the owner sent goes to the people it was sent to.

        send_at stays third positional — callers written before attachments
        existed pass reply(email_id, body, "2026-07-06T15:30:00Z"), and a
        timestamp read as a file path would be a silent, mail-sending bug.
        attachments is keyword-only so the argument order can never shift.

        Args:
            email_id: Outlook message ID to reply to
            body: Reply message body (plain text)
            send_at: Optional UTC ISO time (e.g. "2026-07-06T15:30:00Z") to
                schedule delivery — the reply becomes a deferred draft that
                Exchange holds until then (needs the Mail.ReadWrite scope)
            attachments: Optional list of local file paths to attach — same
                files and 25MB total limit as send()
            cc: Optional CC recipients (comma-separated). Without this, copying
                a third person meant a fresh `send` with "RE:" in the subject —
                a new thread on the receiving end (#1247).
            bcc: Optional BCC recipients (comma-separated)
            reply_all: Keep every original To and Cc recipient. A plain reply
                reaches only the sender, so on a group thread the others were
                dropped, or answered through a fresh `send` in a new thread (#1834).
            draft: Save the reply in Drafts, threaded with To and Cc filled in,
                instead of sending it (needs Mail.ReadWrite)
            return_receipt: With send_at, return the scheduled message id for cancellation

        Returns:
            Confirmation message
        """
        if draft and send_at:
            raise ValueError("A draft is not sent, so it cannot be scheduled: pass draft or send_at, not both")
        if draft or send_at:
            self._require_scope("Mail.ReadWrite")
        body = self._comment(body)

        # Encode first: a rejected file must not leave a reply already sent
        # (or a draft already created) and unattached.
        encoded = self._encoded_attachments(attachments) if attachments else []
        suffix = self._attachment_suffix(attachments)

        # `reply` starts with empty CC/BCC, so setting the collections adds the
        # named people. `replyAll` starts with the original Cc, and setting the
        # collection replaces it, so the original Cc is read and kept first.
        action = "replyAll" if reply_all else "reply"
        extra = {}
        recipients = self._recipients(to) if to else [] if reply_all else self._recipients_of_my_own(email_id)
        if recipients:
            extra["toRecipients"] = recipients
        if subject:
            extra["subject"] = subject
        if cc:
            kept = self._original_cc_without_me(email_id) if reply_all else []
            extra["ccRecipients"] = kept + self._recipients(cc)
        if bcc:
            extra["bccRecipients"] = self._recipients(bcc)

        if draft:
            saved = self._reply_draft(email_id, body, encoded, extra, action=action)
            return f"Reply draft saved{suffix}, not sent. Open it in Outlook: {saved.get('webLink')}"

        if send_at:
            message_id = self._scheduled_reply(email_id, body, encoded, send_at, extra, action=action)
            if return_receipt:
                return {"id": message_id, "send_at": send_at}
            return f"Reply scheduled for {send_at}{suffix}"

        # The reply action takes writable message properties beside the
        # comment, so attachments and recipients ride along without giving up
        # the threading Graph does for us (In-Reply-To, References, same
        # conversation).
        if self._too_big_for_one_request(encoded):
            self._require_scope("Mail.ReadWrite")
            draft_id = self._reply_draft(email_id, body, encoded, extra, action=action)["id"]
            self._request("POST", f"/me/messages/{draft_id}/send")
            return f"Reply sent successfully{suffix}"

        data = {"comment": body}
        if encoded:
            extra["attachments"] = encoded
        if extra:
            data["message"] = extra
        self._request("POST", f"/me/messages/{email_id}/{action}", json=data)
        return f"Reply sent successfully{suffix}"

    @staticmethod
    def _comment(body: str) -> str:
        """Graph renders a comment as HTML, so plain-text newlines collapse into
        one blob: escape and convert paragraphs to <p>/<br>."""
        paragraphs = [html.escape(p.strip()).replace("\n", "<br>") for p in body.split("\n\n") if p.strip()]
        return "".join(f"<p>{p}</p>" for p in paragraphs)

    def forward(self, email_id: str, to: str, body: str = "", *, cc: str = None, bcc: str = None,
                attachments: list = None, draft: bool = False) -> str:
        """Forward an email with every file it carries, or save the forward to Drafts.

        Exchange builds the forward from the message it holds, so the original's
        headers, formatting and files never pass through here.

        Args:
            email_id: Outlook message ID to forward
            to: Recipient email address (comma-separated for several)
            body: Optional note above the forwarded email (plain text)
            cc: Optional CC recipients (comma-separated)
            bcc: Optional BCC recipients (comma-separated)
            attachments: Optional list of local file paths to attach beside the
                original's own files, 25MB together (needs Mail.ReadWrite)
            draft: Save the forward in Drafts instead of sending it (needs Mail.ReadWrite)

        Returns:
            Confirmation message
        """
        encoded = self._encoded_attachments(attachments) if attachments else []
        if encoded or draft:
            self._require_scope("Mail.ReadWrite")
        original = self._request("GET", f"/me/messages/{email_id}?$select=subject,hasAttachments")
        if encoded:
            files = [(file["filename"], file["size"] or 0) for file in self.list_attachments(email_id)]
            files += [(file["name"], len(file["contentBytes"]) * 3 // 4) for file in encoded]
            total = sum(size for _, size in files)
            if total > OUTLOOK_ATTACHMENT_LIMIT:
                raise ValueError(f"Nothing was forwarded: Outlook sends 25 MB of files at most and these are {total / 1e6:.1f} MB: "
                                 + ", ".join(f"{name} ({size / 1e6:.1f} MB)" for name, size in files))

        message = {"subject": forward_subject(original.get("subject") or ""), "toRecipients": self._recipients(to)}
        if cc:
            message["ccRecipients"] = self._recipients(cc)
        if bcc:
            message["bccRecipients"] = self._recipients(bcc)
        request = {"comment": self._comment(body), "message": message}
        carried = ["the original's"] if original.get("hasAttachments") else []
        suffix = self._attachment_suffix(carried + (attachments or []))

        if not (encoded or draft):
            self._request("POST", f"/me/messages/{email_id}/forward", json=request)
            return f"Email forwarded to {to}{suffix}"

        # Added files go to a draft that already holds the original's. Graph does not
        # say whether files named in the forward itself join those or replace them.
        saved = self._request("POST", f"/me/messages/{email_id}/createForward", json=request)
        if not saved.get("id"):
            raise ValueError("Microsoft Graph createForward response did not include an id")
        self._attach(saved["id"], encoded)
        if draft:
            return f"Forward draft saved for {to}{suffix}, not sent. Open it in Outlook: {saved.get('webLink')}"
        self._request("POST", f"/me/messages/{saved['id']}/send")
        return f"Email forwarded to {to}{suffix}"

    def _recipients_of_my_own(self, email_id: str) -> list:
        """The original To when the owner sent this email; [] for mail from anyone else.

        Graph addresses a reply to the sender. On the owner's own sent mail that
        is the owner, so a follow-up came back to them and reached nobody else.
        """
        message = self._request("GET", f"/me/messages/{email_id}?$select=from,toRecipients")
        sender = message.get("from", {}).get("emailAddress", {}).get("address") or ""
        return message.get("toRecipients") or [] if sender.lower() in self.my_addresses() else []

    def _original_cc_without_me(self, email_id: str) -> list:
        """The original Cc, minus the owner's own address.

        replyAll drops the owner from its computed Cc, but once ccRecipients
        is set explicitly that computed list is gone; copying the original
        back as-is would Cc the owner on their own reply whenever they were
        on the original Cc, the usual place to be on a group thread.
        """
        cc = self._request("GET", f"/me/messages/{email_id}?$select=ccRecipients").get("ccRecipients") or []
        mine = self.my_addresses()
        return [r for r in cc if (r.get("emailAddress", {}).get("address") or "").lower() not in mine]

    def _scheduled_reply(self, email_id: str, body: str, encoded: list, send_at: str,
                         recipients: dict | None = None, action: str = "reply") -> str:
        """Create a reply draft, set the deferred-send properties, submit it.

        The reply action is create-and-send in one step, like sendMail was
        for send() (#1198): Graph does not list either as a place to set an
        extended property, so the deferred-send time never reached the copy
        that went out.  A draft is where the property is documented to live:
        createReply keeps the threading, PATCH is the documented way to put an
        extended property on an existing message, and send submits that exact
        draft.  Returns the draft id.
        """
        self._require_scope("Mail.ReadWrite")
        # Recipients and the deferred-send time go on the same PATCH, so the
        # draft is never submitted with one and not the other.
        draft_id = self._reply_draft(email_id, body, encoded, {
            **(recipients or {}),
            "singleValueExtendedProperties": self._deferred(send_at)
        }, action=action)["id"]
        self._request("POST", f"/me/messages/{draft_id}/send")
        return draft_id

    def _reply_draft(self, email_id: str, body: str, encoded: list, changes: dict,
                     action: str = "reply") -> dict:
        """A threaded reply draft with its attachments and changes applied; nothing is sent."""
        create = "createReplyAll" if action == "replyAll" else "createReply"
        # The ordinary Graph id changes when a scheduled reply moves to Sent Items.
        options = {"headers": {"Prefer": 'IdType="ImmutableId"'}} if "singleValueExtendedProperties" in changes else {}
        draft = self._request("POST", f"/me/messages/{email_id}/{create}", json={"comment": body}, **options)
        draft_id = draft.get("id")
        if not draft_id:
            raise ValueError("Microsoft Graph createReply response did not include an id")
        self._attach(draft_id, encoded)
        if changes:
            self._request("PATCH", f"/me/messages/{draft_id}", json=changes)
        return draft

    @staticmethod
    def _deferred(send_at: str) -> list:
        """PidTagDeferredSendTime and PidTagDeferredDeliveryTime: Exchange holds the draft until send_at."""
        return [
            {"id": "SystemTime 0x3FEF", "value": send_at},
            {"id": "SystemTime 0x000F", "value": send_at},
        ]

    def send_draft(self, draft_id: str, send_at: str = None) -> str:
        """Send a draft from the Drafts folder as it is now, or schedule it.

        Args:
            draft_id: Message ID from get_drafts()
            send_at: Optional UTC ISO time (e.g. "2026-07-06T15:30:00Z"); Exchange
                holds the draft until then and it shows in get_scheduled()

        Returns:
            Confirmation message
        """
        self._require_scope("Mail.ReadWrite")
        draft = self._the_draft(draft_id)
        if send_at:
            self._request("PATCH", f"/me/messages/{draft_id}",
                          json={"singleValueExtendedProperties": self._deferred(send_at)})
        self._request("POST", f"/me/messages/{draft_id}/send")
        when = f"scheduled for {send_at}" if send_at else "sent"
        return f"Draft \"{draft['subject']}\" {when} to {draft['to']}"

    def delete_draft(self, draft_id: str) -> str:
        """Delete a draft. Refuses any message that is not a draft.

        Args:
            draft_id: Message ID from get_drafts()

        Returns:
            Confirmation message
        """
        self._require_scope("Mail.ReadWrite")
        draft = self._the_draft(draft_id)
        self._request("DELETE", f"/me/messages/{draft_id}")
        return f"Deleted draft \"{draft['subject']}\" to {draft['to']}"

    def _the_draft(self, message_id: str) -> dict:
        """The draft's subject and recipients; raises if the id names a message that was received or sent."""
        message = self._request("GET", f"/me/messages/{message_id}?$select=id,isDraft,subject,toRecipients")
        if not message.get("isDraft"):
            raise ValueError(f"Message {message_id} is not a draft; only drafts can be sent or deleted this way")
        return self._draft_dict(message)

    def scheduled_send_result(self, message_id: str) -> dict | None:
        """Read the sent copy by immutable id. A deferred draft cannot establish a send."""
        message = self._request("GET", f"/me/messages/{message_id}?$select=id,isDraft,sentDateTime",
                                headers={"Prefer": 'IdType="ImmutableId"'})
        if message.get("id") == message_id and message.get("isDraft") is False and message.get("sentDateTime"):
            return {"id": message_id, "sent_at": message["sentDateTime"]}
        return None

    def get_scheduled(self, max_results: int = 25) -> list:
        """List emails waiting for scheduled delivery (deferred-send drafts).

        Cancel one with cancel_scheduled(id) — deleting the deferred draft
        stops delivery (verified live on outlook.com; some Exchange tenants
        reject the delete with 403 — there, use Outlook's "Cancel Send").

        Args:
            max_results: How many scheduled emails to return

        Returns:
            List of dicts: id, subject, to, send_at (UTC ISO)
        """
        scheduled = []
        for message in self._drafts_folder():
            props = message.get("singleValueExtendedProperties")
            if props:
                scheduled.append({**self._draft_dict(message), "send_at": props[0]["value"]})
            if len(scheduled) >= max_results:
                break
        return scheduled

    def get_drafts(self, max_results: int = 25) -> list:
        """List unsent drafts the owner still has to finish, newest first.

        Scheduled sends live in the same folder and are left out: Exchange
        sends those by itself (see get_scheduled).

        Args:
            max_results: How many drafts to return

        Returns:
            List of dicts: id, subject, to, saved_at (UTC ISO), link (opens it in Outlook)
        """
        drafts = []
        for message in self._drafts_folder():
            if not message.get("singleValueExtendedProperties"):
                drafts.append({**self._draft_dict(message),
                               "saved_at": message.get("lastModifiedDateTime", ""),
                               "link": message.get("webLink", "")})
            if len(drafts) >= max_results:
                break
        return drafts

    @staticmethod
    def _draft_dict(message: dict) -> dict:
        return {
            "id": message["id"],
            "subject": message.get("subject", ""),
            # A draft left half-written can hold a recipient entry with no address.
            "to": ", ".join(address for r in message.get("toRecipients") or []
                            if (address := (r.get("emailAddress") or {}).get("address"))),
        }

    def _drafts_folder(self):
        """Every message in Drafts, with the deferred-send property expanded where it is set."""
        # Graph rejects $filter on this extended property, so page through
        # the drafts folder and filter client-side.
        endpoint = (
            "/me/mailFolders/drafts/messages"
            "?$select=id,subject,toRecipients,lastModifiedDateTime,webLink&$top=100"
            "&$orderby=lastModifiedDateTime desc"
            "&$expand=singleValueExtendedProperties"
            "($filter=id eq 'SystemTime 0x3FEF')"
        )
        while endpoint:
            result = self._request("GET", endpoint)
            yield from result.get("value", [])
            next_link = result.get("@odata.nextLink", "")
            endpoint = next_link.replace(self.GRAPH_API_URL, "") if next_link else None

    def cancel_scheduled(self, email_id: str) -> str:
        """Cancel a scheduled email by deleting it before Exchange sends it.

        Args:
            email_id: Message ID from get_scheduled()

        Returns:
            Confirmation message
        """
        self._request("DELETE", f"/me/messages/{email_id}")
        return f"Canceled scheduled email: {email_id}"

    # === Actions ===

    def mark_read(self, email_id: str) -> str:
        """Mark email as read.

        Args:
            email_id: Outlook message ID

        Returns:
            Confirmation message
        """
        endpoint = f"/me/messages/{email_id}"
        data = {"isRead": True}

        self._request("PATCH", endpoint, json=data)

        return f"Marked email as read: {email_id}"

    def mark_unread(self, email_id: str) -> str:
        """Mark email as unread.

        Args:
            email_id: Outlook message ID

        Returns:
            Confirmation message
        """
        endpoint = f"/me/messages/{email_id}"
        data = {"isRead": False}

        self._request("PATCH", endpoint, json=data)

        return f"Marked email as unread: {email_id}"

    def archive_email(self, email_id: str) -> str:
        """Archive email (move to archive folder).

        Args:
            email_id: Outlook message ID

        Returns:
            Confirmation message ending with the ID the email has now
        """
        return f"Archived email: {self._move(email_id, 'archive')}"

    def move_email(self, email_id: str, folder: str) -> str:
        """Move email to a folder.

        Args:
            email_id: Outlook message ID
            folder: Folder path as list_folders() gives it, e.g. "Inbox/Quotes".
                "inbox" is the inbox in every display language, and brings
                archived or trashed email back.

        Returns:
            Confirmation message ending with the ID the email has now
        """
        try:
            destination = Mailbox(self, None).resolve(folder)
        except UnknownFolder as error:
            raise ValueError(f'{error} To make it: co outlook folder create "{folder}"') from None
        return f"Moved email to {folder}: {self._move(email_id, destination)}"

    def trash_email(self, email_id: str) -> str:
        """Move email to Deleted Items. Nothing is erased: move_email(id, "inbox") brings it back.

        Args:
            email_id: Outlook message ID

        Returns:
            Confirmation message ending with the ID the email has now
        """
        return f"Moved email to Deleted Items: {self._move(email_id, 'deleteditems')}"

    def _move(self, email_id: str, destination: str) -> str:
        """Move a message and return the ID that finds it now: an ordinary Graph ID ends with the move."""
        self._require_scope("Mail.ReadWrite")
        moved = self._request("POST", f"/me/messages/{segment(email_id)}/move",
                              json={"destinationId": destination}, headers=IMMUTABLE)
        return moved["id"]

    # === Folders ===

    def create_folder(self, path: str) -> str:
        """Create an email folder.

        Args:
            path: Where it goes, e.g. "Work" or "Inbox/Quotes". The folder above
                it has to exist already.

        Returns:
            Confirmation message
        """
        self._require_scope("Mail.ReadWrite")
        mailbox = Mailbox(self, None)
        above, _, name = path.rpartition("/")
        parent = mailbox.resolve(above) if above else None
        self._refuse_folder_name(mailbox, parent, name)
        endpoint = f"/me/mailFolders/{segment(parent)}/childFolders" if parent else "/me/mailFolders"
        self._request("POST", endpoint, json={"displayName": name})
        return f"Created folder {path}"

    def rename_folder(self, path: str, new_name: str) -> str:
        """Rename an email folder; it stays where it is. Refuses Outlook's own folders, like Inbox.

        Args:
            path: Folder path as list_folders() gives it, e.g. "Inbox/Quotes"
            new_name: The new name alone, not a path

        Returns:
            Confirmation message
        """
        self._require_scope("Mail.ReadWrite")
        mailbox = Mailbox(self, None)
        if "/" in new_name:
            raise ValueError("Give the new name alone, without the folders above it.")
        folder = self._changeable_folder(mailbox, path)
        above = path.rpartition("/")[0]
        parent = mailbox.resolve(above) if above else None
        self._refuse_folder_name(mailbox, parent, new_name, renaming=folder)
        self._request("PATCH", f"/me/mailFolders/{segment(folder)}", json={"displayName": new_name})
        return f"Renamed folder {path} to {new_name}"

    def delete_folder(self, path: str) -> str:
        """Move an email folder and the mail in it to Deleted Items. Refuses Outlook's own folders, like Inbox.

        Args:
            path: Folder path as list_folders() gives it, e.g. "Inbox/Quotes"

        Returns:
            Confirmation message
        """
        from ..provider_credentials import ProviderCredentialError
        self._require_scope("Mail.ReadWrite")
        mailbox = Mailbox(self, None)
        folder = self._changeable_folder(mailbox, path)
        if folder in mailbox.named("deleteditems", path.rpartition("/")[2]):
            raise ValueError(f"{path} is in Deleted Items already.")
        try:
            # A move, because Graph does not document where DELETE leaves the mail.
            self._request("POST", f"/me/mailFolders/{segment(folder)}/move", json={"destinationId": "deleteditems"})
        except ProviderCredentialError as error:
            if error.status != 409:
                raise
            raise ValueError("Deleted Items has a folder with this name already. Rename this one first: "
                             f'co outlook folder rename "{path}" "<new name>"') from None
        return f"Moved folder {path} and its mail to Deleted Items"

    @staticmethod
    def _changeable_folder(mailbox: Mailbox, path: str) -> str:
        """The ID of a folder the owner made; raises for one that came with Outlook."""
        folder = mailbox.resolve(path)
        if mailbox.is_outlooks_own(folder):
            raise ValueError(f"{path} is one of Outlook's own folders; only folders you made can be renamed or deleted.")
        return folder

    @staticmethod
    def _refuse_folder_name(mailbox: Mailbox, parent: str | None, name: str, renaming: str = None) -> None:
        """Raise when `name` is empty or another folder in the same place has it."""
        if not name.strip():
            raise ValueError("Give the folder a name.")
        if set(mailbox.named(parent, name)) - {renaming}:
            raise ValueError(f"There is a folder called {name} there already. Check co outlook folders.")

    # === Stats ===

    def count_unread(self) -> str:
        """Count unread emails in inbox.

        Returns:
            Number of unread emails
        """
        endpoint = "/me/mailFolders/inbox"
        params = {"$select": "unreadItemCount"}

        result = self._request("GET", endpoint, params=params)
        count = result.get('unreadItemCount', 0)

        return f"You have {count} unread email(s) in your inbox."

    def list_with(self, address: str, start: str, end: str, max_results: int = 1000) -> list:
        """Every message `address` is on -- from, to or cc -- in [start, end), oldest first.

        Investigating one person used to list the whole mailbox a week at a time and
        filter it: minutes per person, and a busy week past the 200-row cap lost mail
        without saying so. KQL `participants:` asks the server for exactly that
        person's mail (about a second), and nextLink paging means nothing is cut off.
        `$search` cannot be combined with `$filter`, so the window's start goes in the
        query and its end is applied here.
        """
        params = {
            "$search": f'"participants:{address} AND received>={start[:10]}"',
            "$top": 250,
            "$select": "id,conversationId,from,replyTo,toRecipients,ccRecipients,subject,receivedDateTime,bodyPreview,isRead," + METADATA,
        }
        raw, endpoint = [], "/me/messages"
        while endpoint and len(raw) < max_results:
            result = self._request("GET", endpoint, params=params, headers={"Prefer": 'IdType="ImmutableId"'})
            raw += result.get("value", [])
            next_link = result.get("@odata.nextLink")
            endpoint, params = (next_link.replace(self.GRAPH_API_URL, ""), None) if next_link else (None, None)
        raw = [m for m in raw if start <= str(m.get("receivedDateTime", "")) < end][:max_results]
        rows = self._email_dicts(raw)
        for row, msg in zip(rows, raw):
            row['thread_id'] = msg.get('conversationId', '')
            row['to'] = [self._recipient(r) for r in msg.get('toRecipients', [])]
            row['cc'] = [self._recipient(r) for r in msg.get('ccRecipients', [])]
            row['reply_to'] = ', '.join(self._recipient(r) for r in msg.get('replyTo', []))
        return sorted(rows, key=lambda row: (str(row.get('date', '')), row['id']))

    def list_between(self, start: str, end: str, max_results: int = 200,
                     newest_first: bool = False, *, inbox: bool = False, unread: bool = False) -> list:
        """Messages received in [start, end), oldest first; the shape list_inbox returns.
        The whole mailbox, sent and deleted mail too, unless `inbox` or `unread` narrows it.

        co rem importer walks a mailbox forward from a cursor, so it needs an
        ascending, date-bounded listing rather than a newest-first search — that
        is the default and why it is the default.

        `newest_first` changes only which end `max_results` keeps, not the order
        of the result. Graph applies `$top` after `$orderby`, so ascending plus a
        cap returns the *oldest* matches: `--since 30d -n 10` answered with ten
        messages from a month ago and nothing since, with no sign that the rest
        existed. A window is asked about its recent end, so the listing asks for
        that end and still hands back ascending rows.
        """
        params = {
            "$filter": f"receivedDateTime ge {start} and receivedDateTime lt {end}" + (
                " and isRead eq false" if unread else ""),
            "$orderby": f"receivedDateTime {'desc' if newest_first else 'asc'}",
            "$top": max_results,
            "$select": "id,conversationId,from,replyTo,toRecipients,ccRecipients,subject,receivedDateTime,bodyPreview,isRead," + METADATA,
        }
        endpoint = "/me/mailFolders/inbox/messages" if inbox else "/me/messages"
        result = self._request("GET", endpoint, params=params, headers={"Prefer": 'IdType="ImmutableId"'})
        rows = self._email_dicts(result.get('value', []))
        # Graph's conversation id is the thread co rem's chat view groups by (#2067).
        for row, msg in zip(rows, result.get('value', [])):
            row['thread_id'] = msg.get('conversationId', '')
        # co rem files the user's own mail under the person it went to, which the
        # from-address cannot say; recipients are only on this listing.
        # Each recipient keeps its name ("Corin Marsh <corin@g.com>"): dropping it mapped
        # every person the owner wrote to from Outlook as a bare address (#1844).
        for row, msg in zip(rows, result.get('value', [])):
            row['to'] = [self._recipient(r) for r in msg.get('toRecipients', [])]
            row['cc'] = [self._recipient(r) for r in msg.get('ccRecipients', [])]
            row['reply_to'] = ', '.join(self._recipient(r) for r in msg.get('replyTo', []))
        # Ascending either way: the flag chose which messages, not their order,
        # and every caller including co rem importer reads them oldest first.
        return sorted(rows, key=lambda row: str(row.get('date', '')))

    @staticmethod
    def _recipient(recipient: dict) -> str:
        """'Name <address>' when Graph knows a name, else the bare address."""
        entry = recipient.get('emailAddress', {})
        address, name = entry.get('address', ''), (entry.get('name') or '').strip()
        return f"{name} <{address}>" if name and '@' not in name and address else address

    def contact_names(self) -> dict:
        """Saved contacts as {address: name}; what the owner calls each person."""
        return {c['email'].lower(): c['name'] for c in self._iter_contacts() if c.get('email') and c.get('name')}

    def my_addresses(self) -> set:
        """The addresses that count as the user's own, lower-cased."""
        line = self.get_my_email()
        return {line.split(":", 1)[-1].strip().lower()} if "@" in line else set()

    def my_name(self) -> str:
        """The display name on the account, or '' when none is set."""
        return str(self._request("GET", "/me", params={"$select": "displayName"}).get("displayName") or "")

    def get_my_email(self) -> str:
        """Get the user's email address.

        Returns:
            User's Microsoft email address
        """
        email = self._credentials.get("EMAIL") or ""
        if email:
            return f"Connected as: {email}"

        # Fallback: fetch from API
        endpoint = "/me"
        params = {"$select": "mail,userPrincipalName"}

        result = self._request("GET", endpoint, params=params)
        email = result.get('mail') or result.get('userPrincipalName', 'Unknown')

        return f"Connected as: {email}"
