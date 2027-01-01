# The library that looked empty

*2026-12-26*

Many people own more Steam games than they have played. "What can I play tonight for an hour, from what I already have?" is a good question for an agent, once it can see the list. Valve has an official interface for that, so `co steam` looked like a matter of reading fields.

The plan had three parts that did not survive Valve's own pages.

Sales went first. The documented store interface has one number about price, which changes when a price may have changed. It never says what the price is. So `co steam game` prints the store page and leaves the price there.

Friends went next. We wanted "who is online right now". The terms have one sentence about it: "You will only retrieve Steam Data about a Steam end user as requested by the end user." A friend has asked for nothing, so the command reads one account, yours.

The third was the list itself. When a profile hides its games, Steam does not refuse. It sends this:

```json
{"response": {}}
```

Valve's developer wiki has players reporting the same reply for public profiles, gone again after some hours. An agent that reads it as a list would tell you that you own nothing. Our plan also saved the list for an hour, so one bad reply would have stayed wrong for the next sixty minutes.

A list that Steam does show comes with a count of its games. The hidden one has no count at all, and that is what `co steam` looks for. Without the count it saves nothing and names the two things to check: whether the Steam ID belongs to the account that made the key, and the privacy setting called Game details.

`co steam` is experimental. If it gets your library wrong, write to aaron@openonion.ai with the command and what it printed.
