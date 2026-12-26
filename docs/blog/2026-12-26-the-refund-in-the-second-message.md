# The refund in the second message

*2026-12-26*

`co intercom` started as a plan to use Intercom's own server for agents. That server covers workspaces hosted in the US and Europe, and its page says that Australia is not supported yet. The plan was a clear message for Australian users.

Intercom also publishes a description of its ordinary API on GitHub, and that one lists a server in Australia next to the other two. So the message is gone, and `co env set INTERCOM_REGION au` took its place.

The description held a warning too. Intercom's search looks into a field called `source.body`. The source of a conversation is its first message.

We put two invented conversations behind a small stand-in for Intercom, with the search built as the description says. Sam opens with "I want a refund". Kim opens with "I cannot sign in", and asks for a refund in the next message. A search for "refund" returned Sam.

An agent that counts complaints this way counts too few and has no reason to doubt it. We found no way to search the replies, so `co intercom search` says so in its help and in every answer:

```json
{"found_in_all": 1, "searched": "subject and first message, not the replies"}
```

Reading has a trap of its own. Intercom returns replies and internal notes in one list. "We are looking at it" and "second time this month, offer 50% only" look alike, and the second was never meant for the customer. `co intercom read` marks each message as seen by `everyone` or by the `team only`.

There is no command that writes to a customer. Notes and closing show a preview until `--yes`.

`co intercom` is experimental. If it misses a conversation it should have found, write to aaron@openonion.ai with the command you ran.
