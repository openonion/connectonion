# Google Drive CLI (co gdrive)

List, search, download, and upload Drive files from the terminal — the same
Drive access your agents get from the [GDrive tool](../useful_tools/gdrive.md),
as a command.

The 1.8.4 implementation uses global settings by default. Select a project with
`co --env-file /absolute/project/.env gdrive list`; see [environment selection](environment.md).

## Quick Start

```bash
# Connect your Google account (one-time)
co auth google

# See what changed recently (the zero-arg default)
co gdrive

# Download file #3 from the listing
co gdrive get 3 --listing <listing-id>

# Upload something
co gdrive put report.pdf
```

Each result prints a next command, including when output is piped.

## Setup

`co gdrive` needs a connected Google account with the Drive scope:

```bash
co auth google
```

Drive was added to the requested scopes **after** Gmail and Calendar. If you
authorized before that, run `co auth google` once more — a token refresh
cannot widen scopes, so an older token has everything except Drive. The
command tells you exactly that if it happens.

## Commands

### `co gdrive` — Recent files

```bash
co gdrive                # 20 most recently modified
co gdrive list -n 50
```

Each list/search prints a frozen token. Numbers require `--listing <listing-id>`
for get, info or rm; full IDs bypass caches. Tokens bind the Drive-confirmed
account and files family, expire after 15 minutes, and retain at most 128 lists.
Concurrent or empty listings cannot change older rows. Legacy last-list caches
and bare numbers now fail instead of selecting a potentially different file.

Trashed files are excluded.

### `co gdrive search <query>` — Find by name

```bash
co gdrive search report
co gdrive search "Q3 budget" -n 5
```

One caveat worth knowing: Drive matches **word prefixes, not any substring**.
On a file named `HelloWorld`, searching `Hello` matches and `World` does not.
That is the API's behavior, not ours.

### `co gdrive info <full-file-id>` — Inspect without downloading

```bash
co gdrive info <full-file-id>
co gdrive info <full-file-id> --json
```

Returns provider-confirmed account, resolved file ID, name, MIME type, modified
time, web link, `raw_size` (null when unknown), export type/suffix and unknown
export size. Use a full ID or a row with `--listing <listing-id>` from list/search. JSON uses
schema 1 with status, complete, data, error and next_command. Exit 0 means the
inspection completed, 1 is an operational failure, 2 is invalid syntax.
Shortcut resolution is limited to 20 entries; cycles, missing targets and trash
fail. Inspection neither downloads bytes nor changes sharing. Recipient link
access remains unverified. The Gmail integration checks that Drive and Gmail
confirm the same account before reading an attachment source.

### `co gdrive get <#>` — Download

```bash
co gdrive get 3 --listing <listing-id>                       # into the current directory
co gdrive get 3 --listing <listing-id> --to ~/Downloads      # into a directory
co gdrive get 3 --listing <listing-id> --to notes.md         # to an exact path
co gdrive get 1A2b3C4d5E6f7G8h        # by full file id
```

Google Docs, Sheets, and Slides have no file bytes of their own, so they are
**exported** on the way down and get the matching extension:

| In Drive | Downloads as |
|---|---|
| Google Doc | Markdown (`.md`) |
| Google Sheet | CSV (`.csv`, first sheet) |
| Google Slides | PDF (`.pdf`) |
| Google Drawing | PDF (`.pdf`) |

Everything else downloads byte-for-byte. Folders and Forms have no export
format at all — the command fails rather than writing a broken file.
Shortcuts resolve to whatever they point at.

A file with bytes of its own, such as a video, streams to disk as it arrives:

- It is written to `NAME.part` and renamed to `NAME` only when its size and
  md5 match what Drive reports. A `.part` that does not match is removed and
  the command says so.
- Every 5 seconds a line on stderr gives bytes so far, rate and time left
  (`1.2 GB of 3.7 GB (32%), 41.0 MB/s, 62 s left`); stdout keeps only the
  result. `--quiet` turns the lines off.
