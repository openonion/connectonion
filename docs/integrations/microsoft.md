# Microsoft Integration (co auth microsoft)

> Manage Outlook email, contacts, and calendar events from your AI agents. 30-second setup.

---

## Quick Start

```bash
co auth microsoft
```

What happens:
1. Starts a temporary `127.0.0.1` callback with an ephemeral encryption key
2. Opens Microsoft OAuth in your browser
3. You authorize Mail, Calendar, Contacts, OneNote, OneDrive, Teams chats and To Do in one consent
4. Microsoft returns an encrypted result directly to the CLI callback
5. Only after that succeeds, the CLI saves credentials to local `.env` and global `~/.co/keys.env`
6. Ready to use Outlook and Microsoft Calendar tools immediately

**That's it.** Your agents can now manage Outlook email and contacts and read
your Microsoft calendar. You can too, from the terminal — see
[`co outlook`](../cli/outlook.md).

**Switching accounts?** Run `co auth microsoft` again and pick the new account. The CLI keeps the current local credentials working while authorization is in progress, then replaces them only after the new encrypted handoff succeeds.

---

## Prerequisites

Before running `co auth microsoft`, you must authenticate with OpenOnion:

```bash
co auth
```

This creates your `OPENONION_API_KEY` which is required for Microsoft OAuth to work.

---

## What Gets Saved

After successful authentication, your `.env` file contains:

```bash
# Microsoft OAuth Credentials
MICROSOFT_ACCESS_TOKEN=eyJ0eXAi...
MICROSOFT_REFRESH_TOKEN=0.ATcA...
MICROSOFT_TOKEN_EXPIRES_AT=2025-12-31T23:59:59
MICROSOFT_SCOPES=Mail.ReadWrite,Mail.Send,Contacts.ReadWrite,Calendars.Read,Calendars.ReadWrite
MICROSOFT_EMAIL=your.email@outlook.com
```

**Security notes:**
- Credentials are saved to both local `.env` and `~/.co/keys.env`
- File permissions set to `0600` (read/write for owner only) on Unix systems
- oo-api stores no Microsoft access token, refresh token, or encrypted credential payload
- Access tokens refresh through a stateless backend proxy; the CLI saves every rotated token locally
- You can revoke access anytime via Microsoft Account settings

---

## Permissions Requested

