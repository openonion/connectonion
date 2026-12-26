# co maps parking

See whether the station car park still has room before you leave home.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co maps parking show "Tallawong"              # free spaces now, and how old the count is
co maps parking show 33 --trend               # and how it changed in the last 30 minutes
co maps parking near "Kellyville"             # the closest ones
co maps parking list                          # all of them, with their IDs
co maps parking usual "Cherrybrook" --days 14 # when it was almost full and full on each past day
```

These are Transport for NSW's commuter (Park&Ride) car parks in and around Sydney, about 40 of them. Nobody publishes open numbers for shopping centres and private car parks there, as far as we know, so `co` has none.

## Setup

Make an account at [opendata.transport.nsw.gov.au](https://opendata.transport.nsw.gov.au), add an application that includes Car Park API, and save its key. It is free. The same key serves `co maps departures --provider nsw` when the application also includes Trip Planner APIs.

```bash
co env set TFNSW_API_KEY <key> --secret
```

A place name in `near` is looked up with Google and needs `GOOGLE_MAPS_API_KEY`. `--lat` and `--lon` do not.

## What it prints

- **`free_now`:** `about 284 of 384`, `about 23 of 455, almost full` (under a tenth), `full`, or `not known` when the last count is more than 60 minutes old. Counters lose power now and then, and the last count stays in the feed.
- **`counted_minutes_ago`:** the age of the count.
- **`usual`:** for each past day, the time in Sydney when it was first almost full and full, and the fewest spaces that were free. `null` means that it never got there. A day whose count never changed is called stuck.

`usual` sends one request a day and each can take 15 seconds, so 14 days can take four minutes.

## Limits

- The count is an estimate from the gates. Spaces for motorcycles and for drivers with a disability are not in it.
- A free space can be gone when you arrive. Compare the usual time with your own arrival.
- A counter can stick while its time goes on. `usual` shows that for past days, and `show` cannot see it.
- Public holidays and event days are in the past days like any other.

Data: Transport for NSW, Creative Commons Attribution. Sources: [Car Park API](https://opendata.transport.nsw.gov.au/data/dataset/car-park-api), [all car parks in one call](https://opendataforum.transport.nsw.gov.au/t/new-consolidated-car-park-api/8857), #4374.
