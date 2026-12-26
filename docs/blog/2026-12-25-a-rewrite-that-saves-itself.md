# A rewrite that saves itself

When you ask REM to rewrite a page, it used to write a draft and stop. You read the draft, compared it with the page, and typed a second command to accept it. We built it that way in November because every investigation used to rewrite the whole page, and one of them was caught dropping four quotes.

The rule kept the quotes safe, and it left a queue. An agent that tidied a long page had to come back to a person with "please accept". The person rarely had anything to add, because comparing two versions of a page about somebody's projects is not a decision. It is proofreading.

So we asked what the person was checking for. It was the thing that had gone wrong: did it lose anything that was cited? A program can answer that. REM already compares quotes and source numbers when it updates pages at night, and now it does the same after a rewrite. If every quote and every source is still there, the page is saved.

If something is missing, the page stays as it was. The draft waits, and the result lists exactly which quote or source went away. An agent can read that list and make a better try, or accept the loss.

What makes this comfortable is that it can be taken back. The old page is kept each time, and `--undo` returns it as long as nothing else has changed the page since.

One limit remains. The check covers what is cited. A sentence without a source can disappear or change, and nobody is told.
