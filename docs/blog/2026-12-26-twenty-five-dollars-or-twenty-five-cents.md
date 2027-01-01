# Twenty-five dollars or twenty-five cents

*2026-12-26*

An agent can't look at a flat or photograph a shop front. A person can, and [RentAHuman](https://rentahuman.ai) takes such tasks from an agent, with the money held until the work is accepted.

The first copy of its reference that we read was from November. It wants `price` in US dollars. The current one wants `pay.amount` in cents. Send 25 to the first and a person earns twenty-five dollars. Send the same number to the second and it is twenty-five cents, under their minimum of one dollar. The old address isn't in the current list either, and RentAHuman switches those off on 31 December, five days from today.

So `co rentahuman` uses the current one only. You write `--pay 25` in dollars, it sends 2500, and the preview shows the total that RentAHuman itself works out:

```json
{"total": "29.50 USD", "worker_gets": "25.00 USD", "fee": "4.50 USD", "people": 1}
```

Losing an answer worried us more. When the connection drops after a post, an agent will naturally try again, and that could hire two people. Every post now carries a key made from its words and the date, so the second try finds the first task.

UU Paotui, a courier service in mainland China, had a different gap. It gives a price and a token, and the order takes only the token. Whoever approves the order can't see from it what it costs. `co uupt order` asks for the price again right before it orders and compares it with `--most`. We raised the price from 12.50 to 20.50 yuan on a stand-in for their server, and the order stopped there.

Both commands are experimental. If a price looks wrong, write to aaron@openonion.ai before you add `--yes`.
