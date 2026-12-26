# The sale that opens at one in the morning

*2026-12-26*

You hear about the concert the day after it sold out. `co gigs` follows the artists you like, tells you once when a date is new, and says when to be ready for the sale.

Ticketmaster has an open interface for dates, and its documentation prints real answers. One is a Radiohead show at Madison Square Garden in July 2016. The public sale opened at `2016-03-18T14:00:00Z`.

The `Z` means UTC. In New York that was ten in the morning on a Friday. For a fan in Sydney it was one in the morning on Saturday. A reminder made from the number as written would have rung at two in the afternoon on Friday in Sydney, eleven hours early, and the fan would have found no sale open.

So every sale in the answer has two times, one on the clock at the show and one on the clock of the computer that asks:

```json
{"what": "public sale", "opens_at_the_show": "2016-03-18T10:00:00-04:00",
 "opens_here": "2016-03-19T01:00:00+11:00"}
```

`co gigs upcoming` lists the sales that open in the next days, presales too, with `remind_at` ten minutes before.

The other printed answer is a golf tournament without a starting time. It carries a flag that says the time is still to be announced. Sales have such a flag as well. `co gigs` reads the flags first and prints null, so no agent puts a guess in a calendar.

It stops at the link. Ticketmaster's terms forbid software that searches its site for tickets, reserves or buys them, even when a person presses the last button. The user buys.

`co gigs` is experimental and needs a free key from Ticketmaster. If a date is wrong, write to aaron@openonion.ai with the command and what it printed.
