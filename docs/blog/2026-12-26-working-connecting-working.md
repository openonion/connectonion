# Working, connecting, working

*2026-12-26*

You send a Bot a message, and the chat says it is working. A moment later it says it is connecting. Then it says it is working again. It looks as if something broke and started over, and you wonder whether to send the message a second time.

Nothing had broken. Five test runs with real Codex Bots all did the same thing. The first "working" was only the value the status was created with, before any engine had been asked for anything. Codex then said it was connecting, which was true, and wrote over it.

The obvious fix was one word: start with "connecting". Before changing it we looked for everyone who moves a Bot on from that first word, and found only Codex. Claude Code and Antigravity never report a stage. For their Bots the lucky default had been right by accident, and the one-word fix would have left them saying "connecting" until the reply arrived.

So the Host now says "working" for those two as it hands them the message, and Codex still speaks for itself. The new test runs one Bot of each kind with a stand-in for the engine. We have not yet timed it with all three real ones.

A default is also a claim. This one was made before anybody knew the answer, and it was right just often enough that nobody asked who was making it.
