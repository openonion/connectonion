# The note that can send an email

*2026-12-26*

A small agency keeps its customers and deals in HighLevel. Someone calls and asks for a March start, and an agent could write that down. A note on a contact sounds like the safest thing a program can write: it is internal, and nobody outside sees it.

Then we read HighLevel's list of workflow triggers. One of them is "Note Added". It starts whenever a note lands on a contact, and HighLevel's own examples for it include sending that person a follow-up email. So an internal note can end up in a customer's inbox, depending on how the account is set up.

`co highlevel note` says so in its preview, next to the contact's name. The agent sees it before it adds `--yes`, and can ask its user first.

```bash
co highlevel contacts "Lee"
co highlevel deals --stage "Proposal sent"
co highlevel note CONTACT_ID "Asked for a March start"
```

The second finding was about errors. We built a stand-in server that checks every request and answer against HighLevel's published API files. In those files, a wrong token gets HTTP 401, and so does a good token that lacks a permission. Our usual line for 401 says that the credential is wrong, expired or revoked. A person with a working token would have made a new one for nothing. `co highlevel` now reads the sentence that comes with the 401, names the missing permission, and says that the token stays the same.

The third was smaller. A lost deal keeps its stage, so "Proposal sent" also holds deals that ended months ago. `deals` lists open ones unless told otherwise.

`co highlevel` is experimental. If it misses a contact or a deal, write to aaron@openonion.ai with the command and what it printed.
