# The 22 yuan lunch that cost 2200

*2026-12-26*

McDonald's China runs a server that agents may use: stores, menu, coupons, prices and orders. `co mcdonalds` talks to it.

```bash
co mcdonalds price 1450123/145012301 920215
co mcdonalds order 1450123/145012301 920215 --collect eat-in
```

McDonald's documents every tool with an example answer, and three of those examples tell one story. The menu lists a meal at `"14"`. The tool that adds up a cart answers `"price": 2200`. The tool that places the order answers `"realTotalAmount": "22"`.

The cart counts in fen, a hundredth of a yuan. The page says so once, next to the fee for cutlery. An agent that reads the raw answer would tell its user that lunch costs 2200 yuan, or trust the number less and guess. `co mcdonalds` prints yuan everywhere.

Money is also why an order takes two steps. Without `--yes` the command shows the meals, the coupon and the amount. With `--yes` it places the order, and McDonald's sends back a link. A person pays there. If the amount on the order differs from the one worked out a moment earlier, the answer says that too.

Then we stopped our test server in the middle of an order. The server had received it, and the command knew only that the line went dead. "Connection failed" invites a second try, and a second lunch. The message now sends the agent to `co mcdonalds orders`, which shows whether the first one was placed.

`co mcdonalds` is experimental and works for mainland China. If a price or an order looks wrong, write to aaron@openonion.ai with the command and what it printed, without your token.
