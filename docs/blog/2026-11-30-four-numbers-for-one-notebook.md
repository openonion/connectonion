# Four numbers for one notebook

We took screenshots of the reader on a real notebook this morning and went down the list of reader bugs filed the day before. The phone Today screen had already been fixed, and the sensitive-text masking now hides the private value rather than the whole sentence. The rest were still there: one colleague listed twice in People, a Projects board whose Done lane read zero, list rows cut down to a name and an ellipsis, and a people total that changed from page to page.

None of them turned out to be a layout problem. The duplicate person was two pages that already existed. An early same-person check had said they were not the same person, and nothing ever asked again. The Done lane stayed empty because no page was ever written in the one wording the board recognised. The rows lost their subject because the question had moved into a snippet that only appears on hover. The totals disagreed because every surface counted from its own source.

We also fixed one of our own mistakes. The night's digest read keys that the send-tier log never writes, so every tier change REM made itself reached the night as the owner's choice. The flow design we are about to build rests on one rule: only an owner action can widen what someone may hear. So the record now keeps REM's actions and the owner's actions apart. A person page now also shows what that person has heard from the owner, read from one record derived from what was actually sent.

Two things are still open. The duplicate pair becomes one row only after the night's same-person check agrees. And the Done lane appears only once a page says the project finished and nothing is still owed, which none does yet.
