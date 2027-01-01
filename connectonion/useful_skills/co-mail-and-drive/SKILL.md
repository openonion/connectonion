---
name: co-mail-and-drive
description: Read and send mail from the user's own Gmail or Outlook account, safely stage Gmail draft attachments, send from the agent's own address, manage Gmail and Outlook contacts and the Outlook calendar, and work with Google Drive and OneDrive files — with `co gmail`, `co outlook`, `co email`, `co gdrive`, and `co onedrive`. Use when the user asks about their inbox, an email or draft they want to prepare, an attachment, a contact, a meeting on their Outlook calendar, or a file in Drive or OneDrive.
---

## Environment selection in the 1.8.4 implementation

Global `keys.env` is the default for every setting and account. To use a project
file, put `--env-file` before the command: `co --env-file /absolute/path/.env gmail
inbox`. Auth and refresh use that selected file. No project env loads implicitly;
process overrides remain explicit and provider fields are kept as whole records.
`co env` (same selector) shows which file is in use, what it holds and which
values the shell overrides — run it first when a command says "not connected in
<file>". See `docs/cli/environment.md` for migration and error recovery.


# co gmail / co outlook / co email / co gdrive

The user's own mail and files, from the shell. One authorization, then plain commands.

**Read the output, not just the exit code.** All four surfaces — `co gmail`,
`co outlook`, `co email` and `co gdrive` — exit `1` when they fail (#1012 fixed
the `co email` exception). The output still carries the recovery step; read it.

## First: which mailbox does the user mean?

| Command | Whose mailbox | Ask for it when |
|---|---|---|
| `co gmail` | the user's **personal Gmail** | "my email", "my inbox", "reply to Bob" |
| `co outlook` | the user's **personal Outlook** | same, on the Microsoft account |
| `co email` | the **agent's own** address (`*@mail.openonion.ai`) | "send from the agent", "what did the agent receive" |
| `co gdrive` | the user's **Google Drive** | "my files", "that doc" |
| `co onedrive` | the user's **own OneDrive**, or a **OneDrive / SharePoint folder shared by link** | "my OneDrive", "put this PDF in the folder they sent", "what is in that SharePoint link" |
| `co outlook calendar` | the user's **Outlook calendar** | "my meetings", "am I free", "book a Teams call" (Google: `co gcalendar`) |

When both mail accounts are connected and the request is ambiguous, ask which one
rather than guessing. Sending from the wrong identity is not undoable.

## Read mail

```bash
co gmail                     # bare command = inbox, 10 most recent
co gmail inbox -n 25 -u      # last 25, unread only
co gmail inbox --since 7d    # the whole window; add -n to keep only the newest N
co gmail read 3 --listing <listing-id>              # token from the displayed listing
co gmail read <message-id> --thread                 # the whole conversation, oldest first
co gmail search "from:alice@example.com is:unread"   # -n to widen
co gmail sent -n 20
```

`co outlook` takes the same shape, and adds `download`, `attachments`, `drafts`, `send-draft`, `delete-draft`, `scheduled`, `cancel`, `contact`:

```bash
co outlook                   # bare command = inbox
co outlook inbox -n 25 -u
co outlook folders --mailbox quotes@example.com --json
co outlook inbox --mailbox quotes@example.com --folder "Inbox/Quotes" --since 1d --json
co outlook read ID --mailbox quotes@example.com --json
co outlook download ID --mailbox quotes@example.com --dir ./samples
co outlook read 3 --listing <listing-id>            # same token rule as Gmail
co outlook read ID --thread                         # the whole conversation, oldest first, sent mail included
co outlook attachments ID                           # names and sizes; co outlook download saves them
co outlook search "invoice" -n 20
co outlook search "invoice" --folder Inbox/Quotes --unread --json
co outlook sent -n 20
```

Organise Outlook mail and its folders (own mailbox only; `mark`, `archive`, `move` and `trash` also take a row number with `--listing`):

```bash
co outlook mark <message-id> --read                 # or --unread
co outlook archive <message-id>
co outlook move <message-id> --to Inbox/Quotes      # a path from co outlook folders
co outlook trash <message-id>                       # to Deleted Items, never erased
co outlook move <message-id> --to inbox             # back; use the ID that archive or trash printed
co outlook folder create Inbox/Quotes               # the folder above must exist
co outlook folder rename Inbox/Quotes "Quotes 2026"
co outlook folder delete "Inbox/Quotes 2026"        # the folder and its mail go to Deleted Items
```

