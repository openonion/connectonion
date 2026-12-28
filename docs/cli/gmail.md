# Gmail CLI (`co gmail`)

Send and read email from your Gmail account right in the terminal — the same
Gmail API access your agents get from the [Gmail tool](../useful_tools/gmail.md),
as a command.

## Quick Start

```bash
# Connect your Google account (one-time)
co auth google

# Check your inbox (the zero-arg default)
co gmail

# Read message #3 from the inbox list
co gmail read 3 --listing <listing-id>

# Create, review, and then explicitly send a draft
co gmail draft create alice@example.com "Hello" "Thanks for the meeting today!"
co gmail draft list               # choose the new draft's row from this listing
co gmail draft preview <draft-id>
co gmail draft review <draft-id> --json
co gmail draft send <draft-id> --confirm <review-token> --json
```

Use the row that matches your draft; `create` prints its full ID but does not
assign it row 1. You can use that ID directly instead of listing again.

## Setup

`co gmail` needs a connected Google account:

```bash
co auth google
```

This opens the Google OAuth flow and saves `GOOGLE_*` credentials (access
token, refresh token, scopes, email) to the selected env file: global
`~/.co/keys.env` by default. Use `co --env-file /absolute/project/.env auth google`
to select another file explicitly. Tokens auto-refresh — the access token is renewed at the
start of every command, so you authorize once. Draft creation and editing need
the `gmail.modify` scope; reconnect if an older token does not have it.

See [Google Integration](../integrations/google.md) for the requested scopes.

## Commands

### `co gmail` — Show the inbox

With no subcommand, prints your most recent emails. Same as `co gmail inbox`.

```bash
co gmail                 # 10 most recent
co gmail inbox -n 25     # last 25
co gmail inbox -u        # unread only
co gmail inbox --since 7d          # everything in the inbox from the last 7 days
co gmail inbox --since 7d -n 50    # the newest 50 of them
co gmail inbox --until 2026-12-01  # the 10 most recent before that date
```

With `--since` and no `-n`, the listing is the whole window, not the newest 10.
`-u` narrows a window too. Sent and archived mail is not in the inbox; search
for it: `co gmail search "newer_than:7d"`.
`-n` still caps it, keeping the newest. A numbered list holds 500 rows; a
bigger window is refused with the next step to take. With `--json`, the window
comes 500 per page: follow `data.next_cursor` with the same `--since` until it
is empty.

Every listing prints a `Listing:` token. A number requires that token, for
example `co gmail read 3 --listing <listing-id>`. Full IDs need no token.
Listings are frozen for 15 minutes and bound to the provider-confirmed account.
Opening another inbox, search, sent, or empty listing cannot change an earlier
row. Up to 128 listings are retained; expired, evicted, corrupt, or mismatched
listings fail with exit 1. Relist or use a full ID. Legacy last-listing caches
are ignored; bare numbers now fail instead of choosing an ambiguous message.

A green ● marks unread.

### `co gmail read <#>` — Read one email

```bash
co gmail read 3 --listing <listing-id>                    # by listing number
co gmail read 18f2c9d0a1b2c3d4     # by full message id
co gmail read 3 --listing <listing-id> --mark-read         # explicitly consume it
co gmail read 18f2c9d0a1b2c3d4 --thread                    # the whole conversation
```

Prints headers in a panel, with Cc and the attachment names when there are any,
and the body below it. Pictures the text itself shows, such as a signature's
logo, are not listed as attachments; `co gmail attachments` lists those too.
When there are files, the command that saves them is printed as a next step.

`--thread` shows the whole conversation, oldest first, each email with its own
headers and body. Unsent drafts in it are left out. With `--json` the emails are
in `data.items`, each with its files in `attachments` as a single read has them.
`--mark-read` marks every email shown.

Unread state is preserved by
default; `--mark-read` opts into changing it
with `gmail.modify` or the full-mail grant. A known read-only grant exits 1;
missing local scope metadata lets the provider decide. The command never
reports success when the requested mark-read action failed.

### `co gmail reply <#> <message>` — Reply

```bash
co gmail reply 18f2c9d0a1b2c3d4 "Sounds good, see you then."
cat reply.txt | co gmail reply 18f2c9d0a1b2c3d4 -
```

Threaded — the reply goes back on the original conversation. A message of `-`
reads the body from stdin.

```bash
co gmail reply 18f2c9d0a1b2c3d4 "Signed copy attached." --cc sam@example.com --attach signed.pdf
co gmail reply 18f2c9d0a1b2c3d4 "Thanks both" --all
co gmail reply 18f2c9d0a1b2c3d4 "Draft for review" --draft --attach signed.pdf
co gmail reply 18f2c9d0a1b2c3d4 "Good morning, here it is." --at +12h
```

