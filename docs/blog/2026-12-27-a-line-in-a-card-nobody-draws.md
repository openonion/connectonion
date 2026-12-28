# A line in a card nobody draws

REM stops investigating when the week's Codex allowance is down to the part kept for the owner. The morning note says so, and so does `co rem status`. The Today page did not. It said "No overnight results", which reads as a night with nothing to do.

The page already had the facts: how much is used, where the floor is, when the week resets. It only needed a sentence, and there was an obvious home for it, a function called `nightCard` that builds a card about the night. We put the sentence there. The unit test for its words was close to passing, one missing space away.

Then we looked for who calls `nightCard`. Nobody does. Today was redesigned some versions ago and the old card stayed in the file. A test that pulls out one function and reads its words would have gone green over a page that never showed them.

The sentence now sits under "What REM finished overnight". We drew the page in Chrome with an invented notebook, once with the pause and once without, at desktop and phone width. With it, the page says:

> This week's Codex allowance is 96% used: investigation is paused, translation and tagging continue. Resumes Mon 22:26, when it resets.

Without it, nothing is added.
