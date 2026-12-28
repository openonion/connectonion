# Five seconds was not our idea

*2026-12-26*

`co outlook send` with a few attachments could answer "Microsoft connection failed; inspect state before retrying a write", while the mail was already on its way. The obvious next move is to send it again, and then the other person has it twice.

Nobody here had decided how long to wait for Microsoft. The library we use for web requests gives up after five seconds when you do not say otherwise, and in the mail and calendar code we never said. Other parts of the same package did: OneNote had met this limit on a real notebook and set its own sixty seconds. OneDrive and Teams set theirs. Mail, where giving up early costs the most, still had the default.

To see it, we ran the real command against a small local server that takes the mail and answers after seven seconds. Before the change the command reported a failure at 5.2 seconds, and the server had the mail. Now it waits, and says "Sent" at 7.2.

The wait is up to sixty seconds for an answer, and ten to reach Microsoft at all. The second number is for the mail listeners, which use the same code and should soon notice that the network is gone.

A default is a decision too. It is just made by someone who does not know what you are sending.