A second Microsoft account (another tenant) sits beside the default one:

```bash
co auth microsoft --add                          # keeps the current default
co outlook accounts                              # * marks the default
co outlook --account sam@partner.example inbox   # --account goes before the command
co outlook accounts default sam@partner.example
co outlook accounts remove sam@partner.example
```

Outlook as an inbox, like `co telegram listen`: one JSON line per new email, read-only in Outlook.

```bash
co outlook listen                                  # background; CO_OUTLOOK_MAILBOX=quotes@example.com for a shared box
co outlook receive -t 60                           # next email as JSON; exit 124 if none
co outlook reply ID "Thanks, quote attached"       # also marks the listened email done
co outlook done ID                                 # handled without a reply
co outlook ls                                      # queued, not taken
co outlook log --since 7d
co outlook check
```

`CO_OUTLOOK_FROM=a@x.com,b@y.com` keeps only those senders and then also reads Junk Email.

Shared Outlook reads need delegated folder access and `co auth microsoft --read-only`.
Use the same mailbox on each call. Any `--since` window, in Gmail or Outlook, is the
whole window unless you pass `-n`. Keep the last successful `--until` for the next `--since` and deduplicate
by immutable ID. Never advance a checkpoint on errors.

The user's own OneDrive, by path as they see it (quote spaces; `/` is the top):

```bash
co onedrive ls "Documents/2026"                          # first column is the path the next command takes; --json
co onedrive search "Q3 report"                           # by name and content, prints paths; --json
co onedrive get "Documents/2026/report.pdf" --to ~/Downloads
co onedrive put report.pdf --in Documents/2026           # refuses a taken name without --replace
co onedrive mkdir Documents/2026/Invoices                # one level; refuses a taken name
co onedrive mv Documents/draft.pdf --to Archive --name final.pdf   # takes on the new folder's sharing
co onedrive rm Documents/old.pdf                         # recycle bin, recoverable
co onedrive put signed.pdf --to <share-link>             # a folder somebody shared by link; ls and get take a link too
```

`put --in`, `mkdir`, `mv` and `rm` need write access the normal sign-in leaves out: the user runs
`co auth microsoft --excel` once.

Drive beyond one page, by type, folder or owner, with checksums; and who can open a file:

```bash
co gdrive list --all --type pdf --in <folder-id> --mine --json   # md5/sha256 on every line
co gdrive verify ./exports/*.pdf --in <folder-id>                # on_drive, differs or missing
co gdrive access <file-id>                                       # who can open it
co gdrive share <file-id> sam@example.com --role reader          # changes access; asks Drive to email them
co gdrive unshare <file-id> sam@example.com                      # takes that access back
co gdrive mkdir "Client films" --in <folder-id>                  # prints the new id
co gdrive mv <file-id> --to <folder-id> --name new.pdf           # move, rename, or both; takes on the folder's sharing
```

Gmail search takes full Gmail query syntax (`from:`, `subject:`, `after:2026/07/01`,
`is:unread`). Outlook search is plain text over sender, subject and body.

`co gmail read` preserves unread state by default. `co gmail read 3 --listing <listing-id> --mark-read`
requires `gmail.modify` or the full-mail grant. A known read-only grant exits
1; unknown local scope metadata lets the provider decide. Read the output and
do not describe a failed mark-read action as completed.

## Send and reply

For Gmail attachments, or whenever a person should review the final message,
use the provider-native draft workflow. Only the last command can send, and it
requires either a current review token or a real terminal's default-No confirmation:

| Intent | Command |
|---|---|
| List and number drafts | `co gmail draft list` |
| Create an unsent draft | `co gmail draft create <to> <subject> <message>` |
| Stage a local file | `co gmail draft attach <draft> <path>` |
| Stage a Drive file | `co gmail draft attach <draft> <file> --drive` |
| Append a Drive URL | `co gmail draft attach <draft> <file> --drive --link` |
| Remove a staged file | `co gmail draft remove <draft> <attachment#>` |
| Replace a staged file | `co gmail draft replace <draft> <attachment#> <source> [--drive]` |
| Inspect recipients, body, and manifest | `co gmail draft preview <draft>` |
| Review exact content and obtain a token | `co gmail draft review <draft> --json` |
| Send that approved content | `co gmail draft send <draft> --confirm <review-token> --json` |

