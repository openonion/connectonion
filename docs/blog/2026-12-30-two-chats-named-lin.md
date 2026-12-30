# Two chats named Lin

I gave two contacts the same display name, 小林, in a test export. Then I asked
`co wechat` to read 小林. Picking the first row would have looked convincing.
Only one of the two contacts had written anything.

The offline reader prints both IDs on the error stream and leaves standard
output empty. A person can pick an ID. A script waiting for messages gets
exit code 2. The distinction caught a mistake in my own test. I was looking
for the IDs on standard output.

I split a draft and a signed contract across two files. The signed copy
went into the first file, with a timestamp in milliseconds. The second file
held the older draft, dated in seconds. Reading the files in order would
have put the draft last. The reader converts both times before choosing
the latest messages.

Then I locked the second file. The first file still had a perfectly good
search result. Printing that result would have hidden the gap from anyone
who saved the output. So the command waits for the last file before printing
a match. On a large export that means a longer wait for the first line.

These tests use invented SQLite files. A successful read tells us what was
in the selected copy. It can't tell us what the Windows client left out.