- Interrupted, or killed? Run the same command again: it finds the `.part`
  and asks Drive only for the rest (`Range`).
- With no data for 60 seconds, or a dropped connection, it reconnects from
  what is on disk, up to 5 times in a row. Then it stops with exit 1, says
  where the `.part` is, and prints the command that resumes it.

```bash
co gdrive get 1A2b3C4d5E6f7G8h --to ~/Footage          # progress on stderr
co gdrive get 1A2b3C4d5E6f7G8h --to ~/Footage --quiet  # no progress lines
```

An existing file is never replaced: if the name is taken (or is a symlink), the
download is saved as `name-1.ext`, `name-2.ext`, … and the printed path says
which. Only the last segment of a Drive name is used, so a file shared as
`../../.zshrc` lands in your `--to` folder as `.zshrc`.

To stage a Drive file directly into an unsent Gmail draft, keep the current
Drive listing and use its row number:

```bash
co gmail draft list               # select an existing draft independently
co gdrive list -n 20
co gmail draft attach <draft-id> <Drive-file-id> --drive
co gmail draft attach <draft-id> <Drive-file-id> --drive --link
```

The first form reads the file into the Gmail draft without writing a local
copy. The link form changes neither Drive content nor sharing permissions.

### `co gdrive list --all` — Every file, with checksums

`co gdrive list` shows the 20 most recent files. With `--all` it pages to the
end, and the filters narrow it: `--type video` (or image, audio, pdf, folder,
doc, sheet, slides, or a MIME type), `--in <folder-id>` for one folder, and
`--mine` for files this account owns. `--json` prints one object per file,
with `md5`, `sha256` and `owned_by_me` wherever Drive has them; `co gdrive info`
includes them too.

```bash
co gdrive list --all --type video --mine --json | wc -l
```

### `co gdrive verify <files...>` — Is it already on Drive?

Before deleting local copies, check each one. A file is `on_drive` when this
account owns a Drive file with the same name, size and md5; `shared_copy` when
the same bytes are only in somebody else's file, which disappears if they
delete it, so it is not a backup; `differs` when a file of that name has other
bytes; `missing` otherwise. It reads only, and exits 0 only when every file is
`on_drive`. Nobody owns a file in a shared drive, so one counts as `on_drive`
only when `--in` names the shared drive folder it is in.

```bash
co gdrive verify ~/video-work/*.mp4 --json
co gdrive verify clip.mp4 --in <folder-id>
```

### `co gdrive share <id> <email>` and `co gdrive access <id>` — Sharing

`share` gives one person access to a file or folder at once, as `reader`
(the default), `commenter` or `writer`. Drive emails them unless
`--no-notify`. An address without a Google account needs that email. `access`
lists who can open it, and reads only.

```bash
co gdrive share <folder-id> intern@example.com --role writer
co gdrive access <folder-id>
```

### `co gdrive unshare <id> <email>` — Take access back

```bash
co gdrive unshare <folder-id> intern@example.com
```

Removes the access that address was given, at once and without an email. It
refuses the owner, and an address that is not on the list `access` prints.

### `co gdrive mkdir <name>` — Create a folder

```bash
co gdrive mkdir "Client films"
co gdrive mkdir Raw --in <folder-id>
```

Prints the new folder's id. Drive allows two folders with one name; this
command does not, and names the one that is already there.

### `co gdrive mv <id>` — Move or rename

```bash
co gdrive mv <file-id> --to <folder-id>
co gdrive mv <file-id> --name "Q3 final.pdf"
co gdrive mv <file-id> --to root          # back to the top of My Drive
```

Works on files and folders. A file takes on the sharing of the folder it moves
into, so check `co gdrive access <file-id>` when that folder is shared.

### `co gdrive put <path>` — Upload

```bash
co gdrive put report.pdf
co gdrive put ./out/report.pdf --name "Q3 Report.pdf"
co gdrive put film.mp4 --in <folder-id>  # into a folder, also on a shared drive
co gdrive put film.mp4 --in <folder-id> --json
co gdrive put interview.mov --quiet      # no progress lines
```

