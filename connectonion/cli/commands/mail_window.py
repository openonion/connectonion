"""A date window and a machine-readable listing, shared by the mail CLIs.

`-n <count>` is the only way to say "how much mail" and it is the wrong unit
for every sweep: a census, a backfill, a weekly digest all want "between these
two dates". Asking for a count and discarding the surplus fetched 1851 messages
to read a 150-day window on a real mailbox.

Both providers already answer the right question -- `Outlook.list_between` and
`Gmail.list_between` were written for co rem sources -- so this only wires
that up and prints it in a shape a caller can parse.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from rich.console import Console

console = Console()
errors = Console(stderr=True)

WINDOW = re.compile(r"(\d+)\s*([dwmy])", re.IGNORECASE)
WINDOW_DAYS = {"d": 1, "w": 7, "m": 30, "y": 365}
# What the providers return and a caller can rely on. Anything else a provider
# happens to include rides along; these are the ones that are always there.
LISTING_FIELDS = ("id", "from", "from_name", "to", "date", "subject", "unread",
                  "internetMessageId", "webLink", "parentFolderId", "hasAttachments", "folderPath")


def parse_since(value: str) -> datetime:
    """`30d`, `2w`, `6m`, `1y`, or an ISO date. Returns an aware UTC datetime."""
    text = (value or "").strip()
    match = WINDOW.fullmatch(text)
    if match:
        days = int(match.group(1)) * WINDOW_DAYS[match.group(2).lower()]
        if days < 1:
            raise ValueError("A window has to be at least one day")
        return datetime.now(timezone.utc) - timedelta(days=days)
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(
            f"Cannot read {value!r} as a date. Use 30d, 2w, 6m, 1y, or 2026-06-01."
        ) from None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def parse_until(value: str | None) -> datetime:
    return parse_since(value) if value else datetime.now(timezone.utc)


# One provider call never asks for more than this. A call that comes back with
# exactly this many has had to choose, so its span is split and asked again.
CHUNK = 200
WEEK = timedelta(days=7)
# Where a window with only an end begins: older than any mailbox.
BEGINNING = datetime(2000, 1, 1, tzinfo=timezone.utc)
# How many rows a numbered listing can hold: a listing file keeps at most 500
# ids, so `co gmail read 501` could never resolve. `--json` has no such limit.
NUMBERED_ROWS = 500


def window_listing(client, since: str | None, until: str | None, last: int | None = None,
                   *, warn: bool = True, **where) -> list:
    """Messages in the window, oldest first: all of them, or the newest `last`.

    `where` narrows what counts (`inbox=True, unread=True`) and goes to the
    provider as it is; without it a window covers the whole mailbox.

    `last=None` is the whole window. That is what `--since` has always promised
    ("everything in a window"), and what it did not do: `-n` defaulted to 10
    and kept applying, so `co gmail inbox --since 7d` printed ten mails (#4048).
    A count is still honoured when the caller gives one.

    Walked **backwards**, from the recent edge towards `since`. A cap has to
    fall on one end or the other, and which end is not a detail: asked for the
    last 30 days of a busy mailbox, walking forwards filled up inside the first
    week and returned mail from a month ago while every message since was never
    fetched. `--since 1d` came back with yesterday and nothing from today.
    Whoever asks for a window wants what happened in it, and the recent end is
    what they mean by that. So a cap drops the oldest, and
    `window_was_truncated` says out loud that it did.

    "Whole" has to be whole: a provider call answers at most `CHUNK`, and a
    week with more mail than that used to come back as its newest `CHUNK` while
    the walk moved on to the week before. A full answer now means "there is
    more here than was returned", so its span is split in two and each half is
    asked again, newer half first, until every answer fits.
    """
    start, end = parse_since(since) if since else BEGINNING, parse_until(until)
    if start >= end:
        raise ValueError("--since has to be earlier than --until")
    if last is not None and last < 1:
        raise ValueError("-n has to be at least 1")
    rows, more = [], False
    # Spans still to ask, newest on top. A week at a time: the providers cap one
    # response, and a busy month would silently come back truncated if it were
    # asked for in a single call. A sliver is not a window: `--since 21d` puts
    # `start` a few hundred microseconds before the third boundary, and asking a
    # provider for that is a round trip that can only come back empty.
    # `--until` alone has no start to walk back to, so its span is asked whole.
    step = WEEK if since else end - start
    cursor, pending = end, []
    while last is None or len(rows) < last:
        if pending:
            low, high = pending.pop()
        elif (cursor - start).total_seconds() >= 1:
            low, high = max(cursor - step, start), cursor
            cursor = low
        else:
            break
        ask = CHUNK if last is None else min(CHUNK, last - len(rows))
        got = _between(client, low, high, ask, where)
        if len(got) < ask:
            rows += got
            continue
        if last is not None and ask == last - len(rows):
            # The newest `ask` of this span are exactly the rows still wanted:
            # every span after it is older. Whether more exists is unknown.
            rows += got
            more = True
            break
        # A full answer kept only `ask` of a larger number. Ask each half again.
        half = (high - low) / 2
        if half.total_seconds() < 1:
            # More than CHUNK messages inside two seconds: keep what came back
            # and say so rather than splitting forever.
            rows += got
            more = True
            continue
        pending += [(low, low + half), (low + half, high)]
    rows.sort(key=lambda row: str(row.get("date", "")))
    if warn and since:
        window_was_truncated(more, last)
    return rows


def _between(client, start, end, count: int, where: dict) -> list:
    """One chunk, keeping the newest when the provider has to choose.

    Gmail's search is newest-first already; Outlook's listing takes an explicit
    flag and older callers of it do not pass one, so this asks only where asking
    is understood rather than making every provider grow a parameter.
    """
    try:
        return client.list_between(start.isoformat(), end.isoformat(), count,
                                   newest_first=True, **where) or []
    except TypeError:
        return client.list_between(start.isoformat(), end.isoformat(), count, **where) or []


def numbered_window(client, since: str | None, until: str | None, last: int | None, **where) -> list:
    """A window for a numbered table, which holds at most `NUMBERED_ROWS`.

    Asking for one row more than fits is how this finds out the window is too
    big without fetching all of it first; a year of a busy mailbox is
    thousands of header reads only to be refused.
    """
    if last is not None:
        return window_listing(client, since, until, last, **where)
    rows = window_listing(client, since, until, NUMBERED_ROWS + 1, warn=False, **where)
    if len(rows) > NUMBERED_ROWS:
        raise ValueError(
            f"More than {NUMBERED_ROWS} emails in this window; a numbered list holds "
            f"{NUMBERED_ROWS}. Use --json for all of them, -n {NUMBERED_ROWS} for the "
            f"newest {NUMBERED_ROWS}, or a shorter --since.")
    return rows


def window_was_truncated(truncated: bool, last: int | None) -> None:
    """Say that a window came back incomplete, on stderr.

    stderr so that `--json` stays exactly one array on stdout and a caller
    parsing it is unaffected — but a person, and anything that reads stderr,
    finds out. A count that silently means "some of them" is the thing this
    module was written to stop.
    """
    if not truncated:
        return
    if last is None:
        errors.print(
            f"[yellow]More than {CHUNK} emails arrived within two seconds; some of them "
            f"are missing. Next: list a narrower window with --since and --until[/yellow]")
        return
    errors.print(
        f"[yellow]Showing the {last} most recent in this window; there may be more. "
        f"Next: drop -n for the whole window[/yellow]")


def print_json_listing(emails: list) -> None:
    """One array, the provider's own values, nothing reformatted for a screen."""
    console.print_json(json.dumps(
        [{field: email.get(field) for field in LISTING_FIELDS if field in email}
         for email in emails], ensure_ascii=False))
