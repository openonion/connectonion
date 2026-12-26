# co almanac

When the sun sets at a place, when the light is golden, what the moon does, and whether the tide will be out.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co almanac day Sydney                          # one day: sun, golden hour, moon, tides
co almanac day Sydney --date 2027-01-02
co almanac sun Shanghai --days 7               # sun and golden hour, up to 31 days
co almanac tides "Bondi Beach"                 # high and low water at the nearest gauge
co almanac tides --lat -33.89 --lon 151.27 --days 3
co almanac next "full moon" Sydney --count 3   # also new moon, first quarter, last quarter
```

Every command prints JSON. Times are the place's own, with their offset from UTC. `null` means it does not happen on that date: about one day a month has no moonrise, and in a polar summer the sun has no sunset.

## Setup

The sun and the moon need nothing, and nobody is asked: `co` works them out on your computer. Tides need one more package:

```bash
pip install 'connectonion[almanac]'
```

It downloads a few MB of tide constants the first time and keeps them.

## Places

A city of more than 15,000 people is found in a list that comes with `co`, and the largest city of that name wins. The answer names the country. Any other name, such as a beach, is looked up with Google Maps, which needs the key from [co maps](experimental-integrations.md#maps). `--lat` and `--lon` need no key; the timezone is then the nearest city's.

## Sun and moon

| Name | What it means here |
|---|---|
| sunrise, sunset | the sun's upper edge meets a flat horizon |
| dawn, dusk | the sun's centre is 6 degrees below the horizon (civil twilight) |
| golden hour | the sun's centre is between 4 degrees below and 6 above. Other apps draw it elsewhere |
| phase, lit_percent | at the middle of the day |

Hills and buildings hide the sun earlier than these times. The formulas hold from 1950 to 2100, to about a minute for sunrise, sunset, moonrise and moonset, and to about five minutes for a phase of the moon. Near the poles, where the sun or the moon can skim along the horizon, they can miss a rise that lasts a few minutes.

## Tides

High and low water are predicted from published constants for the nearest gauge within 50 km. The answer names the gauge and its distance: a beach inside a bay can differ from the gauge outside it. `constants_from` says what the numbers rest on: `gauge` or `official` measurements, or an ocean `model` for a point that never had an instrument.

- **Not for navigation, diving or rock fishing.** Wind and air pressure move the real water.
- **Heights count from mean sea level** (`"zero": "mean_level"`), so a low tide is negative. A printed tide table counts from a low-water mark. At Sydney's Fort Denison that is about 0.9 m lower, so the table's numbers are about 0.9 m higher.
- **No gauge within 50 km** gives no tides and a note. Inland that means there is no tide. On a coast it only means that the dataset has no gauge there. Shanghai is such a place.
- **Each gauge has its own licence.** Show the `credit` text with the numbers. `commercial_use` is `false` where the source allows only non-commercial use, and whether your use fits is for you to judge.
- A `caution` line repeats what the dataset itself doubts about a gauge.

Not included: other tide providers, currents, bloom dates.

Sources: [OpenTideConstants](https://opentideconstants.org/) and [its licences](https://opentideconstants.org/about/#licence), the Astronomical Almanac's low-precision sun, Jean Meeus's *Astronomical Algorithms* (chapter 47) for the moon, and cities and timezones from [GeoNames](https://www.geonames.org/) (CC BY 4.0). Issue: [#4335](https://github.com/openonion/connectonion/issues/4335).
