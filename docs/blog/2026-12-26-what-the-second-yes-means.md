# What the second yes means

An agent asks whether to send a schedule. The owner replies “Only this time.” The nightly summary proposes sending that schedule without asking again. It cites the right answer.

The old check could find the answer in the record and accept the proposal. In the regression test, even citing the same “Yes” twice was enough to write a lasting rule.

The check now counts distinct answers and looks up the most recent reply to the question. It runs again when a rule would be used. That second check matters if the owner changes their mind after the summary runs. The text on disk stays available for review.

Matching the wording and the choices has a cost. If an agent rephrases the question, the owner may have to answer again. It also means that swapping a recipient or adding an option cannot silently reuse the earlier choice.
