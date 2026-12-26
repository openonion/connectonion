# What did Alex say about the invoice?

*2026-12-25*

Five days after `co imessage` shipped, someone asked for an iMessage command
line that works like the WeChat one. We already had a command with that name.
It could not do what they meant.

`co imessage listen` starts at the newest message, so an agent sees what
arrives from now on. `co wechat read` and `co wechat search` look backwards.
A question about last month's invoice needs the second kind, and on iMessage
the only answer we had was "start listening and wait".

The history was in the same file all along. `co imessage recent`, `read` and
`search` now query it directly, read-only, with no listener running.

**One person turned out to be two chats.** Messages keeps a row for iMessage
and another for SMS with the same phone number. Reading by row would show half
a conversation and look complete. The commands join the rows by number, so a
text sent when the data was off sits in its place between the blue ones.

**A name can fit two groups.** The WeChat command takes the first match. Here
`read climb` with two climbing groups lists both and stops, because an agent
that reads the wrong group has no way to notice.

On an invented database of 300,000 messages, on Linux, a search that finds
nothing takes about a second and a half. It has to decode every message, since
newer macOS keeps the text inside a blob that SQL cannot search.

Two limits are printed where they matter. Only messages on that Mac are
searched, and older ones may still be in iCloud. Names from Contacts are not
read yet, so `read Mum` tells you to use the number.

The command is Experimental. If a chat comes out wrong on your Mac, write to
aaron@openonion.ai and say what `co imessage read` showed.
