---
description: A partner sent a SharePoint folder link and asked for a signed PDF in it. co had no command for that, co teams refuses personal Microsoft accounts, and the browser could not start. Now it is co onedrive put.
tags: [Microsoft, OneDrive, CLI]
---

# A PDF into their folder

A partner sent a link to a SharePoint folder
(`https://<tenant>-my.sharepoint.com/:f:/g/personal/...`) and asked for a signed
PDF in it. That should be one step, and it was three dead ends:

- no `co onedrive` or `co sharepoint` command existed;
- `co teams` refuses personal Microsoft accounts, and ours is one;
- the browser fallback could not start in that shell.

Microsoft Graph has a door for exactly this: `/shares/{id}/driveItem` turns a
sharing link into the folder it points at. It works from any account the link
lets in, a personal one included. Now:

```bash
co onedrive put signed-letter.pdf --to <share-link>
co onedrive ls <share-link>
co onedrive get <share-link> report.pdf
```

`put` never replaces a file of the same name unless you add `--replace`, and
files over 4 MB go up in chunks. When the link does not allow what you asked,
the error says that in words about the link, not as "Microsoft permission
denied":

- 403 means view-only, so ask for an edit link;
- 404 means the link has expired or was shared with someone else.

Agents get the same thing as a tool: `OneDrive()`.