- `--cc`, `--bcc` and `--attach/-a` (repeatable) work as on `co gmail send`, and
  the reply stays in its thread. A missing file exits `1` before anything is sent.
- `--all` also keeps the original To and Cc. Your own addresses are dropped, and
  so is anyone listed twice.
- `--draft` saves the reply unsent, in the same thread (threadId, `In-Reply-To`,
  `References`), and prints its draft id. Gmail saves the reply with all its
  attachments in one draft. If a local attachment fails validation, the command
  exits before creating the draft. `co gmail draft attach`, `review` and
  `send` then work on it, and it stays in the thread.
- `--at` sends the reply later, still in its thread; see
  [Scheduled send](#scheduled-send). It is refused together with `--draft`, since
  a draft waits for you to send it.

### `co gmail forward <#> <to> [message]` — Forward

```bash
co gmail forward 18f2c9d0a1b2c3d4 sam@example.com
co gmail forward 3 sam@example.com "For your review" --listing <listing-id>
co gmail forward 18f2c9d0a1b2c3d4 sam@example.com "With our quote" --cc lee@example.com --attach quote.pdf
co gmail forward 18f2c9d0a1b2c3d4 sam@example.com --draft
```

Sends the email on with your note above it, then the original's From, Date,
Subject, To and Cc, then its text, with HTML mail still formatted. A message of
`-` reads the note from stdin.

- Every attachment of the original goes along, embedded pictures and attached
  emails too, and the command names the files it sent. If they come to more than
  Gmail's 25 MB together with yours, it exits `1` and lists each file with its
  size; nothing is sent.
- `--attach/-a` adds your own files, `--cc` and `--bcc` work as on `co gmail send`.
- The subject gets one `Fwd:`, however often the email was forwarded before.
- The forward stays in the original's conversation in your mailbox.
- A signed or encrypted email goes along unchanged below your note, so its
  signature can still be checked.
- `--draft` saves it unsent for `co gmail draft attach`, `review` and `send`.

### `co gmail draft` — Build and review an unsent message

The draft workflow is the safe path when attachments or Drive files are
involved. Creating, attaching, removing, replacing, and previewing do not send
mail. `draft review` is the canonical final review; `preview` remains an
inspection command for existing callers. Send requires a token from that exact
review, or a real terminal's default-No confirmation. Piped `yes` cannot approve.

```bash
co gmail draft list
co gmail draft create alice@example.com "Report" "Please review."
co gmail draft list               # select the matching row before using a number
co gmail draft attach <draft-id> report.pdf
co gmail draft preview <draft-id>
co gmail draft review <draft-id> --json
co gmail draft send <draft-id> --confirm <review-token> --json
```

Draft numbers use `--listing <listing-id>` from `co gmail draft list` and
the same account/expiry rules as messages. Message tokens cannot resolve drafts.
A full Gmail draft ID works without a listing. Attachment numbers come from
`draft preview` and still refer to that draft's current attachment manifest.
Creating a draft prints its ID and does not change any frozen listing.
The ID-only cache lives in the global config directory's `gmail-listings/`;
it stores an account digest, not the account address or message contents.
Answering no, ending input, or interrupting the confirmation prompt keeps the
draft, exits 1, and prints its review command again.

Use local or Drive files without first copying Drive content to disk:

```bash
co gdrive list -n 20
co gmail draft attach <draft-id> 3 --drive --drive-listing <Drive-listing-id>          # attach Drive row 3 as bytes
co gmail draft attach <draft-id> 3 --drive --drive-listing <Drive-listing-id> --link   # append its Drive URL instead
co gmail draft remove <draft-id> 2
co gmail draft replace <draft-id> 1 corrected.pdf
co gmail draft replace <draft-id> 1 3 --drive --drive-listing <Drive-listing-id>
co gmail draft replace <draft-id> 1 <Drive-file-id> --drive --link
```

Google Docs, Sheets, Slides, and Drawings are exported with the same formats as
`co gdrive get`. A Drive link does not change the file's sharing permissions;
the recipient still needs access. The combined decoded attachment size must be
at most 25,000,000 bytes; final MIME must fit 35,000,000 bytes. These are decimal
MB, preserving the existing SDK constant. `review --json` includes the account,
From, To/Cc/Bcc, body and digest, draft/thread IDs, source manifest, per-file and
aggregate sizes, final MIME and base64 sizes, limits, warnings and review token.
The `items` field combines files first and managed links second. Legacy
`attachments` retains its file-only shape. Unknown link sizes are `null`.

Managed Drive records round-trip inside provider MIME; arbitrary body URLs never
become managed items. Links retain unchanged sharing and unverified recipient
access. Editing a managed link's text independently requires removing/replacing
that item. Ordinary edits change the review token. Source metadata is removed
from the outgoing message after it is included in the review hash.

Send re-fetches and rejects any changed token, then supplies the exact reviewed
MIME with the draft ID in one Gmail `drafts.send` request. A late provider edit
cannot substitute outgoing bytes, though consuming the draft can discard that
edit. Gmail provides no draft edit compare-and-swap; avoid concurrent edits.
Create/update preflight rejects invalid sources or oversized MIME before the
provider write. A lost provider update response may still mean the update
completed; inspect the draft before retrying.

A private account/draft-scoped send marker is persisted under the global
`gmail-send-attempts/` directory before submission. It stores hashes and receipt
IDs, never message content. On an ambiguous response, another send command
checks the deterministic Message-ID first. Gmail may rewrite that header, so
new attempts also carry `X-ConnectOnion-Send-Attempt` in the reviewed MIME. If
the Message-ID is missing, recovery inspects at most 100 sent-message metadata
records since five minutes before submission and requires exactly one matching
attempt header. A further result page, duplicate marker or missing match leaves
the result uncertain; it does not resend. Older attempt records without this
header remain guarded but cannot use the fallback. Do not remove that record to
force a retry. A confirmed receipt can be returned even after Gmail has removed
the draft. Explicit HTTP rejections allow a later deliberate attempt. This is a
local retry guard, not a Gmail exactly-once guarantee across other clients or
machines. Existing one-shot send/reply behavior remains separate.

The provider-preserved marker fallback shipped in `1.8.4a2` and is included in stable `1.8.4`,
tracked in #1460. Preview `1.8.4a1` itself still uses only
Message-ID lookup. The live acceptance script checks provider-stored content
and reports whether the inbox label was observed separately; mailbox routing
does not change the send receipt, and this is not independent SMTP delivery proof.

### `co gmail send <to> <subject> <message>` — Send immediately

```bash
co gmail send alice@example.com "Report" "See notes below."
co gmail send alice@example.com "Report" - < body.txt
co gmail send a@x.com,b@y.com "Update" "Shipping today" --cc lead@x.com
co gmail send alice@example.com "Report" "Attached" -a report.pdf -a chart.csv
```

Recipients are comma-separated. `--cc` and `--bcc` take the same form. A
message of `-` reads the body from stdin. Repeat `-a`/`--attach` to attach
several files; their combined size must be at most 25 MB. Because the human
operator explicitly chooses these paths, the CLI may attach a file outside the
current project. Agent-facing `Gmail()` tools remain limited to project files.

`--draft` saves the email, with its files, as a Gmail draft and prints the draft
id instead of sending. It cannot be combined with `--at`.

This command sends immediately and exists for backward compatibility and
automation. Use `co gmail draft` when a human should inspect recipients, body,
and the attachment manifest before delivery.

### `co gmail sent` — Recently sent

```bash
co gmail sent
co gmail sent -n 25
```

Read-only listing of who each message went to, with full message IDs and its own frozen listing token.
Read a sent message directly by ID, or use its row with that token. Older inbox
and search listings retain their original rows.

### `co gmail search <query>` — Search

Takes full Gmail query syntax, not just plain words:

```bash
co gmail search "invoice"
co gmail search "from:alice@example.com is:unread"
co gmail search "subject:meeting after:2026/07/01" -n 25
```

Search results use the same full-ID and `--listing` rules as the inbox.

### `co gmail contact` — Google contacts (experimental)

Experimental. For problems, write to aaron@openonion.ai or open a
[GitHub issue](https://github.com/openonion/connectonion/issues).
The same three verbs as `co outlook contact`:

```bash
co gmail contact list -n 50              # saved contacts
co gmail contact search nadia            # saved contacts, then people you wrote to
co gmail contact add "Nadia Marsh" marsh@example.com
```

Most people keep few saved contacts, but Gmail remembers everyone they wrote to
as an "other contact". `search` looks in both and shows which one each row
came from (`"source": "saved"` or `"other"` with `--json`). `add` leaves an
address that is already a saved contact as it is, so running it twice never
makes a duplicate.

`list` and `search` need the `contacts` or `contacts.readonly` permission,
`search` reads other contacts only when `contacts.other.readonly` was granted,
and `add` needs `contacts`. A login without them says so and names
`co auth google` to grant them.

### Labels, moving and the trash

```bash
co gmail label create Receipts              # a new label
co gmail label create Work/2026             # 2026, nested under Work
co gmail label rename Receipts Invoices
co gmail label delete Invoices              # the label goes, its mail stays
co gmail move <message-id> --to Work/2026   # into that label and out of the inbox
co gmail move <message-id> --to inbox       # back from a label, archive, spam or trash
co gmail trash <message-id>                 # Gmail empties the trash after 30 days
```

Gmail has labels where other mail programs have folders. `move` adds the label
and takes the message out of the inbox; other labels on it stay. A label that
does not exist is refused, and the error prints the `label create` command.

`create` and `rename` refuse a name that is already there; Gmail ignores case.
Renaming Work also renames the labels nested under it, so Work/2026 becomes
Clients/2026. `delete` removes only the label you name. Inbox, Sent and the
other labels Gmail made cannot be renamed or deleted.

There is no command that deletes a message for good. `trash` prints the
`move ... --to inbox` command that brings the message back. All of these take
`--json`, and `move` and `trash` take a row number with `--listing`.

## Scheduled send

```bash
co gmail send alice@example.com "Quote" "Attached." --attach quote.pdf --at +12h
co gmail send alice@example.com "Morning" "See you at 10." --at 2026-12-23T22:00:00Z
co gmail reply <message-id> "On it" --at +30m      # goes out in the same thread
co gmail scheduled              # what is waiting, with its id and state
co gmail cancel <id>            # take one back before it goes
```

Gmail's API has no scheduled send, so `--at` does not hand the message to
Gmail. co builds the message at once (attachments are read and checked then)
and keeps it in `~/.co/gmail-scheduled/`, readable only by you. A background
sender on this computer sends it when it is due and exits when nothing is left.

- **The computer is asleep or off at that time:** the email goes out the next
  time the sender runs, late. After a restart nothing runs until you use
  `co gmail scheduled` (or schedule another), which starts the sender again.
- **Gmail is signed in as another account by then:** it is not sent, and
  `co gmail scheduled` says so.
- **This computer is offline, or signed out of Google:** the email waits and is
  tried again every minute, so it goes out late, once Gmail can be reached.
- **Gmail refuses the send** (quota, rate limit): it is retried, up to five
  tries, then shown as not sent with the reason.
- **The sender stopped in the middle of a send, or Gmail's answer was lost** (a
  timeout, a dropped connection, a server error): the email is shown as "may
  have been sent" and is never sent a second time. Check `co gmail sent`.

`--at` takes `+30m`, `+2h`, or a UTC ISO time with a zone, like Outlook's.
A reply is written when you schedule it: its recipients and subject are those of
the email as it was then.

## Piping

### Structured pages and mailbox actions (1.8.4 candidate)

```bash
co gmail inbox --json
co gmail search "in:sent" -n 25 --json
co gmail search "in:sent" -n 25 --cursor <next-cursor> --json
co gmail read <message-id> --json
co gmail draft list --json
co gmail draft preview <draft-id> --json
co gmail mark <message-id> --read
co gmail mark <message-id> --unread
co gmail archive <message-id>
co gmail star <message-id> --remove
co gmail label list --json
co gmail label add <message-id> <label-name-or-id>
co gmail label remove <message-id> <label-name-or-id>
co gmail label create <name>
co gmail label rename <label-name-or-id> <new-name>
co gmail label delete <label-name-or-id>
co gmail move <message-id> --to <label-name-or-id>
co gmail move <message-id> --to inbox
co gmail trash <message-id>
co gmail attachments <message-id> --json
co gmail download <message-id> --all --to ~/Downloads --json
co gmail download <message-id> --attachment <attachment-id> --to ~/Downloads --json
co gmail unanswered --within-days 30 --last 20 --json
```

Every new mailbox command supports `--json`, as do inbox, sent, search, read,
draft list, preview, review and send. `co gmail --json` is the default inbox. JSON uses
one schema-1 envelope: `provider`, `account`, `operation`, `status`, `complete`,
`data`, `error`, `next_command`. It prints no prompts or extra stdout text.
New commands put human hints on stderr. Operational/partial failures exit 1;
invalid flags and missing arguments exit 2. A read with `--mark-read` fails when
that mutation fails. Unknown scope metadata lets the provider decide.

`data.next_cursor` continues the same account/query/filter/limit for 15 minutes.
`data.truncated` reports more candidate pages; `complete` means this requested
page or operation completed, not that the entire mailbox was fetched. Messages
and drafts allow 1–500 items; unanswered scans 1–100 threads per page and can
return fewer matches. Provider counts are estimates. Unanswered's estimate is
explicitly for candidate threads. Live pages may repeat/omit rows if mail changes.
Human listings also report whether more provider results exist.

Unanswered selects the latest non-draft message by provider timestamp, checks
that it is incoming and within the selected window, and includes conversations
you started. Exact normalized mailbox identity and provider SENT evidence avoid
substring matches and guessed aliases. `--exclude-automated` is optional and
filters Auto-Submitted and bulk/list/junk headers. Sender names such as support,
billing and invoice are not automatically filtered.

Incoming attachments include nested named files and explicitly inline parts.
Provider attachment IDs and `part:<partId>` inline identifiers are stable within
the message. Attached-message bytes are downloaded as one file; nested children
are also listed when the provider supplies them as MIME parts. Downloads require
an existing destination directory and exactly one selector: `--all` or
`--attachment ID`. Names are sanitized; collisions gain suffixes. Existing files
and symlinks are never overwritten. Private temporary files become visible only
after base64 and size checks pass. Limits: 25 MB/file, 100 MB/invocation,
100 attachments, MIME depth 30/1,000 nodes, and 40 MB per streamed API response.
Filesystems without atomic hard-link placement report a failure. Partial results
retain completed files and include each path, hash or error; inspect before retry.

Actions need `gmail.modify` or the full-mail grant. Read/list/download operations
need Gmail read access. No automatic reply or Drive sharing is
added. [DD-068](../design-decisions/068-gmail-mailbox-pages-and-downloads.md)
records the transport and pagination decisions.

### Human output

In a terminal you get a Rich table with truncated columns. When output is
piped, you get the plain listing with **full message ids** instead, so scripts
and agents never receive a truncated value:

```bash
co gmail inbox -n 50 | grep "ID:"
co gmail draft list | cat
co gmail draft preview <draft-id> | cat
```

The plain piped forms keep the literal next-command tip, including after
failures, so the recovery step remains visible to scripts and agents.

## Using it from an agent

The CLI wraps the same `Gmail` tool your agents use:

```python
from connectonion import Agent, Gmail

agent = Agent("assistant", tools=[Gmail()])
agent.input("Any unread mail from Alice?")
```

Or call it directly:

```python
gmail = Gmail()
gmail.list_inbox(last=10, unread=True)
gmail.list_search("from:alice@example.com")
gmail.send("alice@example.com", "Report", "See attached.")

draft = gmail.create_draft("alice@example.com", "Report", "Please review.")
gmail.add_draft_attachment(draft["id"], "report.pdf")
gmail.get_draft(draft["id"])
```

## Troubleshooting

| Exit / result | Recovery command |
|---|---|
| 0, inbox or search result | `co gmail read <full-message-id>` |
| 1, missing permission | `co auth google` |
| 1, unknown message number or unreadable numbering cache | `co gmail inbox` |
| 1, send/reply connection failure | `co gmail sent` |
| 1, declined or stale draft confirmation | `co gmail draft review <draft-id> --json` |
| 1, uncertain draft send | `co gmail sent --json` |
| 2, missing read argument | `co gmail read --help` |

Read the printed cause and next command even when piping output: a failed
Google request says both on stderr. Provider error bodies are omitted. A limit
Google applied, full storage, a service that is switched off and an item this
account may not open are each named, since signing in again fixes none of them.
A connection failure after sending can mean the response
was lost after delivery: inspect sent mail before repeating the send or reply.

- **"Google account not connected"** → run `co auth google`.
- **Missing Gmail scopes** → run `co auth google` again to re-consent.
- **Unavailable draft listing** → run
  `co gmail draft list` and use its full ID or its number with `--listing`.
- **`Draft has no attachment #N`** → run `co gmail draft preview <draft>` and
  use the current manifest number.
- **A Drive link opens as access denied for the recipient** → change sharing in
  Drive yourself, or attach the file bytes with `--drive` instead of `--link`.
- **Unavailable message listing** → relist with `co gmail inbox`, then use a
  full ID or the new token. An account mismatch cannot fall back to another list.
- **An intentional project account is no longer selected** → use
  `co --env-file /absolute/project/.env gmail inbox`. The 1.8.4 implementation
  defaults to global settings; see [environment migration](environment.md).

## See also

- [`co outlook`](outlook.md) — same surface for an Outlook mailbox
- [`co email`](email.md) — your agent's own address, no OAuth needed
- [Gmail tool](../useful_tools/gmail.md) — the full method list for agents
