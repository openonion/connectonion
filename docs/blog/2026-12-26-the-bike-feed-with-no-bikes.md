# The bike feed with no bikes

*2026-12-26*

You come out of the station and need a bike. An agent that plans the trip should know whether one is there.

Hundreds of bike systems publish that in one open format, GBFS, and there is a public list of them. Our plan for `co maps bikes` said Australia was not on the list. Today it is. One line, Flamingo Sydney, with an address and no key needed.

We read it today. The feed was fresh and well formed. It had zero stations and zero vehicles.

A program that trusts the list would report "no bikes near you", and you would walk one street further and ask again. So an empty answer now says why it is empty:

```
$ co maps bikes --system flamingo_sydney --lat -33.87 --lon 151.21
"note": "Flamingo Sydney publishes a feed, and it holds no station and no bike now. It may not be running."
```

Then we read the same company's feed for Auckland. That one was busy, with more than 180 vehicles on the part we read. Every one of them was a scooter. The format calls them all vehicles, and the kind is in a separate file. `co` reads that file and counts only bicycles, so Auckland gets its own sentence too.

Oslo was simpler. At Østbanehallen, beside the central station, 4 bikes and 29 free docks. Of the first six stations in the feed, it was the only one with a bike. It was the morning of 26 December.

```bash
co maps bike-systems Oslo
co maps bikes --system oslobysykkel --lat 59.911 --lon 10.752 --min 1
```

No operator in mainland China is on the list, and the command says that as well. Renting stays in the operator's app.

This is experimental. If the numbers differ from the operator's own map, write to aaron@openonion.ai with the command and what the map showed.