```bash
co gmail draft list
co gmail draft create bob@example.com "Subject" "Body text"
co gmail draft list           # create prints an ID; it does not assign row 1
co gmail draft attach <draft-id> report.pdf
co gdrive list
co gmail draft attach <draft-id> 3 --drive --drive-listing <Drive-listing-id>
co gmail draft attach <draft-id> 3 --drive --drive-listing <Drive-listing-id> --link
co gmail draft remove <draft-id> 2
co gmail draft replace <draft-id> 1 corrected.pdf
co gmail draft preview <draft-id>
co gmail draft review <draft-id> --json
co gmail draft send <draft-id> --confirm <review-token> --json
```

`draft create`, `attach`, `remove`, `replace`, `preview`, and `review` never
send. Show the review to the user before sending. `--confirm` binds approval to
the account, draft, thread and current MIME content; it is not a blanket `--yes`.
Without a token, send requires a real terminal and defaults to No. Piped input
cannot approve. Declining, EOF or interruption leaves the draft intact, exits
1, and prints the review command. A stale token requires a new review.

Send submits the reviewed MIME in the same request that consumes the draft.
A concurrent Gmail edit cannot substitute different outgoing content, but may
be discarded when Gmail consumes that draft. Avoid editing it during send.
An uncertain result is recorded before submission; repeat attempts inspect a
unique Message-ID in sent mail and never blindly submit again. Keep the global
`gmail-send-attempts/` records when investigating an uncertain result.

Outlook inbox/search row numbers follow the same rule (`--listing`, 15
minutes, same account); `co outlook cancel` numbers still come from the last
`co outlook scheduled`.

Gmail message and draft row numbers require `--listing <listing-id>` from
the corresponding listing. Tokens bind to the provider-confirmed account and
expire after 15 minutes; only the newest 128 are retained. Full IDs work without
tokens. Other listings never retarget an older row. Bare numbers and legacy
last-listing caches are rejected. Attachment numbers come from the current
`draft preview`; Drive file numbers require `--drive-listing <Drive-listing-id>` when passed to
Gmail attach/replace, or `--listing <listing-id>` with Drive get/info/rm.
After creating a draft, prefer its printed full ID.

`--drive` attaches bytes without making a local copy. Native Docs, Sheets,
Slides, and Drawings are exported using the same formats as `co gdrive get`.
`--drive --link` appends the web URL but does not grant the recipient access or
change Drive sharing. Managed link source records live inside the Gmail draft,
survive restart, and are stripped from outgoing MIME. Ordinary body URLs are
never managed items. `co gmail draft replace <draft> <item#> <Drive-file-id>
--drive --link` can replace a file or link in one update. Preview/review numbers
cover files first, then links; use the current manifest after every edit.
Review shows source, export type, byte count, link access warnings, and duplicate
names. Unknown Drive sizes remain unknown. The limits are 25,000,000 decoded
file bytes and 35,000,000 final MIME bytes (decimal MB).

Each success and guarded failure prints a literal next command. Read it even
when output is piped; it is part of the CLI contract.

```bash
co gmail send bob@example.com "Subject" "Body text"
co gmail reply 18f2c9d0a1b2c3d4 "Sounds good, see you then."
co gmail reply 18f2c9d0a1b2c3d4 "Signed copy attached." --cc sam@example.com --attach signed.pdf
co gmail reply 18f2c9d0a1b2c3d4 "Draft for review" --draft   # unsent, in the thread
co gmail reply 18f2c9d0a1b2c3d4 "On it" --at +30m            # later, in the thread
co gmail send bob@example.com "Quote" "Attached." --attach quote.pdf --draft   # unsent
co gmail forward 18f2c9d0a1b2c3d4 sam@example.com "For your review"   # every attachment goes along
co gmail send bob@example.com "Report" - < body.md      # '-' body reads stdin
co gmail send bob@example.com "Invoice" "Attached." --cc a@x.com --attach invoice.pdf
```

