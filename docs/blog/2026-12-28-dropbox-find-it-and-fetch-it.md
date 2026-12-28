# Find it and fetch it

`co dropbox` could list a folder and describe a file. If you did not know which folder, you listed them one by one, and when you found the file you still could not read it.

```bash
co dropbox search "lease 2026" --path /Contracts
co dropbox get "/Contracts/Lease 2026.pdf" --to Downloads
```

`search` prints Dropbox's own answer, with a cursor when there are more matches. `get` saves one file and never replaces one that is already there. If the download breaks off, the half file is removed.

Dropbox hands out a link for each download that works for four hours without a sign-in. We never print it, not even when a download fails.

Downloading needs one more permission, `files.content.read`. If your Dropbox app was made without it, tick it on the app's page and run `co dropbox connect` again. Dropbox names a missing permission in a field our error messages did not read, so all you saw was that the credential was refused. The message now includes what Dropbox said.

We built this from Dropbox's published API description and tested it against stand-in answers. It has not run on a real Dropbox account yet.
