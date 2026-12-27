# co onedrive

Files in your own OneDrive, by path, and in a OneDrive or SharePoint folder that
someone shared with you by link. Text with `://` in it is a link; anything else
is a path in your own OneDrive.

## Your own OneDrive

```bash
co auth microsoft                                             # once; enough to read
co auth microsoft --excel                                     # once; adds write access to your own files

co onedrive ls                                                # the top of your OneDrive
co onedrive ls "Documents/2026" --json                        # one JSON object per item
co onedrive search "Q3 report" -n 10                          # by name and content; prints paths
co onedrive get "Documents/2026/report.pdf" --to ~/Downloads
co onedrive put report.pdf --in Documents/2026                # add --replace for a file of the same name
co onedrive mkdir Documents/2026/Invoices
co onedrive mv Documents/draft.pdf --to Archive --name final.pdf
co onedrive rm Documents/old.pdf                              # to the recycle bin
```

Write a path as OneDrive shows it, from the top, with `/` between folders. `/`
alone is the top. Quote a path with spaces. `ls` and `search` print full paths,
so a line's first column is what the next command takes.

The normal `co auth microsoft` sign-in may read your files but not change them.
`put --in`, `mkdir`, `mv` and `rm` need `Files.ReadWrite`, which
[`co auth microsoft --excel`](../integrations/microsoft.md#excel-added-on-its-own)
adds to the sign-in you have. Without it they stop before changing anything and
name that command.

## A folder shared by link

The `https://<tenant>-my.sharepoint.com/:f:/g/personal/...` or
`https://1drv.ms/...` link they sent.

```bash
co auth microsoft                                             # once
co onedrive ls  <share-link>                                  # what the folder holds
co onedrive get <share-link> report.pdf --to ~/Downloads      # download one file
co onedrive put signed-letter.pdf --to <share-link>           # upload into the folder
co onedrive put v2.pdf --to <share-link> --replace            # replace a file of the same name
```

## Who can do what

Access comes from the link and your Microsoft sign-in together.

- A link that lets anyone **edit** is enough for `put`, even from a personal
  account (outlook.com), where `co teams` does not work.
- A link that only lets people **view** allows `ls` and `get`. `put` then
  stops with HTTP 403 and says the link does not let your account add files.
- A link shared with **specific people** works only when you are signed in as
  one of them. Otherwise Microsoft answers 404, and the error says to check the
  link or sign in with the account it was shared with.

The full `co auth microsoft` sign-in asks for OneDrive and SharePoint access.
`co auth microsoft --core` does not, so `co onedrive` asks you to sign in again.

## What it changes

- `ls` and `search` only read.
- `get` writes one new local file and never overwrites one.
- `put` adds one file to a folder that is already there. If a file of that name is already
  there, nothing is uploaded unless you pass `--replace`. Files over 4 MB go up
  in 5 MiB chunks through an upload session.

- `mkdir` makes one folder. The folder it goes in must be there, and a taken name
  is refused.
- `mv` moves, renames, or both. It refuses a taken name and says what is there. A
  moved file can be opened by everyone who can open its new folder, so an
  unattended agent has to ask first.
- `rm` moves a file, or a folder with all it holds, to your OneDrive's recycle
  bin. Restore it on onedrive.com. An unattended agent has to ask first.

To undo a `put` into your own OneDrive, use `rm`. In a shared folder, delete the
file in OneDrive or SharePoint.

## For agents

```python
from connectonion import Agent, OneDrive
agent = Agent("files", tools=[OneDrive()])
```

For your own OneDrive the tool has `list_onedrive(folder)`,
`search_onedrive(words, last=20)`, `download_from_onedrive(path, to)`,
`upload_to_onedrive(path, folder, replace=False)`, `make_onedrive_folder(path)`,
`move_in_onedrive(path, folder, name)` and `trash_in_onedrive(path)`. For a share
link it has `list_shared(link)`, `download_shared(link, name, to)` and
`upload_to_shared(path, link, replace=False)`.
