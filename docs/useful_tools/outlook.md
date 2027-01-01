# Outlook

Give your agents Outlook access via Microsoft Graph API.

## Usage

**Option 1: Import directly**

```python
from connectonion import Outlook

agent = Agent("assistant", tools=[Outlook()])
```

**Option 2: Copy and customize**

```bash
co copy outlook
```

```python
from tools.outlook import Outlook  # Your local copy
```

## Quick Start

```python
from connectonion import Agent, Outlook

outlook = Outlook()
agent = Agent("assistant", tools=[outlook])

agent.input("Show me my recent emails")
agent.input("Send an email to alice@example.com saying hello")
```

## Setup

```bash
co auth microsoft
```

Your agent can now read and manage Outlook emails and contacts.

**Switch accounts?** Run `co auth microsoft` again to connect a different Microsoft account.

**Prefer the terminal?** The same functions are available as
[`co outlook`](../cli/outlook.md) commands (`inbox`, `read`, `send`, `reply`, `forward`,
`sent`, `search`, `scheduled`, and `contact add/list/search`).

## Agent Methods

### Reading

**`read_inbox(last=10, unread=False)`**
- Read emails from inbox
- `last`: Number of emails (default: 10)
- `unread`: Only unread emails (default: False)

**`list_inbox(last=10, unread=False)`**
- Programmatic counterpart of `read_inbox()` — returns a list of dicts
  (`id`, `from`, `from_name`, `subject`, `date`, `snippet`, `unread`)
  instead of a formatted string. Used by the `co outlook` CLI.

**`get_sent_emails(max_results=10)`**
- Get emails you sent

**`get_email_body(email_id, *, attachments=False)`**
- Get full email content with headers, Cc included
- `attachments`: Also name the attached files, which takes one more request

**`get_email_thread(email_id)`**
- The whole conversation an email belongs to, oldest first, each email with its
  ID, headers, attachment names and content
- `list_thread(email_id)` returns the same emails as Microsoft Graph messages

**`list_attachments(email_id)`**
- Attachments as dicts (`id`, `filename`, `mime_type`, `size`, `inline`) without
  downloading them; `inline` marks pictures inside the text

### Search

**`search_emails(query, max_results=10, *, folder=None, unread=False)`**
- Search using Microsoft Graph search, newest first
- `folder`: Only in this folder, by its path, e.g. `"Inbox/Quotes"`
- `unread`: Only unread emails, among the newest 1,000 matches
- Examples: `"quarterly report"`, `"meeting notes"`, `"invoice"`

### Contacts

**`add_contact(name, email)`**
- Create a contact in the root Outlook Contacts folder
- Returns a dict with `id`, `name`, and `email`
- Requires the delegated `Contacts.ReadWrite` scope

**`list_contacts(max_results=25)`**
- List saved contacts as `id` / `name` / `email` dicts

**`search_contacts(query, max_results=25)`**
- Find contacts by a case-insensitive display-name or email substring

```python
outlook.add_contact("Nadia Marsh", "marsh@example.com")
outlook.list_contacts()
outlook.search_contacts("nadia")
```

If Microsoft was connected before contacts were enabled, run
`co auth microsoft` again to consent to `Contacts.ReadWrite`.

### Sending

**`send(to, subject, body, cc=None, bcc=None, attachments=None, send_at=None)`**
- Send email via Microsoft Graph API, now or scheduled
- `to`: Recipient email (comma-separated for multiple)
- `subject`: Email subject
- `body`: Email body (plain text)
- `cc`: Optional CC recipients
- `bcc`: Optional BCC recipients
- `attachments`: Optional list of local file paths (images, screenshots,
  PDFs, etc.). Agent-facing `Outlook()` instances can attach only resolved
  files inside the current project. The 25MB total limit is enforced before
  file contents are read. Over 3MB, the mail is first a draft that the files
  are uploaded to, which needs `Mail.ReadWrite`.
- `send_at`: Optional UTC ISO time (e.g. `"2026-07-06T15:30:00Z"`) —
  Exchange holds delivery until then (deferred send, works with just the
  `Mail.Send` scope)

```python
outlook.send(
    "alice@example.com", "Report", "See attached.",
    attachments=["report.pdf", "screenshot.png"],
    send_at="2026-07-06T15:30:00Z",
)
```

**`reply(email_id, body, send_at=None, *, attachments=None, cc=None, bcc=None)`**
- Reply to an existing email (threaded), now or scheduled
- Replying to your own sent mail goes to its `To` recipients, not back to you
- `body` is plain text — paragraphs (blank-line separated) convert to HTML
  `<p>` blocks and single newlines to `<br>`, with HTML characters escaped,
  so replies keep their formatting in Outlook
