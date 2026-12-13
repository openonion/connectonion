# The inbox was empty. There were ten messages.

We linked a Discord account, checked the connection and found zero unread messages. We opened a recent conversation and found five messages each way. The listener had been offline. What looked like a count of messages waiting in Discord was a count of files waiting on this computer.

We already had a way to deliver a message. Each arrival gets a line in a log and a file in a queue. A worker can claim the file and reply. Running yesterday’s conversation through that path would give a worker a chance to answer yesterday’s questions all over again.

So we tried writing only the log. Then we tested a reconnect.

If a process dies between writing a log line and creating its queue file, the next delivery of that message repairs the missing file. We had just built an importer that left every message looking like a crash.

An imported line now carries a history flag. When the same message arrives again, the inbox can tell why the file is missing. A live message interrupted between writes still gets its file back. A historical message stays in the archive.

We tested one conversation in a temporary inbox. We could search both sides, read an individual message and replay the same page offline. The replay added zero messages. The queue stayed empty. That last zero was finally the answer to the question we meant to ask.

There’s a separate cost to fetching history. Discord forbids automation of personal accounts and may terminate one. The import command previews offline, and ordinary searches never fill gaps on their own.
