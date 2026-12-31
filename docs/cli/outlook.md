# Outlook CLI (co outlook)

Manage email, contacts and your calendar from your Outlook account right in
the terminal — the same Microsoft Graph access your agents get from the
[Outlook tool](../useful_tools/outlook.md) and the
[Microsoft Calendar tool](../useful_tools/microsoft_calendar.md), as commands.

Outlook is one product with three panes — Mail, Calendar, People — and
`co outlook --help` is grouped the same way: **Mail**, **Send**,
**Scheduled sends**, **Contacts**, **Calendar**.

## Quick Start

```bash
# Connect your Microsoft account (one-time)
co auth microsoft

# Check your inbox (the zero-arg default)
co outlook

# Read message #3 from that list (the listing prints its token)
co outlook read 3 --listing <listing-id>
co outlook read 3 --listing <listing-id> --mark-read

# Send a message
co outlook send alice@example.com "Hello" "Thanks for the meeting today!"

# Save and find contacts
co outlook contact add "Nadia Marsh" marsh@example.com
co outlook contact search nadia

# Your calendar
co outlook calendar today
co outlook calendar teams "Design review" 2026-09-10T10:00:00Z 2026-09-10T11:00:00Z --attendees a@x.com --yes
```

That's the whole surface. Everything below is detail. Every command ends by
naming the next one — including when its output is piped — so an agent driving
`co outlook` never has to guess a command name.

## Poll a shared mailbox without writing to it

First have the mailbox owner grant the signed-in user read access in Exchange.
Use a separate env file if you also use a full account for sending.

```bash
co auth microsoft --read-only
co outlook folders --mailbox quotes@example.com --json
co outlook inbox --mailbox quotes@example.com --folder "Inbox/Quotes" --since 2026-12-10T10:00:00Z --until 2026-12-10T10:10:00Z --json
co outlook read MESSAGE_ID --mailbox quotes@example.com --json
co outlook download MESSAGE_ID --mailbox quotes@example.com --dir ./samples
```

The read-only profile requests `User.Read Mail.Read Mail.Read.Shared offline_access`.
It declines broader consent. The OpenOnion sign-in service must support the
`read-only` profile. For a tenant-owned Microsoft Entra public client, enable
public client flows, grant the same delegated permissions and use the following
command instead. Sign-in and token refresh go directly to Microsoft.

```bash
co auth microsoft --read-only --app-id APPLICATION_UUID --tenant DIRECTORY_UUID
```

Only enter the displayed code for a sign-in you initiated. No client secret is needed.
Use `co auth microsoft` to replace the reader with full access. The existing
`--core` option includes write and send permissions.

Use `--folder` alone for your own account. `co outlook inbox --since` returns
the whole window, with or without a folder or mailbox, unless `-n` limits it to
the newest messages. Without a folder it lists the Inbox; `--until` alone lists
the newest messages before that date. A numbered list holds 500 rows; `--json` has no limit. The interval
includes the start and excludes the end. After processing the complete JSON array
successfully, use the previous end time as your next start. Overlap a small interval
and deduplicate by mailbox and immutable `id` to tolerate delayed arrivals.
The JSON listing includes `folderPath`, `internetMessageId`, `parentFolderId`,
`webLink` and `hasAttachments` when available. Pass the same mailbox with
every read and download. Attached messages are saved as MIME `.eml` files.
Neither shared reads nor JSON reads allow `--mark-read`.

