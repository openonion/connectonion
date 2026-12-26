# The moon that did not rise

*2026-12-26*

"When should I be at the beach for the sunset, and will the tide be out?" An agent needs the sun, the moon and the sea for that. The sun and the moon looked like the easy part, because a well-known Python package, astral, works them out. We planned to use it.

First we compared it with another program, PyEphem, for every day of 2027. For Sydney the sunrises and sunsets agreed to within half a minute. The moon agreed too, on most days. On 13 January astral said that the moon does not rise. PyEphem had it rising at 10:35 in the morning. The same happened to 14 moonrises and 15 moonsets in that one year, and to a similar number in Shanghai. One of Shanghai's was 23 January, the evening after the full moon.

A day without a moonrise is real, about once a month. So `null` is a normal answer, and an agent has no way to see that this one is wrong.

`co almanac` now does its own sum: the sun's place from a short formula, the moon's from its 22 largest terms, and a search for each moment the height crosses the horizon. For Sydney and Shanghai it found every rise and set that PyEphem found, all within a minute. Its full moons for 2027 are within five minutes of the US Naval Observatory's.

```bash
co almanac day Sydney --date 2027-01-13
```

The tides brought a smaller surprise. The dataset counts from mean sea level, so a low tide is negative, while a printed table counts from a low-water mark. The answer says which zero it uses, and which gauge it asked.

`co almanac` is experimental. If a time looks wrong, write to aaron@openonion.ai with the command and what you saw.
