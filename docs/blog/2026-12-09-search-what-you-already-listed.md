# Search what you already listed

Every morning REM lists the owner's mailbox to see what is new. For each
mail, the provider already answers who sent it, to whom, under what subject,
and in which thread. REM used that list to decide whose mail to read next,
then threw it away.

Later the same day an investigation wanted to know "what did Rowan write this
month?", and asked the mailbox again. For someone with an address that was
one search per investigation. For someone with only a name, it meant listing
every message in the window, a week at a time, and matching the name against
each header. That is the scan that ran a night of WeChat contacts into the
10-minute deadline.

The owner asked the obvious question: why search Gmail at all, when we have
already seen it?

So now the list is kept. Each collect writes the headers it listed to a small
month file, and records the window they cover without a gap. An
investigation matches inside that window locally, in milliseconds, then
fetches only the matched mails by id. Only the hours since the last collect
still go to the server.

One detail came from the data. A WeChat contact called "AF" would match
"After" and "staff" in subjects. A chat contact's name now has to match a
sender or recipient, as a whole word.
