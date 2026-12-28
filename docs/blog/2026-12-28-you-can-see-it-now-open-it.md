# You can see it, now open it

`co sharepoint` could find a site, list its libraries and list the files in them. Then it stopped. An agent asked "what does the plan on the project site say?" could answer that a file called `Plan.docx` exists.

```bash
co sharepoint get <drive-id> <file-id> --to Downloads
```

It saves the file under its own name and never replaces one that is already there. Give it a folder by mistake and it prints the command that lists that folder.

`co onedrive get` already knew how to save a file from Microsoft, so both now use the same code. Moving it showed one thing to fix. Microsoft hands out a temporary address for each download, and anyone who has the address can open the file. If a download was refused, the error an agent received from our OneDrive tool included that address. It now gives the HTTP status and leaves the address out.

We ran it on a personal OneDrive, which answers the same requests, and compared the saved file with the size and checksum Microsoft gives for it. We have not run it on a company SharePoint site yet.
