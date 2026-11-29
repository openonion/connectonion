# The organisation page that counted before it spoke

The Organisations place in the REM reader was a table with eight columns. It had a column picker, sort arrows, a switch between "By structure" and "Flat", and a row of kind chips. Where the notebook did not know something, the cell held a dash, and a notebook rarely knows eight things about a company. The record behind each row opened with a sentence like "You know 1 person here", followed by a tree whose first node repeated the page title.

Nothing on the page was wrong. Each number was true. The trouble was the order: the page counted before it said anything. A reader who opened Fernhill Labs wanted to know what the company is and when they last spoke to someone there, and got a tally.

So the table went. The list is now one column, the same at 1440 pixels and at 390. Organisations sit in three worded bands by last contact: the last 30 days, earlier in the last twelve months, and longer ago. A row is the name, one sentence, its units as links, a twelve-month strip of contact, and "N people · last contact" in words. Organisations known only by name close the page as one run of links. The record opens with one sentence about the organisation, then only the facts that are known, then the people as rows under their unit.

The turn came from CI. An older end-to-end test failed on all three Python versions: it asserted that the opening contained "You know". That test had been written for a real bug, where the record repeated a stale "0 people" line from the file while the live count was 1. The sentence we had removed on purpose was the one the test used as its proof.

There were two honest ways out. Put the sentence back, or decide what the test was protecting. It was protecting two things: the stale count must never be shown, and the live count must be. Neither needs the count to sit in the opening. The test now reads the count where the record says it, once, over the people it counts: "1 person, by last contact". It also asserts the new rule, that the opening holds no count at all.

The lesson is about tests more than about tables. A test can pin a fact or pin a sentence, and from the outside they look the same until the copy changes. When this one went red, the useful question was what it had been written to catch.

What was measured: the place's type allowances in the visual-system test went from 50 caption and 37 leading exceptions to none. The first screen went from 11 blocks to 4 on a desktop, and from 10 to 6 on a phone. No designer has reviewed it yet, and the issue asked for one.
