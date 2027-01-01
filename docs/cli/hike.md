# co hike

Find a marked walk that fits your time and your legs, and put it on your watch.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co hike near --lat 49.99 --lon 11.53 --hours 3 --climb-max 400   # longest first
co hike near "Katoomba NSW" --within 10
co hike show 1798924                                             # surface, difficulty, when it was last edited
co hike gpx 1798924 --out walk.gpx                               # for a watch or a map app
```

No key and no account. A place name needs `GOOGLE_MAPS_API_KEY`, as `co maps place` does. Coordinates need nothing.

## Before you go

`co hike` never says that a walk is safe. It reads a map that volunteers draw, and nobody here has checked it.

It does **not** know about closures, fire, flood, snow, river levels or the weather. A path on the map can be gone. Look at the park's own page and the official warnings first, take more than an estimate needs, and tell someone where you go and when you will be back.

## What it prints

| Field | Meaning |
|---|---|
| `km` | Measured along the route. `recorded_length` is what the mappers wrote down, when they did. If the two differ much, trust neither |
| `climb_m`, `descent_m` | Worked out from satellite heights on a grid of about 30 metres. Changes under 10 metres are not counted, because the data itself wobbles that much. In gorges and along cliffs it can be far off |
| `hours` | The German rule for signposts, DIN 33466: 4 km, 300 metres up or 500 metres down an hour, the smaller of the flat and the steep time counted half. Without breaks |
| `loop` | `false` means that the walk ends somewhere else, `end_is_km_from_start` away. The hours are then one way |
| `gaps` | How often the route on the map is interrupted. The way across a gap is in neither the length nor the time |
| `hardest_path` | The highest [difficulty](https://wiki.openstreetmap.org/wiki/Key:sac_scale) recorded on any part. `null` means that nobody recorded one, not that it is easy |
| `last_edited` | The day the route's own entry changed last. Its paths can be older or newer |
| `start` | For the forecast there, and for the way to it |

A route whose shape is incomplete in the data gets no length at all. `near` counts those in `incomplete_in_the_data`. A route with unknown heights gets no hours.

## Limits

- Only routes that are marked as walks. Many good paths belong to no route. National and international long-distance trails are left out of `near`; `show` still takes their number.
- `near` measures the three longest candidates for each walk you ask for. `not_looked_at` counts the others.
- Both services are free and run for everybody: [Overpass](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) for the routes, and [Open Topo Data](https://www.opentopodata.org) for heights, which allows 1,000 requests a day. `co` waits a second between requests, so `near` can take a minute.
- AllTrails and Komoot have no open interface for a person's own tool.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. If you publish a walk, name them. #4380.