`--cc`, `--bcc` and `--attach/-a` (repeatable) work on `co gmail send`, `co gmail reply`
and `co outlook send`. `co gmail reply --all` keeps everyone on the original, and
`--draft` saves a reply (in its thread) or a new email unsent for `draft review` / `send`.
`--at +2h` (or a UTC ISO time) on `send` or `reply` schedules it; with `--draft` it is refused. Gmail itself has no
scheduled send, so this computer holds the message and sends it: if the computer is asleep
at that time it goes out late. `co gmail scheduled` lists what is waiting (and restarts the
sender after a reboot); `co gmail cancel <id>` takes one back. Attachments are checked before the send: a missing file or a set
over the size limit (25MB for Gmail and Outlook) exits `1` without sending.

To pass an email on, use `co gmail forward ID TO [NOTE]` or `co outlook forward ID TO [NOTE]`,
never a fresh `send` with its text pasted in: forward carries the original's headers, formatting
and every attachment. Both take `--listing`, `--cc`, `--bcc`, `--attach` (added beside the
original's files) and `--draft`. If the files are too large, nothing is sent and the error lists
them. Before forwarding, check that everything in the email and its files is meant for the new reader:

```bash
co outlook forward 3 sam@example.com "For your review" --listing <listing-id>
co outlook forward 3 sam@example.com "For your review" --listing <listing-id> --draft
```

`co outlook reply` takes `--cc` / `--bcc` too, and the reply stays in its thread —
before 1.8.4b1 copying a third person meant a fresh `send` with "RE:" in the
subject, which the recipient saw as a new conversation:

```bash
co outlook reply 3 "Looping in Sam" --listing <listing-id> --cc sam@example.com
```

A plain reply reaches only the sender. On a thread with several people, answer
them all with `--all` — never a fresh `send` with "Re:", which starts a new thread:

```bash
co outlook reply 3 "Thanks both" --listing <listing-id> --all
```

Outlook additionally schedules. A scheduled send or reply ends with the cancel
path; run it as printed rather than looking for a separate command:

```bash
co outlook send bob@example.com "Nudge" "Following up" --at +2h    # +30m, +2h, or 2026-07-06T15:30:00Z
co outlook reply 3 "On it" --listing <listing-id> --at +30m
co outlook scheduled          # what is queued, numbered
co outlook cancel 1           # pull one back before it goes
```

When the user wants to finish an email themselves ("draft it, I'll send it"),
save it to their Outlook Drafts instead of sending. `--draft` takes the same
`--cc`, `--bcc` and `--attach`; a reply draft stays in its thread. It prints a
link that opens the draft in Outlook. Nothing is sent, and `--draft` with `--at`
is refused:

```bash
co outlook send bob@example.com "Intro" "Body for them to edit" --draft
co outlook reply 3 "Draft reply" --listing <listing-id> --draft
co outlook drafts             # unsent drafts, newest first, numbered, each with its link
co outlook send-draft 1                # send it as it now reads in Outlook
co outlook send-draft 1 --at +2h       # or schedule it; then it shows in co outlook scheduled
co outlook delete-draft 2              # refuses anything that is not a draft
```

Send a draft only after the user has said to; they usually edit it first.

Outlook can also save an email's attachments: `co outlook download 3 --listing <listing-id> --to ~/Downloads`.

## Gmail mailbox actions and incoming attachments (1.8.4 candidate)

```bash
co gmail mark <message-id> --read
co gmail mark <message-id> --unread
co gmail archive <message-id>
co gmail star <message-id>
co gmail star <message-id> --remove
co gmail label list --json
co gmail label add <message-id> <label-name-or-id>
co gmail label remove <message-id> <label-name-or-id>
co gmail label create Work/2026                 # nested under Work; a taken name is refused
co gmail label rename Receipts Invoices         # labels nested under it move along
co gmail label delete Invoices                  # its mail stays
co gmail move <message-id> --to Work/2026       # adds the label, leaves the inbox
co gmail move <message-id> --to inbox           # back, also from archive or trash
co gmail trash <message-id>                     # recoverable for 30 days
co gmail attachments <message-id> --json
co gmail download <message-id> --all --to ~/Downloads --json
co gmail download <message-id> --attachment <attachment-id> --to ~/Downloads --json
co gmail unanswered --within-days 30 --last 20 --json
```

Message numbers also work with their explicit `--listing` token. When the user
says "folder", Gmail's word is label: `move` files a message under one. Deleting
a label cannot be undone, though its mail stays; no command deletes a message
for good. Mark requires
exactly one of `--read`/`--unread`; download requires exactly one of `--all` or
`--attachment ID`. Modify operations need `gmail.modify` or the full-mail grant;
reads/downloads need Gmail read access. Missing local scopes let the API decide.
Unanswered scans one page of up to `--last` threads whose latest non-draft
message is incoming; user-started threads are included. `--exclude-automated`
opts into header-based filtering. Support/billing/invoice senders are included
by default. The result is a page, never an exact total of replies owed.

Inbox, sent, search, read, draft list/preview/review/send and every new mailbox leaf accept
`--json`. Bare `co gmail --json` is inbox JSON. Put the flag after a subcommand
when using one. Schema 1 includes `provider`, `account`, `operation`, `status`,
`complete`, `data`, `error`, and a literal `next_command`; stdout is one JSON
document. Exit 0 is success, 1 is operational/partial failure, 2 is usage error.
Normal new-command hints go to stderr. Check per-file results on partial exit.

List JSON includes `data.next_cursor`, `truncated`, and labeled estimates.
Continue with `--cursor` while repeating the same query/filter/limit. Cursors
bind account and arguments for 15 minutes; changed/expired cursors require a
fresh listing. Messages/drafts allow 1–500 items; unanswered scans 1–100 threads
and can return fewer matches. A changing live mailbox is not a frozen snapshot.

Incoming attachment IDs cover nested named files and explicit inline parts.
Use the exact ID, including a `part:` prefix when printed. Downloads require an
existing directory, preserve existing files, and suffix duplicate names. Limits
are 25 MB per file, 100 MB per invocation and 100 parts. Successful files remain
on partial failure; inspect each path/hash/error before retrying. These commands
do not send mail or change Drive sharing.

**Never send on the user's behalf without showing them the exact text and final
attachment manifest first.** Prefer `co gmail draft`; print its preview and wait
for a yes. Sending is not undoable — scheduling is, until it goes out.

## Contacts

Gmail and Outlook take the same three verbs:

```bash
co outlook contact add "Full Name" name@example.com
co outlook contact list -n 50
co outlook contact search nadia
co gmail contact add "Full Name" name@example.com   # an address already saved is left as it is
co gmail contact list -n 50 --json
co gmail contact search nadia --json                 # saved contacts, then people the user wrote to
```

`co gmail contact search` also finds Gmail's "other contacts" (people the user
wrote to), marked `"source": "other"`; most people keep few saved contacts, so
look there before asking the user for an address.

