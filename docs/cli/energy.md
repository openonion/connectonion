# co energy

Why did the power bill go up, and what would the same use have cost on another plan? For Australian electricity.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co energy explain bills.json                                              # two bills: more days, more use, or higher prices
co energy plans meter.csv --postcode 2000 --retailer agl --retailer origin # the same days on other plans
co energy plans meter.csv --postcode 2000 --retailer agl --network Ausgrid --from 2026-06-01 --to 2026-08-31
```

No key and no account. `explain` works offline. `plans` reads public data from the Australian Energy Regulator, and the meter file stays on your computer.

## Two bills

An agent can read the bills, as PDF or in your mail, and write down what is printed on them, in dollars:

```json
{"before": {"days": 90, "daily": 1.05, "usage": [{"name": "anytime", "kwh": 900, "price": 0.31}], "total": 373.50},
 "after":  {"days": 99, "daily": 1.20, "usage": [{"name": "anytime", "kwh": 1188, "price": 0.34}], "total": 502.72}}
```

A bill with peak and off-peak has one `usage` line for each. Solar that you sold is a line with a negative price. Take all prices with GST, or all without.

`explain` splits the change and shows each sum: here `more_days` 37.35, `more_use_a_day` 61.38, `higher_prices` 50.49 and `rest` -20.00, together 129.22. `rest` is what those lines leave out: discounts, credits, rebates and fees.

## Other plans

Ask your supplier or your network for your **interval data in NEM12 format**. It is a CSV file with your use for every 5, 15 or 30 minutes.

`--retailer` takes the short name in the [regulator's list](https://www.aer.gov.au/documents/consumer-data-right-energy-retailer-base-uris-and-cdr-brands), such as `agl`, `origin`, `energyaustralia`, `red-energy`, `alinta`, `engie`, `globird`, `momentum`, `ovo-energy`, `powershop` or `tango`. Each plan is one request, 20 for each retailer unless you change `--limit`; `plans_not_read` counts the others.

Each plan shows `dollars`, GST included, and the `sums` behind it. The plans come cheapest first. Compare with your bill for the same days.

- **`not_in_the_sum`:** discounts, fees such as a monthly membership, and conditions such as a seniors card. Look here before you compare: a plan can be first in the list because its membership fee is not counted.
- **`not_computed`:** the reason why a plan has no number: a demand charge, a wholesale price, a quota, solar paid by the hour, or no price for a controlled load.
- **`days_with_estimates`:** days for which the network estimated some of your use.

## How it counts

- The regulator's prices are without GST. `co` adds 10 percent, and none on what you are paid for solar.
- A meter file is in Eastern Standard Time all year. Peak hours follow the plan: local time with daylight saving, or standard time when the plan says so or says nothing.
- Channel `E2` is taken as the controlled load, such as hot water on its own switch. The other `E` channels are your ordinary use, and `B` channels are solar sold.
- Price steps, such as the first 8 kWh a day, are spread evenly over the days.
- Public holidays are priced like other days.

## Limits

- What past days would have cost is no promise for the next ones. Prices change, and so does your use.
- Household electricity in NSW, ACT, Victoria, Queensland, South Australia and Tasmania. No gas, no business plans.
- It does not switch your supplier.

Sources: [regulator's plan data](https://www.aer.gov.au/energy-product-reference-data), [data format](https://consumerdatastandardsaustralia.github.io/standards/), [NEM12 format](https://aemo.com.au/-/media/files/electricity/nem/retail_and_metering/metering-procedures/2021/mdff-specification-nem12-nem13-v24.pdf), [time in meter files](https://ausgrid.com.au/Your-energy-use/Meters/Access-your-meter-data/Help-with-meter-data-request), #4391.
