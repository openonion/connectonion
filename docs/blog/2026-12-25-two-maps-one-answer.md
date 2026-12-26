# Two maps, one answer

*2026-12-25*

Someone in Beijing asks their agent for a badminton court near Wangjing. The agent has `co maps`, which asks Google, and Google knows little about mainland China. The people who live there open Amap or Baidu Maps, and `co` could reach neither.

Both companies offer a web service to anyone with a key, and `co amap` and `co baidumap` now call them. An agent can find places around a spot with their distance, opening hours and phone number. It can plan a route by car, transit, bicycle or foot, and it can read the weather.

The two services disagree on nearly everything a caller has to type. Amap writes a point as longitude then latitude, and Baidu's place search wants latitude first. Amap counts pages from one and Baidu from zero. Amap sends its numbers as text. Baidu writes 999999 where a sensor has no reading. An agent that learned one of them would get the other wrong in ways that still look like an answer.

The hardest difference does not show at all. Maps in China shift every position by a few hundred metres under a system called GCJ-02, and Baidu shifts it again under its own. A point copied from one app to the other lands on the wrong block, with nothing to say so. Every request we send Baidu asks for GCJ-02, so a location printed by one command works in the other. A position from a GPS device needs `--gps`, which converts it first. We checked that conversion against three published pairs of points, and it agrees to about ten centimetres.

So the two commands take the same options and print the same JSON. A test runs both and compares the shape of the answers.

Neither company's free allowance covers commercial use. Amap gives a verified individual 5,000 place searches a month, for personal study and research. Baidu gives an individual 100 a day. The help says so before anyone makes a key, and when the allowance runs out the command says that instead of a code.
