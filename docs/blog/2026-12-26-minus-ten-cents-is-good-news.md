# Minus ten cents is good news

*2026-12-26*

Amber Electric sells power in Australia at a price that follows the market, new every five minutes. An agent that sees it can heat the water when power is cheap, and hold back the pool pump at dinner time. Amber has an open interface for its customers, so `co amber` is mostly a thin layer over it.

The part that is not thin is one minus sign. Each price comes with a channel: `general` is what you buy, `feedIn` is the solar you sell. Amber describes its price field as the cents you will pay per kilowatt-hour, and that holds for both. When you earn ten cents for a kilowatt-hour of solar, you pay minus ten:

```
"channelType": "feedIn", "perKwh": -10
```

Amber's help also warns that the price for solar can go negative, and then exporting costs you money. Put the two sentences next to each other and an agent does the wrong thing at the best hour of the day: it reads minus ten, thinks "negative, so stop exporting", and switches the solar off. Home Assistant's own Amber integration multiplies this number by minus one before it shows it.

`co amber now` prints no bare number for either channel:

```
you are paid 10.0 cents for each kWh you sell
selling costs you 2.0 cents for each kWh: use the power or stop exporting
```

`co amber cheapest --hours 3 --before 07:00` answers the question an agent has at night. In our first version a half hour that was missing from the forecast counted as zero cents, so a gap would have won. A block with a gap is now left out.

`co amber` is experimental. If a price does not match Amber's app, write to aaron@openonion.ai with both.