`co auth microsoft` asks once for everything an agent or co rem can use
(#1887). Every scope below is one you can grant yourself: none needs an
administrator (Microsoft's permissions reference, delegated
`AdminConsentRequired: No`).

| Source | Scopes | What agents can do |
|--------|--------|--------------------|
| Mail | `Mail.ReadWrite`, `Mail.Send`, `Mail.Read.Shared` | Read, search, mark read, archive, send; read shared mailboxes |
| Calendar | `Calendars.Read`, `Calendars.ReadWrite`, `Calendars.Read.Shared` | Read availability, create and update events; read shared calendars |
| Contacts, people | `Contacts.ReadWrite`, `People.Read`, `User.ReadBasic.All` | Add and search contacts; the people you work with most; names in your organisation's directory |
| **OneNote** | `Notes.ReadWrite`, `Notes.ReadWrite.All` | List, read and create pages in your notebooks; on a work or school account also ones shared with you, including Class Notebooks. A personal account accepts only `Notes.ReadWrite` |
| **OneDrive, SharePoint** | `Files.Read.All`, `Sites.Read.All` | Read your files, files shared with you, and documents on SharePoint sites you can open |
| **Teams** | `Chat.Read`, `Team.ReadBasic.All`, `Channel.ReadBasic.All`, `OnlineMeetings.Read` | Read your 1:1 and group chats, team and channel names, meeting details |
| **To Do**, settings | `Tasks.ReadWrite`, `MailboxSettings.Read` | Your task lists; your time zone and working hours |
| Account | `User.Read`, `offline_access` | Which account is connected; stay signed in |

**Left out on purpose:** Teams channel posts (`ChannelMessage.Read.All`) and
meeting transcripts and recordings. Each needs an administrator's consent, and
one such scope makes the whole sign-in fail for most school and company
accounts.

### Teams meeting transcripts, added on their own

Someone who wants Teams transcripts (for `co teams-meeting`) adds them to the
sign-in they already have, in a separate step:

```bash
co auth microsoft --transcripts
```

It asks Microsoft for `OnlineMeetingTranscript.Read.All` alone; everything else
the account approved stays as it is, and the plain `co auth microsoft` (full,
`--core` or `--read-only`) still asks for exactly the list above. Work or school
accounts only; Microsoft offers transcripts to no personal account.

This permission needs an administrator's approval. When Microsoft asks for it,
the command prints the link to send them, which approves transcripts and
nothing else, so the standard link below never grows:

```
https://oo.openonion.ai/api/v1/oauth/microsoft/admin-consent?profile=transcripts
```

If the approval is refused, or you approve with another account, nothing is
saved and your sign-in keeps working. A tenant can also switch off Graph access
to transcripts in the Teams admin center; Graph then answers 403 with
`GraphAccessToTranscriptsDisabled`, whatever was approved.

### Excel, added on its own

Excel's API needs write access to files even to read one cell, and the normal
sign-in grants files read-only. Someone who wants `co excel` adds that access to
the sign-in they already have:

```bash
co auth microsoft --excel
```

It asks Microsoft for `Files.ReadWrite` alone, which covers your own files.
Microsoft lets people approve it themselves; an organisation can still insist on
an administrator, and then the command prints a link that approves only this. As
with transcripts, a refusal or another account changes nothing.

`co onedrive put --in`, `mkdir`, `mv` and `rm` use the same permission to change
your own OneDrive.

`co excel update` still previews, and writes only with `--yes`. A workbook in
someone else's SharePoint library may still answer 403.

### When the full sign-in is refused

Microsoft's consent screen is all or nothing: Accept or Cancel. Some
organisations also block users from granting this much. When that happens,
`co auth microsoft` says which it was and offers the core set (mail,
calendar, contacts, the people you work with), which is what it asked for
before 1.8.9:

```bash
co auth microsoft          # everything above; offers --core if refused
co auth microsoft --core   # mail, calendar, contacts and people only
```

Each tool checks its own scope. `OneNote()` or `co onenote` without a
OneNote scope says so and names `co auth microsoft`, never a bare
Graph 403.

### When your organisation needs an administrator to approve

Most companies and universities block employees from approving apps.
Microsoft then shows "Need admin approval", and `co auth microsoft` prints
the one link to send to IT:

```
https://oo.openonion.ai/api/v1/oauth/microsoft/admin-consent
```

A Global Administrator opens it once and clicks Accept. It approves every
scope above for the whole organisation, and the page then says "Approved"
(or Microsoft's reason if not). After that, each person's
`co auth microsoft` works without asking anyone again. Add
`?tenant=contoso.com` to send the admin straight to their organisation.

Two organisations (two work accounts) are two sign-ins, one settings file
each: `co --env-file ~/.co/other.env auth microsoft`.

---

## Using Microsoft OAuth in Agents

Once authenticated, your agents can use Microsoft-powered tools:

### Send Email via Outlook

```python
from connectonion import Agent, Outlook

outlook = Outlook()

agent = Agent(
    "Outlook Assistant",
    tools=[outlook]
)

agent.input("Send an email to alice@example.com saying hello")
```

### Read Calendar Events

```python
from connectonion import Agent, MicrosoftCalendar

calendar = MicrosoftCalendar()

agent = Agent(
    "Calendar Assistant",
    tools=[calendar]
)

agent.input("What's on my calendar this week?")
```

---

## Outlook Tool Methods

The `Outlook` tool provides these capabilities:

```python
from connectonion import Outlook

outlook = Outlook()

# Reading emails
outlook.read_inbox(last=10, unread=False)  # Get recent inbox emails
outlook.get_sent_emails(max_results=10)    # Get sent emails
outlook.search_emails("quarterly report")   # Search all emails
outlook.get_email_body(email_id)           # Get full email content

# Sending emails
outlook.send(to="alice@example.com", subject="Hello", body="Hi there!")
outlook.send(to="alice@example.com", subject="Hello", body="Hi!", cc="bob@example.com")
outlook.send(to="alice@example.com", subject="Report", body="See attached.",
             attachments=["report.pdf"],              # local files, 25MB in total
             send_at="2026-07-06T15:30:00Z")           # deferred send (UTC ISO)
outlook.reply(email_id, body="Thanks for your message")
outlook.reply(email_id, body="Signed copy attached.",
              attachments=["signed.pdf"])              # threaded, same limit as send

# Contacts
outlook.add_contact("Nadia Marsh", "marsh@example.com")
outlook.list_contacts(max_results=25)
outlook.search_contacts("nadia")

# Actions
outlook.mark_read(email_id)     # Mark email as read
outlook.mark_unread(email_id)   # Mark email as unread
outlook.archive_email(email_id) # Move to archive folder

# Stats
outlook.count_unread()          # Count unread emails in inbox
outlook.get_my_email()          # Get connected Microsoft email address
```

---

## Microsoft Calendar Tool Methods

The `MicrosoftCalendar` tool provides:

```python
from connectonion import MicrosoftCalendar

calendar = MicrosoftCalendar()

# Reading events
calendar.list_events(days_ahead=7, max_results=20)  # Get upcoming events
calendar.get_today_events()                          # Get today's events
calendar.get_event(event_id)                         # Get event details

# Creating events
calendar.create_event(
    title="Team Meeting",
    start_time="2025-01-15 14:00",
    end_time="2025-01-15 15:00",
    description="Weekly sync",
    attendees="alice@example.com,bob@example.com",
    location="Conference Room A"
)

# Create Teams meeting (with auto-generated meeting link)
# Work or school accounts only: on a personal account it raises before creating anything.
calendar.create_teams_meeting(
    title="Project Sync",
    start_time="2025-01-15 14:00",
    end_time="2025-01-15 15:00",
    attendees="alice@example.com,bob@example.com"
)

# Updating & deleting
calendar.update_event(event_id, title="Updated Title")
calendar.delete_event(event_id)

# Meetings & availability
calendar.get_upcoming_meetings(days_ahead=7)   # Get events with attendees
calendar.find_free_slots("2025-01-15", duration_minutes=60)  # Find free time
calendar.check_availability("2025-01-15 14:00")  # Check if specific time is free
```

---

## Troubleshooting

### "Not authenticated with OpenOnion"

You need to run `co auth` first to get your `OPENONION_API_KEY`:

```bash
co auth
co auth microsoft
```

### Authorization Timeout

If the browser window doesn't complete authorization within 5 minutes:

```bash
# Try again
co auth microsoft
```

### Access Denied / User Cancelled

If you click "Cancel" on the Microsoft consent screen:

```bash
# Just run it again when ready
co auth microsoft
```

### Credentials Not Working

Check if credentials are properly saved:

```bash
# Check local .env
cat .env | grep MICROSOFT_

# Check global keys
cat ~/.co/keys.env | grep MICROSOFT_
```

If credentials exist but don't work, re-authenticate:

```bash
co auth microsoft
```

### Switch Microsoft Account

To use a different Microsoft account:

```bash
co auth microsoft
```

The current local connection is not cleared first. If authorization is cancelled or fails, it keeps working; a successful flow replaces it with the newly selected account.

### Revoke Access

To disconnect your Microsoft account:

1. Via Microsoft Account Settings:
   - Go to https://account.live.com/consent/Manage
   - Find "OpenOnion" and click "Remove"

2. Manually remove credentials:
   ```bash
   # Remove from local .env
   sed -i '' '/^MICROSOFT_/d' .env

   # Remove from global keys
   sed -i '' '/^MICROSOFT_/d' ~/.co/keys.env
   ```

---

## Environment Variables Reference

After running `co auth microsoft`, these variables are available:

```bash
MICROSOFT_ACCESS_TOKEN      # Short-lived token for API calls (expires in 1 hour)
MICROSOFT_REFRESH_TOKEN     # Long-lived token for getting new access tokens
MICROSOFT_TOKEN_EXPIRES_AT  # ISO timestamp when access token expires
MICROSOFT_SCOPES            # Comma-separated list of granted scopes
MICROSOFT_EMAIL             # Your Microsoft account email address
```

**Usage in code:**

```python
import os

# Check if Microsoft OAuth is configured
if os.getenv("MICROSOFT_ACCESS_TOKEN"):
    print(f"Connected as: {os.getenv('MICROSOFT_EMAIL')}")
else:
    print("Not connected. Run: co auth microsoft")
```

---

## How It Works

Behind the scenes, `co auth microsoft`:

1. **Creates a one-command listener**: Binds an exact `127.0.0.1` callback and generates an ephemeral Curve25519 key
2. **Initiates OAuth**: Calls `/api/v1/oauth/microsoft/init` with the callback URL and ephemeral public key
3. **Opens Microsoft**: Launches the consent screen with the required scopes
4. **Receives one sealed result**: oo-api redirects the encrypted credential payload directly to the local callback; there is no backend polling or credential endpoint
5. **Decrypts in the CLI**: Only the ephemeral private key held by this command can read the result
6. **Saves locally after success**: Writes credentials to `.env` and `~/.co/keys.env` with owner-only permissions

The backend handles:
- OAuth 2.0 authorization code flow
- sealing the callback result to the CLI's ephemeral public key
- stateless token exchange and refresh requests to Microsoft

The backend does **not** store Microsoft tokens or credential payloads. Outlook
and Microsoft Calendar persist refreshed access tokens and rotated refresh
tokens back to the CLI's local env files.

---

## Comparison: Google vs Microsoft

| Feature | Google (`co auth google`) | Microsoft (`co auth microsoft`) |
|---------|--------------------------|--------------------------------|
| Email | Gmail | Outlook |
| Calendar | Google Calendar | Microsoft Calendar |
| API | Google APIs | Microsoft Graph API |
| Scopes | gmail.send, calendar | Mail.ReadWrite, Mail.Send, Contacts.ReadWrite, Calendars.* |
| Token endpoint | oauth2.googleapis.com | login.microsoftonline.com |

Both follow the same CLI pattern and save credentials in the same format.

---

## Security Best Practices

1. **Never commit `.env` files**: Add to `.gitignore`
   ```bash
   echo ".env" >> .gitignore
   ```

2. **Use environment-specific credentials**:
   - Development: Use test Microsoft account
   - Production: Use production account

3. **Regularly rotate credentials**:
   ```bash
   # Re-authenticate every few months
   co auth microsoft
   ```

4. **Monitor usage**: Check your Microsoft Account activity regularly

5. **Revoke when done**: If you stop using a project, revoke access

---

## Related

- [Google Integration](google.md) - Gmail and Google Calendar integration
- [CLI Auth](../cli/auth.md) - Authenticate with OpenOnion first
- [Global .co Directory](../co-directory-structure.md) - Where credentials are stored

---

## Privacy Policy & Terms

By using `co auth microsoft`, you agree to:
- [OpenOnion Privacy Policy](https://o.openonion.ai/privacy)
- [OpenOnion Terms of Service](https://o.openonion.ai/terms)
- [Microsoft APIs Terms of Use](https://docs.microsoft.com/en-us/legal/microsoft-apis/terms-of-use)

We only use your Microsoft data for the purposes you authorize. We never:
- Sell your data
- Share with third parties (except Microsoft)
- Store more than necessary
- Access data beyond requested scopes

You can revoke access at any time.
