# co health

Read workouts, sleep, steps and weight from the file that the Health app on an iPhone exports.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed. Leave your health data out of the issue.

```bash
co health import export.zip                       # keep workouts, sleep, steps and weight
co health import export.zip --kind resting-heart  # heart rate only when you name it
co health summary --days 7                        # totals and averages for a week
co health summary --days 7 --until 2026-12-20     # an earlier week, to compare
co health list workouts --since 2026-12-01
co health list weight --days 90
co health forget                                  # delete the local copy
```

## Setup

No key and no account. A computer cannot read Apple Health itself, so the way in is the export:

1. On the iPhone open Health and tap your picture or initials.
2. Tap Export All Health Data. It can take several minutes.
3. Send `export.zip` to this computer, for example with AirDrop, and import it.

The export is a snapshot. For newer days, export and import again.

## Where the data goes

- `import` keeps only the kinds you name, in one local file: `health.db` in co's global folder (`~/.co`). On macOS and Linux its permissions let only you read it.
- Without `--kind` it keeps workouts, sleep, steps and weight. `heart` and `resting-heart` are kept only when you name them. Cycle tracking and medical records are never kept.
- What an agent reads with `summary` or `list` goes to the AI model you chose. `summary` prints totals and averages, so it sends less than `list`.
- `forget` deletes the local file. The export stays where you saved it.

## What the numbers mean

| Kind | One line in `list` | How it is counted |
|---|---|---|
| `workouts` | a workout: start, minutes, type, distance, energy | the same workout from two apps counts once |
| `sleep` | a sleep: from, to, hours asleep and in each stage | belongs to the day it ends on; three hours awake start a new sleep |
| `steps` | a day | one device at a time, see below |
| `weight` | a weighing, in kilograms | every record |
| `heart`, `resting-heart` | a day: lowest, average, highest | the average of that day's readings |

**Two devices, one walk.** A watch and a phone both record the same steps. `co` starts with the device that recorded the most that day. It adds a record from another device only when nothing counted so far overlaps it. The part left out is shown as `also_counted_by_another_device`. The Health app follows the order of sources that you set in it. That order is not in the export, so its total can differ a little.

**Days.** The export writes every time with the UTC offset the phone had on the day of the export, so in a country with summer time half of the year is an hour off. `co` counts days in the time zone that the export names. If it names none, `co` uses this computer's zone and tells you when that differs from the phone's. `--tz Australia/Sydney` sets it.

**Importing again** replaces the kinds you name. An export holds the whole history, so nothing is counted twice, and what you deleted in Health is gone here too.

## Limits

- Large files are read as a stream. If the file is damaged or cut short, the import stops and the earlier copy stays as it was.
- Some exports are not valid XML. `co` reads past the two faults known so far: a broken format description at the top, and workout statistics with two start dates.
- `co` gives no diagnosis and no diet or weight target.

Sources: [export from the Health app](https://support.apple.com/en-asia/guide/iphone/iph27f6325b2/14.0/ios), [how Health orders its sources](https://support.apple.com/en-au/108779), [the double start date](https://developer.apple.com/forums/thread/714063). Issue: [#4347](https://github.com/openonion/connectonion/issues/4347).
