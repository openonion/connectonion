# co dji

Read devices, routes, flights and photos from DJI FlightHub 2, for example to write an inspection report.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed. This is not a DJI product.

```bash
co dji projects                                             # the IDs that the others need
co dji devices --project <project ID>
co dji routes --project <project ID>
co dji flights --project <project ID> --since 7d            # or --since 2026-12-01 --until 2026-12-07
co dji photos <flight ID> --project <project ID>            # lists them
co dji photos <flight ID> --project <project ID> --out site-a   # saves them
```

It only reads. DJI's API can also start flights and steer them, and none of that is here.

## Setup

```bash
co env set DJI_FLIGHTHUB_KEY <organization key> --secret
co env set DJI_FLIGHTHUB_URL <address>
```

The key is in FlightHub 2 under **My Organization > Organization Settings > OpenAPI**. Older versions call the page FlightHub Sync. It opens everything in the organization that its user can see, so keep it like a password.

DJI's own pages name three addresses, and do not say in one place which organization belongs to which:

| Address | Where DJI names it |
|---|---|
| `https://api-openapi.dji.com` | its examples for OpenAPI 2.0 |
| `https://es-flight-api-us.djigate.com` | outside mainland China |
| `https://es-flight-api-cn.djigate.com` | mainland China |

When one refuses a key that is right, try the next, or ask DJI.

## What to know

- **Flights.** `flights` prints status, times, waypoints done, whether the photos are uploaded, and what went wrong. FlightHub 2 sends 100 at most. When there are more, the answer says so: ask for fewer days, or for one `--device`.
- **Photos.** Only flights along a route have them here. For a flight that somebody flew by hand, look in FlightHub 2.
- `photos --out` saves whole files or nothing, and skips what is already there. When it stops, the same command goes on. Add `--videos` for the videos.
- A file from a flight can show people and private ground. Look before you pass it on.
- **Which drones.** DJI's enterprise models and docks in FlightHub 2's public cloud. A Mini or an Air is not in FlightHub 2, and a FlightHub 2 on your own servers has other addresses inside its API.

Sources: DJI's [OpenAPI 2.0 for the public cloud](https://fh.dji.com/user-manual/en/custom-development/open-api/public-cloud-v2.html), its [reference](https://s.apifox.cn/5113ab93-b1c2-4f3c-bc06-c3656c5352fb), its [examples](https://github.com/dji-sdk/FlightHub-2-OpenAPI-V2-Demo). Issue [#4222](https://github.com/openonion/connectonion/issues/4222).
