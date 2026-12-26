# Eighty columns of nobody

*2026-12-26*

An Outlook message ID is about 150 characters long. `co outlook sent` prints it so that the next command can use it. In a terminal that works. Run the same command from an agent, or send it through `grep`, and the ID arrived in two pieces, on two lines. Neither piece opens anything.

Nothing in our code cuts IDs. The library that draws our output asks the terminal how wide it is, and when there is no terminal it assumes eighty columns, a width no one is looking at. It folds everything at that edge: event IDs, meeting links, the link `co gdrive put` prints so you can open the file.

We had met this before. `co gmail inbox` was already right, and `co email addresses` printed plain rows when piped, each with a comment explaining why. The lesson had been learned one line at a time, and the lines beside them had not heard it. `co email inbox` still sent agents a drawn table, with the sender's address cut to fit.

Now the listings in mail, calendar and drive print whole IDs and links when piped, and the `co email` ones are tab-separated rows. The body of a mail keeps its links whole too, which matters when the link is the point of the mail.

The tests run every one of these at eighty columns on purpose. The older ones used two hundred, which is why they were quiet. All with made-up mail.
