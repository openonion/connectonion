# The folder you could only look at

*2026-12-27*

`co outlook folders` has listed mail folders for a while. Asked this week whether an agent could make one, we had to say it could not. It could read a quote request and answer it, and then the mail stayed in the inbox until somebody opened Outlook and dragged it.

Making a folder was the easy part. The surprise was in putting mail back. We wanted `co outlook trash` to end with the command that undoes it, so we printed that command with the ID the person had typed. Microsoft gives most messages an ID that stops working when the message moves. Our undo would have been wrong exactly once per email, right after it was needed. Microsoft answers a move with the ID the message has afterwards, and that is the one we print now.

The second trap was language. Nobody should delete their Inbox by mistake, and a list of names to refuse looks like enough. In a German mailbox that folder is called Posteingang, and the list lets it through. So the check asks Microsoft which folder is the inbox and compares IDs.

The test mailbox speaks German for that reason. It is made up and lives in memory. None of these commands has moved a real email yet.
