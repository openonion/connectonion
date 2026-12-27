# Gmail has no folders

Alice wants her agent to put a receipt in a folder called Receipts. `co gmail` could add a label to a message, but only a label that already existed, and nothing in it could make one. She had to open Gmail first.

So we added `co gmail label create`, and `co gmail move` to file a message. The second one looked like a single request. A folder holds a message in one place. In Gmail the inbox is itself a label, and so is the trash, so moving means adding one label and taking another away.

That mattered most on the way back. `move --to inbox` could have added the inbox label and stopped. For an archived message that is enough. A message in the trash would have carried both labels, and Gmail empties the trash after 30 days. The command now looks at where the message is and takes it out of the trash first.

Nesting had the same surprise. Work/2026 sits under Work only because its name starts that way. Google's guide to labels does not say what happens to it when Work is renamed, so we rename it too, after checking that none of the new names is taken.

All of this was tried against a made-up mailbox: the tests read the exact requests Gmail would receive. Nobody has yet run it on a real account.
