# One number for every Monday

*2026-12-26*

A call ends with five promises, and a week later two of them are gone. When the call was recorded, Zoom has every sentence. `co zoom` lets an agent read them and write the list of who does what.

The first plan was simple: take the meeting number, fetch the transcript. A weekly meeting uses one number all year, though. Ask with it and you have to be told which Monday you got.

Zoom also gives each occurrence an ID of its own, a uuid. On [Zoom's developer forum](https://devforum.zoom.us/t/getting-meeting-transcript-info-works-with-uuid-but-not-with-meeting-id/138985) their staff said that the transcript took only the uuid, despite the documentation. So `co zoom` turns a number into the uuid of the latest occurrence and tells you:

```
This is the latest of 2 meetings with this number.
00:00:16  Ana Wu: The launch date is the 14th. I will write to the printer today.
00:00:21  Sam Lee: Good. I send the new price list on Monday.
```

Those two lines are invented, from the copy of Zoom's interface that we tried this on. We then sent the same requests with Zoom's own library and compared. All six kinds matched, down to the uuid, which has to be encoded twice.

The forum held a second surprise. Zoom's AI writes a summary too, but the permission to read it is missing for some apps of the kind we use. `co zoom show` says so and sends the agent to the transcript, which holds the sentences anyway.

`co zoom` is experimental. If it misses a meeting, write to aaron@openonion.ai with the command and what it printed.
