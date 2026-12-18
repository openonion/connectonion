# Four places that were only lists

The REM reader has a rail of places. Some of them, such as People and Projects, have had real design attention. Four had not: Principles, Decisions, Opportunities and Works. Click any of them and you got the same generic list of page titles. Click one on a new notebook and you got "No pages yet" and a link that said "Explore memory".

The empty message was the first thing that bothered us. It said what was missing without saying what the place is for or how it fills. A person who has just installed the tool reads that line on most of the rail.

The harder problem showed up when we put invented content in. A principle and a decision are different shapes of thing. A notebook holds a handful of principles and each is one sentence you want to read slowly. It holds many decisions, and you want to scan them by project. The generic list gave both the same row.

So each place got one idea. Principles are cards: the sentence large, its one-line reason, and "From N decisions" with each decision as a link. Decisions are rows grouped by project, and each row opens in place to show what was chosen, why, and what it cost. Opportunities and Works share one row: name, one sentence, and a day.

The day was the complication. Every page in the notebook has a date on it, the date the notebook's writer extracted it. It was right there, and a decision row looks finished with a date at the end. But the extraction date is when the machine noticed the decision, not when it was made. A decision from March, found in a transcript in November, would have read "Decided November". So "Decided" appears only when the page's own first lines state a day. Most rows have no date, and that is the truthful version.

The empty state became one component. It says what the place will hold, how it fills, and the command that fills it, as text you can select: `co rem abstract`, `co rem investigate`. There is a hidden slot beside it for a run button that a later issue will build. We did not build the button.

Two places are not wired to it, and the pull request says why. Knowledge keeps its own sentence because other tests and the docs pin it. Sessions was not rebuilt at all; six of its captions were lifted to the standard size and nothing else.

What was measured: the new pages add no exceptions to the type scale, and Sessions' allowances fell from 37 to 31 and from 39 to 35. Sixteen new browser tests run on a new invented notebook. No designer has reviewed the pages yet.
