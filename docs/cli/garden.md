# co garden

Water one zone of the garden, skip the watering before rain, and stop, on a [Rachio](https://rachio.com) sprinkler controller.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co garden zones                                  # the names that water takes
co garden status                                 # what runs now, and until when watering is skipped
co garden forecast                               # the forecast Rachio has for the garden
co garden water "Front lawn" --minutes 10 --yes
co garden stop                                   # at once, no --yes
co garden skip --hours 24 --yes                  # no schedule waters for 24 hours
co garden resume --yes                           # end the skip
```

`water`, `skip` and `resume` print a preview until you add `--yes`.

## Setup

Open [app.rach.io](https://app.rach.io), go to Account Settings and copy the API key. Then:

```bash
co env set RACHIO_API_KEY <key> --secret
```

## Don't water before the rain

Let an agent look every evening, with [`co schedule`](schedule.md):

```yaml
- name: water or not
  at: "20:00"
  tz: Australia/Sydney
  run: >
    Run co garden forecast and co garden status. If 5 mm of rain or more is likely in the next 24 hours, run
    co garden skip --hours 24 --yes, add the date to garden-skips.txt and tell me why in one line. If that file shows
    three evenings in a row, say so, because the forecast can be wrong and the plants need water.
```

Set your own number of millimetres. Many places ban watering at some hours. `co` does not know those rules, so tell your agent once.

## What to know

- **`water`** takes 1 to 60 minutes. The end goes to Rachio together with the start, so the zone does not wait for this computer to stop it. The command answers only when Rachio reports the zone as running. If the controller is watering already, it starts nothing.
- **`stop`** closes everything on every controller of the account and then checks. An offline controller may not hear it, and the command says so. Later schedules still run.
- **`skip`** holds the schedules for 1 to 168 hours, from now. They come back by themselves. It applies to all controllers, or to one with `--controller NAME`.
- **Limits:** Rachio allows 3,500 requests a day. One command uses 2 to 10.
- **Other brands:** Gardena, Hydrawise and many more work through Home Assistant, with `co hass`.

Sources: [Rachio API](https://rachio.readme.io/v1.0/reference), #4393.
