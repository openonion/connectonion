# 773 shares of almost nothing

*2026-12-26*

Somebody with shares at a broker and coins at two exchanges has three apps and no single answer to "what do I own?". `co portfolio` reads Tiger Brokers, Binance and OKX and prints one list.

A number that is wrong here looks exactly like a number that is right. Tiger's own Python client carries an example answer: NVDA, `quantity` 773, worth 1.42 dollars. The holding is 0.00773 shares. A second field, `position_scale`, says to move the decimal point five places. Tiger sends another field with the real amount, `positionQty`, and that is the one we read.

The same documents say that a question about positions returns stocks unless you name another kind. An option worth 1,290 dollars would have been missing from the total, with no error. `co portfolio` asks for each kind by name.

We had no account to read, so we wrote stand-ins for the three services that check every signature. To know that the stand-ins were right, we let the official Python clients of all three talk to them first. All were accepted. Then our own command asked, and Binance's stand-in refused it.

The signature was correct when we made it. It sat in the address, and the HTTP library we use drops everything after the question mark when it is also given an empty list of parameters. A test that compared our signature with itself would have passed.

There is no command for buying, selling or withdrawing, and `co portfolio accounts` warns when a key could do those things.

`co portfolio` is experimental. If a number differs from your app, write to aaron@openonion.ai with the command and the kind of holding.
