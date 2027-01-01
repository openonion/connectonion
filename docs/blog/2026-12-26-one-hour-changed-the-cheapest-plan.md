# One hour changed the cheapest plan

*2026-12-26*

The power bill is higher, and you wonder whether another plan would be cheaper. In Australia both halves of the answer are open. The energy regulator publishes the plans, and your supplier or network gives you your own use, down to five minutes, in a file called NEM12. `co energy plans` puts the two together.

We took the example file of an open-source NEM12 reader, a home meter with solar in March 2023, and three plans that we made up in the regulator's format. One had a single price of 30 cents. One charged 50 cents from 15:00 to 21:00 and 20 cents otherwise. The third was the same plan with one field changed, `timeZone`, from local time to standard time.

| Plan | March |
|---|---|
| peak hours in local time | $91.50 |
| one price | $92.28 |
| peak hours in standard time | $93.96 |

A meter file keeps Eastern Standard Time all year. In March, Sydney's clocks are an hour ahead of it. That hour moved 7 kWh of evening use in or out of the peak, and it decided whether the single price was the better deal. The plan says which clock it means. A tool that skips the field gives a wrong winner with a straight face.

The second thing is tax. The regulator's prices are without GST, and your bill is with it. Leave that out, and every other plan looks 9 percent cheaper than yours.

So `co energy plans` prints every sum behind every number, and says which plans it cannot work out.

`co energy` is experimental. If a sum does not match your bill, write to aaron@openonion.ai with the plan's ID and the sums it printed.