See Microsoft's [delegated mail guide](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders),
[immutable IDs](https://learn.microsoft.com/en-us/graph/outlook-immutable-id)
and [device code sign-in](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code).

## Listen for new mail

`co outlook listen` treats a mailbox like a chat inbox, the same way `co telegram listen` does. It follows
Microsoft Graph's delta query and writes each new email to `~/.co/inbox/outlook`, where `co outlook receive`
hands it out as one JSON line. It only reads: it never marks, moves or deletes mail, so a `--read-only`
sign-in is enough.

```bash
co outlook listen                         # runs in the background; one listener per computer
co outlook receive -t 60                  # the next email as JSON; exit 124 if none came
co outlook reply ID "Thanks, quote attached"   # replies and marks the listened email done
co outlook done ID                        # handled without a reply
co outlook ls                             # queued, not yet taken
co outlook log --since 7d                 # everything the listener has seen
co outlook check                          # sign-in, mailbox, folders and queue
```

Each email arrives with the subject and plain-text body in `text`, the sender's address in `sender`, and the
conversation in `chat`. Ids are immutable ids, so `co outlook read ID` and `co outlook reply ID` keep working
after a rule moves the email. An email with files names the `co outlook download` command for them.

Settings are environment variables, for example in the project's `.env`:

| Variable | Default | What it does |
|---|---|---|
| `CO_OUTLOOK_MAILBOX` | your own mailbox | A shared mailbox, such as `quotes@example.com`. Needs `Mail.Read.Shared`, which `co auth microsoft --read-only` asks for |
| `CO_OUTLOOK_FOLDERS` | `Inbox` | Comma-separated folder paths, as `co outlook folders` prints them |
| `CO_OUTLOOK_FROM` | everyone | Only these senders, comma-separated. With it set, Junk Email is read too |
| `CO_OUTLOOK_EVERY` | `60s` | How often to look: `90`, `90s`, `5m`. Never less than 15 seconds |
| `CO_OUTLOOK_SINCE` | now | How far back the first listen starts: `7d`, `12h` or a date |

The listener keeps its place: stopped or offline for a while, it picks up the mail that came in between, back to
the moment you first started it.

Junk Email is read only with `CO_OUTLOOK_FROM`. A quote request from a new customer often lands there, but
without a sender list the listener would queue every spam message for your agent to answer.

The listener does not reply on its own. A `host.yaml` handler that answers mail replies in the thread from
your own mailbox only; a reply as a shared mailbox is yours to send with `co outlook reply`.

## More than one Microsoft account

Connect a second account, for example a mailbox a partner company gave you in its own Microsoft 365 tenant, without signing out of your own:

```bash
co auth microsoft --add                         # sign in to the second account; your default stays
co outlook accounts                             # list them; * marks the default
co outlook --account sam@partner.example inbox  # one command as the second account
co outlook accounts default sam@partner.example # make it the default from now on
co outlook accounts remove sam@partner.example  # forget it on this computer
```

`--account` goes before the command and works for every `co outlook` command, the calendar and contacts included. Without it, commands use the default account.

Only one listener runs per computer, and it follows one account. `co outlook --account sam@partner.example listen --restart` switches it to that account, and `co outlook listen --restart` switches it back. Each account keeps its own place in its mailbox. The queue is shared: `co outlook receive` hands out what is waiting, whichever account it came to.

The default account is the `MICROSOFT_*` record in `~/.co/keys.env`, as before, so nothing changes for one account. Each extra account is a file of its own in `~/.co/microsoft-accounts/`, holding only that account's sign-in, so refreshing one account never touches another. `co outlook accounts default` swaps the two files' records; neither sign-in is lost. The default can't be removed until another account is the default.

For an account that belongs to a separate project, `co --env-file PATH auth microsoft` and `co --env-file PATH outlook inbox` keep it in that project's env file instead.

## Setup

`co outlook` needs a connected Microsoft account:

```bash
co auth microsoft
```

This opens the Microsoft OAuth flow and saves `MICROSOFT_*` credentials
(access token, refresh token, scopes, email, expiry) to the global
`~/.co/keys.env`, or to the file named by `co --env-file PATH auth microsoft`.
A project directory never selects credentials on its own.

The stored access token is used for as long as it is valid; a refresh happens
only within five minutes of its expiry or after Microsoft Graph answers 401.
Before 1.8.4 every command discarded the stored token and went through the
refresh broker first, so an oo-api outage made a perfectly reachable mailbox
look expired (#1312).

Microsoft credentials remain CLI-local. oo-api performs the OAuth exchange and
refresh as a stateless proxy, while Outlook saves rotated tokens back to the
selected env file; the backend does not retain the token pair.

Contact commands require `Contacts.ReadWrite` and calendar commands require
`Calendars`. If you authenticated before those were requested, run
`co auth microsoft` once more to grant them — a refresh cannot widen scopes.
See [Microsoft Integration](../integrations/microsoft.md) for all requested
scopes.

## Commands

### `co outlook contact` — Manage contacts

Contacts start deliberately small: a display name and one email address.

```bash
# Create
co outlook contact add "Nadia Marsh" marsh@example.com

# List (25 by default)
co outlook contact list
co outlook contact list -n 50

# Find by a case-insensitive name or email substring
co outlook contact search nadia
co outlook contact search gmail.com -n 10
```

`list` and `search` print a Rich table in a terminal. When output is piped,
each contact is a tab-separated `name`, `email`, and full Microsoft Graph ID,
so scripts do not receive truncated values.

### `co outlook` — Show the inbox

With no subcommand, prints your most recent emails. Same as `co outlook inbox`.

```bash
co outlook
```

### `co outlook inbox` — List received email

```bash
co outlook inbox                 # last 10
co outlook inbox -n 25           # last 25  (alias: --last)
co outlook inbox -u              # only unread  (alias: --unread)
```

Unread messages are marked with a green `●`. The leftmost `#` is the email's
number. Each inbox or search listing also prints a line
`Listing: <listing-id> (expires in 15 minutes ...)`; a number means a row of
*that* listing only, so pass both: `co outlook read 3 --listing <listing-id>`.
The token is bound to the connected account, expires after 15 minutes, and a
later listing (including an empty one) never changes what an older token's
rows point at. A bare number without `--listing` is refused rather than
guessed — before 1.8.9 a single saved numbering outlived `inbox --json` and
empty searches, and `reply 1` could answer a different person than the one on
screen (#1754). `--json` output carries full message IDs and freezes no
listing; full IDs work everywhere without a token.

**Options**
- `--last, -n` — how many to show (default: 10)
- `--unread, -u` — only unread messages

### `co outlook read <#>` — Read one message

```bash
co outlook read 3 --listing <listing-id>
co outlook read 3 --listing <listing-id> --mark-read
co outlook read <message-id>
```

Prints the sender, recipients, Cc, subject, date, attachment names and the full body.
When something is attached, it ends with the `co outlook download` command that saves
it; logos and pictures inside the text are not named. Accepts a `#` with the
`--listing` token of the inbox or search listing that showed it, or a full
Graph message ID. The message is
left unread by default. Use `--mark-read` when opening it should consume it;
that opt-in needs the `Mail.ReadWrite` scope.

**The whole conversation** — `--thread` prints every email of it, oldest first, each
with its own ID, headers, attachment names and text. Mail you sent and mail in Deleted
Items is part of it; unsent drafts are left out. With `--json` it is an array of the
messages `read --json` returns:

```bash
co outlook read 3 --listing <listing-id> --thread
co outlook read <message-id> --thread --json
```

`--mark-read` marks only the email you named.

### `co outlook attachments <#>` — List attachments

```bash
co outlook attachments 3 --listing <listing-id>
co outlook attachments <message-id> --json
```

Names, sizes and types, without downloading. Logos and pictures inside the text are
listed too, marked `(inside the text)`; `co outlook download` saves those only with
`--include-inline`. `--mailbox` reads a shared mailbox's email.

### `co outlook reply <#> <message>` — Reply

```bash
co outlook reply 3 "Sounds good, see you then." --listing <listing-id>
co outlook reply <message-id> "Sounds good, see you then."
```

Sends a threaded reply to an email from that listing (or a full message ID). Use `-` as the
message to read the reply body from stdin, and `--at +2h` (or a UTC ISO
time) to schedule the reply like a scheduled send. A scheduled reply is a
reply draft that Exchange holds until then, so it needs the `Mail.ReadWrite`
scope and shows up in `co outlook scheduled` like any other scheduled send.

**Options**
- `--listing` — listing ID printed with the table; required with a `#`
- `--all` — reply to everyone on the email (original To and Cc), not only the sender
- `--cc` — CC recipients (comma-separated); the reply stays in its thread
- `--bcc` — BCC recipients (comma-separated)
- `--attach, -a FILE` — attach a local file; repeat for multiple
- `--at` — schedule delivery: `+30m`, `+2h`, or a UTC ISO time

**Copying a third person** — `--cc` and `--bcc` are set on Graph's reply
action (or on the deferred reply draft when `--at` is used), so the message
keeps its `In-Reply-To` / `References` headers and lands in the existing
conversation. Before 1.8.4b1 the only way to copy someone was a fresh
`co outlook send` with "RE:" in the subject, which the recipient saw as a new,
history-less thread (#1247):

```bash
co outlook reply 3 "Looping in Sam so he has the context." --listing <listing-id> --cc sam@example.com
```

**Following up on your own email** — a reply to an email you sent goes to the
people it was sent to, not back to you.

**Answering a group thread** — a plain reply reaches only the sender. `--all`
posts to Graph's `replyAll` (or drafts with `createReplyAll` when `--at` is
used), so everyone on the original To and Cc gets the answer in the same
thread. Before 1.8.9b19 the only way to reach them all was a fresh
`co outlook send` with "Re:" in the subject, a new thread on every
recipient's side (#1834):

```bash
co outlook reply 3 "Thanks both, Thursday works." --listing <listing-id> --all
```

`--all` combines with `--cc`, `--bcc`, `--attach` and `--at`. With `--cc` the
named people are added to the original Cc rather than replacing it, and you
are left off your own Cc.

**Attachments** — same files, limit, and flag as `send`, still a real reply:

```bash
co outlook reply 3 "Signed copy attached." --listing <listing-id> \
    --attach signed.pdf --attach cover.png
```

The files ride on Graph's reply action, so the message stays in the original
conversation instead of going out as a new email. Attachments and `--at`
combine — a scheduled reply keeps its files (they are added to the reply
draft before it is scheduled).

### `co outlook mark` / `archive` / `move` / `trash` — Organise your mail

```bash
co outlook mark 3 --read --listing <listing-id>       # or --unread
co outlook archive 3 --listing <listing-id>
co outlook move 3 --to Inbox/Quotes --listing <listing-id>
co outlook trash 3 --listing <listing-id>
co outlook move <message-id> --to inbox               # back from Archive or Deleted Items
```

Each takes a `#` with its `--listing` token or a full message ID. `--to` is a path as
`co outlook folders` prints it; `inbox` is the inbox in every display language. `trash`
moves the email to Deleted Items and never erases it. `archive` and `trash` end with the
command that brings the email back, with the ID the email has now: the ID you gave can
stop working when the email moves.

These need the `Mail.ReadWrite` scope and work on your own mailbox only. A shared
mailbox (`--mailbox`) stays read-only.

### `co outlook folder create` / `rename` / `delete` — Mail folders

```bash
co outlook folders                                    # the paths these take
co outlook folder create Inbox/Quotes                 # the folder above must exist
co outlook folder rename Inbox/Quotes "Quotes 2026"   # the new name alone, not a path
co outlook folder delete "Inbox/Quotes 2026"
```

`create` refuses a name that is taken. `delete` moves the folder with all its mail to
Deleted Items, where you can move it back in Outlook. Folders that came with Outlook
(Inbox, Sent Items, Drafts, Archive, Deleted Items, Junk Email and the like) are refused by
`rename` and `delete`, whatever language Outlook shows their names in.

### `co outlook forward <#> <to> [message]` — Forward

```bash
co outlook forward <message-id> sam@example.com
co outlook forward 3 sam@example.com "For your review" --listing <listing-id>
co outlook forward <message-id> sam@example.com "With our quote" --cc lee@example.com --attach quote.pdf
co outlook forward <message-id> sam@example.com --draft
```

Sends the email on with your note above it. Exchange builds the forward from the
message it holds, so the original's headers, formatting and attachments go along
without passing through your computer. Use `-` as the message to read the note
from stdin.

**Options**
- `--listing` — listing ID printed with the table; required with a `#`
- `--cc`, `--bcc` — more recipients (comma-separated)
- `--attach, -a FILE` — add a local file beside the original's own; repeat for multiple
- `--draft` — save the forward to your Outlook Drafts and print a link that opens it

The subject gets one `Fwd:`, however often the email was forwarded before.
`--attach` and `--draft` need the `Mail.ReadWrite` scope. With `--attach`, the
original's files and yours may come to 25 MB together; over that it exits `1`
and lists each file with its size, and nothing is sent.

### `co outlook send <to> <subject> <message>` — Send

```bash
co outlook send bob@example.com "Subject line" "Body text"
```

All three arguments are positional and required. `to`, `--cc`, and `--bcc`
take comma-separated addresses for multiple recipients.

**Options**
- `--cc` — CC recipients (comma-separated)
- `--bcc` — BCC recipients (comma-separated)
- `--attach, -a FILE` — attach a local file; repeat for multiple
- `--at` — schedule delivery: `+30m`, `+2h`, or a UTC ISO time

**Attachments** — screenshots, PDFs, images, anything:

```bash
co outlook send bob@example.com "Report" "See attached." \
    --attach report.pdf --attach screenshot.png
```

> The limit is 25MB in total. Over 3MB, co makes a draft, uploads the files to it
> and then sends it; if an upload fails, the draft is deleted and nothing is sent. A human invoking
> the CLI may explicitly name a file outside the project; agent-facing
> `Outlook()` tools remain limited to project files.

**Scheduling** — the message is created as a draft carrying a deferred-send
time, and Exchange holds it until then. Creating the draft needs the
`Mail.ReadWrite` scope, which `co auth microsoft` grants by default; a token
issued before that scope was added needs one more `co auth microsoft`:

```bash
co outlook send bob@example.com "Reminder" "Standup in 30." --at +30m
co outlook send bob@example.com "Launch" "We're live!" --at 2026-07-06T15:30:00Z
```

`+30m` / `+2h` are relative to now; anything else is taken as a UTC ISO time.
The confirmation names the way back, because a scheduled send is the one you
are most likely to want to take back (#1314):

```
✓ Scheduled for 2026-09-09T22:30:00Z to bob@example.com
  From: you@example.com
  Cancel before it goes out: co outlook scheduled, then co outlook cancel <#>
Next: co outlook scheduled
```

**Save as a draft** — `--draft` puts the message in your Outlook Drafts instead
of sending it, for you to finish and send yourself. It takes `--cc`, `--bcc` and
`--attach`, needs the same `Mail.ReadWrite` scope, and prints a link that opens
the draft. `reply --draft` keeps the reply in its thread with To and Cc filled
in. A draft is never sent, so `--draft` with `--at` is refused (#2729):

```bash
co outlook send bob@example.com "Intro" "Draft for me to edit" --draft
co outlook reply 3 "Draft reply" --listing <listing-id> --draft
co outlook drafts          # unsent drafts, newest first, numbered, with links; scheduled sends are left out
co outlook send-draft 1               # send draft 1 as it now reads in Outlook
co outlook send-draft 1 --at +2h      # or schedule it: it moves to co outlook scheduled
co outlook delete-draft 2             # delete draft 2
```

`send-draft` and `delete-draft` take numbers only from the last `co outlook
drafts` listing, and read the message first: anything that is not a draft (a
received or sent email) is refused rather than sent or deleted.

**Long bodies** — pass `-` as the message to read the body from stdin:

```bash
co outlook send alice@example.com "Weekly update" - < body.txt
```

### `co outlook sent` — List sent email

```bash
co outlook sent            # last 10
co outlook sent -n 25      # last 25
```

### `co outlook search <query>` — Search

```bash
co outlook search "quarterly report"
co outlook search invoice -n 25
co outlook search invoice --folder Inbox/Quotes --unread --json
```

Matches sender, subject and body via Microsoft Graph search, newest first.

- `--last, -n` — how many to show (default: 10)
- `--folder` — only this folder, not its subfolders; a path from `co outlook folders`
- `--unread, -u` — only unread emails. Microsoft's search cannot ask for these, so co
  picks them out of the results, and a search ends at the newest 1,000 matches
- `--json` — one JSON array with full message IDs, like `co outlook inbox --json`

### `co outlook scheduled` / `co outlook cancel <#>` — Manage scheduled sends

```bash
co outlook scheduled      # what's queued, and when it sends
co outlook cancel 1       # cancel it before Exchange sends it
```

Shows every email waiting for scheduled delivery (deferred-send drafts),
numbered for cancel, with recipient, subject, and local send time:

```
                     ⏰ Outlook — scheduled sends
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ To                          ┃ Subject                ┃ Sends at     ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━┩
│ greta.holloway@unsw.edu.au │ RE: Access to the MCIC │ Jul 07 08:00 │
└─────────────────────────────┴────────────────────────┴──────────────┘
```

Scheduled emails sit in Drafts until delivery time; `cancel` deletes the
pending message so it never goes out. (Some Exchange work/school tenants
reject the delete with 403 — there, use Outlook's own "Cancel Send".)

### `co outlook calendar` — Your calendar

The Microsoft half of what `co gcalendar` does for Google, leaf for leaf
(`teams` where Google has `meet`). Event IDs are stable Graph IDs, never row
numbers. Reads run at once; every write previews by default and prints the
exact `--yes` command that performs it.

| Command | Python method on `MicrosoftCalendar` |
|---|---|
| `list --days 7 -n 20` | `list_events` |
| `today` | `get_today_events` |
| `read EVENT_ID` | `get_event` |
| `meetings --days 7` | `get_upcoming_meetings` |
| `free 2026-09-10 --minutes 30` | `find_free_slots` |
| `create TITLE START END [--attendees … --location … --description …]` | `create_event` |
| `teams TITLE START END --attendees EMAILS` | `create_teams_meeting` |
| `update EVENT_ID --title … --start … --end …` | `update_event` |
| `delete EVENT_ID` | `delete_event` |

```bash
co outlook calendar                                 # bare = upcoming events
co outlook calendar today
co outlook calendar free 2026-09-10 --minutes 30
co outlook calendar create "Standup" 2026-09-10T09:00:00+10:00 2026-09-10T09:15:00+10:00
# {"mode": "preview", "operation": "create", ...}
# No changes made.
# Next: co outlook calendar create Standup 2026-09-10T09:00:00+10:00 2026-09-10T09:15:00+10:00 --yes
```

Times: an ISO offset is converted to UTC, and a naive time means UTC — Graph
receives every event with `timeZone: UTC`. Every printed time names its zone:
`list`, `read` and `meetings` say `UTC`, and a create typed with an offset is confirmed in that
offset (`Start: 2026-09-10 09:00 AM +10:00`), so it can be checked against what
was typed. Before 1.8.9 times printed bare, and a 4 pm Sydney meeting read as
`06:00 AM` (#1755). An all-day event prints as its date,
`2026-12-28 (all day)`; `read` also gives the day after its last one,
`End: 2026-12-29 (not included)`. Two dates and no times make an all-day event, the end
being the day after its last: `create "Day off" 2026-12-28 2026-12-29`. `update --start`
without `--end` moves the event and keeps its length. `update` preserves omitted fields;
empty strings do not clear a field. `today` and `free` go by this
computer's clock and print its offset: midnight to midnight, and 09:00–17:00. On
a server that runs in UTC those are UTC hours; set `TZ` to change that. `free`
covers this calendar only, not attendees'; an event shown as free (a holiday,
a birthday) or cancelled does not fill a slot. Needs the `Calendars` scope.

Exit 0 is a read, a preview, or a successful write; 1 is an operational failure
with a recovery command; 2 is invalid arguments. A Graph error prints its HTTP
status and a next command, never the response body.

## Same functions, in your agent

The CLI is a thin wrapper over the [Outlook tool](../useful_tools/outlook.md),
so anything `co outlook` does, your agent can do too:

```python
from connectonion import Agent, Outlook

outlook = Outlook()
agent = Agent("assistant", tools=[outlook])

agent.input("Check my inbox and send the report to alice@example.com")
```

Or call it directly:

```python
outlook = Outlook()
outlook.list_inbox(last=10, unread=True)
outlook.add_contact("Nadia Marsh", "marsh@example.com")
outlook.list_contacts(max_results=25)
outlook.search_contacts("nadia")
outlook.send(
    "alice@example.com", "Report", "See attached.",
    attachments=["report.pdf"],
    send_at="2026-07-06T15:30:00Z",
)
```

## Troubleshooting

Each failure names the layer that actually broke, so the printed `Next:` line
is the fix (#1313). Three layers can fail, and each has its own command:

| Printed cause | Layer | Next command |
|---|---|---|
| `Microsoft account not connected` | no local record | `co auth microsoft` |
| `Microsoft <scope> permission missing` (Mail, `Contacts.ReadWrite`, `Calendars`) | record predates the scope | `co auth microsoft` — a refresh cannot widen scopes |
| `No OpenOnion API key …` / `OpenOnion authentication failed while refreshing provider access.` | your OpenOnion key is missing or dead; the Microsoft grant is fine | `co auth` |
| `Microsoft authorization expired or was revoked.` | Microsoft rejected the refresh token | `co auth microsoft` |
| `Microsoft access token is expiring and the saved record has no refresh token.` | incomplete local record | `co auth microsoft` |
| `Microsoft Graph API error (HTTP nnn).` | Graph refused the call; the body is never printed | the command's own next step (`co outlook inbox`, `co outlook calendar list`) |

Other cases:
- **`No email #N in your inbox`** → the number is out of range; run
  `co outlook inbox` to refresh the listing.
- **`co outlook cancel` rejected with 403** → some Exchange work/school
  tenants lock deferred messages against API deletion; use Cancel Send in
  Outlook instead. On personal outlook.com accounts cancel works normally.

Teams meetings need a work or school Microsoft account. Before creating anything, `co outlook calendar teams` reads the calendar's `allowedOnlineMeetingProviders`; when `teamsForBusiness` is not among them (a personal outlook.com account reports `unknown`), it exits 1 with "This Microsoft account can't create Teams meetings", and no event is created and no invitation is sent. Without this check Graph would ignore the Teams request, create the event anyway and mail every attendee an invitation with no link.

If Teams creation on an account that allows Teams still returns an event without a usable meeting link, the command exits 1 and retains the event ID. Follow `co outlook calendar read EVENT_ID` to inspect that event; do not repeat creation. A missing event ID requires listing the calendar before another write.
