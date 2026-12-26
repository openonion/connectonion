# co warnings

Official fire warnings in New South Wales, near the places you name.

**This does not replace the official app, the radio or an emergency call.** It may be late, wrong or incomplete. In danger in Australia call 000.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co warnings add "Mum" --lat -33.71 --lon 150.31 --km 25    # or --at "Katoomba NSW"
co warnings now                                            # what is listed near every place
co warnings show fire/688361                               # one warning's official text, whole
co warnings watch --every 10                               # a line for every change, until stopped
co warnings rm "Mum"
```

No sign-in is needed. `--at` looks the name up with Google and needs the key that [`co maps`](experimental-integrations.md#maps) uses. `add` prints the coordinates and the name it found, so check them.

## What it covers

The warnings and incidents of the NSW Rural Fire Service, fires in New South Wales. **Storms, floods, the ACT and every other state are not covered.** `add` refuses Canberra and places more than about 10 km outside New South Wales. Near a border, the other side's fires are not seen.

## What `now` prints

JSON. For each place, the highest warning level comes first, then the closest.

- `level`, `headline` and `official_advice` are the source's own words. `Not Applicable` is also theirs: an incident without a warning level. `message` is `Actual, Alert` for a real warning; a test, an exercise or a cancelled one says so there.
- `distance_km` is measured to the nearest edge of the fire as drawn, or to its point if that is closer, and is 0 inside the drawn area. It is null when the source has no position yet, and such a warning is always listed.
- `updated` is when the source last changed that entry. `source_updated` is when it wrote the two lists: `fire` holds the incidents, `alert` the areas of current alerts. The second is written only when an alert changes, so an old time there is normal.
- `read_at` is when `co` read them.

An empty list means that the source lists nothing there. It does not mean that the place is safe.

## When it cannot see

The command fails and says "I can't see the warnings right now", with the time of the last good look, when the service does not answer, when any part of a list cannot be understood, or when the list of fires is more than 90 minutes old. The Rural Fire Service says it updates it every 30 minutes. A failure never looks like an empty list.

## `watch`

Places are read again at every look, so a place you `add` meanwhile is watched too. The first look prints what is listed already as `new`. After that there is a line for each warning that is `new`, `changed` or `no longer listed near here`, and `cannot see` for every look that fails. A change is a different level, headline, event, status, size, advice or distance; a new time alone is not. The source does not say why an entry disappears.

`co` gives no advice of its own on staying or leaving, and does not guess how a fire will move.

Source: © State of New South Wales (NSW Rural Fire Service), [CC BY 4.0](https://www.rfs.nsw.gov.au/news-and-media/stay-up-to-date/feeds). For current information go to www.rfs.nsw.gov.au. Planned in [#4365](https://github.com/openonion/connectonion/issues/4365).
