# Whose terms are they?

`co rem` puts the week's weather on your calendar. It got the forecast from Open-Meteo, which is good and needs no account. Its free service has one condition: non-commercial use.

`co` is open source, under Apache 2.0, and for a moment that seemed to settle it. It doesn't. Our licence covers our code. The weather service's terms cover the person asking it for a forecast, and that person may be running `co rem` at a company. We can't know, and we should not decide for them.

So the calendar's weather now has a setting. `weather.provider` takes `met-norway` or `open-meteo`, and the help gives the terms of each in a line. The default is MET Norway, the Norwegian Meteorological Institute, which allows any use, commercial too, as long as it gets the credit.

Changing the default cost something, and it took reading the data tables to see what. MET Norway forecasts the whole planet, but its chance of rain covers only the Nordic countries. In Sydney or Shanghai there is no "70% chance of rain" to show. The page could have dropped the number and nobody would have known why. Instead it says how much is expected, such as "4.2 mm of rain or snow". Anyone who prefers a percentage can switch back with one command.

The other work was finding cities. Open-Meteo looked up a name for us, so its terms would have applied to that request too. Now `co` carries a list of 34,006 places from GeoNames and finds yours on your own computer, in Chinese or Japanese too. With MET Norway, only rounded coordinates leave the machine. A town with fewer than 15,000 people is not on the list, so the setting also takes coordinates.
