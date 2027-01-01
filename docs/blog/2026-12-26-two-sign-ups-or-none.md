# Two sign-ups, or none

*2026-12-26*

"Who signed up in the last three hours?" is a fair question for an agent. When the sign-ups come through Jotform, somebody usually exports a spreadsheet first. `co jotform` reads them directly.

Each answer in Jotform's data carries a time such as `2026-12-26 03:16:50`. It names no time zone. The obvious guess is UTC. Jotform's support team says otherwise in its public answers: the server writes these times in New York, and the filter for "newer than" expects New York too.

We built a local copy of the API with that clock and asked it for the last three hours, once in each time zone.

| Filter written in | Sign-ups found |
|---|---|
| New York time | 2 |
| UTC | 0 |

The second line is the bad one, because it looks like a quiet morning. `co jotform` now converts `--since` before it asks, and prints every answer's time in UTC.

```bash
co jotform answers <form-id> --since 3h --only 3,4
co jotform answers <form-id> -n 5000 --csv signups.csv
```

The file needed care for another reason. Anyone can type `=HYPERLINK("https://example.com","Click me")` into a form, and a spreadsheet would run it. Such a cell now starts with a `'` and stays text. Our first idea would have done the same to every phone number that starts with `+1`, so numbers are let through.

`co jotform` is experimental. If a time looks wrong, write to aaron@openonion.ai with the command and what it printed.
