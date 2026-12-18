# The mailbox everyone shares

A sales team asked an agent to watch their quotes inbox. It wasn't anyone's own inbox. It was a shared mailbox, something like `quotes@`, that several people in the company read. `co outlook` could only read the signed-in person's own mail, so the agent had nothing to watch (#3738).

The obvious fix was to ask for more of Microsoft's permissions. That turned out to be the wrong direction. The full `co auth microsoft` grant can also send mail and write to the calendar, and an IT admin asked to approve all of that just so a script can read one inbox will usually say no. An unattended reader needs to read, and nothing else.

So there are now two pieces. `co auth microsoft --read-only` asks for mail reading only, including mail that others have shared with you (#3149). After that, `--mailbox quotes@example.com` points `folders`, `inbox`, `read` and `download` at the shared mailbox instead of your own, and `--folder "Inbox/Quotes"` picks a folder inside it.

The second surprise came from polling. A script that checks every ten minutes has to remember what it already handled, and Outlook's normal message IDs change when a message moves between folders. A rule that files a quote into a subfolder made the same mail look new again. Listings now ask for immutable IDs, so a message keeps its ID wherever it moves, and `--since`/`--until` give the script a clean window to page through.

What we haven't checked yet: an admin approving the read-only grant on a real company tenant. That is the step that decides whether this is usable, and it's the first thing to test in 1.9.9a1.
