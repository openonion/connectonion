"""
Purpose: Gmail integration tool for reading, sending, and managing emails via Google API
LLM-Note:
  Dependencies: imports from [os, base64, google.oauth2.credentials, googleapiclient.discovery, googleapiclient.errors] | imported by [useful_tools/__init__.py] | requires OAuth tokens from 'co auth google' | tested by [tests/unit/test_gmail.py]
  Data flow: Agent calls Gmail methods → refreshes the locally held Google token through oo-api's stateless exchange → builds Gmail API service → direct calls to Gmail REST endpoints → returns formatted results (email summaries, bodies, send confirmations)
  State/Effects: reads GOOGLE_* env vars and OPENONION_API_KEY | persists refreshed tokens only to the selected record (process overrides remain in memory) | makes HTTP calls to Gmail API | can modify mailbox state (mark read/unread, archive, star, send emails)
  Integration: exposes Gmail class with read_inbox(), get_sent_emails(), search_emails(), get_email_body(), get_email_thread(), draft CRUD/attachment methods, send(), reply(), forward(), mark_read(), mark_unread(), archive_email(), star_email(), get_labels(), add_label(), count_unread(), get_all_contacts(), analyze_contact(), get_unanswered_emails(), update_contact() | used as agent tool via Agent(tools=[Gmail()])
  Performance: network I/O per API call | batch fetching for list operations | email body fetched separately (lazy loading)
  Errors: raises ValueError if OAuth not configured | HttpError from Google API propagates | returns error strings for display to user

Gmail tool for reading and managing Gmail emails.

Usage:
    from connectonion import Agent, Gmail

    gmail = Gmail()
    agent = Agent("assistant", tools=[gmail])

    # Agent can now use:
    # - read_inbox(last, unread)
    # - get_sent_emails(max_results)
    # - get_all_emails(max_results)
    # - search_emails(query, max_results)
    # - get_email_body(email_id)
    # - get_email_attachments(email_id)
    # - send(to, subject, body, cc, bcc)
    # - reply(email_id, body)
    # - forward(email_id, to, body, cc, bcc, attachments, draft)
    # - mark_read(email_id)
    # - mark_unread(email_id)
    # - archive_email(email_id)
    # - star_email(email_id)
    # - get_labels()
    # - add_label(email_id, label)
    # - get_emails_with_label(label, max_results)
    # - count_unread()
    # - get_all_contacts(max_emails)
    # - analyze_contact(email, max_emails)
    # - get_unanswered_emails(older_than_days, max_results)
    # - update_contact(email, type, priority, deal, next_contact_date, ...)

Example:
    from connectonion import Agent, Gmail

    gmail = Gmail()
    agent = Agent(
        name="gmail-assistant",
        system_prompt="You are a Gmail assistant.",
        tools=[gmail]
    )

    agent.input("Show me my recent emails")
    agent.input("Search for emails from alice@example.com")
"""

import base64
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httplib2
from google_auth_httplib2 import AuthorizedHttp
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from ..backend import backend_url
from ..credentials import require_ambient_api_key
from ..provider_credentials import resolve_provider_credentials, refresh_credentials, token_expiry
from ..project import project_root
from ._attachment_files import path_of_open_file
from .gmail_mailbox import GmailMailbox, _headers, attached_files, retry_mailbox_read
from .mail_forward import forward_message

GMAIL_ATTACHMENT_LIMIT = 25_000_000
GOOGLE_API_TIMEOUT_SECONDS = 30


def _authorized_http(credentials: Credentials) -> AuthorizedHttp:
    # A stalled Gmail socket blocked a real 90-day REM init indefinitely. The
    # Google client retries timed-out reads, but only when the transport has a
    # timeout in the first place.
    return AuthorizedHttp(credentials, http=httplib2.Http(timeout=GOOGLE_API_TIMEOUT_SECONDS))



def _iso_date(header: str, fallback: str) -> str:
    """An RFC 2822 Date header as ISO 8601 with its offset.

    A `-0000` date ("no timezone information") parses to a naive datetime, and
    co rem refuses a timestamp without an offset: one such Date from a real
    mailbox stopped `co rem investigate me` and init's first page with "Source
    contains an invalid timestamp" (#2013). RFC 5322 reads -0000 as UTC.
    """
    from datetime import timezone as _tz
    from email.utils import parsedate_to_datetime
    try:
        moment = parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return fallback
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_tz.utc)
    return moment.isoformat()

