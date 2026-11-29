# The levels page never said what a level could run

The page that explains `admin`, `whitelist`, `contact` and `stranger` is careful about who is *answered*. It has a table of `trust:` values, a table of who wins in a WhatsApp group, and a note that `co whatsapp consume` passes the caller to the command. What it never says is what being a contact actually lets someone run — and that turned out to be the part that mattered.

Measured on HEAD, with the whitelist that ships in `host.yaml`:

```
co gmail search …      -> command          (allowed outright)
co browser …           -> command          (allowed outright)
co env                 -> command          (allowed outright)
co email send …        -> external_effect  (needs approval)
co deploy              -> publication       (needs approval)
```

Direct execution requires `admin`, `whitelist` or `contact` (`network/host/server.py:84`), and a contact is not asked for a whitelisted tool. So a contact reads the owner's mail and drives the owner's **logged-in browser** with no prompt anywhere. The two commands that do stop for approval stop for the wrong person: `external_effect` is not a special class, so `co email send` never stops for the owner at all, and a special class stops for the owner only when nobody is connected (`approvals.py:123`) — with a client connected, the requester answers its own call.

None of that was hidden in the code on purpose. It is what a level system looks like when the documentation tracks the admission half and leaves the reach half to be discovered by whoever runs into it. The page now says both halves, and links the open decision (#2506) rather than describing as policy something the owner is in the middle of changing.

Two things the page still cannot answer for a reader. A contact's reach through the browser is not listable — `co browser` is a general-purpose driver, so "reads mail" is one consequence among many. And the approval gap depends on whether anyone is connected at the moment of the call, which a reader has to reason about rather than look up.

The fix for the behaviour is a separate, smaller change. This one is only the sentence that should have existed first: a level decides reach, and reach is worth stating beside admission, because the person deciding whether to add someone to `contacts.txt` is deciding about exactly this.