## Outlook calendar

Same Microsoft account, needs the `Calendars` scope (`co auth microsoft` grants
it). Event IDs are stable IDs, not row numbers. Reads run at once; every write
previews by default and prints the exact `--yes` command that performs it.

```bash
co outlook calendar                               # bare = upcoming events
co outlook calendar list --days 14 -n 50
co outlook calendar today
co outlook calendar read <event-id>               # ID from the listing
co outlook calendar meetings --days 7             # events that have attendees
co outlook calendar free 2026-09-10 --minutes 30  # 09:00–17:00 local time, your calendar only
co outlook calendar create "Standup" 2026-09-10T09:00:00+10:00 2026-09-10T09:15:00+10:00 --attendees a@x.com
co outlook calendar teams "Design review" 2026-09-10T10:00:00Z 2026-09-10T11:00:00Z --attendees a@x.com,b@x.com
co outlook calendar update <event-id> --title "Moved" --start 2026-09-11T10:00:00Z
co outlook calendar delete <event-id>
```

Times: an ISO offset is converted to UTC; a naive time means UTC, so give
`create` the offset that `free` prints. `update`
preserves omitted fields. `free` reads only this calendar, not attendees'.
The preview shows arguments, not proof of account access: after an uncertain
write, run `co outlook calendar list` before retrying.

## Drive files

```bash
co gdrive                          # bare command = 20 most recently modified
co gdrive list                     # explicit form of the same listing
co gdrive search report -n 50
co gdrive info <full-file-id> --json # metadata, unknown sizes and export format; no download
co gdrive get 3 --listing <listing-id> --to ~/Downloads   # download row 3
co gdrive put report.pdf --name "Q3 report.pdf"
co gdrive put film.mp4 --in <folder-id>   # refused if that name is already there
co gdrive rm 3 --listing <listing-id>                     # move to trash (recoverable)
```

A large file (a video) streams into `NAME.part` with a progress line on
stderr every 5 seconds (bytes, rate, time left). If it is interrupted, or exits
1 saying it is stuck, run the same `co gdrive get` again: it resumes from the
`.part`. A completed download is size- and md5-checked before it gets its name.

