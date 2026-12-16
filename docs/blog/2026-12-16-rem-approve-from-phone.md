# Approving Sarah's reply from my phone

In our test notebook, REM's correspondence Bot finishes the reply to Sarah while I am away from my Mac. The Mac has it on To Do. A paired iPhone showed nothing: the remote reader left out drafts, approvals and Bot questions, and reported itself read-only.

The first question was who may approve. We had planned to make the phone a lesser device. The owner settled it on 2026-12-16: approving is a person's act, not a device's. If I paired the phone, I can approve on it.

## One signed frame, sent twice

The phone now sends `REM_DRAFT_APPROVE` over the same signed owner session it reads with. It names the card, the draft's version and a revision of its words. If the night rewrote the draft after I opened it, the Host says "stale" and sends nothing, so I never approve words I have not seen.

Phones lose signal. If the answer does not arrive, the app sends the same frame again. Each tap carries an idempotency key, and the Host returns the first result for a key it has seen. One tap holds one reply for ten minutes, however many frames it took to say so. `REM_DRAFT_UNDO` works the same way while the reply is held.

A Bot is not the owner, so its frame is refused. Reading stays read-only: approving has its own frame instead of a write hidden inside a read.
