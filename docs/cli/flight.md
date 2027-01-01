# co flight

Ask whether your flight is on time, and hear once when something about it changes.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co flight status MU562 --date 2027-01-05                        # times, delay, terminals, gate
co flight status MU562 --date 2027-01-05 --provider variflight  # ask the other provider
co flight watch MU562 --date 2027-01-05                         # what changed since the last look
co flight watch MU562 --date 2027-01-05 --minutes 20            # tell of a new time only from 20 minutes
```

`--date` is the day the flight leaves, on the clock of the airport it leaves from. For a plane overhead, use `co planes`.

## Setup: a key from one provider

| Provider | Key | Terms, in short |
|---|---|---|
| `flightaware` | [AeroAPI](https://flightaware.com/aeroapi), saved as `FLIGHTAWARE_API_KEY` | The Personal plan is for private use and never for work. 5 US dollars of look-ups a month are free, 10 look-ups a minute. It tells of a flight only from about two days before. |
| `variflight` 飞常准 | [its console](https://mcp.variflight.com), saved as `VARIFLIGHT_API_KEY` | 0.50 yuan a look-up, 50 yuan to start with. Strong in China. |

```bash
co env set FLIGHTAWARE_API_KEY <key> --secret
```

Without `--provider`, the one whose key you saved is asked. You judge whether its terms fit your use. One look asks one provider once.

## What the answer says

Each airport's times are on its own clock. `late_minutes` compares the newest known time with the timetable, and is `null` when nobody has said. `provider_says` is the provider's own word for the state.

`state` is one of `scheduled`, `delayed`, `departed`, `arrived`, `cancelled`, `diverted`, `returned` or `unknown`.

**`unknown` is an answer.** The provider lost track of the flight, or uses a word that `co` does not know, or the flight should have left an hour ago and nobody said that it did. It does not mean on time, late or cancelled, so ask the airline.

FlightAware marks a flight as cancelled whenever it stops tracking it, for any reason. `co flight` says `cancelled` only when FlightAware's text says so too.

## Watching

`watch` looks once, compares with the last look and prints each change once: state, terminal, gate, check-in desks, baggage belt, and times that moved by 10 minutes or more. Small moves add up until they are worth telling. `look_ups` counts what this flight has used.

It does not wait or run by itself. Put it in [`co schedule`](schedule.md), rarely on the day before and more often in the last hours:

```yaml
- name: my flight
  every: 30m
  run: "Run co flight watch MU562 --date 2027-01-05. If it lists changes, tell me what they mean for my day."
```

The last look is kept in `flight-watch.json` in co's global folder and dropped 30 days after the flight.

When a flight moves, the agent does the rest with other commands, such as `co gcalendar update` for the meeting and `co gmail send` for the hotel.

## Not included

- **Checking in and picking a seat.** We found no official way for a passenger's own tool. Use the airline's page, and never give `co` passport details.
- **A list of flights and a check-in reminder.** Airlines open check-in at different times, so put the time from the airline's page in the calendar with `co gcalendar create`.

Sources: [AeroAPI's description](https://static.flightaware.com/rsrc/aeroapi/aeroapi-openapi.yml), [its personal licence](https://www.flightaware.com/commercial/aeroapi/AeroAPI_Personal_License_Jul2026_v2.pdf), [VariFlight's documentation](https://mcp.variflight.com/docs/aviation) and [its flight status fields](https://dataworks.variflight.com/wp-content/uploads/2026/04/Flight-Status-Query_V3.pdf). Issue #4349.