## The two gotchas that make you report something false

**1. Gmail numbers require a frozen listing token.** Use full IDs where
possible. Inbox, search, sent, and draft lists each print a token; pass it as
`--listing <listing-id>` when using a row. Wrong accounts, expired/evicted or
corrupt listings fail with exit 1 and require relisting. Do not retry a bare
number or silently select a different row. Drive uses the same frozen-token rule; Outlook retains last-listing numbering.

**2. Piping changes the output — and you are always piping.** In a terminal these
commands print a Rich table with truncated columns and a next-step tip. Piped, they
print the untruncated form with full IDs instead:

```bash
co gmail inbox -n 50 | grep "ID:"   # full message ids, numbered 1., 2., ...
co gdrive list -n 100 | cut -f4     # name<TAB>type<TAB>size<TAB>id<TAB>row-number
co outlook contact list | cut -f2   # name<TAB>email<TAB>id
co email inbox | cut -f1,2          # id<TAB>from<TAB>to<TAB>subject<TAB>time<TAB>read|unread
```

Never parse a truncated table column; take IDs from the piped output. The piped
form keeps the next-command tip and uses the full first Gmail ID.

Two more, for Drive specifically:

- **Drive search matches word prefixes, not substrings.** On `HelloWorld`, `Hello`
  matches and `World` does not. Empty result = say the search found nothing, not
  that the file doesn't exist.
- **Google Docs/Sheets/Slides/Drawings are exported on download** — to `.md`, `.csv`
  (first sheet only), `.pdf` and `.pdf`. Other Google-native types (folders, Forms)
  have no export format and raise "it cannot be downloaded".

## The agent's own address (`co email`)

```bash
co email                       # bare command = inbox
co email inbox -n 20 -u
co email inbox -n 1000 --offset 1000  # the next page of older mail
co email read 41               # the id in the # column, not the row position
co email send bob@example.com "Subject" "Body"
co email send bob@example.com "Subject" "Body" --from ellis.work@example.org
co email addresses             # every address this account owns; default marked
co email sent -n 20 --to bob@example.com
co email sent read 12
```

Received inbox pages accept `-n/--last` from 1 through 1000. Use `--offset` to
skip newer rows and continue through older mail; for example, page through
offsets 0, 1000, 2000 until the command returns no rows.

It is a smaller surface than Gmail/Outlook, and the differences bite:

- **No `reply`, no `search`, no attachments, no scheduling.** To answer a message,
  send a new one with the subject you want.
- **`read` takes the id printed in the `#` column** (a server id), not "row 3", and
  currently finds it among the latest 1000 received.
- A failed send that is safe to retry prints the **full retry command**
  (`co email send ... --idempotency-key <key>`) — run it as printed so a send
  that actually went out is not duplicated.
- `co email sent` can answer "Sent mail is not available on this backend yet" —
  that is the deployment, not your command.
- `-u/--unread` is filtered locally after fetching `-n` emails, so
  `co email inbox -n 10 -u` means "unread among the last 10", not "the last 10 unread".

**Choosing the sender.** The account can own several addresses. `co email addresses`
lists them (piped: `address<TAB>default`) and marks the default; `--from` on
`co email send` picks one. Sending as an address the account does not own is a
guarded failure: the server answers 403, nothing is sent, and the message ends with
`See your addresses: co email addresses`. An account with no owned addresses gets an
empty listing (exit `0`) and the pointer `co email name <name>` to claim one.

Account admin: `co email name ellis` checks a custom address (`--buy` claims it,
from credits) and `co email upgrade plus|pro` raises the quota.

## Exit codes and what to do about them

| exit | Meaning | What to do |
|---|---|---|
| `0`, clean output | success — including legitimately empty listings | continue |
| `1` | guarded failure: account not connected, scope missing, unknown listing or attachment number, declined/rejected send, unowned `--from` address, attachment missing/too large | run the literal next command (`co auth google`, re-list/preview, correct the path) |
| `2` | usage error: unknown subcommand, missing or bad argument | fix the syntax; the error names the argument, `--help` lists the rest |

For Gmail and Drive, these are the concrete recovery routes:

