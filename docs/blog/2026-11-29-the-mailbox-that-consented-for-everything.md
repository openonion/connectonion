# The mailbox that consented for everything

A consent record exists so that a change the owner has not seen cannot quietly become a change the notebook acts on. This one works by fingerprint: the summary of what is approved is saved, and each scheduled read compares the current summary against it. The comparison was being made against a summary the refresh had already rewritten — so the record was not asking a question, it was checking its own new answer.

`ensure_consent()` called `refresh_init_mailboxes()` first. That refresh called `grant_init_sources()`, which marked every enabled source consented and replaced the fingerprint with the state of the world. A mailbox authenticating after init — the exact case the refresh exists for — therefore carried everything else pending along with it: a coding source the owner had just subscribed, a runner or model change, a schedule change. The next check compared the new summary with itself.

Only one of the two faults was arithmetic. The refresh admitting mail is a product decision (#1946): a mailbox that authenticates later is covered by what init granted for future mail. Granting a coding source the owner subscribed afterwards is not part of that decision, and `grant_init_sources()` had no way to say so — it consented everything it could see. It now takes `mail_only`, and the refresh passes it.

The other fault was ordering. `ensure_consent()` reads the saved fingerprint and the approved summary before the refresh, then compares the post-refresh state with the newly admitted mailboxes put back the way they were approved. A new mailbox still needs no confirmation. Every other difference still asks, and the prompt lists it under `changes`. Declining no longer leaves the new source consented on disk, because the refresh no longer writes to it at all.

`test_a_later_mailbox_does_not_consent_a_new_coding_scope` builds the sequence deliberately: a global init, a `codex` directory scope subscribed afterwards, then a mailbox that authenticates. On `main` the scope came out consented and no prompt appeared. The test now asserts that the prompt appears, that its `changes` names the scope, and that declining leaves the scope unconsented.

What is not covered is two writers at once — a mailbox authenticating while a prompt is already open. The fix handles the sequential case, which is how the scheduler and the mailbox check actually run, and a race would show up as an extra confirmation rather than a silent grant.
