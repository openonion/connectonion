---
description: Two Macs signed in to Gmail should find each other without an address or pairing code. An unsent draft lets REM discover the other device while keeping ownership a separate decision.
tags: [REM, Design]
---

# A mailbox for device discovery

The question started with an old MacBook Pro and a newer Mac on the same
Gmail account. The owner knew both were his. REM knew only the address of
the machine it was running on. Asking him to copy a pairing code would
make him shuttle a piece of information between machines that already had
a place in common.

A device card can sit in that common place as a Gmail draft. The command
writes it with no recipients and signs it with the device's key. When a
second Mac scans the drafts, it can verify the other public key and see
which Google account the card names. Each notebook creates a pending
question. The owner sees the other machine's address without looking up
his own network settings or sending an email to himself.

We considered using that same draft to carry approval. A valid signature
proves which key wrote the card. The receiver still needs to know who can
approve devices for the notebook, since permission to write a draft is
widely useful and can be shared. This preview stops at pending questions.
A notebook needs a separately verifiable owner decision before a device can
receive its pages.

A fixture runs the two notebooks against one draft store. Both find the
other and create one Task each. Repeating the scan after a draft is replaced
or a machine is renamed keeps the original Task. The fixture also checks
that a bad signature and a different account leave no question. The next
check is running the install on both Macs, where the real draft list and
account grant can exercise the same path. [Design issue](https://github.com/openonion/connectonion/issues/3659)