| Result | Next command |
|---|---|
| Gmail listing succeeded | `co gmail read <full-message-id>` |
| Drive listing succeeded | `co gdrive get <full-file-id>` |
| Empty Gmail inbox | `co gmail search <query>` |
| Empty Gmail search | `co gmail inbox` |
| Empty Drive listing | `co gdrive search <name prefix>` |
| Empty Drive search | `co gdrive list` |
| Missing Google permission (exit 1) | `co auth google` |
| Gmail read/list failure (exit 1) | `co gmail inbox` |
| Gmail send/reply/forward connection failure (exit 1, delivery uncertain) | `co gmail sent` |
| Drive connection or local I/O failure (exit 1) | `co gdrive list` |
| Missing upload path (exit 1) | `co gdrive put <path to an existing file>` |
| Missing Gmail read argument (exit 2) | `co gmail read --help` |
| Stale draft review (exit 1) | `co gmail draft review <draft-id> --json` |
| Uncertain draft delivery (exit 1) | `co gmail sent --json` |
| Missing Drive info argument (exit 2) | `co gdrive info --help` |
| Missing Drive get argument (exit 2) | `co gdrive get --help` |

For Outlook, mail and calendar share one credential layer, and the next command
names the layer that actually failed (#1313):

| Result | Next command |
|---|---|
| Outlook send, reply or forward succeeded | `co outlook sent` |
| Scheduled send or reply succeeded | `co outlook scheduled`, then `co outlook cancel <#>` to pull it back |
| No `OPENONION_API_KEY`, or oo-api rejected it during a token refresh (exit 1) | `co auth` — not `co auth microsoft`; the Microsoft grant is fine |
| Microsoft revoked the refresh token, or the record has no refresh token (exit 1) | `co auth microsoft` |
| Microsoft `<scope>` permission missing (exit 1) | `co auth microsoft` (re-consent; a refresh cannot widen scopes) |
| Graph returned an error status (exit 1; body never printed) | `co outlook inbox` / `co outlook calendar list` |
| Calendar write preview (exit 0, `No changes made.`) | the printed `co outlook calendar <op> … --yes` |
| `update` with no fields (exit 2) | `co outlook calendar update --help` |

A connection failure does not prove a write failed: inspect the provider state
before repeating a send, reply, upload, or draft creation. Provider error bodies
are omitted from CLI error messages. Outlook and agent-mail recovery behavior
is outside the Gmail/Drive audit.

The printed messages carry the current recovery step — trust them over this table.

When a command says the account is not connected:

```
❌ Google account not connected in <file> → co env shows that file; then co auth google
❌ Gmail permission missing         → co auth google      (re-consent)
❌ Gmail draft permission missing   → co auth google      (re-consent)
❌ Google Drive permission missing  → co auth google      (re-consent)
❌ Microsoft account not connected  → co auth microsoft
❌ Microsoft <scope> permission missing → co auth microsoft   (Mail, Contacts.ReadWrite, Calendars)
Error: OpenOnion authentication failed while refreshing provider access. → co auth
❌ No API key found (co email)      → co auth
```

"Permission missing" on a connected account means the token predates a scope added
later. A refresh **cannot widen scopes** — only re-running `co auth` fixes it.
`co auth` opens a browser and needs a human to click through: **tell the user to run
it themselves**, do not try to drive that flow.

## Done checklist

- [ ] Right mailbox chosen (asked, if both were connected)
- [ ] Exact text shown to the user before any send
- [ ] Final Gmail attachment manifest shown before any draft send
- [ ] Gmail and Drive numbers paired with their listing token; Outlook numbers from the latest listing
- [ ] IDs taken from piped output, never from a truncated table column
- [ ] `--from` address taken from `co email addresses`, never guessed
- [ ] Empty search reported as "no match", not as "does not exist"

Teams meetings need a work or school Microsoft account. Before creating anything, `co outlook calendar teams` reads the calendar's `allowedOnlineMeetingProviders`; when `teamsForBusiness` is not among them (a personal outlook.com account reports `unknown`), it exits 1 with "This Microsoft account can't create Teams meetings", and no event is created and no invitation is sent. Without this check Graph would ignore the Teams request, create the event anyway and mail every attendee an invitation with no link.

If Teams creation on an account that allows Teams still returns an event without a usable meeting link, the command exits 1 and retains the event ID. Follow `co outlook calendar read EVENT_ID` to inspect that event; do not repeat creation. A missing event ID requires listing the calendar before another write.
