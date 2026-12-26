# One local Google login

Run `co auth google`. The CLI opens Google's official page without asking
questions in the terminal. Choose an account and review the requested access
there. If the browser does not open, use the printed URL on the same computer.

Google requests email and basic profile to identify the account. The default
request also offers Gmail read, send and modify, Calendar, Drive, YouTube,
Contacts and automatically saved contacts. Google controls the grouping and
may display an unverified-app warning before the choices. See
[Google's granular permissions guide](https://developers.google.com/identity/protocols/oauth2/resources/granular-permissions).

## Optional permissions

| Service | Choices for `--scopes` |
|---|---|
| Gmail | `gmail.readonly`, `gmail.send`, `gmail.modify` |
| Drive | `drive.readonly`, `drive` |
| Calendar | `calendar.readonly`, `calendar` |
| YouTube | `youtube.readonly`, `youtube.upload`, `youtube` |
| Contacts | `contacts.readonly`, `contacts`, `contacts.other.readonly` |

Some Google permissions bundle several capabilities. For example, `gmail.modify`
includes reading and sending messages. For direct sends without inbox access,
choose `gmail.send`. Replies require reading the original message.

Use `--scopes` to limit the request before the browser opens. Each successful login replaces the
previous local Google connection in the selected environment. Include every
permission you want to keep, even if you granted it before. The CLI disables automatic merging of previous grants.
If you cancel or grant only identity access, the prior local login stays in place. It reports the permissions actually
granted, including any omissions. A wider grant is rejected before saving.
To revoke older access at Google, use [Google Account permissions](https://myaccount.google.com/permissions).
[Search Console](../cli/gsc.md) uses separate credentials.

```bash
co auth google --scopes youtube.readonly
co auth google --scopes gmail.readonly,gmail.send,drive.readonly,calendar.readonly
```

### Add one permission later

Two permissions are left out of the normal sign-in and added only by someone who
wants them, to the login they already have:

```bash
co auth google --tasks   # tasks, for co gtasks
co auth google --meet    # meetings.space.readonly, for co meet
```

Google asks for the permissions you already granted plus the new one, so keep
them all ticked. If one is unticked, or you approve with another account,
nothing is saved and your login keeps working. While Google has not reviewed
OpenOnion for these two, it shows an "unverified app" warning first.

## Where credentials live

The CLI creates an ephemeral encryption key and a loopback callback. oo-api keeps
only existing expiring OAuth state/PKCE data. After consent it exchanges the code,
seals the token bundle for that CLI and redirects it to `127.0.0.1`.
No Google credential row or scope column is created or updated. No Google
schema/data migration is required.

The CLI saves `GOOGLE_ACCESS_TOKEN`, `GOOGLE_REFRESH_TOKEN`,
`GOOGLE_TOKEN_EXPIRES_AT`, `GOOGLE_SCOPES` and `GOOGLE_EMAIL` in
`~/.co/keys.env` (or `AGENT_CONFIG_PATH/keys.env`) with owner-only permissions.
Use `co --env-file PATH auth google` to choose a different destination. Cancellation preserves the old login. Inspect with `co status`, never
by printing credential files.

Refresh sends the locally held refresh token over TLS to the stateless oo-api
broker. Its Google application secret stays on the server. User tokens exist
there transiently during exchange, not in durable storage. Returned rotation and
scopes are saved locally. Google content requests go directly from this computer
to Google.

## Python API

```python
from connectonion import Gmail, GDrive, GoogleCalendar, YouTube

print(Gmail().read_inbox(last=5))
print(GDrive().list_recent(last=5))
print(GoogleCalendar().list_events(days_ahead=7))
print(YouTube().channel())
```

See [Gmail](../cli/gmail.md), [Drive](../cli/gdrive.md),
[Calendar](../cli/gcalendar.md), and [YouTube](../cli/youtube.md) for command and
confirmation rules. Direct Python methods can write: invoke them only for
user-approved actions. Meet links use Calendar conference data, not a separate
Meet API. No separate Docs, Sheets, Photos, Contacts or Analytics command groups
ship in this release.

## Upgrade and recovery

Deploy with the matching local-token CLI. Older clients that expect server-side
polling or bodyless refresh must upgrade. Legacy database rows are untouched, not
migrated or reset; the new flow never reads them. Existing local refresh tokens
remain usable.

For missing, denied or expired authorization, run `co auth google`. Keep the CLI
running on the same computer as the browser; consent waits up to five minutes.
Account switches replace the old login only after successful handoff. Revoke in
[Google Account permissions](https://myaccount.google.com/permissions), then remove
local GOOGLE_* entries without printing or committing them. A remote dashboard
cannot erase local credentials.

Operators must enable the APIs and satisfy Google's verification requirements.
YouTube consent is not proof of upload approval, processing or available quota.

References: [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server),
[YouTube uploads](https://developers.google.com/youtube/v3/docs/videos/insert).
