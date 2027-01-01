# co bmw

Read your own BMW or MINI through BMW CarData. It cannot control the car.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co bmw cars              # the cars on your account
co bmw status            # battery or fuel, range, mileage, lock, doors, windows, next service
co bmw status --refresh  # ask BMW again
```

## Setup, once

1. In the [My BMW](https://www.bmw.co.uk/en/shop/ls/country-selection) or [MINI](https://www.mini-connected.com/en_CD/choose-market.html) portal of your country, open your car and then BMW CarData.
2. Create a CarData client, and subscribe it to **CarData API**. Do this before signing in, because a sign-in only works for what was subscribed.
3. Save the client ID and sign in:

```bash
co env set BMW_CLIENT_ID <id>
co bmw connect           # prints a link and a code; approve within 5 minutes
co bmw connect --finish  # after approving
```

With several cars, run `co env set BMW_VIN <vin>`.

A sign-in lasts two weeks without a request to BMW. Each request that needs a new token starts the two weeks again. Reading the saved answer does not.

## 50 requests a day

BMW answers 50 requests a day for an account, for all of its cars and all tools together, and starts again at 00:00 UTC. So `co bmw` keeps the last answer on this computer, in a file that only you can read.

- `status` prints the saved answer with `asked_bmw` and `minutes_ago`, and uses no request.
- `status --refresh` uses one.
- The very first `status` uses up to four: it looks for your cars, looks for the list of readings that `co` needs at BMW, creates it (BMW calls it a container, and keeps at most 10), and reads.

## What it prints

```json
{"vin": "WBA00000000000000", "asked_bmw": "2026-12-26T09:56:25+00:00", "minutes_ago": 0,
 "battery": {"value": "64", "unit": "percent", "as_of": "2026-12-26T06:52:11.000Z"},
 "mileage": {"value": "18344", "unit": "km", "as_of": "2026-12-25T17:03:40.000Z"},
 "lock": {"value": "SECURED", "as_of": "2026-12-26T06:52:11.000Z"},
 "not_reported": ["charge_target", "fuel", "sunroof"]}
```

(Shortened.) Each reading has its own `as_of`: the time the car sent it to BMW. A new answer can hold an old reading, because a parked car sends little. `not_reported` names what this car has not sent, so do not take a door in that list for closed.

`SECURED` and `LOCKED` both mean locked. Values are BMW's own words; its [catalogue](https://www.bmw.co.uk/en-gb/mybmw/public/cardata-telematic-catalogue) explains them.

## Limits

- BMW lists the European Economic Area, the UK and Switzerland, and MINI only in the EU. Australia and China are not on the list.
- The car needs an active SIM card and ConnectedDrive contract, and you must be its main user.
- CarData takes no commands: no locking, no climate, no charging.
- Not included: BMW's data stream, the charging history, the car's position and its picture.

Sources: [integration guide](https://bmw-cardata.bmwgroup.com/customer/public/api-documentation/Id-CarData-API_Additional-information), [API specification](https://bmw-cardata.bmwgroup.com/customer/public/api-specification), [countries](https://www.bmwgroup.com/en/general/regulations/cardata.html). Issue [#4205](https://github.com/openonion/connectonion/issues/4205).
