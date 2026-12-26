# A mail reader that can only read

Picture a small accounting firm. Its office manager wants an agent to watch the shared `invoices@` mailbox overnight and file what arrives. The agent never needs to send a message or move one, and the firm's IT contractor will approve exactly that much and no more. `co auth microsoft --read-only` was built for this person (#3738). Through OpenOnion's own Microsoft app it did not work at all: the server answered `Unknown profile 'read-only'`, and the only way in was to register your own app in Microsoft Entra and pass `--app-id`.

Adding the profile was the easy part. The interesting question was what "read-only" has to mean after the first sign-in.

**A refresh could quietly become a full mailbox key.** To keep sign-ins working for older users, the server refreshed every Microsoft token with `.default`, which asks Microsoft for everything this user, or their tenant admin, has ever approved for the app. That is right for the core and full sign-ins. For a reader it is wrong: if the contractor had once approved the full profile for the rest of the firm, the overnight agent's next refresh would come back able to send mail. The CLI's own scope check would then refuse the token and the reader would stop working.

So a read-only account now says which profile it is on every refresh. The CLI already remembers that the account is a mail reader. The server asks Microsoft for exactly the reader's scopes, `User.Read`, `Mail.Read` and `Mail.Read.Shared`. If Microsoft still answers with more, or does not say what it granted, the server refuses to pass the token on. The sign-in has the same guard. The server keeps nothing new to know which profile a sign-in belongs to: the one-time OAuth state for a read-only sign-in is issued under its own provider name, and that record is deleted when the sign-in finishes.

**The approval link has to match the request.** When an organisation blocks user consent, the CLI prints a link an administrator opens once. That link approved the full profile, which asks the contractor to approve sending mail, OneDrive and Teams for an agent that reads one mailbox. A refused read-only sign-in now prints `admin-consent?profile=read-only`, says in one sentence that it approves reading mail only, and ends with `Next: co auth microsoft --read-only`.

**Nothing changes for everyone else.** A core or full account sends the same refresh as before and gets the same answer. An older CLI that sends no profile gets the old behaviour. The reader is still one command with no new flags.

What we did not check: a real Microsoft tenant. The tests fake Microsoft's token responses, including a widened one, and each guard was removed once to confirm its test fails without it. Whether Microsoft ever widens an explicit-scope refresh in practice is something the first real reader will tell us.
