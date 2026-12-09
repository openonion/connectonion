"""Mail as a source, worked one correspondent at a time.

A notebook's people pages are written from mail, and a person's page written
from all of their mail at once is a different page from one assembled a week
at a time: the timeline is complete, the way they write is observed across
every mail rather than guessed from one, and nothing is spread over batches
that a later batch has to reconcile. So the unit of work is a correspondent,
not a week. The listing is scanned forward once (metadata only) into a queue
per correspondent; a batch takes whole people in order of their first mail,
oldest person first, and reads bodies only for the mail it takes. A person
with more mail than a batch holds is sliced oldest-first and the maintainer
extends their page on the next batch.

A mailbox has no byte offsets, so scanning progress is a timestamp plus the
ids already seen at that exact second (mail arrives in bursts). The adapter
needs two calls from a client -- an ascending, date-bounded listing and one
body -- and nothing else; `Outlook` and `Gmail` in useful_tools provide them.
The user's own mail speaks as `user` and is filed under the person it went to;
everyone else's speaks as `other`, with the sender kept as `speaker`, so the
maintainer can tell a request received from a commitment made.
"""

import hashlib
import json
import re
import ssl
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .files import RemError, read_json, state_path, write_json

RELATED_ORG_SCOPE = ("Related contact outside the target mail domains; verify person/company/domain identity "
                     "from primary messages before attributing this exchange to the organization.")
from .source import TRUNCATION_NOTE, Batch, timestamp

# Reservation confirmations, CI notifications and newsletters are the bulk of a
# mailbox and almost never say anything the user would want remembered. Off by
# setting `exclude_automated: false` on the subscription. The domain list is
# newsletter platforms measured in a real 60-day mailbox (32 mails from two
# platforms, none of them the user's knowledge).
AUTOMATED_SENDER = re.compile(r"(no-?reply|do-?not-?reply|notification|notifications|newsletter|mailer-daemon|"
                              r"postmaster|noreply|automated|alerts?|digest|marketing)@"
                              r"|@(?:[a-z0-9-]+\.)*(?:substack\.com|beehiiv\.com)$",
                              re.IGNORECASE)
LISTING_WINDOW = timedelta(days=7)   # one listing call covers this much of the timeline
LISTING_LIMIT = 200                  # per call; a fuller window is split until each half fits
MAX_BODY_CHARS = 8_000               # a mail body beyond this is a pasted log or a marketing template
SELF = "me"                          # the correspondent of a mail the user sent only to themselves
# Where the quoted thread below a reply begins. Those mails were already read on
# their own day; carrying them again turned a 17-mail batch into 370k tokens.
# Outlook's HTML-to-text collapses a mail into one line, so none of these may
# rely on line starts or ends; each is the first sign of the quoted thread.
# No word boundaries either: flattened text runs "…Program ManagerFrom: Rowan…"
# straight through, so the header words themselves are the only signal.
# Unflattened, `Sent:` or `Date:` starts the line after `From:` with no rule above it (#2349).
QUOTED_REPLY = re.compile(
    r"(?:\bOn [^\n]{0,160}? wrote:|-{3,}\s*Original Message\s*-{3,}|_{10,}|"
    r"From: [^\n]{0,240}?(?:\n?Sent|\nDate): |From: [^\n]{0,240}?Date: [^\n]{0,80}?Subject: |"
    r"在[^\n]{0,80}写道[：:]|(?:^|\n)> )",
    re.MULTILINE)
# Signature furniture: links wrapped in angle brackets (how Outlook renders a
# hyperlink), Outlook booking links, newsletter/unsubscribe links. Tokens, not
# facts; a plain URL in prose stays. Flattened text leaves no space after a
# URL, so each pattern names where the URL ends rather than reading to a space.
SIGNATURE_NOISE = re.compile(
    r"<https?://[^>]{0,400}>"
    r"|https?://outlook\.office\.com/bookwithme/(?:[^\s<>]*?ep=bwmEmailSignature|[^\s<>]*?\?anonymous)"
    r"|https?://[^\s<>]*?(?:typeform\.com/newsletter|unsubscribe|list-manage\.com|mailchimp)[^\s<>]*?(?=\s|<|$)",
    re.IGNORECASE)


