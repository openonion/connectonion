# Forty lamps, none to sell

*2026-12-26*

A small shop on Amazon that runs out of a product loses sales until the next box arrives. "What is running low?" is a good question for an agent to ask every morning.

Amazon's stock answer has one number for each product, `totalQuantity`. We took an invented desk lamp with 40 in total and asked for everything under 10. By that number the lamp is fine. Amazon's own description of it reads: "The total number of units in an inbound shipment or in Amazon fulfillment centers." All 40 lamps were on a truck. Nobody could buy one.

So `co amazon-seller stock` goes by the units that can be picked and shipped now, and prints the others beside them:

```json
{"sku": "LAMP-1", "title": "Desk lamp", "can_sell": 0, "on_the_way": 40, "broken": 0}
```

The next page had a trap too. Amazon hands out a token for it that expires after 30 seconds. An agent that reads a page, thinks, and then asks for the next one is likely to be too late. The command reads all pages itself, half a second apart, and says so if a shop is too large.

Orders were simpler, and more private. Amazon publishes a sample order with a name and an address in Tokyo. We sent it through `co amazon-seller orders` from a server on our own machine. What came out was the products, the money and the last day to ship. The command never asks for the buyer.

`co amazon-seller` only reads. It is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed, without your keys.
