# The calendar library that moved in

*2026-12-26*

`co` could read Google and Outlook calendars. Plenty of people keep theirs in iCloud, Fastmail or a Nextcloud server at work, and those share a protocol called CalDAV. Python has a mature library for it, also called `caldav`, and the plan was to use it.

Before writing anything, we put it in an empty environment next to `requests`, which `co` already depends on, and looked at what came along.

```
before: urllib3 2.8.1
after:  urllib3 2.25.912
```

There is no urllib3 2.25. The library depends on `niquests`, which depends on `urllib3-future`, and that package installs itself under the name `urllib3`. Its authors say so openly: when both are present, theirs takes over. `pip list` went on showing 2.8.1. From then on every command in `co` that uses `requests` would have run on a different network library because somebody wanted to see their calendar.

So `co caldav` speaks the protocol itself, with the `httpx` we already have. It takes five kinds of request. The hard part of a calendar is elsewhere, in the repeats: every Tuesday at seven Berlin time, except the fifth of January, and the one before that moved to Wednesday. Two small packages, `icalendar` and `recurring-ical-events`, work that out and bring no network code.

We gave a Nextcloud server that choir practice, a monthly call set in Sydney time and a four-day trip, then asked it to expand them itself. For the next 40 days its dates and ours were the same.

`co caldav` is experimental. If a date is wrong, write to aaron@openonion.ai with the command and how the event repeats.