def strip_quoted(body: str) -> str:
    """The reply itself, without the thread it quotes; a bare forward is all quote, so it stays."""
    match = QUOTED_REPLY.search(body)
    return body[:match.start()] if match and body[:match.start()].strip() else body


def strip_noise(body: str) -> str:
    return SIGNATURE_NOISE.sub("", body)


def _address(value: str) -> str:
    match = re.search(r"<([^>]+)>", value or "")
    return (match.group(1) if match else (value or "")).strip().lower()


def _addresses(value) -> list[str]:
    """Every address in a To/Cc value: a list of addresses, a list of header strings
    ("A <a@x>, B <b@y>"), or one such string."""
    values = value if isinstance(value, (list, tuple)) else [value]
    parts = [part for item in values for part in re.split(r"[;,]", str(item or ""))]
    return [a for a in (_address(part) for part in parts) if a]


def participants(row: dict) -> list[str]:
    """Canonical addresses in the actual headers, including Cc."""
    return [_address(row.get("from", "")), *_addresses(row.get("to")), *_addresses(row.get("cc"))]


def on_domains(row: dict, domains: list[str]) -> bool:
    """Header domain membership; a name or a domain mentioned in prose is not membership."""
    suffixes = tuple(f"{sep}{domain.casefold()}" for domain in domains if domain for sep in ("@", "."))
    return bool(suffixes) and any(address.endswith(suffixes) for address in participants(row))


def org_member(row: dict, domains: list[str], exclude: set) -> bool:
    """Domain membership through someone other than the owner or a notice address."""
    return on_domains({'to': [a for a in participants(row) if a not in exclude]}, domains)


def notice_addresses(root: Path) -> set:
    state = read_json(state_path(root, 'map.json'), {})
    return {address.casefold() for row in state.get('automated_correspondents', [])
            for address in [row.get('address', ''), *row.get('addresses', [])] if address}


def org_mail(row: dict, domains: list[str], own: set, notices: set, known: set, contacts: set) -> bool:
    # 2026-10-20: the owner's company gathered 983 items in 505–816 s for 0–4
    # quotes; most of 577 resolved sources were notices to the owner's address.
    addresses = set(participants(row))
    sender = _address(row.get('from', ''))
    if (sender not in own and on_domains({'from': sender}, domains)
            and re.search(r'\b(?:invoice|receipts?|ABN|billing|payment)\b', row.get('subject', ''), re.I)):
        return True
    if _address(row.get('from', '')) in notices and not (known - own).intersection(addresses):
        return False
    if on_domains(row, domains):
        return org_member(row, domains, own | notices)
    return bool(contacts.intersection(addresses) - own - notices)


def is_own(sender: str, mine: set) -> bool:
    """The user's own mail. Exchange lists the owner's Sent Items under a legacy DN
    (`/o=first organization/…/cn=recipients/cn=…`) instead of an address -- 64 of the
    96 sent mails in a real 60-day mailbox -- and only the mailbox owner appears that
    way, so a sender that is not an address is the user."""
    return sender in mine or "@" not in sender


def correspondent(row: dict, mine: set) -> str:
    """The person a mail is about: its sender, or for the user's own mail, who it went to."""
    sender = _address(row.get("from", ""))
    if not is_own(sender, mine):
        return sender
    others = [a for a in _addresses(row.get("to")) + _addresses(row.get("cc")) if a not in mine]
    return others[0] if others else SELF


def _fit_text(text: str, room: int) -> str:
    if len(text) <= room:
        return text
    keep = max(room - len(TRUNCATION_NOTE) - 12, 200)
    return text[:keep] + TRUNCATION_NOTE.format(dropped=len(text) - keep)


