# A later message is not a lost claim

A project page in REM can get a second pass that only adds quotes. The writer keeps the page and adds the person's own words for more of what it says, each with its source. In one test the second pass took the page from three quotes to nine, and REM threw it away and kept the first page. It only happened near midnight, and only in some time zones: Sydney failed where UTC passed (#3742).

The cause was a line REM writes itself. `Last activity` is the date of the newest source the page cites, and the program fills it in on every write (#2952). When the extra quotes cite a message from after midnight, that date moves to the next day. The check that stops a rewrite from losing what the page said compared the old page with the new one, found `Last activity: 12 December` missing, and refused the page as if the writer had dropped a claim.

Now that check leaves `Last activity` to the program. If the new page still has the line, a changed date is not a loss, and a writer that leaves it out is not blamed for a field it never owned. Every other cited line is still checked: in the same tests, a pass that removes the quotation marks from one quote is still refused, and the page keeps all three of its earlier quotes.

The tests now pin the clock to two times that cross midnight, one in UTC and one in Sydney, so the bug shows up whatever time it is when they run.