- `send_at`: Optional UTC ISO time — Exchange holds delivery until then. It
  keeps the third-positional slot it has always had, so
  `reply(email_id, body, "2026-07-06T15:30:00Z")` still schedules
- `attachments`: Keyword-only list of local file paths, validated and limited
  exactly like `send()`. They travel on Graph's reply action, so the message
  stays in the original conversation
- `cc`, `bcc`: Keyword-only comma-separated addresses. They are set on the
  reply action's message (or PATCHed onto the deferred reply draft when
  `send_at` is given), so copying a third person keeps the reply in its
  thread instead of starting a new "RE:" conversation (#1247)

```python
outlook.reply(
    email_id, "Signed copy attached.",
    attachments=["signed.pdf"],
    cc="sam@example.com",
)
```

**`forward(email_id, to, body="", *, cc=None, bcc=None, attachments=None, draft=False)`**
- Forward an email with `body` as a note above it. Exchange carries the
  original's headers, formatting and attachments itself
- `attachments` adds local files beside them, 25 MB together. This and `draft`
  need the `Mail.ReadWrite` scope
- `draft=True` saves the forward in Drafts and returns a link that opens it

### Scheduled sends

**`get_scheduled(max_results=25)`**
- List emails waiting for scheduled delivery (deferred-send drafts)
- Returns dicts with `id`, `subject`, `to`, `send_at` (UTC ISO)

**`cancel_scheduled(email_id)`**
- Cancel a scheduled email by deleting its deferred draft before delivery
- Works on personal outlook.com accounts; some Exchange work/school
  tenants reject the delete with 403 — there, use Outlook's "Cancel Send"

### Actions

**`mark_read(email_id)`**
- Mark email as read

**`mark_unread(email_id)`**
- Mark email as unread

**`archive_email(email_id)`**
- Move email to archive folder

**`move_email(email_id, folder)`**
- Move email to a folder, by its path from `list_folders()`, e.g. `"Inbox/Quotes"`
- `"inbox"` brings archived or trashed email back, in every display language

**`trash_email(email_id)`**
- Move email to Deleted Items; it is never erased

An email's ID can change when it moves. `archive_email`, `move_email` and
`trash_email` end their answer with the ID it has now.

### Folders

**`list_folders()`**
- Your folders with their `path`, including subfolders

**`create_folder(path)`**, **`rename_folder(path, new_name)`**, **`delete_folder(path)`**
- `create_folder` makes one level and refuses a name that is taken
- `delete_folder` moves the folder and its mail to Deleted Items
- Renaming or deleting one of Outlook's own folders, like Inbox, is refused

Moving mail and changing folders need the `Mail.ReadWrite` scope, which
`co auth microsoft` asks for.

### Stats

**`count_unread()`**
- Count unread emails in inbox

**`get_my_email()`**
- Get connected Microsoft email address

## Example

```python
from connectonion import Agent, Outlook, Memory

outlook = Outlook()
memory = Memory()

agent = Agent(
    name="email-assistant",
    tools=[outlook, memory],
    system_prompt="You help manage Outlook emails and remember important info."
)

agent.input("Save Nadia Marsh <marsh@example.com> as a contact")
agent.input("Check unread emails and save important deadlines to memory")
agent.input("Send an email to alice@example.com about the project update")
agent.input("Find all emails about the quarterly report")
```

## Customizing

Need to modify Outlook's behavior? Copy the source to your project:

```bash
co copy outlook
```

Then import from your local copy:

```python
# from connectonion import Outlook  # Before
from tools.outlook import Outlook    # After - customize freely!
```

## Troubleshooting

**Missing Microsoft Mail scopes**: Run `co auth microsoft`

**Missing Microsoft Contacts.ReadWrite scope**: Run `co auth microsoft` again
to grant the new contact permission.

**Credentials not found**: Run `co auth microsoft`

**OpenOnion authentication failed while refreshing Microsoft access**: Run
`co auth`. Your Microsoft access token is reused while it remains valid, but a
refresh still needs a valid OpenOnion session.

**Microsoft authorization expired or permission denied**: Run
`co auth microsoft` again. Tokens auto-refresh when possible; reauthorization
is required after Microsoft revokes a refresh token or when a scope is missing.

Teams meetings need a work or school Microsoft account. Before creating anything, `co outlook calendar teams` reads the calendar's `allowedOnlineMeetingProviders`; when `teamsForBusiness` is not among them (a personal outlook.com account reports `unknown`), it exits 1 with "This Microsoft account can't create Teams meetings", and no event is created and no invitation is sent. Without this check Graph would ignore the Teams request, create the event anyway and mail every attendee an invitation with no link.

If Teams creation on an account that allows Teams still returns an event without a usable meeting link, the command exits 1 and retains the event ID. Follow `co outlook calendar read EVENT_ID` to inspect that event; do not repeat creation. A missing event ID requires listing the calendar before another write.
