# Asking one question instead of three

*2026-12-23*

Once in a while the Host checks whether a question to the owner has waited more
than a day. If it has, the answer is recorded as a no. The check needs one list:
the open questions.

It was getting that list from the function that fills the approvals page. That
function also loads everything on Today and every draft reply, because the page
shows them. The check threw both away.

It now tells the function to leave those two out. On a notebook with no open
questions, choosing what to expire went from about 700 ms to under 4.

Nobody had noticed the cost. Nothing was slow in front of a person, and the
answer was right. It showed up as a Mac that was busy while nothing was happening.
