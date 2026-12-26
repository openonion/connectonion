# One night, two days of snow

*2026-12-26*

`co weather` learned two questions people ask the night before: how is the sea in the morning, and how much snow falls overnight?

Open-Meteo answers both with a ready daily number, the highest wave of the day and the day's total snowfall. Printing those would have been the whole change.

Then we fed the command an invented snowfall that starts at noon on Sunday and ends at seven on Monday, 0.7 cm an hour. The calendar cuts it at midnight, so the daily totals said 7.7 cm for Sunday and 5.6 cm for Monday. Someone standing at the lift at six on Monday has 12.6 cm of new snow in front of them, and neither number tells them.

The highest wave has the same problem. It can come at eleven at night, and nobody who reads "2 metres today" at breakfast would know.

So `co weather` asks for the hours and does its own sums. Every line is one morning at 06:00:

```bash
co weather -36.50,148.30 --snow --days 4
co weather -33.89,151.28 --waves --at-least 1 --at-most 2
```

The second command prints nothing when no morning fits, so an agent that runs it every evening can stay silent through an ordinary week.

A wave forecast is for a point on a grid of about 8 km, out at sea. The first line of the answer names that point and its distance from the place you gave. Reefs and sandbars do the rest, and the forecast has never seen them.

These numbers come from a model, and `co weather` never calls a sea or a slope safe. It is experimental. If a morning looks nothing like its forecast, write to aaron@openonion.ai with the command and what you saw.
