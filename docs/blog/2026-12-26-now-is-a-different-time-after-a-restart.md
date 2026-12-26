# Now is a different time after a restart

*2026-12-26*

`co outlook listen` starts from now. A mailbox can hold ten years of mail, and nobody wants all of it handed to an agent on the first day. After each look at the mailbox it saves a link from Microsoft that means "continue from here".

Now turned out to be the weak part. Each start worked out its own, and it was written down nowhere until the first look had succeeded. Start the listener at nine with no network, restart it at half past, and it began at half past. The mail in between was never fetched.

The saved link had the opposite problem: it was kept too faithfully. Microsoft can forget a link, and says so with one particular code, which the listener handled. If Microsoft refused the link with a plain "bad request", the listener stopped and left the link in its file. Every later start read the same link and stopped again, until someone deleted the file by hand.

The listener now writes down when it first started, before asking for anything. A refused link is dropped once and the folder is read again from the last mail delivered. If that is refused too, it stops.

We tried this with made-up answers, not a real mailbox. A default like "now" is only a default the first time. After that it is a fact about the past, and it has to be saved like one.
