# Why renaming a task can make it appear twice

The phone keeps a local copy of a task while it waits for the Mac to accept it. To decide when to remove that copy, the phone compares the request key, the Bot and the title with the row the Mac sends back.

That last check matters when you dictate a long request. If the Mac shortens the title to fit on one line before it replies, the phone sees a different task. The local copy and the new row can both stay on screen.

The proposed fix keeps the original title for that comparison. The list reads a separate display title. Renaming the task adds an event to the same history, so a second device can detect an edit made elsewhere.

There is another receipt to protect. A follow-up can be waiting for the Bot when someone changes the title. We added a test that changes the title during that wait. The pending reply still belongs to the same turn, and the Bot gets the request once.
