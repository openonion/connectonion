# co maps bikes

Say how many shared bikes and docks are free near a place now, before you walk there.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co maps bike-systems Oslo                                             # find the system's ID
co maps bike-systems --country US -n 200                              # every system in a country
co maps bikes --system oslobysykkel --lat 59.911 --lon 10.752         # stations and single bikes, closest first
co maps bikes "Union Square, San Francisco" --system lyft_bay --min 2 # only stations with two bikes or more
```

Bikes need no key and no account. A place name needs `GOOGLE_MAPS_API_KEY`, as `co maps place` does. Coordinates need nothing.

## Where the numbers come from

Bike systems publish what is free in one open format, GBFS. MobilityData keeps the public list of them: 1,291 systems in 48 countries when this was written. `co` reads that list, then the system's own feed. Each operator sets its own terms, so the answer names the system.

## What it prints

- **`stations`:** the name, how far it is in a straight line, `bikes` free now, how many of those are `electric`, `free_docks` to return one to, and how many minutes ago the station reported.
- **`single_bikes`:** bikes that stand on their own and are neither reserved nor broken, with their range when the feed gives it. A system may also list a docked bike here without saying that it is docked.
- **`rent_in`:** the operator's website. Renting and unlocking happen in its app. A bike can be gone when you arrive.
- **`note`:** why an answer is empty: the wrong city, a feed with nothing in it, or a system that has only scooters.

`null` means that the feed does not say. Scooters, mopeds and cars are in the same feeds, and are never counted as bikes. A bike's ID is never shown or stored, because following one over time could show somebody's trip.

To wait for a bike, repeat the command with `--min 2`. Most feeds change about once a minute.

## Where it does not work

- **Mainland China:** no system there is on the public list, 美团, 哈啰 and 青桔 included. Their own apps are the only place to look.
- **Australia:** one system, Flamingo Sydney. Its feed held no bike and no station when this was written.
- **Five systems** give their data only with a key. `co maps bike-systems` marks them with `needs_key`.
- The list names places, without coordinates, so `co` cannot pick the system for you.

Sources: [GBFS](https://github.com/MobilityData/gbfs), [list of systems](https://github.com/MobilityData/gbfs/blob/master/systems.csv), #4392.
