# co maps charge

Find a car charger near a place or along a drive, and see whether one is free.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co maps charge along "Sydney" "Canberra" --kw 100 --plug ccs2   # on the way, smallest detour first
co maps charge near "Goulburn NSW"                              # closest first
co maps charge near --lat -34.75 --lon 149.72 --km 5
co maps charge show PLACE_ID --kw 100                           # one station again, before you turn off
```

## Setup

`GOOGLE_MAPS_API_KEY`, the same key as `co maps place` and `co maps route`, with Places API (New) and Routes API enabled.

Each search is billed to that key's project. Charger data is in Google's Enterprise + Atmosphere price group, above a plain `co maps place`. `along` makes one route request and one search, and `near` with a place name makes two searches.

## What it prints

- **`free_now`:** the answer in one line, each kind of plug on its own: `0 of 4 ccs2 350 kW, 2 of 2 type2 22 kW, checked 6 minutes ago`.
- **`not known`:** Google has no live number for that station, or its last check is more than 30 minutes old. The old number stays in `plugs` with its age.
- **`plugs`:** kind, power, how many, `free`, `out_of_order` and `checked_minutes_ago`. `null` means that Google does not say.
- **`detour_minutes`, `minutes_from_start`, `km_from_start`:** for `along`. The detour is the drive through the station minus the direct drive, both with current traffic, without the charging itself.
- **`toilet`:** `true` when Google lists one at the station. For coffee nearby, ask `co maps place "coffee near ADDRESS"`.

With `--kw` or `--plug`, only the plugs that fit are listed and counted.

## Limits

- A plug that is free now can be taken when you arrive. Run `show` again shortly before.
- One charger can have several plugs and fill one car at a time, so fewer cars may fit than plugs are free.
- `tesla` is Google's word for Tesla's own stations. Some of them also charge other cars, with a ccs2 plug.
- `along` returns up to 20 stations, and Google may put most of them near one end. For a stop in the middle, search the half you need: `along "Goulburn" "Canberra"`.
- No booking, no prices, and no starting of a charge.

Sources: [charger fields](https://googleapis.dev/dotnet/Google.Maps.Places.V1/latest/api/Google.Maps.Places.V1.EVChargeOptions.Types.ConnectorAggregation.html), [search along a route](https://developers.google.com/maps/architecture/search-along-route-places-and-routes-api), [price groups](https://developers.google.com/maps/documentation/places/web-service/text-search), #4369.
