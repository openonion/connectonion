---
description: How the device scan keeps an unanswered question in place when the shared mailbox shows a rush of new cards.
tags: [REM, Design, Devices]
---

# When a mailbox finds fifty devices

Finding a second laptop in a shared mailbox should leave one question for its
owner. A busy mailbox can make a much larger claim. Fifty distinct signed cards
would have meant fifty questions, even if none belonged to the owner.

The scan now leaves room for ten open questions per local device. Existing
questions keep their places. A second scan can still report the cards it saw
and how many are waiting, without adding another ten questions. Closing a
question frees one place and keeps its previous decision in the Task.

In a test with fifty cards, two simultaneous scans saw the same ten questions.
One closure freed exactly one place. This keeps discovery bounded while the
design for authorizing a device is reviewed separately.
