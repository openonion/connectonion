# The night both computers read the same mail

Imagine leaving a laptop open on the desk beside a Mac mini. Both have access to the same Gmail account. Both wake up for their scheduled REM round. The laptop reads a message and pays for a summary. The Mac mini can do exactly the same thing a second later. Each holds its own notebook lock, and both locks worked perfectly.

We could merge the two summaries in the morning. By then the owner has already paid twice.

So we tried moving the decision to the start of the round. In a test with two synthetic notebooks we made opening the Gmail client on the standby computer fail the test. The standby finished its batch with zero model attempts and never opened the client. The harder part was letting that computer take over.

Consider what happens if a laptop hands off a partially read mailbox and its Wi-Fi drops. Did the other computer get the file? Starting again on the laptop would be convenient. It could also put us right back where we started.

In this preview the laptop pauses before the encrypted grant becomes available. The grant carries the last confirmed position, pending headers and the saved extraction for the unfinished batch. The other computer checks the account and the transfer number before it resumes. We tried losing the file, issuing another copy and switching back. Replaying the old file after the switch failed.

That choice has a cost. A lost transfer can leave both computers idle until the owner repeats the grant. And if a computer crashes after the model answers but before the summary reaches disk, the next run may still have to pay for that call. Those are the two places to look first when testing the handoff on real computers.