def collect_mail(subscription: dict, progress: dict, max_items: int, max_chars: int, client, *,
                 now=None, only: str = "") -> Batch:
    """`only` narrows the batch to one correspondent, named by address or part of one.

    "Sync my mail with Rowan" is the most natural thing to ask of a notebook and there
    was no way to say it. Everyone else keeps their place in the queue: this passes
    over them, it does not consume them.
    """
    if not subscription.get("enabled") or not subscription.get("consented"):
        raise RemError("Source is disabled or not yet authorized; run start to confirm access")
    mine = {a.lower() for a in client.my_addresses()}
    end = now or datetime.now(timezone.utc)
    listed = []
    updated = _scan(subscription, progress, client, mine, end, listed)
    window = (timestamp(progress["scanned_until"]) if progress.get("scanned_until") else timestamp(subscription["since"]), end)
    queue = updated["pending"]
    if only:
        needle = _address(only) or only.strip().lower()
        queue = {address: rows for address, rows in queue.items() if needle in address}
    items, used, dropped_missing = [], 0, 0
    for address, rows in _turns(queue, max_items - len(items)):
        for row in rows:
            body = _body(client, row["id"])
            if body is None:
                # Deleted from the mailbox after it was queued: it 404s on every
                # sync, and left in the queue it stopped the whole mailbox (2026-10).
                _consume(updated["pending"], address, row["id"])
                dropped_missing += 1
                updated.setdefault("dropped_missing", []).append(row["id"])
                continue
            head, _, rest = body.partition("--- Email Body ---")
            body = head + "--- Email Body ---" + strip_noise(strip_quoted(rest)) if rest else strip_noise(strip_quoted(body))
            text = _fit_text(body[:MAX_BODY_CHARS * 2], MAX_BODY_CHARS)
            # Provider ids run to 150 characters; a Sources line of them is unreadable. The
            # short form names the mail, the reference is what `co outlook read` needs.
            short = hashlib.sha256(row["id"].encode()).hexdigest()[:12]
            item = {"role": "user" if is_own(row["from"], mine) else "other", "speaker": row["from"],
                    "correspondent": address, "text": text, "timestamp": row["when"],
                    "source": f"{subscription['kind']}:{short}", "reference": f"{subscription['kind']}:{row['id']}",
                    "project": "", "subject": row.get("subject", "")}
            room = max_chars - used - 300
            if room < 500:
                return Batch(items, updated, dropped_missing=dropped_missing, listed=listed, listed_window=window)
            item["text"] = _fit_text(item["text"], room)
            size = len(json.dumps(item, ensure_ascii=False))
            if used + size > max_chars:
                return Batch(items, updated, dropped_missing=dropped_missing, listed=listed, listed_window=window)
            items.append(item)
            used += size
            _consume(updated["pending"], address, row["id"])
    return Batch(items, updated, dropped_missing=dropped_missing, listed=listed, listed_window=window)


def _scan(subscription: dict, progress: dict, client, mine: set, end: datetime, listed: list | None = None) -> dict:
    """Advance the listing scan to `end`, queueing every mail worth reading under its
    correspondent. Metadata only; a body is read when its person's turn comes. Every
    listed header also goes to `listed`, for the header ledger (#3693)."""
    since = timestamp(subscription["since"])
    scanned = timestamp(progress["scanned_until"]) if progress.get("scanned_until") else since
    seen = set(progress.get("seen", []))
    pending = {address: list(rows) for address, rows in progress.get("pending", {}).items()}
    updated = {"scanned_until": scanned.isoformat(), "seen": sorted(seen), "pending": pending}
    if progress.get('dropped_missing'):
        updated['dropped_missing'] = list(progress['dropped_missing'])
    window_start = scanned
    while window_start < end:
        window_end = min(window_start + LISTING_WINDOW, end)
        listing = _list_all(client, window_start, window_end)
        if listed is not None:
            listed.extend(listing)
        rows = sorted(({**row, "when": timestamp(row["date"])} for row in listing), key=lambda r: (r["when"], r["id"]))
        for row in rows:
            if row["when"] < scanned or (row["when"] == scanned and row["id"] in seen):
                continue
            sender = _address(row.get("from", ""))
            skip = subscription.get("exclude_automated", True) and not is_own(sender, mine) and AUTOMATED_SENDER.search(sender)
            if not skip:
                pending.setdefault(correspondent(row, mine), []).append(
                    {"id": row["id"], "when": row["when"].isoformat(), "from": sender, "subject": row.get("subject", "")})
            _advance(updated, row["when"], row["id"], scanned, seen)
            scanned, seen = timestamp(updated["scanned_until"]), set(updated["seen"])
        window_start = window_end
    return updated


