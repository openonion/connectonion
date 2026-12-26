# The charity that looked like a fake

*2026-12-26*

A friend shares a fundraiser and you want to know whether the charity is real. Australia's regulator publishes its register as one open file, so `co charity check` can answer on your own computer.

The first version compared names. It ignored capitals, "The" and "Ltd", and it forgave spelling, so "Smith Famly" led to The Smith Family. Then we looked up how a few well-known charities are registered. The animal charity most people in Sydney call the RSPCA has this legal name:

```text
THE ROYAL SOCIETY FOR THE PREVENTION OF CRUELTY TO ANIMALS, NEW SOUTH WALES
```

The four letters appear nowhere in it. A search by name finds nothing, and an agent that reads "nothing found" could tell somebody that the RSPCA looks suspicious. So the command also compares initials, and says why it lists each name:

```json
{"why": "has these initials", "name": "THE ROYAL SOCIETY FOR THE PREVENTION OF CRUELTY TO ANIMALS, NEW SOUTH WALES"}
```

That made us careful with the empty answer too. A charity can be missing because it is foreign, small, new, or has its details withheld. The command says all of that each time, and links to the regulator's own page, which also shows charities that lost their registration.

The opposite mistake is as easy. A copied website can use a real name. When the name is on the register, the answer asks the agent to compare the business number and the website before anyone gives.

There is no score, and no way to pay. A search over 64,000 rows took under three seconds here.

`co charity` is experimental. If it misses a charity you know, write to aaron@openonion.ai with the name.
