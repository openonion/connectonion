# GDrive

Give your agents Google Drive access — list, search, download, and upload files.

## Usage

**Option 1: Import directly**

```python
from connectonion import GDrive

agent = Agent("assistant", tools=[GDrive()])
```

**Option 2: Copy and customize**

```bash
co copy gdrive
```

```python
from tools.gdrive import GDrive  # Your local copy
```

## Quick Start

```python
from connectonion import Agent, GDrive

drive = GDrive()
agent = Agent("assistant", tools=[drive])

agent.input("What did I change in Drive this week?")
agent.input("Download the Q3 report to my Downloads folder")
```

## Setup

```bash
co auth google
```

Drive was added to the requested scopes **after** Gmail and Calendar. If you
authorized before that, run `co auth google` once more — a token refresh cannot
widen scopes, so an older token has everything except Drive.

## Methods

| Method | Returns | What it does |
|---|---|---|
| `list_files(last=20)` | `list[dict]` | Recently modified files, newest first |
| `search_files(query, last=20)` | `list[dict]` | Files whose name matches |
| `list_recent(last=20)` | `str` | Same as `list_files`, formatted for reading |
| `search(query, last=20)` | `str` | Same as `search_files`, formatted for reading |
| `download(file_id, dest=".", progress=None)` | `str` | Save a file locally; binary files stream into `NAME.part`, resume on a rerun, and are size- and md5-checked. `progress` is called with one status line at a time |
| `upload(path, name=None, progress=None)` | `dict` | Send a local file to Drive in 8 MB chunks; a dropped connection continues from what Drive already has. `progress` is called with one status line at a time. `folder` is a Drive folder id; a name already in it raises `FileExistsError` unless `keep_both` |
| `delete(file_id)` | `str` | Move to trash (recoverable) |

The `list_*` methods return data for programmatic use; `list_recent`/`search`
return the readable text an agent shows a user. Each file dict is:

```python
{
    "id": "1A2b3C4d5E6f7G8h",
    "name": "Q3 Report.pdf",
    "type": "application/pdf",
    "modified": "2026-07-26T14:30:00.000Z",
    "size": 248000,          # 0 for folders, shortcuts, and native docs
    "link": "https://drive.google.com/file/d/1A2b3C4d5E6f7G8h/view",
}
```

## Three things that will surprise you

**Search matches word prefixes, not substrings.** Drive's `name contains`
operator works on token boundaries: on a file named `HelloWorld`, searching
`Hello` matches and `World` does not. An empty result does not mean the file
is absent.

**Google Docs, Sheets, and Slides are exported, not downloaded.** They have no
file bytes of their own, so `download()` converts them and adds the matching
extension:

| In Drive | Saved as |
|---|---|
| Google Doc | Markdown `.md` |
| Google Sheet | CSV `.csv` — **first sheet only** |
| Google Slides | PDF `.pdf` |
| Google Drawing | PDF `.pdf` |

Folders and Forms have no export format at all; `download()` raises with a
clear message rather than writing something unopenable. Shortcuts resolve to
whatever they point at.

**Downloads never replace a file, and agents stay in the project.** A Drive
name is picked by whoever shared the file, so `download()` keeps only its last
path segment (`../../.zshrc` lands as `.zshrc` in your folder), never writes
through a symlink, and gives a taken name a `-1`, `-2`… suffix instead of
overwriting. By default the destination must be inside the project; pass
`GDrive(allow_external_downloads=True)` when your own code, not a model, picks
the folder. The `co gdrive` CLI does that, because there you typed `--to`.

**Deleting trashes.** `delete()` moves the file to the Drive trash rather than
destroying it, so an agent calling it by mistake stays recoverable from
drive.google.com.

## Complete Example

```python
from connectonion import Agent, GDrive

drive = GDrive()

# Find and fetch, programmatically (into the project; see above for elsewhere)
matches = drive.search_files("invoice", last=5)
for f in matches:
    print(f["name"], f["size"], f["link"])

if matches:
    drive.download(matches[0]["id"], dest="downloads")

# Or hand it to an agent and let it decide
agent = Agent("assistant", tools=[drive])
agent.input("Find my most recent invoice and download it")
```

## Scope

Uses the full `https://www.googleapis.com/auth/drive` scope. The narrower
`drive.file` scope only grants access to files the app itself created — it
cannot see anything you made in the Drive web UI, which would leave
`list_files()` essentially empty.

## From the terminal

The same tool backs [`co gdrive`](../cli/gdrive.md):

```bash
co gdrive                          # 20 most recently modified
co gdrive search report
co gdrive get 3 --listing <listing-id> --to ~/Downloads
co gdrive put report.pdf
```

## See Also

- [`co gdrive`](../cli/gdrive.md) — the CLI wrapper
- [Gmail](gmail.md) — the same shape for mail
- [Google Integration](../integrations/google.md) — OAuth scopes requested

### Read-only metadata in the 1.8.4 candidate

`get_info(file_id)` resolves shortcuts and returns metadata, `raw_size` (None
when absent), `export_type`, `export_suffix` and unknown `export_size` without
reading file bytes. `get_account_email()` asks Drive for the authenticated
account. Shortcut cycles, chains beyond 20 entries and trashed targets fail.
The CLI exposes this through `co gdrive info <full-file-id> --json`.
