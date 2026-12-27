# Seven megabytes to Bob

Alice asks her agent to mail Bob a short film. `co outlook send` answers:

```
Attachments exceed Outlook's 3MB send limit.
```

Outlook has no such limit. In Outlook itself she could have attached a file many
times that size. Three megabytes is what Microsoft Graph takes in one request
together with the message, and we had made it a rule for the whole mail.

## What changed

The limit is now 25 MB in total. Under 3 MB nothing is different: one request,
and the mail is gone. Over it, `co` does what Outlook does:

1. make a draft
2. upload each large file to the draft in parts
3. send the draft

`reply`, `--draft` and `--at` work the same way, and a reply stays in its thread.

If an upload fails halfway, the draft is deleted. Otherwise a mail that looks
finished but lacks its attachment would wait in Drafts for someone to send.

A 7 MB file took two seconds to send. The copy that arrived had the same checksum
as the one on disk.

Making a draft needs the `Mail.ReadWrite` permission, which `co auth microsoft`
asks for by default. A sign-in without it is told so before anything is created.
