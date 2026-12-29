# One publisher stopped the rest

*2026-12-28*

`co sub` with no arguments refreshes every publisher you follow. If one of them
could not be verified, the command ended there, in 58 lines of Python:

```text
ValueError: publisher signature belongs to a different address
```

The refusal was right. The record named another address, so its skills must not
be installed. But the message did not say which publisher it was, so there was
nothing to remove, and every publisher after it in the list kept its old skills.

Stopping at the first failure was a choice. The guide said that carrying on
would hide real problems, and to look again if someone hit it. Someone did.

Now the refresh names the one it refused and goes on:

```text
✗ design-notes (0x7b1e…) not refreshed: publisher signature belongs to a different address
  To stop following it: co sub remove design-notes

4 of 5 refreshed. A refused publisher keeps the skills it already installed.
```

The command still exits with 1, so a scheduled refresh does not report success.
A server that cannot be reached at all still stops the command, because every
other publisher is behind the same server.

We do not know yet why that record had another address. It may be a publisher
with a new identity, or a wrong answer from the relay.
