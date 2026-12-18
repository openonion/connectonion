# co onedrive

Files in a OneDrive or SharePoint folder that someone shared with you by link:
the `https://<tenant>-my.sharepoint.com/:f:/g/personal/...` or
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

- `ls` only reads.
- `get` writes one new local file and never overwrites one.
- `put` adds one file to the shared folder. If a file of that name is already
  there, nothing is uploaded unless you pass `--replace`. Files over 4 MB go up
  in 5 MiB chunks through an upload session.

To undo a `put`, delete the file in OneDrive or SharePoint; `co onedrive` does
not delete.

## For agents

```python
from connectonion import Agent, OneDrive
agent = Agent("files", tools=[OneDrive()])
```

The tool has `list_shared(link)`, `download_shared(link, name, to)` and
`upload_to_shared(path, link, replace=False)`.
