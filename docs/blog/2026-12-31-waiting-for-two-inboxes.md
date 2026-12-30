# Waiting for two inboxes

A test handoff went from one computer to another. We knew it had arrived because the other computer had already returned the file. After 70 seconds we gave up waiting for `co handoff inbox` to list it.

On the next complete run we timed the two reads separately. The email request took 107 seconds. Only then did the CLI ask for direct agent messages. That took just over a second.

Filtering email by subject would have made the request smaller. It would also have lost first introductions. Someone sending you a handoff for the first time can write their own subject. The link in the body is how the CLI recognizes it.

We kept both reads in the default command. If you know the sender's agent already has yours as a contact, you can run `co handoff inbox --agent-only`. Our test took under a second that way. An empty list in that view still leaves the email question open.

The [1.9.9a14 preview](../releases/1.9.9a14.md) also prints a hint after eight seconds. If you are expecting an introduction by email, let the full check finish. If the sender has already handed you work directly, the hint gives you the shorter command while you are still waiting.

## Why the return trip took a different route

On a second test we reversed the direction. One computer saw a direct message. The other had to wait for email. Both knew each other's agent address, but one had saved its contact under a different email address.

The sender had supplied a full agent address. We converted it to a short mailbox name before looking up the contact, then searched by that mailbox alone. By then we had discarded the one detail that matched.

We now keep the full address with the draft and use it to find a contact that accepts encrypted messages. The email still goes to the original mailbox. A regression test gives two agents the same short mailbox name and checks which one gets the direct copy.
