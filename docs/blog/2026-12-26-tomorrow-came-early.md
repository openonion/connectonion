# Tomorrow came early

*2026-12-26*

`co rem` has read a weather forecast for its calendar for weeks. Turning that into `co weather Sydney` looked like an afternoon of printing what was already there.

It printed the right numbers, with "today" on the first line and "tomorrow" on the second. Then we asked what happens at twenty past eleven at night.

The forecast comes in hours, in UTC. Late in the evening it may start with the next full hour, and that hour can already belong to the next day. The first line would still say "today". Someone packing a bag before bed would read Sunday's rain as Saturday's.

Lines are now named by their date. When nothing is left of today, there is no "today".

Dates raised the next question: whose? For its own calendar, `co rem` knows its owner's timezone. A stranger asking about Oslo from Sydney has none to offer, and the list of 34,140 cities on your computer had no timezones in it. It does now. For coordinates, `co` uses the timezone of the nearest city on the list, measured the short way round the globe, because near Fiji the nearest city can be on the other side of the date line.

```
$ co weather Sydney
Sydney, AU, Sat 26 Dec 13:53 (Australia/Sydney), °C
now        22°, clear, wind 11 km/h
today      20° to 22°, rain, 0.9 mm
tomorrow   17° to 25°, showers, 0.7 mm
Also called Sydney: CA 46.14,-60.18. Give the coordinates to choose one.
Data from MET Norway. Not a storm warning service.
```

There is a Sydney in Canada, too. The bigger one wins, and the other is one line away.