Uploads to the top of My Drive, or into the folder given with `--in` (`--folder`
is the same option). Prints the new file's id, size, md5 and link; `--json`
prints them as one object. Find a folder id with `co gdrive list --type folder`.

With `--in`, a file whose name is already in that folder is refused with exit
code 1, and the message has the id of the one that is there. Use `--name` for
another name, or `--keep-both` for a second file of the same name. `put` never
overwrites a file. Without `--in`, names are not checked.

A large file goes up in 8 MB chunks through one Drive upload session. While it
runs, a progress line (bytes, rate, time left) goes to stderr, so stdout holds
only the result. When the connection drops or Drive answers with a server
error, `put` asks Drive how much it already has and continues from there. After
5 retries in a row with no new bytes it stops with exit code 1.

The session lasts as long as the command. If you stop it and run it again, the
upload starts from the beginning. This differs from `get`, which can resume
from its `.part` file.

### `co gdrive rm <#>` — Trash

```bash
co gdrive rm 3 --listing <listing-id>
```

Moves the file to the Drive trash. It is **not** permanently deleted — restore
it from drive.google.com if that was a mistake.

## Piping

In a terminal you get a Rich table with truncated columns. When output is
piped, each file is one tab-separated row of `name`, `type`, `size`, the
**full file id**, and the **row number** used by `get`. The original four
columns keep their positions; the row number is column five:

```bash
co gdrive list -n 100 | cut -f4      # just the ids
co gdrive search report | cut -f1    # just the names
```

These commands also print a final tip line, which is not a file row. If parsing
rows, filter for five tab-separated fields first:

```bash
co gdrive list | awk -F '\t' 'NF == 5 { print $4 }'
```

The tip names a full ID. Row numbers remain column five and require the printed
listing token. Filter metadata and tip lines when parsing tab-separated rows.

## Using it from an agent

```python
from connectonion import Agent, GDrive

agent = Agent("assistant", tools=[GDrive()])
agent.input("What did I change in Drive this week?")
```

Or call it directly:

```python
drive = GDrive()
drive.list_files(last=20)
drive.search_files("report")
drive.download("1A2b3C4d5E6f7G8h", dest="downloads")   # inside the project
GDrive(allow_external_downloads=True).download("1A2b3C4d5E6f7G8h", dest="~/Downloads")
drive.upload("report.pdf")
```

## Troubleshooting

| Exit / result | Recovery command |
|---|---|
| 0, listing or search results | `co gdrive get <full-file-id>` |
| 0, empty search | `co gdrive list` |
| 1, missing permission | `co auth google` |
| 1, unknown row or unreadable cache | `co gdrive list` |
| 1, missing upload file | `co gdrive put <path to an existing file>` |
| 1, that name is already in the folder | `co gdrive put <path> --in <folder-id> --name <other name>`, or add `--keep-both` |
| 1, upload stuck after 5 retries | `co gdrive search <name>`, to see whether it arrived |
| 1, provider, connection, or local I/O failure | `co gdrive list` |
| 2, missing download argument | `co gdrive get --help` |

Provider error bodies are omitted. A lost upload response does not establish
that the upload failed. Inspect the latest listing before uploading again to
avoid duplicates. The printed recovery command remains visible through pipes.

- **"Google account not connected"** → run `co auth google`.
- **"Google Drive permission missing"** → your token predates Drive support;
  run `co auth google` again to re-consent.
- **`No file #N in your last listing`** → the number is out of range or the
  listing changed; run `co gdrive` to refresh the numbering.
- **A search finds nothing you can see in Drive** → Drive matches word
  prefixes, not substrings. Try the beginning of a word in the name.

## See also

- [`co gmail`](gmail.md) — the same shape for your Gmail mailbox
- [Google Integration](../integrations/google.md) — the OAuth scopes requested
