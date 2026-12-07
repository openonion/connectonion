# The test that looked in the wrong place

A knowledge entry in the REM reader is a page of prose, with an "On this page" outline in the side column and, on a phone, a jump bar across the top. For a long entry that outline is how you find your way. For an entry of two sections it was the same two headings, repeated beside the text.

The issue asked for the outline to appear only when an entry is long enough to need one. We went to see how far off the page was, and found a test that already claimed the job. Its name said that counters at zero are not shown, and inside it was an assertion that a short entry has no outline.

It passed. The outline was on the screen.

The test searched for the outline inside the reading column. The outline has never lived there; it lives in the side column. So the test asked whether something existed in a place it could not be, got "no", and went green. It would have stayed green whatever the page did.

That changed the task. The fix to the page is one rule: an entry with fewer than five headings gets no outline and no jump bar. Its place in the knowledge graph stays in the side column, because that still says something. An entry with five or more headings keeps both.

The fix to the test mattered more. It now searches the whole page for the outline and the jump bar, and also checks that the local graph is still there, so it cannot pass by looking at an empty element. A second test builds a long entry and requires the outline to appear. With only the first test, a reader with no outline anywhere would pass.

Then the fix went wrong once. The work was split into one pull request per issue, and the line that applies the threshold had been written in a different commit. On its own branch, the outline was built before the threshold was checked, so the rule did nothing. We caught it when the branch had to stand alone, moved the line, and ran the browser tests again.

What we took from it: an assertion that something is absent is only as good as where it looks. "Not found" is the default answer to a wrong question. A test of absence needs a partner that proves the thing can be found when it should be there.

What ran: 624 unit tests for the reader and the 11 browser tests for the entry page.