class Gmail(GmailMailbox):
    """Gmail tool for reading and managing emails."""

    @property
    def _credentials(self):
        if not hasattr(self, "_credential_record"):
            self._credential_record = resolve_provider_credentials("google")
        return self._credential_record

    @_credentials.setter
    def _credentials(self, value):
        self._credential_record = value

    def __init__(self, emails_csv: str = "data/emails.csv", contacts_csv: str = "data/contacts.csv",
                 allow_external_attachments: bool = False, *, send_only: bool = False):
        """Initialize Gmail tool.

        Args:
            emails_csv: Path to CSV file for email caching (default: "data/emails.csv")
            contacts_csv: Path to CSV file for contact caching (default: "data/contacts.csv")
            allow_external_attachments: Let trusted operator code attach files
                outside the project. Agent-facing instances should keep the
                secure default.
            send_only: Require send access instead of inbox access for direct sends.

        Raises ValueError if scope is missing.
        """
        self._credentials = resolve_provider_credentials("google")
        scopes = self._credentials.scopes
        if not scopes:
            self._credentials.require_configured()
        required = "gmail.send" if send_only else "gmail.readonly"
        if scopes and not scopes.intersection({required, "gmail.modify", "https://mail.google.com/"}):
            raise ValueError(
                f"Missing '{required}' scope.\n"
                f"Current scopes: {scopes}\n"
                "Please authorize Gmail access:\n"
                "  co auth google"
            )

        self._service = None
        self._local = threading.local()
        self._scopes = scopes
        self.emails_csv = emails_csv
        self.contacts_csv = contacts_csv
        self._attachment_root = project_root().resolve()
        self._allow_external_attachments = allow_external_attachments

    def _get_service(self):
        """Get Gmail API service, refreshing the access token once per instance.

        Mirrors Outlook: refresh unconditionally on first use rather than doing
        expiry arithmetic. An access token lasts an hour, so a cached one is
        nearly always stale by the next run anyway, and the old
        "only refresh if GOOGLE_TOKEN_EXPIRES_AT says so" check silently did
        nothing at all when that variable was absent — which the backend allows,
        since /google/credentials returns expires_at: null when the stored row
        has no expiry. That produced 401s that looked like broken auth.
        """
        if not hasattr(self, "_local"):
            self._local = threading.local()
        service = getattr(self._local, "service", None)
        if service:
            return service

        self._credentials.require_configured()
        access_token = self._credentials.get("ACCESS_TOKEN")
        expiry = token_expiry(self._credentials.get("TOKEN_EXPIRES_AT"))
        if self._credentials.get("REFRESH_TOKEN") or not access_token or (expiry and expiry <= datetime.now(timezone.utc) + timedelta(minutes=5)):
            access_token = self._refresh_via_backend(None)
        expiry = self._token_expiry()

        # Backend owns client_id/client_secret. google-auth invokes our broker
        # handler when a cached long-running Gmail service receives a 401.
        creds = Credentials(
            token=access_token,
            refresh_token=None,
            scopes=self._credentials.scopes or None,
            expiry=expiry,
            refresh_handler=self._refresh_handler,
        )

        service = build('gmail', 'v1', http=_authorized_http(creds))
        self._local.service = service
        self._service = service
        return service

    def _token_expiry(self) -> datetime | None:
        expiry = token_expiry(self._credentials.get("TOKEN_EXPIRES_AT"))
        return expiry.replace(tzinfo=None) if expiry else None

    def _refresh_handler(self, request, scopes=None):
        """Let google-auth recover a long-running Gmail client after a 401."""
        return self._refresh_via_backend(None), self._token_expiry()

    def _refresh_via_backend(self, refresh_token: str | None) -> str:
        # The argument is retained for callers; it must belong to this record.
        from ..provider_credentials import ProviderCredentialError
        api_key = require_ambient_api_key()
        if refresh_token and refresh_token != self._credentials.get("REFRESH_TOKEN"):
            raise ProviderCredentialError("record_changed", "Refresh token differs from the selected account.", "co status")
        return refresh_credentials(self._credentials, backend=backend_url(),
                                   api_key=api_key)

    def _email_dicts(self, messages, max_results=10, recipients=False):
        """Fetch metadata for message stubs and return plain email dicts.

        `recipients=True` adds 'to' and 'cc' from the same fetch, so a listing
        that needs them costs one call per message, not two. Each call retries
        a rate limit or server error with backoff: one refused call used to end
        a whole 90-day scan.
        """
        service = self._get_service()
        emails = []
        wanted = ['From', 'Subject', 'Date'] + (['To', 'Cc'] if recipients else [])

        for msg in messages[:max_results]:
            message = service.users().messages().get(
                userId='me',
                id=msg['id'],
                format='metadata',
                metadataHeaders=wanted
            ).execute(num_retries=3)

            headers = message['payload']['headers']
            subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'No Subject')
            from_email = next((h['value'] for h in headers if h['name'] == 'From'), 'Unknown')
            date = next((h['value'] for h in headers if h['name'] == 'Date'), 'Unknown')

            emails.append({
                'id': msg['id'],
                'from': from_email,
                'subject': subject,
                'date': date,
                'snippet': message.get('snippet', ''),
                'unread': 'UNREAD' in message.get('labelIds', [])
            })
            if recipients:
                emails[-1]['to'] = [h['value'] for h in headers if h['name'] == 'To']
                emails[-1]['cc'] = [h['value'] for h in headers if h['name'] == 'Cc']

        return emails

    def _format_dicts(self, emails, sent=False):
        """Format email dicts (from _email_dicts) into a readable list; sent mail shows who it went to."""
        if not emails:
            return "No emails found."

        output = [f"Found {len(emails)} email(s):\n"]
        for i, email in enumerate(emails, 1):
            status = "[UNREAD]" if email['unread'] else ""
            person = f"To: {', '.join(email['to'])}" if sent else f"From: {email['from']}"
            output.append(f"{i}. {status} {person}")
            output.append(f"   Subject: {email['subject']}")
            output.append(f"   Date: {email['date']}")
            output.append(f"   Preview: {email['snippet'][:80]}...")
            output.append(f"   ID: {email['id']}\n")

        return "\n".join(output)

    def _format_emails(self, messages, max_results=10):
        """Helper to format raw message stubs as a readable list."""
        if not messages:
            return "No emails found."
        return self._format_dicts(self._email_dicts(messages, max_results))

    # === Reading ===

    def get_account_email(self) -> str:
        """Return the provider-confirmed account for this client, not saved metadata."""
        if not getattr(self, "_account_email", None):
            profile = retry_mailbox_read(lambda: self._get_service().users().getProfile(userId='me').execute())
            value = profile.get('emailAddress')
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Gmail did not return an account identity")
            self._account_email = value.strip().casefold()
        return self._account_email

    def list_inbox(self, last: int = 10, unread: bool = False) -> list:
        """Fetch inbox emails as dicts (id, from, subject, date, snippet, unread).

        Programmatic counterpart of read_inbox() — used by the CLI.

        Args:
            last: Number of emails to retrieve (default: 10)
            unread: Only get unread emails (default: False)

        Returns:
            List of email dicts, newest first
        """
        service = self._get_service()

        results = service.users().messages().list(
            userId='me',
            q="is:unread in:inbox" if unread else "in:inbox",
            maxResults=last
        ).execute()

        self._last_message_page = results
        return self._email_dicts(results.get('messages', []), last)

    def list_search(self, query: str, max_results: int = 10, recipients: bool = False) -> list:
        """Search emails and return them as dicts (same shape as list_inbox, `recipients` adds to and cc).

        Programmatic counterpart of search_emails() — used by the CLI.
        """
        service = self._get_service()

        results = service.users().messages().list(
            userId='me',
            q=query,
            maxResults=max_results
        ).execute()

        self._last_message_page = results
        return self._email_dicts(results.get('messages', []), max_results, recipients)

    def read_inbox(self, last: int = 10, unread: bool = False) -> str:
        """Read emails from inbox.

        Args:
            last: Number of emails to retrieve (default: 10)
            unread: Only get unread emails (default: False)

        Returns:
            Formatted string with email list
        """
        return self._format_dicts(self.list_inbox(last=last, unread=unread))

    def get_sent_emails(self, max_results: int = 10) -> str:
        """Get emails you sent.

        Args:
            max_results: Number of emails to retrieve (default: 10)

        Returns:
            Formatted string with sent email list
        """
        service = self._get_service()

        results = service.users().messages().list(
            userId='me',
            q="in:sent",
            maxResults=max_results
        ).execute()

        messages = results.get('messages', [])
        return self._format_emails(messages, max_results)

    def get_all_emails(self, max_results: int = 50) -> str:
        """Get emails from all folders.

        Args:
            max_results: Number of emails to retrieve (default: 50)

        Returns:
            Formatted string with email list
        """
        service = self._get_service()

        results = service.users().messages().list(
            userId='me',
            maxResults=max_results
        ).execute()

        messages = results.get('messages', [])
        return self._format_emails(messages, max_results)

    # === Search ===

    def search_emails(self, query: str, max_results: int = 10) -> str:
        """Search emails using Gmail query syntax.

        Args:
            query: Gmail search query (e.g., "from:alice@example.com", "subject:meeting")
            max_results: Number of results to return (default: 10)

        Returns:
            Formatted string with matching emails
        """
        emails = self.list_search(query, max_results)
        if not emails:
            return f"No emails found matching query: {query}"
        return self._format_dicts(emails)

    # === Content ===

    def _extract_body(self, payload) -> str:
        """Extract body from email payload, preferring text/plain, falling back to stripped HTML."""
        from bs4 import BeautifulSoup

        def strip_html(html: str) -> str:
            soup = BeautifulSoup(html, 'html.parser')
            for tag in soup(['script', 'style']):
                tag.decompose()
            block_tags = (
                'address', 'article', 'aside', 'blockquote', 'br', 'caption', 'dd', 'details',
                'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer', 'form',
                'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'li', 'main', 'nav',
                'ol', 'p', 'pre', 'section', 'summary', 'table', 'tbody', 'td', 'tfoot',
                'th', 'thead', 'tr', 'ul',
            )
            for tag in soup(block_tags):
                tag.insert_after(' ')
            return ' '.join(soup.get_text().split())

        # Single part email
        if 'body' in payload and payload['body'].get('data'):
            data = base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8', errors='replace')
            if payload.get('mimeType') == 'text/html':
                return strip_html(data)
            return data

        # Multipart email
        if 'parts' in payload:
            plain_body = None
            html_body = None
            attached_body = ''
            for part in payload['parts']:
                mime = part.get('mimeType', '')
                if mime == 'text/plain' and part['body'].get('data'):
                    plain_body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='replace')
                elif mime == 'text/html' and part['body'].get('data'):
                    html_body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='replace')
                elif 'parts' in part:
                    nested = self._extract_body(part)
                    if mime.startswith('message/'):  # an attached mail is not what the sender wrote
                        attached_body = attached_body or nested
                    elif nested:
                        return nested
            if plain_body:
                return plain_body
            if html_body:
                return strip_html(html_body)
            return attached_body
        return ''

    def get_email_body(self, email_id: str) -> str:
        """Get full email body.

        Args:
            email_id: Gmail message ID

        Returns:
            Full email content with headers
        """
        service = self._get_service()

        message = service.users().messages().get(
            userId='me',
            id=email_id,
            format='full'
        ).execute()

        return self._message_text(message)

    def get_email_thread(self, email_id: str) -> str:
        """Get the whole conversation an email belongs to, oldest first.

        Args:
            email_id: Gmail message ID of any email in the conversation

        Returns:
            Every email in it, each with its ID, headers, attachment names and body
        """
        messages = self._thread_messages(email_id)
        return "\n\n".join(f"=== Email {number} of {len(messages)} (ID: {message['id']}) ===\n{self._message_text(message)}"
                           for number, message in enumerate(messages, 1))

    def _message_text(self, message: dict) -> str:
        """One message as an agent or a person reads it."""
        headers, files = _headers(message), attached_files(message)
        body = self._extract_body(message['payload'])
        if not body:
            body = message.get('snippet', 'No body content')

        output = [
            f"From: {headers.get('from', 'Unknown')}",
            f"To: {headers.get('to', 'Unknown')}",
            *([f"Cc: {headers['cc']}"] if headers.get('cc') else []),
            f"Subject: {headers.get('subject', 'No Subject')}",
            f"Date: {headers.get('date', 'Unknown')}",
        ]
        if files is None:
            output.append("Attachments: too many to list")
        elif files:
            output.append("Attachments: " + ", ".join(file['filename'] for file in files))
        output += ["\n--- Email Body ---\n", body]

        return "\n".join(output)

    def get_email_attachments(self, email_id: str) -> str:
        """List attachments in email.

        Args:
            email_id: Gmail message ID

        Returns:
            List of attachment names and sizes
        """
        service = self._get_service()

        message = service.users().messages().get(
            userId='me',
            id=email_id,
            format='full'
        ).execute()

        attachments = []

        if 'parts' in message['payload']:
            for part in message['payload']['parts']:
                if part.get('filename'):
                    size = part['body'].get('size', 0)
                    attachments.append({
                        'filename': part['filename'],
                        'size': size,
                        'id': part['body'].get('attachmentId', '')
                    })

        if not attachments:
            return "No attachments in this email."

        output = [f"Found {len(attachments)} attachment(s):\n"]
        for i, att in enumerate(attachments, 1):
            size_kb = att['size'] / 1024
            output.append(f"{i}. {att['filename']} ({size_kb:.1f} KB)")
            output.append(f"   ID: {att['id']}\n")

        return "\n".join(output)

    # === Drafts ===

    def _require_draft_write_scope(self) -> None:
        """Require one of the scopes accepted by Gmail's draft write APIs."""
        scopes = self._credentials.scopes
        if scopes and not any(scope in scopes for scope in ("gmail.modify", "gmail.compose", "https://mail.google.com/")):
            raise ValueError(
                "Gmail draft permission missing.\n"
                "Reconnect Google to grant draft access:\n"
                "  co auth google"
            )

    @staticmethod
    def _decode_message(raw: str):
        """Decode Gmail's base64url `raw` field into an EmailMessage."""
        from email import policy
        from email.parser import BytesParser

        padded = raw + "=" * (-len(raw) % 4)
        return BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(padded))

    @staticmethod
    def _encode_message(message) -> str:
        """Encode an EmailMessage for Gmail's `raw` field."""
        # At the default 78 columns a longer Message-ID, as Outlook writes them, is encoded
        # as if it were text, and the recipient's mail program cannot match the reply to it.
        wide = message.policy.clone(max_line_length=998)
        return base64.urlsafe_b64encode(message.as_bytes(policy=wide)).decode("ascii")

    @staticmethod
    def _attachment_parts(message) -> list[tuple[object, object]]:
        """Return every attachment with its parent, including nested MIME parts."""
        found = []

        def visit(parent):
            if not parent.is_multipart():
                return
            for part in parent.iter_parts():
                if part.get_filename() or part.get_content_disposition() == "attachment":
                    found.append((parent, part))
                else:
                    visit(part)

        visit(message)
        return found

    @staticmethod
    def _attachment_dict(part) -> dict:
        payload = part.get_payload(decode=True)
        if payload is None:
            payload = part.as_bytes()
        return {
            "name": part.get_filename() or "attachment",
            "type": part.get_content_type(),
            "size": len(payload),
        }

    @staticmethod
    def _message_body(message) -> str:
        """Return the draft body without treating an attachment as content."""
        part = message.get_body(preferencelist=("plain", "html")) if message.is_multipart() else message
        if part is None or part.get_content_disposition() == "attachment":
            return ""
        content = part.get_content()
        return content if isinstance(content, str) else ""

    def _draft_message(self, draft_id: str):
        draft = self._get_service().users().drafts().get(
            userId="me", id=draft_id, format="raw"
        ).execute()
        return draft, self._decode_message(draft["message"]["raw"])

    def _draft_dict(self, draft_id: str, message) -> dict:
        from .gmail_draft_sources import file_source, read_links
        parts = self._attachment_parts(message)
        attachments = [self._attachment_dict(part) for _, part in parts]
        items = [{**item, **file_source(part)} for item, (_, part) in zip(attachments, parts)]
        items.extend({key:value for key,value in row.items() if key != "text"} for row in read_links(message))
        return {
            "id": draft_id,
            "to": str(message.get("To", "")),
            "cc": str(message.get("Cc", "")),
            "bcc": str(message.get("Bcc", "")),
            "subject": str(message.get("Subject", "")),
            "body": self._message_body(message),
            "attachments": attachments,
            "items": items,
            "attachment_size": sum(item["size"] for item in attachments),
        }

    def list_drafts(self, last: int = 20) -> list:
        """List Gmail drafts with recipient, subject, and attachment metadata."""
        if last < 1:
            return []
        service = self._get_service()
        response = service.users().drafts().list(
            userId="me", maxResults=last
        ).execute()
        self._last_draft_page = response
        stubs = response.get("drafts", [])
        drafts = []
        for stub in stubs:
            full = service.users().drafts().get(
                userId="me", id=stub["id"], format="full"
            ).execute()
            message = full.get("message", {})
            headers = {
                header.get("name", "").lower(): header.get("value", "")
                for header in message.get("payload", {}).get("headers", [])
            }

            def count(parts) -> int:
                return sum(
                    (1 if part.get("filename") else count(part.get("parts", [])))
                    for part in parts
                )

            drafts.append({
                "id": stub["id"],
                "to": headers.get("to", ""),
                "subject": headers.get("subject", ""),
                "attachments": count(message.get("payload", {}).get("parts", [])),
            })
        return drafts

    def create_draft(self, to: str, subject: str, body: str, cc: str = None,
                     bcc: str = None, *, in_reply_to: str = None, attachments: list = None) -> dict:
        """Create an unsent Gmail draft, optionally with files or replying in an existing thread."""
        self._require_draft_write_scope()
        message = self._reply_draft_message(body, attachments or [])
        message["To"] = to
        message["Subject"] = subject
        if cc:
            message["Cc"] = cc
        if bcc:
            message["Bcc"] = bcc
        thread_id = None
        if in_reply_to:
            original = self._get_service().users().messages().get(
                userId="me", id=in_reply_to, format="metadata").execute()
            headers = {row['name'].lower(): row['value'] for row in original.get('payload', {}).get('headers', [])}
            if headers.get('message-id'):
                message['In-Reply-To'] = headers['message-id']
                message['References'] = (headers.get('references', '') + ' ' + headers['message-id']).strip()
            thread_id = original.get('threadId')
        return self._save_new_draft(message, thread_id)

    def _save_new_draft(self, message, thread_id: str | None) -> dict:
        from .gmail_draft_mime import validate_message

        validate_message(self, message)
        result = self._draft_dict("", message)
        payload = {"raw": self._encode_message(message)}
        if thread_id:
            payload['threadId'] = thread_id
        created = self._get_service().users().drafts().create(
            userId="me", body={"message": payload}
        ).execute()
        result["id"] = created["id"]
        return result

    def get_draft(self, draft_id: str) -> dict:
        """Return a draft's exact headers/body and attachment manifest."""
        _, message = self._draft_message(draft_id)
        return self._draft_dict(draft_id, message)

    def _update_draft(self, draft_id: str, message) -> dict:
        from .gmail_draft_mime import validate_message
        self._require_draft_write_scope()
        result = self._draft_dict(draft_id, message)
        validate_message(self, message)
        payload = {"raw": self._encode_message(message)}
        # An update without the draft's threadId can take a reply draft out of
        # its thread, so a file staged later reached the recipient as new mail (#3260).
        thread_id = self._get_service().users().drafts().get(
            userId="me", id=draft_id, format="minimal").execute().get("message", {}).get("threadId")
        if thread_id:
            payload["threadId"] = thread_id
        self._get_service().users().drafts().update(
            userId="me", id=draft_id, body={"message": payload},
        ).execute()
        return result

    def _draft_attachment_budget(self, draft_id: str, replacing: int | None = None) -> int:
        """Bound an incoming Drive stream against the current remaining file budget."""
        _, message = self._draft_message(draft_id)
        if replacing is not None:
            self._remove_draft_item(message, replacing)
        used = sum(self._attachment_dict(part)["size"] for _, part in self._attachment_parts(message))
        if used > GMAIL_ATTACHMENT_LIMIT:
            raise ValueError("Existing attachments exceed the 25MB limit; remove an item first.")
        return GMAIL_ATTACHMENT_LIMIT - used

    def _add_draft_attachment(self, draft_id: str, name: str, mime_type: str,
                              data: bytes, *, source: dict | None = None) -> dict:
        _, message = self._draft_message(draft_id)
        existing = sum(
            item["size"]
            for item in (self._attachment_dict(part) for _, part in self._attachment_parts(message))
        )
        if existing + len(data) > GMAIL_ATTACHMENT_LIMIT:
            raise ValueError("Attachments exceed Gmail's 25MB send limit.")
        self._attach_draft_bytes(message, name, mime_type, data, source)
        return self._update_draft(draft_id, message)

    @staticmethod
    def _attach_draft_bytes(message, name: str, mime_type: str | None, data: bytes, source: dict | None) -> None:
        from .gmail_draft_sources import tag_file

        main, _, sub = (mime_type or "application/octet-stream").partition("/")
        message.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)
        tag_file(list(message.iter_parts())[-1], data, source)

    def add_draft_attachment(self, draft_id: str, path: str) -> dict:
        """Stage a local file into a Gmail draft; the draft remains unsent."""
        from contextlib import ExitStack
        import mimetypes

        with ExitStack() as stack:
            name, handle = self._open_attachments([path], stack)[0]
            data = handle.read(GMAIL_ATTACHMENT_LIMIT + 1)
        mime_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return self._add_draft_attachment(draft_id, name, mime_type, data, source={"source":"local"})

    def add_draft_link(self, draft_id: str, name: str, url: str) -> dict:
        """Append a Drive link to a plain-text draft without changing sharing."""
        _, message = self._draft_message(draft_id)
        part = message.get_body(preferencelist=("plain",)) if message.is_multipart() else message
        if part is None or part.get_content_type() != "text/plain":
            raise ValueError("Draft has no plain-text body; attach the Drive file instead.")
        body = part.get_content()
        separator = "" if body.endswith("\n\n") else ("\n" if body.endswith("\n") else "\n\n")
        part.set_content(f"{body}{separator}{name}: {url}\n")
        return self._update_draft(draft_id, message)

    def _add_managed_draft_link(self, draft_id: str, item: dict) -> dict:
        from .gmail_draft_sources import add_link
        _, message = self._draft_message(draft_id)
        add_link(message, item)
        return self._update_draft(draft_id, message)

    def _remove_draft_item(self, message, attachment: int) -> None:
        from .gmail_draft_sources import remove_link
        parts = self._attachment_parts(message)
        if attachment < 1:
            raise ValueError(f"Draft has no attachment #{attachment}.")
        if attachment > len(parts):
            try:
                remove_link(message, attachment - len(parts) - 1)
            except ValueError as error:
                raise ValueError(f"Cannot remove attachment #{attachment}: {error}") from None
            return
        parent, selected = parts[attachment - 1]
        parent.set_payload([part for part in parent.iter_parts() if part is not selected])

    def remove_draft_attachment(self, draft_id: str, attachment: int) -> dict:
        """Remove one file or managed link by its current review number."""
        _, message = self._draft_message(draft_id)
        self._remove_draft_item(message, attachment)
        return self._update_draft(draft_id, message)

    def _replace_draft_attachment(self, draft_id: str, attachment: int, name: str,
                                  mime_type: str, data: bytes, *, source: dict | None = None) -> dict:
        from email.message import EmailMessage
        from .gmail_draft_sources import tag_file
        _, message = self._draft_message(draft_id)
        parts = self._attachment_parts(message)
        selected = parts[attachment - 1] if 1 <= attachment <= len(parts) else None
        if selected:
            parent, old = selected
            position = list(parent.iter_parts()).index(old)
        self._remove_draft_item(message, attachment)
        total = sum(self._attachment_dict(part)["size"] for _, part in self._attachment_parts(message))
        if total + len(data) > GMAIL_ATTACHMENT_LIMIT:
            raise ValueError("Attachments exceed Gmail's 25MB send limit.")
        replacement = EmailMessage()
        main, _, sub = (mime_type or "application/octet-stream").partition("/")
        replacement.set_content(data, maintype=main, subtype=sub or "octet-stream")
        replacement.add_header("Content-Disposition", "attachment", filename=name)
        tag_file(replacement, data, source)
        if selected:
            payload = list(parent.iter_parts())
            payload.insert(position, replacement)
            parent.set_payload(payload)
        else:
            if message.get_content_subtype() != "mixed":
                message.make_mixed()
            message.attach(replacement)
        return self._update_draft(draft_id, message)

    def _replace_draft_link(self, draft_id: str, attachment: int, item: dict) -> dict:
        from .gmail_draft_sources import add_link
        _, message = self._draft_message(draft_id)
        self._remove_draft_item(message, attachment)
        add_link(message, item)
        return self._update_draft(draft_id, message)

    def replace_draft_attachment(self, draft_id: str, attachment: int, path: str) -> dict:
        """Replace one draft attachment with a local file in one update."""
        from contextlib import ExitStack
        import mimetypes

        with ExitStack() as stack:
            name, handle = self._open_attachments([path], stack)[0]
            data = handle.read(GMAIL_ATTACHMENT_LIMIT + 1)
        mime_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return self._replace_draft_attachment(draft_id, attachment, name, mime_type, data, source={"source":"local"})

    def _send_draft(self, draft_id: str, *, raw: str | None = None, thread_id: str | None = None) -> dict:
        """Send the CLI-reviewed payload in the same operation that consumes the draft."""
        if not raw:
            raise ValueError("A reviewed raw payload is required; use co gmail draft review.")
        self._require_draft_write_scope()
        message = {"raw": raw}
        if thread_id:
            message["threadId"] = thread_id
        return self._get_service().users().drafts().send(
            userId="me", body={"id": draft_id, "message": message}
        ).execute()

    def _open_attachments(self, attachments: list, stack) -> list[tuple[str, object]]:
        """Open and validate attachments, retaining the checked file objects."""
        import stat

        opened = []
        total = 0
        for given in attachments:
            path = Path(given).expanduser()
            display_name = path.name
            if not path.is_file():
                raise FileNotFoundError(f"Attachment not found: {given}")

            resolved = path.resolve()
            if not self._allow_external_attachments:
                try:
                    resolved.relative_to(self._attachment_root)
                except ValueError:
                    raise PermissionError(
                        f"Attachment is outside the project: {given}"
                    ) from None

            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            if os.name != "nt":
                # A checked path can still be replaced by a FIFO before open().
                # Do not let an untrusted attachment block the agent indefinitely;
                # fstat() below remains the authoritative regular-file check.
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
                    raise PermissionError(
                        f"Attachment is outside the project: {given}"
                    ) from None

            total += descriptor.st_size
            if total > GMAIL_ATTACHMENT_LIMIT:
                raise ValueError("Attachments exceed Gmail's 25MB send limit.")
            opened.append((display_name, handle))
        return opened

    def _multipart_with(self, body: str, attachments: list[tuple[str, object]]):
        """A message carrying the body and each file, named as the sender named it.

        The filename is what the recipient sees and what their client uses to
        decide how to open it, so it is taken from the path rather than
        invented. The type is guessed the same way -- a wrong guess degrades to
        a download prompt, while omitting it makes some clients show the file
        inline as gibberish.
        """
        import mimetypes
        from email import encoders
        from email.mime.base import MIMEBase
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        message = MIMEMultipart()
        message.attach(MIMEText(body))

        remaining = GMAIL_ATTACHMENT_LIMIT
        for display_name, handle in attachments:
            guessed, _ = mimetypes.guess_type(display_name)
            main, _, sub = (guessed or "application/octet-stream").partition("/")
            part = MIMEBase(main, sub or "octet-stream")
            handle.seek(0)
            payload = handle.read(remaining + 1)
            if len(payload) > remaining:
                raise ValueError("Attachments exceed Gmail's 25MB send limit.")
            remaining -= len(payload)
            part.set_payload(payload)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment",
                            filename=display_name)
            message.attach(part)

        return message

    def send(self, to: str, subject: str, body: str, cc: str = None,
             bcc: str = None, attachments: list = None, html: str = None) -> str:
        """Send email via Gmail API, optionally with files attached.

        Args:
            to: Recipient email address
            subject: Email subject
            body: Email body (plain text)
            cc: Optional CC recipients (comma-separated)
            bcc: Optional BCC recipients (comma-separated)
            attachments: Optional list of file paths to attach
            html: Optional HTML version of the body; the plain body stays as the text alternative

        Returns:
            Confirmation message with sent message ID

        Raises:
            FileNotFoundError: naming the attachment that does not exist
        """
        raw_message = self.compose_raw(to, subject, body, cc=cc, bcc=bcc,
                                       attachments=attachments, html=html)
        return f"Email sent successfully to {to}. Message ID: {self.send_raw(raw_message)}"

    def compose_raw(self, to: str, subject: str, body: str, cc: str = None,
                    bcc: str = None, attachments: list = None, html: str = None) -> str:
        """The exact message `send` would send, base64url-encoded, without sending it.

        A scheduled send (#934) stores this and hands it to send_raw when it is
        due, so it goes through the same attachment and size checks as a send now.
        """
        from contextlib import ExitStack
        from email.mime.text import MIMEText

        # A plain MIMEText unless there is something to attach. Sending every
        # mail as multipart would work, but it changes the bytes every existing
        # caller produces for no reason -- and some mail clients render a
        # single-part multipart differently from a plain one.
        if attachments:
            with ExitStack() as stack:
                opened = self._open_attachments(attachments, stack)
                message = self._multipart_with(body, opened)
        elif html:
            from email.mime.multipart import MIMEMultipart
            message = MIMEMultipart("alternative")
            message.attach(MIMEText(body, "plain"))
            message.attach(MIMEText(html, "html"))
        else:
            message = MIMEText(body)
        message['To'] = self._address_header(to)
        message['Subject'] = subject

        if cc:
            message['Cc'] = self._address_header(cc)
        if bcc:
            message['Bcc'] = self._address_header(bcc)

        return base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')

    @staticmethod
    def _address_header(recipients: str) -> str:
        """Encode the names only: MIMEText would encode a non-ASCII header whole, addresses included."""
        from email.utils import formataddr, getaddresses

        if recipients.isascii():
            return recipients
        people = [formataddr((name, address)) for name, address in getaddresses([recipients]) if address]
        return ', '.join(people) or recipients

    def send_raw(self, raw_message: str, thread_id: str = None) -> str:
        """Send a message built by compose_raw, or a reply in its thread; return its Gmail message ID."""
        sent_message = self._get_service().users().messages().send(
            userId='me',
            body={'raw': raw_message, **({'threadId': thread_id} if thread_id else {})}
        ).execute()
        return sent_message['id']

    def reply(self, email_id: str, body: str, cc: str = None, bcc: str = None,
              attachments: list = None, reply_all: bool = False, draft: bool = False, *,
              to: str = None, subject: str = None) -> str | dict:
        """Reply to an email in its thread, optionally with CC, BCC, files, everyone, or as a draft.

        Args:
            email_id: Gmail message ID to reply to
            body: Reply message body (plain text)
            cc: Optional CC recipients (comma-separated), added to the thread's reply
            bcc: Optional BCC recipients (comma-separated)
            attachments: Optional list of file paths to attach
            reply_all: Also keep the original To and Cc recipients (yourself left out)
            draft: Save the reply as an unsent draft in the same thread instead of sending

        Returns:
            Confirmation message with the sent message ID, or the draft dict when draft=True
        """
        message, about = self._reply_message(email_id, body, cc=cc, bcc=bcc, attachments=attachments,
                                             reply_all=reply_all, draft=draft, to=to, subject=subject)
        if draft:
            return self._save_new_draft(message, about['thread_id'])
        sent_id = self.send_raw(self._encode_message(message), about['thread_id'])
        return f"Reply sent successfully. Message ID: {sent_id}"

    def _compose_reply(self, email_id: str, body: str, **options) -> dict:
        """The reply `reply` would send now, not sent: its raw message, thread, recipient and subject (for --at)."""
        message, about = self._reply_message(email_id, body, **options)
        return {'raw': self._encode_message(message), **about}

    def _reply_message(self, email_id: str, body: str, *, cc: str = None, bcc: str = None, attachments: list = None,
                       reply_all: bool = False, draft: bool = False, to: str = None, subject: str = None):
        """Build a reply; return it with its thread and, in plain words, its recipient and subject."""
        from contextlib import ExitStack
        from email.mime.text import MIMEText

        recipient, original_subject, cc, threading, thread_id = self._reply_envelope(email_id, cc, reply_all)
        recipient, subject = to or recipient, subject or original_subject
        if draft:
            self._require_draft_write_scope()
            message = self._reply_draft_message(body, attachments or [])
        elif attachments:
            with ExitStack() as stack:
                message = self._multipart_with(body, self._open_attachments(attachments, stack))
        else:
            message = MIMEText(body)
        message['To'] = self._address_header(recipient)
        message['Subject'] = subject
        if cc:
            message['Cc'] = self._address_header(cc)
        if bcc:
            message['Bcc'] = self._address_header(bcc)
        for name, value in threading.items():
            message[name] = value
        return message, {'thread_id': thread_id, 'to': recipient, 'subject': subject}

    def _reply_draft_message(self, body: str, attachments: list[str]):
        """Build the entire unsent message before creating a draft in Gmail."""
        from email.message import EmailMessage

        message = EmailMessage()
        message.set_content(body)
        self._attach_local_files(message, attachments)
        return message

    def _attach_local_files(self, message, attachments: list[str]) -> None:
        import mimetypes
        from contextlib import ExitStack

        remaining = GMAIL_ATTACHMENT_LIMIT
        with ExitStack() as stack:
            for name, handle in self._open_attachments(attachments, stack):
                contents = handle.read(remaining + 1)
                if len(contents) > remaining:
                    raise ValueError("Attachments exceed Gmail's 25MB send limit.")
                remaining -= len(contents)
                self._attach_draft_bytes(message, name, mimetypes.guess_type(name)[0], contents, {"source": "local"})

    def forward(self, email_id: str, to: str, body: str = "", cc: str = None, bcc: str = None,
                attachments: list = None, draft: bool = False) -> str | dict:
        """Forward an email with every file it carries, or save the forward as a draft.

        Args:
            email_id: Gmail message ID to forward
            to: Recipient email address (comma-separated for several)
            body: Optional note above the forwarded email (plain text)
            cc: Optional CC recipients (comma-separated)
            bcc: Optional BCC recipients (comma-separated)
            attachments: Optional list of file paths to attach beside the original's own
            draft: Save the forward as an unsent draft instead of sending

        Returns:
            Confirmation message naming the files, or the draft dict when draft=True

        Raises:
            ValueError: naming the files, when they are more than Gmail takes in one mail; nothing is sent
        """
        from .gmail_draft_sources import SOURCE_HEADER

        if draft:
            self._require_draft_write_scope()
        original = self._get_service().users().messages().get(userId='me', id=email_id, format='raw').execute()
        message = forward_message(base64.urlsafe_b64decode(original['raw'] + '=' * (-len(original['raw']) % 4)), body)
        for part in message.walk():     # a sender's own claim of where a file came from
            del part[SOURCE_HEADER]
        self._attach_local_files(message, attachments or [])
        message['To'] = self._address_header(to)
        if cc:
            message['Cc'] = self._address_header(cc)
        if bcc:
            message['Bcc'] = self._address_header(bcc)

        parts = self._attachment_parts(message)
        files = [self._attachment_dict(part) for _, part in parts]
        total = sum(file['size'] for file in files)
        if total > GMAIL_ATTACHMENT_LIMIT:
            raise ValueError(f"Nothing was forwarded: Gmail sends 25 MB of files at most and these are {total / 1e6:.1f} MB: "
                             + ", ".join(f"{file['name']} ({file['size'] / 1e6:.1f} MB)" for file in files))
        if draft:
            return self._save_new_draft(message, original.get('threadId'))

        for part in message.walk():     # a note for co gmail draft, not for the recipient
            del part[SOURCE_HEADER]
        sent = self._get_service().users().messages().send(
            userId='me', body={'raw': self._encode_message(message), 'threadId': original.get('threadId', '')}
        ).execute()
        # Pictures shown inside the text go along too, and are not files to a reader.
        names = [file['name'] for file, (parent, _) in zip(files, parts) if parent.get_content_subtype() != 'related']
        return (f"Email forwarded to {to}" + (f" with attachment(s): {', '.join(names)}" if names else "")
                + f". Message ID: {sent['id']}")

    def _reply_envelope(self, email_id: str, cc: str | None, reply_all: bool):
        """Who a reply goes to, its subject, its Cc, its threading headers and its thread."""
        from email.utils import getaddresses

        original = self._get_service().users().messages().get(
            userId='me',
            id=email_id,
            format='metadata',
            metadataHeaders=['From', 'Reply-To', 'To', 'Cc', 'Subject', 'Message-ID', 'References']
        ).execute()

        # Header names are case-insensitive; senders write "Message-Id" as often
        # as "Message-ID", and an exact-case lookup dropped In-Reply-To (#1755).
        headers = {h['name'].lower(): h['value'] for h in original['payload']['headers']}
        original_subject = headers.get('subject', '')
        original_message_id = headers.get('message-id', '')

        # Reply-To is where the sender asked replies to go: web forms, booking
        # sites and lists send From a noreply and put the person there (#1755).
        recipient = headers.get('reply-to') or headers.get('from', '')
        # Replying to my own sent mail means following up with its recipients,
        # not writing to myself.
        mine = self.my_addresses()
        addresses = [address.lower() for _, address in getaddresses([recipient]) if address]
        own_mail = bool(addresses) and set(addresses) <= mine and bool(headers.get('to'))
        if own_mail:
            recipient = headers['to']

        if reply_all:
            recipient, cc = self._reply_all_recipients(headers, recipient, cc, mine, own_mail)

        subject = original_subject if original_subject.startswith('Re: ') else f"Re: {original_subject}"
        threading = {}
        if original_message_id:
            threading['In-Reply-To'] = original_message_id
            threading['References'] = f"{headers.get('references', '')} {original_message_id}".strip()
        return recipient, subject, cc, threading, original.get('threadId', '')

    @staticmethod
    def _reply_all_recipients(headers: dict, recipient: str, cc: str | None, mine: set,
                              own_mail: bool) -> tuple[str, str | None]:
        """Keep each other address once, with the reply recipient in To."""
        from email.utils import formataddr, getaddresses

        taken = set(mine)

        def collect(fields: list[str]) -> list[str]:
            kept = []
            for name, address in getaddresses(fields):
                if address and address.lower() not in taken:
                    taken.add(address.lower())
                    kept.append(formataddr((name, address)))
            return kept

        direct = collect([recipient])
        fields = [headers.get('cc', '')] if own_mail else [headers.get('to', ''), headers.get('cc', '')]
        copied = collect([*fields, cc or ''])
        if not direct and copied:
            direct.append(copied.pop(0))
        if not direct:
            raise ValueError("Reply all found no recipients other than your own addresses.")
        return ', '.join(direct), ', '.join(copied) or None

    # === Actions ===

    def mark_read(self, email_id: str) -> str:
        """Mark email as read.

        Args:
            email_id: Gmail message ID

        Returns:
            Confirmation message
        """
        service = self._get_service()

        service.users().messages().modify(
            userId='me',
            id=email_id,
            body={'removeLabelIds': ['UNREAD']}
        ).execute()

        return f"Marked email as read: {email_id}"

    def mark_unread(self, email_id: str) -> str:
        """Mark email as unread.

        Args:
            email_id: Gmail message ID

        Returns:
            Confirmation message
        """
        service = self._get_service()

        service.users().messages().modify(
            userId='me',
            id=email_id,
            body={'addLabelIds': ['UNREAD']}
        ).execute()

        return f"Marked email as unread: {email_id}"

    def archive_email(self, email_id: str) -> str:
        """Archive email (remove from inbox).

        Args:
            email_id: Gmail message ID

        Returns:
            Confirmation message
        """
        service = self._get_service()

        service.users().messages().modify(
            userId='me',
            id=email_id,
            body={'removeLabelIds': ['INBOX']}
        ).execute()

        return f"Archived email: {email_id}"

    def star_email(self, email_id: str) -> str:
        """Add star to email.

        Args:
            email_id: Gmail message ID

        Returns:
            Confirmation message
        """
        service = self._get_service()

        service.users().messages().modify(
            userId='me',
            id=email_id,
            body={'addLabelIds': ['STARRED']}
        ).execute()

        return f"Starred email: {email_id}"

    # === Labels ===

    def get_labels(self) -> str:
        """List all Gmail labels.

        Returns:
            List of label names and IDs
        """
        service = self._get_service()

        results = service.users().labels().list(userId='me').execute()
        labels = results.get('labels', [])

        if not labels:
            return "No labels found."

        output = [f"Found {len(labels)} label(s):\n"]
        for label in labels:
            label_type = label.get('type', 'user')
            output.append(f"- {label['name']} (ID: {label['id']}, Type: {label_type})")

        return "\n".join(output)

    def add_label(self, email_id: str, label: str) -> str:
        """Add label to email.

        Args:
            email_id: Gmail message ID
            label: Label name or ID

        Returns:
            Confirmation message
        """
        service = self._get_service()

        # Try to find label by name first
        results = service.users().labels().list(userId='me').execute()
        labels = results.get('labels', [])

        label_id = label
        for lbl in labels:
            if lbl['name'].lower() == label.lower():
                label_id = lbl['id']
                break

        service.users().messages().modify(
            userId='me',
            id=email_id,
            body={'addLabelIds': [label_id]}
        ).execute()

        return f"Added label '{label}' to email: {email_id}"

    def get_emails_with_label(self, label: str, max_results: int = 10) -> str:
        """Get emails with specific label.

        Args:
            label: Label name (e.g., "Important", "Work")
            max_results: Number of emails to retrieve (default: 10)

        Returns:
            Formatted string with email list
        """
        service = self._get_service()

        # Find label ID by name
        results = service.users().labels().list(userId='me').execute()
        labels = results.get('labels', [])

        label_id = None
        for lbl in labels:
            if lbl['name'].lower() == label.lower():
                label_id = lbl['id']
                break

        if not label_id:
            return f"Label not found: {label}"

        results = service.users().messages().list(
            userId='me',
            labelIds=[label_id],
            maxResults=max_results
        ).execute()

        messages = results.get('messages', [])

        if not messages:
            return f"No emails with label: {label}"

        return self._format_emails(messages, max_results)

    # === Stats ===

    def count_unread(self) -> str:
        """Count unread emails.

        Returns:
            Number of unread emails
        """
        service = self._get_service()

        results = service.users().messages().list(
            userId='me',
            q="is:unread",
            maxResults=1
        ).execute()

        # Get total from resultSizeEstimate
        count = results.get('resultSizeEstimate', 0)

        return f"You have {count} unread email(s)."

    def list_with(self, address: str, start: str, end: str, max_results: int = 1000) -> list:
        """Every message `address` is on -- from, to or cc -- in [start, end), oldest first.

        The server answers "this person's mail" directly (under a second) instead of
        the caller listing the whole mailbox and filtering it, and page tokens mean a
        busy correspondent is not silently cut off.
        """
        from datetime import datetime
        from email.utils import parsedate_to_datetime
        first = int(datetime.fromisoformat(start).timestamp())
        last = int(datetime.fromisoformat(end).timestamp())
        service = self._get_service()
        query = f"{{from:{address} to:{address} cc:{address}}} after:{first} before:{last}"
        ids, token = [], None
        while len(ids) < max_results:
            page = service.users().messages().list(userId='me', q=query, maxResults=500,
                                                   pageToken=token).execute()
            ids += [m['id'] for m in page.get('messages', [])]
            token = page.get('nextPageToken')
            if not token:
                break
        rows = []
        for message_id in ids[:max_results]:
            message = service.users().messages().get(
                userId='me', id=message_id, format='metadata',
                metadataHeaders=['From', 'To', 'Cc', 'Subject', 'Date']).execute()
            headers = {h['name']: h['value'] for h in message.get('payload', {}).get('headers', [])}
            date = _iso_date(headers.get('Date', ''), start)
            rows.append({'id': message_id, 'from': headers.get('From', ''), 'to': [headers.get('To', '')],
                         'cc': [headers.get('Cc', '')] if headers.get('Cc') else [],
                         'subject': headers.get('Subject', ''), 'date': date,
                         'snippet': message.get('snippet', ''),
                         'unread': 'UNREAD' in message.get('labelIds', [])})
        return sorted(rows, key=lambda row: (row['date'], row['id']))

    def list_between(self, start: str, end: str, max_results: int = 200, *,
                     inbox: bool = False, unread: bool = False) -> list:
        """Messages received in [start, end), oldest first, with ISO dates: the
        whole mailbox, sent and archived mail too, unless `inbox` or `unread` narrows it.

        Gmail's search takes epoch seconds for after:/before:, returns newest
        first, and reports the Date header in RFC 2822; co rem importer wants
        the opposite of all three, so it is normalised here.
        """
        where = (" in:inbox" if inbox else "") + (" is:unread" if unread else "")
        return self._list_between(start, end, max_results, defer_full=False, where=where)

    def list_between_for_rem(self, start: str, end: str, max_results: int = 200) -> list:
        """List REM metadata with bounded direct reads and split full windows early.

        The Google SDK transport can time out before a historical scan begins.
        REM needs the same bound and account binding as GmailMailbox's direct
        reads, and its contact scan benefits from independent metadata calls.
        """
        first = int(datetime.fromisoformat(start).timestamp())
        last = int(datetime.fromisoformat(end).timestamp())
        page = self._mailbox_get('messages', params={
            'q': f'after:{first} before:{last}', 'maxResults': max_results})
        self._last_message_page = page
        stubs = page.get('messages', [])
        if len(stubs) >= max_results:
            return [{'id': row['id']} for row in stubs]

        def fetch(stub):
            message = self._mailbox_get(f'messages/{quote(stub["id"], safe="")}', params={
                'format': 'metadata',
                'metadataHeaders': ['From', 'Reply-To', 'To', 'Cc', 'Subject', 'Date']},
                ensure_service=False)
            headers = message.get('payload', {}).get('headers', [])
            def value(name):
                return next((h['value'] for h in headers if h['name'].lower() == name), '')

            cc = value('cc')
            return {'id': stub['id'], 'thread_id': stub.get('threadId', ''),
                    'from': value('from'), 'reply_to': value('reply-to'), 'to': [value('to')],
                    'cc': [cc] if cc else [],
                    'subject': value('subject'), 'date': _iso_date(value('date'), start),
                    'snippet': message.get('snippet', ''),
                    'unread': 'UNREAD' in message.get('labelIds', [])}

        if not stubs:
            return []
        with ThreadPoolExecutor(max_workers=min(8, len(stubs))) as pool:
            rows = list(pool.map(fetch, stubs))
        return sorted(rows, key=lambda row: (row['date'], row['id']))

    def _list_between(self, start: str, end: str, max_results: int, *, defer_full: bool, where: str = "") -> list:
        from datetime import datetime
        first = int(datetime.fromisoformat(start).timestamp())
        last = int(datetime.fromisoformat(end).timestamp())
        # co rem files the user's own mail under the person it went to, so the
        # listing carries To/Cc, fetched with From in one call per message.
        page = self._get_service().users().messages().list(
            userId='me', q=f"after:{first} before:{last}{where}", maxResults=max_results).execute(num_retries=3)
        self._last_message_page = page
        # REM bisects every full window to avoid losing mail at the provider's
        # cap. Fetching 200 headers here only to throw them away and fetch them
        # again in the halves made a real 201-message week take minutes.
        if defer_full and len(page.get('messages', [])) >= max_results:
            return [{'id': message['id']} for message in page['messages']]
        rows = self._email_dicts(page.get('messages', []), max_results, recipients=True)
        # The listing names each message's conversation; co rem's thread view groups by it (#2067).
        threads = {message['id']: message.get('threadId', '') for message in page.get('messages', [])}
        for row in rows:
            row['date'] = _iso_date(row['date'], start)
            row['thread_id'] = threads.get(row['id'], '')
        return sorted(rows, key=lambda row: (row['date'], row['id']))

    def my_addresses(self) -> set:
        """Primary address plus send-as aliases, lower-cased; what counts as the user's own mail."""
        addresses = {self._mailbox_get('profile').get('emailAddress', '').lower()}
        for alias in self._mailbox_get('settings/sendAs').get('sendAs', []):
            if alias.get('sendAsEmail'):
                addresses.add(alias['sendAsEmail'].lower())
        return {address for address in addresses if address}

    def contact_names(self) -> dict:
        """Saved and "other" contacts as {address: name}.

        Other contacts are the people Gmail remembers because the owner wrote to
        them; they need contacts.other.readonly, and a login without it raises,
        which co rem treats as "no contacts" rather than a failed map.
        """
        from googleapiclient.discovery import build
        people = build('people', 'v1', http=_authorized_http(self._get_service()._http.credentials),
                       cache_discovery=False)
        names = {}
        for listing, key, params in ((people.people().connections(), 'connections',
                                      {'resourceName': 'people/me', 'personFields': 'names,emailAddresses'}),
                                     (people.otherContacts(), 'otherContacts', {'readMask': 'names,emailAddresses'})):
            token = None
            while True:
                page = listing.list(pageSize=1000, pageToken=token, **params).execute()
                for person in page.get(key, []):
                    name = ((person.get('names') or [{}])[0].get('displayName') or '').strip()
                    for email in person.get('emailAddresses', []):
                        if name and '@' not in name and email.get('value'):
                            names.setdefault(email['value'].lower(), name)
                token = page.get('nextPageToken')
                if not token:
                    break
        return names

    def my_name(self) -> str:
        """The primary send-as display name, or '' when none is set."""
        aliases = self._get_service().users().settings().sendAs().list(userId='me').execute().get('sendAs', [])
        return next((a.get('displayName') or '' for a in aliases if a.get('isPrimary')), '')

    def get_my_identity(self) -> str:
        """Get the user's email address and aliases (who am I?).

        Returns:
            User's primary email and all send-as aliases (their organization domains)
        """
        service = self._get_service()

        # Get primary email
        profile = service.users().getProfile(userId='me').execute()
        primary_email = profile.get('emailAddress', '')

        # Get all send-as aliases
        send_as = service.users().settings().sendAs().list(userId='me').execute()
        aliases = []
        domains = set()
        for alias in send_as.get('sendAs', []):
            email = alias.get('sendAsEmail', '')
            if email and email != primary_email:
                aliases.append(email)
            # Extract domains
            if '@' in email:
                domain = email.split('@')[1]
                if domain not in ['gmail.com', 'hotmail.com', 'outlook.com', 'yahoo.com']:
                    domains.add(domain)

        result = f"Primary email: {primary_email}\n"
        if aliases:
            result += f"Aliases: {', '.join(aliases)}\n"
        if domains:
            result += f"Organization domains: {', '.join(sorted(domains))}\n"
            result += f"\nUse exclude_domains=\"{','.join(sorted(domains))}\" to exclude your own addresses from contact lists."

        return result

    def detect_all_my_emails(self, max_emails: int = 100) -> str:
        """Detect all email addresses receiving mail (including routed aliases).

        Uses simple rule: if email was forwarded to our Gmail (X-Forwarded-To),
        the FIRST address in To header (that's not our Gmail) is our routed address.

        Args:
            max_emails: Number of recent emails to scan (default 100)

        Returns:
            All detected email addresses (primary + aliases + routed addresses)
        """
        routed_emails, primary_email, known_emails = self._detect_routed_addresses(max_emails)

        # Extract org domains
        detected_org_domains = {email.split('@')[1] for email in routed_emails if '@' in email}

        result = f"Primary email: {primary_email}\n"
        if known_emails - {primary_email}:
            result += f"Send-as aliases: {', '.join(sorted(known_emails - {primary_email}))}\n"
        if detected_org_domains:
            result += f"Organization domains: {', '.join(sorted(detected_org_domains))}\n"
        if routed_emails:
            result += f"Routed addresses detected: {', '.join(sorted(routed_emails))}\n"

        all_my_emails = known_emails | routed_emails
        result += f"\nAll your addresses ({len(all_my_emails)}): {', '.join(sorted(all_my_emails))}"

        return result

    def _detect_routed_addresses(self, max_emails: int = 100) -> tuple:
        """Internal: Detect routed addresses using simple first-address rule.

        Rule: If X-Forwarded-To points to our Gmail, the FIRST address in To header
        (that's not our Gmail) is our routed address.

        Returns:
            tuple: (routed_emails set, primary_email str, known_emails set)
        """
        import re
        service = self._get_service()

        # Get primary email
        profile = service.users().getProfile(userId='me').execute()
        primary_email = profile.get('emailAddress', '').lower()

        # Get send-as aliases
        send_as = service.users().settings().sendAs().list(userId='me').execute()
        known_emails = {primary_email}
        for alias in send_as.get('sendAs', []):
            email = alias.get('sendAsEmail', '').lower()
            if email:
                known_emails.add(email)

        # Scan forwarded emails
        routed_emails = set()
        results = service.users().messages().list(
            userId='me',
            maxResults=max_emails,
            q='in:inbox'
        ).execute()

        for msg_meta in results.get('messages', []):
            msg = service.users().messages().get(
                userId='me',
                id=msg_meta['id'],
                format='metadata',
                metadataHeaders=['To', 'X-Forwarded-To']
            ).execute()

            headers = {h['name']: h['value'] for h in msg.get('payload', {}).get('headers', [])}

            # Check if this email was forwarded to our Gmail
            forwarded_to = headers.get('X-Forwarded-To', '').lower()
            if primary_email not in forwarded_to:
                continue

            # Get FIRST email in To header - that's the routed address
            to_header = headers.get('To', '')
            to_emails = re.findall(r'[\w.+-]+@[\w.-]+\.\w+', to_header.lower())
            if to_emails:
                first_email = to_emails[0]
                # If first email is not our Gmail, it's a routed address
                if first_email not in known_emails:
                    routed_emails.add(first_email)

        return routed_emails, primary_email, known_emails

    def get_all_my_emails(self, max_emails: int = 100) -> set:
        """Return set of all email addresses associated with this account.

        Combines:
        - Primary Gmail address
        - Send-as aliases configured in Gmail
        - Addresses detected from forwarded emails (Cloudflare routes)

        Uses simple rule: for forwarded emails, the FIRST address in To header is our routed address.

        Args:
            max_emails: Number of emails to scan for detecting routed addresses

        Returns:
            Set of email addresses (lowercase)
        """
        routed_emails, primary_email, known_emails = self._detect_routed_addresses(max_emails)
        return known_emails | routed_emails

    # === CRM ===

    def _scan_contacts(self, max_emails: int = 500, exclude_automated: bool = True, exclude_domains: str = "") -> tuple:
        """Internal helper: scan emails and return contact data (no CSV writing).

        Returns:
            tuple: (contacts_dict, email_records) where contacts_dict maps email -> {name, frequency, last_contact}
        """
        import re
        from collections import defaultdict

        service = self._get_service()

        # Get user's email addresses to exclude self
        profile = service.users().getProfile(userId='me').execute()
        user_email = profile.get('emailAddress', '').lower()

        # Get user's send-as addresses (aliases)
        user_addresses = {user_email}
        user_domains = set()

        # Add explicitly excluded domains
        if exclude_domains:
            for domain in exclude_domains.split(','):
                user_domains.add(domain.strip().lower())

        send_as = service.users().settings().sendAs().list(userId='me').execute()
        for alias in send_as.get('sendAs', []):
            alias_email = alias.get('sendAsEmail', '').lower()
            user_addresses.add(alias_email)
            if '@' in alias_email:
                domain = alias_email.split('@')[1]
                if domain not in ['gmail.com', 'hotmail.com', 'outlook.com', 'yahoo.com']:
                    user_domains.add(domain)

        automated_patterns = [
            'mailer-daemon', 'postmaster@', 'bounce@', 'bounces@',
            'unsubscribe', 'unsub-', 'optout@', 'opt-out@',
            'noreply@', 'no-reply@', 'donotreply@', 'do-not-reply@',
            'mailchimp.com', 'sendgrid.net', 'amazonses.com', 'mailjet.com',
            'customer.io', 'responsys', 'oraclecloud.com',
        ]

        def is_automated(email_addr: str) -> bool:
            return any(pattern in email_addr.lower() for pattern in automated_patterns)

        # Get emails with pagination
        messages = []
        page_token = None
        while len(messages) < max_emails:
            results = service.users().messages().list(
                userId='me',
                maxResults=min(100, max_emails - len(messages)),
                pageToken=page_token
            ).execute()
            messages.extend(results.get('messages', []))
            page_token = results.get('nextPageToken')
            if not page_token:
                break

        contacts = defaultdict(lambda: {'name': '', 'threads': set(), 'last_contact': None})
        email_records = []

        for msg in messages:
            message = service.users().messages().get(
                userId='me',
                id=msg['id'],
                format='metadata',
                metadataHeaders=['From', 'To', 'Cc', 'Subject', 'Date']
            ).execute()

            headers = message['payload']['headers']
            headers_dict = {h['name']: h['value'] for h in headers}

            email_records.append({
                'id': msg['id'],
                'thread_id': message.get('threadId', ''),
                'from_email': headers_dict.get('From', ''),
                'to_email': headers_dict.get('To', ''),
                'subject': headers_dict.get('Subject', ''),
                'date': headers_dict.get('Date', ''),
                'snippet': message.get('snippet', '')[:200]
            })

            seen_in_msg = set()
            for header in headers:
                if header['name'] in ['From', 'To', 'Cc']:
                    value = header['value']
                    email_pattern = r'<([^>]+)>|([^\s<>,]+@[^\s<>,]+)'
                    matches = re.findall(email_pattern, value)

                    for match in matches:
                        email = match[0] or match[1]
                        email = email.strip('"\'<> ')
                        if email and '@' in email and email not in seen_in_msg:
                            email_lower = email.lower()

                            if email_lower in user_addresses:
                                continue
                            email_domain = email_lower.split('@')[1] if '@' in email_lower else ''
                            if email_domain in user_domains:
                                continue
                            if exclude_automated and is_automated(email):
                                continue

                            seen_in_msg.add(email)

                            name_match = re.search(rf'([^<>]+)<{re.escape(email)}>', value)
                            name = name_match.group(1).strip() if name_match else email.split('@')[0]

                            thread_id = message.get('threadId', msg['id'])
                            if not contacts[email]['name']:
                                contacts[email]['name'] = name
                            contacts[email]['threads'].add(thread_id)

                            email_date = headers_dict.get('Date', '')
                            if email_date and not contacts[email]['last_contact']:
                                from email.utils import parsedate_to_datetime
                                try:
                                    dt = parsedate_to_datetime(email_date)
                                    contacts[email]['last_contact'] = dt.strftime('%Y-%m-%d')
                                except:
                                    contacts[email]['last_contact'] = email_date[:10]

        # Convert to simple dict format
        result = {}
        for email, info in contacts.items():
            result[email] = {
                'email': email,
                'name': info['name'],
                'frequency': len(info['threads']),
                'last_contact': info.get('last_contact', ''),
                'type': '',
                'company': '',
                'relationship': '',
                'priority': '',
                'deal': '',
                'next_contact_date': '',
                'tags': '',
                'notes': ''
            }

        return result, email_records

    def get_all_contacts(self, max_emails: int = 500, exclude_automated: bool = True, exclude_domains: str = "") -> str:
        """Get all unique contacts from emails with frequency count. OVERWRITES contacts.csv.

        Use this for initial setup. For regular updates that preserve CRM data, use sync_contacts().

        Args:
            max_emails: Maximum emails to scan (default: 500)
            exclude_automated: Filter out no-reply, system, and automated senders (default: True)
            exclude_domains: Comma-separated domains to exclude (e.g. "mycompany.com,myorg.ai")

        Returns:
            List of contacts sorted by frequency with email, name, and count
        """
        import csv

        # Scan emails using helper
        contacts, email_records = self._scan_contacts(max_emails, exclude_automated, exclude_domains)

        # Sort by frequency descending
        sorted_contacts = sorted(contacts.values(), key=lambda x: int(x['frequency']), reverse=True)

        # Write emails CSV
        if self.emails_csv:
            with open(self.emails_csv, 'w', newline='', encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=['id', 'thread_id', 'from_email', 'to_email', 'subject', 'date', 'snippet'])
                writer.writeheader()
                writer.writerows(email_records)

        # Write contacts CSV (OVERWRITES - use sync_contacts to preserve CRM data)
        if self.contacts_csv:
            fieldnames = ['email', 'name', 'frequency', 'last_contact', 'type', 'company', 'relationship', 'priority', 'deal', 'next_contact_date', 'tags', 'notes']
            with open(self.contacts_csv, 'w', newline='', encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(sorted_contacts)

        # Format output
        output = [f"Found {len(contacts)} unique contacts (sorted by thread count):\n"]
        for c in sorted_contacts:
            output.append(f"- {c['name']} <{c['email']}> ({c['frequency']} threads)")

        return "\n".join(output)

    def analyze_contact(self, email: str, max_emails: int = 50) -> str:
        """Analyze a specific contact using LLM to extract context and relationship info.

        Args:
            email: Contact's email address to analyze
            max_emails: Number of recent emails to analyze (default: 50)

        Returns:
            LLM-generated analysis with context, tags, and relationship notes
        """
        from connectonion.llm_do import llm_do

        # Search for emails from this contact
        emails_result = self.search_emails(query=f"from:{email} OR to:{email}", max_results=max_emails)

        # Use LLM to analyze with markdown system prompt
        from pathlib import Path

        input_data = f"""Contact: {email}

Emails:
{emails_result}"""

        # Get path to prompt file relative to this module
        # gmail.py is in connectonion/useful_tools/, prompt_files/ is in connectonion/prompt_files/
        prompt_path = Path(__file__).parent.parent / "prompt_files" / "analyze_contact.md"

        analysis = llm_do(
            input_data,
            system_prompt=prompt_path
        )

        return f"Analysis for {email}:\n\n{analysis}"

    def get_unanswered_emails(self, within_days: int = 120, max_results: int = 20) -> str:
        """Describe one page of latest-incoming threads; use list_unanswered for cursors."""
        page = self.list_unanswered(within_days=within_days, last=max_results)
        output = self._format_dicts(page['items'])
        if page['truncated']:
            output += "\nMore candidate threads exist; use list_unanswered and next_cursor to continue."
        return output

    # === CSV Caching ===

    def sync_emails(self, days_back: int = 300) -> str:
        """Sync emails to CSV cache file with full content (incremental).

        First run: fetches all emails from last N days with full body.
        Subsequent runs: only fetches new emails not already in cache.

        Args:
            days_back: How many days of email history to sync (default: 300)

        Returns:
            Summary of sync operation
        """
        if not self.emails_csv:
            return "No emails_csv path configured. Initialize Gmail with emails_csv parameter."

        import base64
        import csv
        from datetime import datetime, timedelta

        service = self._get_service()

        # Get existing email IDs from cache
        existing_ids = set()
        if os.path.exists(self.emails_csv):
            with open(self.emails_csv, 'r', encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    existing_ids.add(row['id'])

        # Build query for date range
        after_date = (datetime.now() - timedelta(days=days_back)).strftime('%Y/%m/%d')
        query = f"after:{after_date}"

        # Fetch ALL email IDs in date range with pagination
        messages = []
        page_token = None
        while True:
            results = service.users().messages().list(
                userId='me',
                q=query,
                maxResults=100,
                pageToken=page_token
            ).execute()
            messages.extend(results.get('messages', []))
            page_token = results.get('nextPageToken')
            if not page_token:
                break

        # Filter out already cached emails
        new_msg_ids = [msg for msg in messages if msg['id'] not in existing_ids]

        def get_email_body(payload):
            """Extract plain text body from email payload."""
            if 'body' in payload and payload['body'].get('data'):
                return base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8', errors='replace')

            if 'parts' in payload:
                for part in payload['parts']:
                    if part['mimeType'] == 'text/plain' and part['body'].get('data'):
                        return base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='replace')
                    # Recurse into nested parts
                    if 'parts' in part:
                        result = get_email_body(part)
                        if result:
                            return result
            return ''

        new_emails = []
        for msg in new_msg_ids:
            message = service.users().messages().get(
                userId='me',
                id=msg['id'],
                format='full'
            ).execute()

            headers = {h['name']: h['value'] for h in message['payload'].get('headers', [])}
            body = get_email_body(message['payload'])

            new_emails.append({
                'id': msg['id'],
                'thread_id': message.get('threadId', ''),
                'from_email': headers.get('From', ''),
                'to_email': headers.get('To', ''),
                'subject': headers.get('Subject', ''),
                'date': headers.get('Date', ''),
                'body': body,
                'snippet': message.get('snippet', '')
            })

        # Append new emails to CSV
        fieldnames = ['id', 'thread_id', 'from_email', 'to_email', 'subject', 'date', 'body', 'snippet']
        file_exists = os.path.exists(self.emails_csv) and os.path.getsize(self.emails_csv) > 0
        with open(self.emails_csv, 'a', newline='', encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()
            writer.writerows(new_emails)

        return f"Synced {len(new_emails)} new emails (from {len(messages)} total in last {days_back} days). Cache now has {len(existing_ids) + len(new_emails)} emails."

    def sync_contacts(self, max_emails: int = 500, exclude_domains: str = "") -> str:
        """Sync contacts - adds new, updates existing, KEEPS all contacts, PRESERVES CRM data.

        Unlike get_all_contacts() which overwrites everything, sync_contacts():
        - Adds NEW contacts with empty CRM fields
        - Updates frequency and last_contact for existing contacts
        - KEEPS contacts not in recent scan (they're still valid, just no recent emails)
        - PRESERVES existing CRM fields (type, priority, company, relationship, etc.)

        Use get_all_contacts() for initial setup, sync_contacts() for regular updates.

        Args:
            max_emails: Maximum emails to scan (default: 500)
            exclude_domains: Comma-separated domains to exclude

        Returns:
            Summary of sync operation
        """
        if not self.contacts_csv:
            return "No contacts_csv path configured. Initialize Gmail with contacts_csv parameter."

        import csv

        # Step 1: Load existing contacts with ALL data
        existing = {}
        if os.path.exists(self.contacts_csv):
            with open(self.contacts_csv, 'r', encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    existing[row['email'].lower()] = dict(row)

        old_count = len(existing)

        # Step 2: Scan emails using helper (no CSV write)
        fresh, _ = self._scan_contacts(max_emails, True, exclude_domains)

        # Step 3: Merge - update existing, add new, KEEP contacts not in scan
        new_count = 0
        updated_count = 0
        for email, data in fresh.items():
            email_key = email.lower()
            if email_key in existing:
                # Update frequency and last_contact, keep CRM fields
                existing[email_key]['frequency'] = str(data['frequency'])
                existing[email_key]['last_contact'] = data['last_contact']
                if not existing[email_key].get('name'):
                    existing[email_key]['name'] = data['name']
                updated_count += 1
            else:
                # New contact
                existing[email_key] = data
                new_count += 1

        # Step 4: Write merged data (sorted by frequency)
        fieldnames = ['email', 'name', 'frequency', 'last_contact', 'type', 'company',
                      'relationship', 'priority', 'deal', 'next_contact_date', 'tags', 'notes']
        sorted_contacts = sorted(existing.values(), key=lambda x: int(x.get('frequency', 0)), reverse=True)

        with open(self.contacts_csv, 'w', newline='', encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(sorted_contacts)

        return f"Synced {len(existing)} contacts ({new_count} new, {updated_count} updated, {old_count - updated_count} unchanged)"

    def get_cached_contacts(self) -> str:
        """Get contacts from CSV cache (fast, no API call).

        Returns:
            List of cached contacts sorted by frequency
        """
        if not self.contacts_csv or not os.path.exists(self.contacts_csv):
            return "No cached contacts. Run sync_contacts() first."

        import csv

        contacts = []
        with open(self.contacts_csv, 'r', encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                contacts.append(row)

        if not contacts:
            return "No contacts in cache. Run sync_contacts() first."

        result = [f"Cached contacts ({len(contacts)}):\n"]
        for c in contacts[:50]:
            result.append(f"- {c['name']} <{c['email']}> ({c['frequency']} emails)")

        return "\n".join(result)

    def update_contact(self, email: str, type: str = None, company: str = None,
                       relationship: str = None, priority: str = None, deal: str = None,
                       next_contact_date: str = None, tags: str = None, notes: str = None,
                       last_contact: str = None) -> str:
        """Update CRM fields for a contact in contacts.csv.

        Args:
            email: Contact email address (required)
            type: Contact type - PERSON, SERVICE, or NOTIFICATION
            company: Company/organization name
            relationship: e.g., "applicant", "vendor", "investor", "friend"
            priority: high, medium, or low
            deal: Active opportunity/project name
            next_contact_date: When to follow up (YYYY-MM-DD)
            tags: Comma-separated tags
            notes: Additional context
            last_contact: Date of last contact (YYYY-MM-DD)

        Returns:
            Confirmation message
        """
        if not self.contacts_csv or not os.path.exists(self.contacts_csv):
            return f"Contact {email} not found. Run sync_contacts() first."

        import csv

        # Read existing contacts
        contacts = []
        found = False
        with open(self.contacts_csv, 'r', encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            for row in reader:
                if row['email'] == email:
                    found = True
                    if type is not None:
                        row['type'] = type
                    if company is not None:
                        row['company'] = company
                    if relationship is not None:
                        row['relationship'] = relationship
                    if priority is not None:
                        row['priority'] = priority
                    if deal is not None:
                        row['deal'] = deal
                    if next_contact_date is not None:
                        row['next_contact_date'] = next_contact_date
                    if tags is not None:
                        row['tags'] = tags
                    if notes is not None:
                        row['notes'] = notes
                    if last_contact is not None:
                        row['last_contact'] = last_contact
                contacts.append(row)

        if not found:
            return f"Contact {email} not found in contacts.csv"

        # Write back
        with open(self.contacts_csv, 'w', newline='', encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(contacts)

        updates = []
        if type:
            updates.append(f"type={type}")
        if priority:
            updates.append(f"priority={priority}")
        if deal:
            updates.append(f"deal={deal}")
        if next_contact_date:
            updates.append(f"next_contact_date={next_contact_date}")
        if relationship:
            updates.append(f"relationship={relationship}")
        if company:
            updates.append(f"company={company}")
        if last_contact:
            updates.append(f"last_contact={last_contact}")

        return f"Updated {email}: {', '.join(updates) if updates else 'no changes'}"

    def bulk_update_contacts(self, updates: list) -> str:
        """Update multiple contacts in one operation (efficient batch update).

        Args:
            updates: List of dicts, each with 'email' (required) and optional fields:
                     type, company, relationship, priority, deal, next_contact_date, tags, notes
                     Example: [{"email": "foo@bar.com", "type": "PERSON", "priority": "high"},
                              {"email": "baz@qux.com", "type": "NOTIFICATION", "priority": "low"}]

        Returns:
            Summary of updates made
        """
        if not self.contacts_csv or not os.path.exists(self.contacts_csv):
            return "No contacts.csv found. Run sync_contacts() first."

        import csv

        # Build lookup map from updates list
        updates_map = {}
        for u in updates:
            if 'email' in u:
                updates_map[u['email'].lower()] = u

        # Read all contacts
        contacts = []
        fieldnames = None
        with open(self.contacts_csv, 'r', encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            for row in reader:
                email_key = row['email'].lower()
                if email_key in updates_map:
                    update = updates_map[email_key]
                    for field in ['type', 'company', 'relationship', 'priority', 'deal', 'next_contact_date', 'tags', 'notes', 'last_contact']:
                        if field in update and update[field] is not None:
                            row[field] = update[field]
                contacts.append(row)

        # Write back
        with open(self.contacts_csv, 'w', newline='', encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(contacts)

        return f"Bulk updated {len(updates_map)} contacts"
