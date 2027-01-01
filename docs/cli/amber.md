# co amber

See what power costs right now at an Amber Electric home in Australia, and when it will be cheapest.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co amber now                                    # what you pay, and what you are paid for solar
co amber cheapest --hours 3 --before 07:00      # the best three hours in a row before 07:00
co amber cheapest --hours 2 --before 21:00 --sell # when selling pays most
co amber forecast --hours 12                    # every half hour ahead
co amber usage --from 2026-12-01 --to 2026-12-14 # what you used, sold and paid
```

## Setup

You need to be an Amber customer. At [app.amber.com.au](https://app.amber.com.au), open Developers, switch Developers Mode on and generate a token. Then:

```bash
co env set AMBER_API_TOKEN <token> --secret
```

An account with several homes needs `--site`; the error lists their IDs.

## Buying and selling

Amber gives every price as what you pay, in cents per kWh, GST and network charges included. On the solar channel that turns the sign round: Amber's `-10` means that you earn ten cents. `co` puts it into words:

| Channel | Amber sends | `co amber now` says |
|---|---|---|
| buy | `24.33` | you pay 24.3 cents for each kWh you use |
| buy | `-3.2` | you are paid 3.2 cents for each kWh you use |
| sell | `-10` | you are paid 10.0 cents for each kWh you sell |
| sell | `2` | selling costs you 2.0 cents for each kWh: use the power or stop exporting |

In `forecast`, `sell` is what you earn, so a number below 0 is what selling costs. A negative wholesale price is seldom a negative price for you, because the network's charges are still in it.

## The cheapest hours

`cheapest` finds one unbroken block from now until the deadline and shows its average price beside the price of starting now. `between` is Amber's own low and high guess. `07:00` is the next 07:00 where the home is, wherever the agent runs.

`co amber` only reads. To act on a price, run this again shortly before, read `co amber now`, and then use the command for the device, such as `co hass call` for a water heater or a pool pump. To wait for a low price, repeat `co amber now`; prices change every five minutes.

## Limits

- A forecast is a guess, about a day or two ahead, and it moves. `now` with `"final": false` can still change until its half hour or five minutes end.
- `usage` goes back 90 days, reads a week per request, and does not include Amber's monthly fee and daily charges. Its days start at midnight Eastern Standard Time.
- Amber limits how often an account may ask, and does not say how often in its guide. The error says when to try again.

Sources: [Amber on its API](https://help.amber.com.au/hc/en-us/articles/360038985552-Do-you-have-an-API), [Amber's Python package](https://pypi.org/project/amberelectric/), [negative feed-in prices](https://help.amber.com.au/hc/en-us/articles/360043443531-What-is-Amber-s-Feed-in-Tariff-FiT), #4328.