# A dropped connection is retried; a timeout still splits the window (below).
# On 2026-10-20 one Gmail SSLError in the 13th listed week stopped a first init
# after 33 minutes, before any page was investigated.
TRANSIENT = (ssl.SSLError, ConnectionError, httpx.NetworkError, httpx.RemoteProtocolError)
LISTING_ATTEMPTS = 4
SERVER_ERRORS = {500, 502, 503, 504}


def error_status(error) -> int | None:
    """Gmail keeps HTTP status on resp; Graph puts it on the error itself."""
    status = getattr(error, 'status', None)
    if status is None:
        status = getattr(getattr(error, 'resp', None), 'status', None)
    if status is not None:
        return status
    match = re.search(r'\b(?:HTTP|HttpError) (50[0-9])\b', str(error))
    return int(match[1]) if match else None


def _listed(listing, start: datetime, end: datetime) -> list:
    """One window's listing, asked again after a connection or server error, with backoff."""
    for attempt in range(LISTING_ATTEMPTS):
        try:
            return listing(start.isoformat(), end.isoformat(), LISTING_LIMIT)
        except Exception as error:  # providers have distinct HTTP error types
            transient = isinstance(error, TRANSIENT) or error_status(error) in SERVER_ERRORS
            if not transient or attempt == LISTING_ATTEMPTS - 1 or 'timeout' in type(error).__name__.lower():
                raise
            time.sleep(2 ** (attempt + 1))


