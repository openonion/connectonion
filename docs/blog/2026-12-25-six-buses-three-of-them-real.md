# Six buses, three of them real

*2026-12-25*

KMB runs most of the buses in Kowloon, and it publishes when the next ones arrive. No key, no sign-in. We asked about a stop at the Star Ferry pier at 18:35 this evening and got six times back for route 1:

| Towards | Time | Remark |
|---|---|---|
| Star Ferry | 18:38:05 | |
| Star Ferry | 18:41:39 | |
| Star Ferry | 18:53:36 | |
| Chuk Yuen Estate | 18:40:00 | Scheduled Bus |
| Chuk Yuen Estate | 18:50:00 | Scheduled Bus |
| Chuk Yuen Estate | 19:02:00 | Scheduled Bus |

All six are in a field called `eta`, for estimated time of arrival. The first three are buses on the road, timed to the second. The other three have not left the terminus. They are the timetable, and only the remark says so.

An agent that reads `eta` and tells you "your bus comes in 4 minutes" is right about the first kind and guessing about the second. So in `co maps departures` every time carries a word: `live` or `scheduled`.

```bash
co maps stops "Star Ferry" --provider kmb
co maps departures C88E34E485B43EFB --provider kmb
```

Sydney has the same trap in another form. Transport for NSW gives a planned time and an estimated one, and when it has no live data the estimate may simply repeat the plan. We call a time live only when Transport for NSW says it is tracking the service, or when the two differ.

The question behind all this is usually when to leave the house. `co maps route "UNSW" "Town Hall" --mode transit --provider nsw --arrive 15:00` answers with one moment, `leave_at`, and the walk to the stop is already in it. If nothing can get you there by 15:00 any more, it says that first.

That 15:00 is Sydney time, even when the computer is in Shanghai.

These commands are experimental. If a bus marked live never comes, write to aaron@openonion.ai with the command and what it printed.
