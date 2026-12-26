# No rows where nmae is A

*2026-12-26*

`co gsheet read <id> --where nmae=A` printed nothing and reported success. The column is called "name". An agent that types this gets a clear answer, "no such rows", and acts on it. It may add the row again.

Asking which columns exist would have been easy, and `update` in the same file already did: a wrong column there is refused, with the real ones listed. Writing had been treated as the risky half. But an empty answer to a question nobody meant to ask is just as good at causing a wrong write one step later.

Reading more of the file turned up two relatives. A `null` in a new row went into the Sheet as the word "None". And in a Sheet with two columns called "status", reading showed the second while updating changed the first, so you could look at one cell and edit another without a hint.

We first thought of refusing Sheets like that. But people do have them, and most of the time the double column has nothing to do with the question. So the second one is now called "status (2)", in reading and in writing alike.

All of this ran against a faked Sheet, not a live one.
