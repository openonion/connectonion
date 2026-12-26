# Asking for one more thing

`co gtasks`, `co meet` and `co excel` could not work for anyone who signed in the normal way. Each needs a permission the sign-in never asked for. They said so clearly, before sending anything, and that was all they could do.

The short fix was to add the three permissions to the sign-in everyone uses. We didn't want that. Excel's API needs write access to files even to read one cell, and someone who only wants their mail read should not be asked for it. So each is now a separate step: `co auth google --tasks`, `co auth google --meet` and `co auth microsoft --excel`. Teams transcripts already worked this way.

Google and Microsoft needed opposite handling. Microsoft remembers what an account approved before, so we ask it for one permission and exchange the result for a token that covers everything. Google issues a token for exactly the list you send. Asking it for Tasks alone would have produced a working Tasks token, and `co gmail` would have stopped reading mail the next minute. Google does offer to merge earlier approvals, but that can also bring back permissions a person had since chosen to do without. So we send the permissions already saved plus the new one, and Google shows that whole list again.

That list has tick boxes, which means it can come back shorter than it left. If anything is missing, or the approval came from a different account, nothing is saved. The old sign-in keeps working and the message names what was not granted.

There are limits. Google has to review an app before it can ask strangers for these two permissions without a warning, and we have not been through that review for them. The Tasks and Meet services also have to be switched on in our Google project. The sign-in server needs its own small change first.
