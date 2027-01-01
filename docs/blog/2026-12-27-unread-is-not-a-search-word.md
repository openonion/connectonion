# Unread is not a search word

*2026-12-27*

`co outlook search invoice` found the invoices. Asked for only the unread ones, in one folder, it had no way to say so, although `co outlook inbox` could do both. It looked like a matter of passing two options along.

The folder was easy. Unread turned out to be something Microsoft's mail search cannot be asked. Its search takes words, people and dates. A filter can ask for unread, but Microsoft does not accept a search and a filter in the same request. So `co` now searches, reads the results newest first, and keeps the unread ones until it has as many as you wanted. A search ends at 1,000 matches, and the help page says that too.

Reading a whole conversation had the same shape. Microsoft will pick out one conversation, and it will sort a list of mail, but asking for both at once can be refused as inefficient. We ask for the conversation and sort it here.

While checking which requests ask Microsoft for lasting IDs, we found that the inbox, folder and sent lists did, and search did not. A mail found by search had an ID that stops working once the mail is moved to another folder. That was one missing header.

The tests use a made-up mailbox that refuses the combinations Microsoft refuses. It has not been tried on a real one yet.
