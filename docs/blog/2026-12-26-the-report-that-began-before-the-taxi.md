# The report that began before the taxi

*2026-12-26*

Receipts pile up until the end of the month. An agent can take the photo of a taxi receipt and send it in the same evening, so we built `co expensify`.

Expensify has an interface that creates an expense from a shop, a date and an amount. We found no way in its manual to add the picture. It also reads pictures that are mailed to `receipts@expensify.com`, and makes the expense with the picture attached. So `co expensify add` mails the photo from your own Gmail. The words in such a mail are ignored, so a note like "Client visit" comes back to you as something to type in.

Sending is easy to do twice. Expensify calls two expenses the same when the date and the amount match, and `co` looks for that first.

That check nearly missed the ordinary case. We asked for everything since 20 December, the day of the taxi. The manual says what that date does: it leaves out whole reports, by the day they were submitted or created. A report that you opened on 1 December is left out, together with the taxi of the 20th inside it. `co` now asks for reports from three months earlier and compares the days itself.

The list comes back through a small template that we write and Expensify fills in. We ran it through the same template engine with invented expenses. Without two extra characters, 1234567 came out as `1,234,567`, which breaks the line for any program that reads it.

Submitting stays with you. `co expensify` has no command for it.

It is experimental. If it misses a duplicate, write to aaron@openonion.ai with the command and what it printed.
