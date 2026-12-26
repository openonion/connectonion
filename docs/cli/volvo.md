# co volvo

Check your Volvo, warm it up and lock it, through Volvo's own API.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co volvo status               # battery or fuel, range, lock, open doors and windows, warnings
co volvo climate start --yes  # and stop
co volvo lock --yes
```

`climate` and `lock` print a preview until you add `--yes`. Nothing here unlocks the car or starts its engine: the sign-in never asks Volvo for those two permissions, so its token cannot do either.

## Setup, once

1. Sign in at [developer.volvocars.com](https://developer.volvocars.com) and create an application on your account page. It gives you a VCC API key.
2. Publish the application. Tick these permissions, and enter a redirect address, such as a page of your own site. Volvo then sends a client ID and secret.
   - Connected Vehicle API: vehicle relation, doors status, lock status, windows status, warnings, diagnostics workshop, diagnostics engine status, brake status, tyre status, fuel status, trip statistics, commands, command accessibility, climatization start stop, lock
   - Energy API: state read
3. Save them and sign in with the Volvo ID that the Volvo Cars app uses:

```bash
co env set VOLVO_API_KEY <key> --secret
co env set VOLVO_CLIENT_ID <id>
co env set VOLVO_CLIENT_SECRET <secret> --secret
co env set VOLVO_REDIRECT_URI https://example.com/back   # exactly as in the application
co volvo connect                                         # prints a link; open it
co volvo connect '<the address you land on>'
```

**Tick "Remember me" on Volvo's sign-in page.** Without it the sign-in ends after 60 minutes without use. With it, it lasts 90 days without use and 180 days at most. Then run `co volvo connect` again.

Volvo accepts each renewal once, so sign in on every computer that uses `co volvo` instead of copying the sign-in.

With several cars on the account, run `co env set VOLVO_VIN <vin>`. An application made before Volvo's new sign-in, with a client ID that starts with `dc-`, does not work here, and Volvo ends it on 31 January 2027. Create a new one.

## What it prints

`status` prints JSON:

```json
{"vin": "YV1CT9551B1570982", "battery_percent": 64.0, "charging": "IDLE", "battery_as_of": "2026-12-26T07:41:09.112Z",
 "fuel": "21.5 l", "range": {"electricRange": "41 km", "distanceToEmpty": "320 km"}, "locked": false,
 "not_closed": {"rearRightWindow": "AJAR", "sunroof": "UNKNOWN"}, "locked_and_closed_as_of": "2026-12-26T07:41:09.112Z",
 "warnings": {"diagnostics.washerFluidLevelWarning": "TOO_LOW"}, "takes_commands": "AVAILABLE", "why_not": null,
 "not_reported": ["tyres: HTTP 404"]}
```

- These are the last readings that the car sent. The two `as_of` times say when, and count for the oldest one.
- `null` and `UNKNOWN` mean that the car did not say. A car without a sunroof shows `UNKNOWN` for it.
- `not_reported` lists what this car does not have (404) or what your application may not read (403).

`lock` and `climate` first ask the car which commands it offers, because that differs by model and market, then send one command. `volvo_said` is Volvo's own word for the result. `lock` then reads the lock back. The climate cannot be read back: Volvo's API has no field for it, and the Volvo Cars app does.

When Volvo cannot tell whether the car did it, the command says so and sends nothing twice.

## Limits

- Volvo allows 100 requests a minute, 10 commands a minute and 10,000 requests a day. One `status` uses 12.
- Published applications work for cars in Europe, the Middle East, Africa, the US, Canada and Latin America. Volvo has not opened other regions yet, such as Australia and China.
- Cars with the Volvo On Call add-on from model year 2010, and cars with Google built in from 2020.
- After 3 to 5 days without a drive the car sleeps and takes no commands until somebody starts it.
- No command starts or stops charging, and the temperature is the one set in the car.

With Home Assistant already running, its Volvo integration and [`co hass`](experimental-integrations.md#hass) reach the same car.

Sources: [Connected Vehicle API](https://developer.volvocars.com/apis/connected-vehicle/v2/overview/), [Energy API](https://developer.volvocars.com/apis/energy/v2/details), [authorisation](https://developer.volvocars.com/apis/docs/authorisation), [the new sign-in](https://developer.volvocars.com/news/volvoid-migration). Issue [#4204](https://github.com/openonion/connectonion/issues/4204).