def _list_all(client, start: datetime, end: datetime, *, on_error=None) -> list:
    """Every mail in [start, end), however many there are.

    A full listing means there may be more, and nothing after it asks again: a
    week with 250 mails kept 200 and the scan moved on to the next week, so the
    other 50 were never read and nothing said so. Which 50 depends on the
    provider -- Outlook's cap keeps the oldest, Gmail's the newest -- so a cursor
    from the last row would still lose Gmail's. Halving the window until each
    half fits works for both.
    """
    listing = getattr(client, 'list_between_for_rem', client.list_between)
    try:
        rows = _listed(listing, start, end)
    except Exception as error:
        # A real all-history Outlook scan reached 2010 and lost its whole map
        # when a year-wide listing timed out. Smaller queries often succeed.
        # Auth and other errors still surface; a one-day timeout is incomplete.
        if 'timeout' not in type(error).__name__.lower():
            raise
        if end - start <= timedelta(days=1):
            if on_error is not None:
                on_error(start, end, error)
                return []
            raise
        middle = start + timedelta(seconds=(end - start).total_seconds() // 2)
        unique = {row['id']: row for row in _list_all(client, start, middle, on_error=on_error)
                  + _list_all(client, middle, end, on_error=on_error)}
        return list(unique.values())
    if len(rows) < LISTING_LIMIT:
        return rows
    # Whole seconds: Gmail's search takes epoch seconds, so a finer split asks the same question twice.
    middle = start + timedelta(seconds=(end - start).total_seconds() // 2)
    if middle <= start:
        raise RemError(f"The mailbox lists more than {LISTING_LIMIT} mails in the second at {start.isoformat()}; "
                        "the scan stopped there rather than skip any of them")
    unique = {row["id"]: row for row in _list_all(client, start, middle, on_error=on_error)
              + _list_all(client, middle, end, on_error=on_error)}
    return list(unique.values())


def _turns(pending: dict, max_items: int):
    """Whole correspondents in order of their first mail; the first one is sliced when
    it alone is more than a batch, so the largest correspondent cannot block the rest."""
    order = sorted(pending, key=lambda address: min(row["when"] for row in pending[address]))
    taken = 0
    for address in order:
        rows = sorted(pending[address], key=lambda row: (row["when"], row["id"]))
        if taken + len(rows) > max_items:
            if taken:
                return
            rows = rows[:max_items]
        taken += len(rows)
        yield address, rows
        if taken >= max_items:
            return


def _body(client, email_id: str) -> str | None:
    """The mail's text, or None when the mailbox says it no longer exists."""
    try:
        return read_mail(client.get_email_body, email_id)
    except MissingMail:
        return None


class MissingMail(RemError):
    """One provider-confirmed missing message or attachment, with its native ID."""

    def __init__(self, provider, identity, operation, status, error):
        super().__init__(f'{provider.title()} {operation} {identity} no longer exists: {error}')
        self.rem_provider, self.missing_id, self.operation = provider, identity, operation
        self.status = status


# A read answered 401 or 403 needs `co auth`, 408 timed out and 429 is throttling: those are
# the mailbox's state. Any other 4xx is the mailbox refusing this one request.
GONE, NOT_THIS_READ = (404, 410), (401, 403, 408, 429)
STEPS = {'message': 'reading message', 'attachments': 'listing the attachments of message'}


class RefusedMail(RemError):
    """One read the mailbox refused: that read's page or night item is set aside, never the round.

    2026-11-16: a citation that was no message id reached Graph as one, Graph answered
    HTTP 400, and the raw error left `co rem catchup` after 22 minutes with no totals
    and none of the stages after it. The message names the step and the status,
    because "Microsoft Graph API error (HTTP 400)" names neither the read nor the page."""

    def __init__(self, provider, identity, operation, status):
        super().__init__(f"{provider.title() or 'The mailbox'} refused {STEPS.get(operation, 'reading ' + operation)} "
                         f'{identity} (HTTP {status})')
        self.rem_provider, self.refused_id, self.operation = provider or None, identity, operation
        self.status = status


def missing_mail_path(root, provider, identity, operation='message'):
    key = hashlib.sha256(f'{operation}:{identity}'.encode()).hexdigest()
    return state_path(root, f'mail/dropped-missing/{provider}/{key}.json')


def read_mail(call, identity: str, *, provider: str = '', root: Path | None = None, operation: str = 'message'):
    """Read one piece of mail; only a provider's HTTP 404/410 means it is gone.

    Another 4xx that is not about authorization or throttling is this read refused
    (RefusedMail). Every other read error passes through unchanged, including through
    legacy parking handlers. Keep the missing ID separately from any retained original body.
    """
    from googleapiclient.errors import HttpError
    from ..provider_credentials import ProviderCredentialError
    from ..useful_tools.gmail_mailbox import MailboxError
    try:
        return call(identity)
    except Exception as error:  # This boundary covers one read, never a round.
        error.rem_read_failure = True
        status = error_status(error)
        if status is None and isinstance(error, MailboxError):
            match = re.search(r'\bHTTP (\d{3})\b', str(error))
            status = int(match[1]) if match else None
        if not isinstance(error, (HttpError, ProviderCredentialError, MailboxError)) or status is None:
            raise
        if 400 <= status < 500 and status not in GONE + NOT_THIS_READ:
            raise RefusedMail(provider or getattr(error, 'rem_provider', ''), identity, operation, status) from error
        if status not in GONE:
            raise
        missing = MissingMail(provider, identity, operation, status, error)
        if root is not None:
            write_json(missing_mail_path(root, provider, identity, operation), {
                'provider': provider, 'id': identity, 'operation': operation, 'status': status, 'reason': str(missing)})
        raise missing from error


def _consume(pending: dict, address: str, email_id: str) -> None:
    pending[address] = [row for row in pending[address] if row["id"] != email_id]
    if not pending[address]:
        del pending[address]


def _advance(updated: dict, when: datetime, email_id: str, scanned: datetime, seen: set) -> None:
    """Move the scan point; ids at its exact second are remembered, older ones dropped."""
    if when > scanned:
        updated["scanned_until"], updated["seen"] = when.isoformat(), [email_id]
    else:
        updated["seen"] = sorted(seen | {email_id})
