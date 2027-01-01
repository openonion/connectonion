# Two free plugs, and both were slow

*2026-12-26*

You are driving from Sydney to Canberra in an electric car and need twenty minutes at a fast charger. Google's place data knows the plugs at a station, their power, how many are free, and when somebody last checked. `co maps charge` asks it.

Our first answer added the plugs up. We ran it against a small server that speaks Google's own message types, with three invented stations. One had four fast plugs, all taken, and two slow ones, both free. The command said:

```
2 of 6 plugs free, checked 6 minutes ago
```

Every number in that line is right, and it sends you to a station where you would wait. A 22 kW plug takes hours for what a 350 kW plug does over a coffee. The line now keeps each kind apart:

```
0 of 4 ccs2 350 kW, 2 of 2 type2 22 kW, checked 6 minutes ago
```

The second station said two of two were free. Its last check was 15 hours old. Google sends such a number in the same field as a fresh one, and only the time beside it tells them apart. `co` calls anything older than 30 minutes "not known", and prints the age. The third station had no number at all, which is also "not known", never "free".

`--kw 100` has the same trap. Google lets a station through when any of its plugs is strong enough, and still counts all of them. So `co` counts again, with only the plugs your car asked for.

`co maps charge` is experimental. If a station that it calls free is full, write to aaron@openonion.ai with the command and what you found there.
