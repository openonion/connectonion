# The weekly meeting that was not there

`co apple-notes`, `co apple-reminders`, `co apple-calendar` and `co apple-mail` let an agent on your Mac read those four apps, and add to them when you pass `--yes`.

Apple has no public API for them. Each command runs a small script through macOS's own automation, the route `co imessage` already uses. Your text travels as an argument. It is never pasted into the script, so a quote in a note title stays a quote.

Calendar needed the most thought. Ask it for the events between Monday and Friday and it compares dates on the stored event. A meeting that has repeated every Tuesday since March is stored once, in March. A plain date search leaves it out and says nothing.

An agent told "Tuesday is free" would book over it. So `events` returns two lists: the one-off events in your range, and every repeating event with its first time and its rule. The agent has to work out the Tuesdays itself. That is more work, and it can see that the meeting exists.

Other limits are in the help text too:

- Notes come back as plain text. A locked note says it is locked.
- There is no command to append to a note. Automation can only replace the whole text, and attachments may not survive that.
- Mail makes drafts. No command sends them.

I wrote this on a Mac with its screen locked. macOS asks for permission in a dialog, and nobody was there to click it. The scripts compile and the tests pass against a stand-in for the apps, but no command here has read a real note yet. That is why the help still begins with "Experimental".
