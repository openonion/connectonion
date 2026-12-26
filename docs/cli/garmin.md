# co garmin

Read your own runs, sleep and heart rate from Garmin Connect, so an agent can answer "did I sleep worse in the weeks I ran more?".

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co garmin activities --since 2026-12-01                   # your activities, with their IDs
co garmin activity 123456789                              # one of them in detail
co garmin activity 123456789 --output run.fit             # its original recording
co garmin sleep --since 2026-12-01 --until 2026-12-07     # one summary for each night
co garmin health --day 2026-12-24                         # what Garmin counted that day
co garmin heart --day 2026-12-24                          # heart rate through the day; a long answer
```

## This is health data

What `co` prints goes to the model your agent uses. Garmin allows you to analyse your own data and leaves the choice of an AI service to you, so read how that service keeps what it is sent. `co` keeps no copy: only `--output` writes a file, where you say.

Garmin's terms allow personal, non-commercial use. Do not build a service for other people's data on it. Garmin has another program for that.

## Setup

1. Make a key at https://connect.garmin.com/app/settings/personalApiToken. You choose how long it lasts: 30, 90 or 180 days, or one year. Garmin shows it once.
2. Save it:

   ```bash
   co env set GARMIN_PERSONAL_API_KEY <key> --secret
   ```

**When the key ends**, `co` names the page for a new one. Garmin emails you about a week before. On the last day `co` also says how many hours are left: Garmin's access tokens live 24 hours, or less when the key ends sooner, so a short token means an ending key.

## What it prints

Garmin's JSON as it came, on stdout. Notes go to stderr. A full page of `activities` tells you how to ask for the next one. An empty list means that Garmin has nothing for those days, often because the watch has not synced yet.

The recording usually is a FIT file, and `co` takes it out of the ZIP that Garmin sends. When the original has another format, `co` names it and saves nothing under the wrong ending. `--output run.zip` saves the ZIP as it came. A file that is already there stays, unless you add `--force`.

## Limits

- Garmin decides which numbers the Personal API holds. It has fewer than the app shows, and they may change.
- Garmin limits how often you may ask and does not publish the number. When it refuses, wait and run the command again.
- Strava is not read here: its [API policy](https://www.strava.com/legal/api_policy) forbids AI use of its data.

Sources: [Personal API questions](https://developer.garmin.com/gc-developer-program/personal/personal-faq/), [Garmin's own Python client](https://github.com/garmin/connect-personal-api-python), [reference](https://developer.garmin.com/gc-developer-program/personal/swagger-docs/). Issue #4289.
