# "No flights this week"

*2026-12-26*

Teams that inspect bridges and roofs with DJI's enterprise drones keep their flights in FlightHub 2. An agent that writes the report needs to know what flew, and to get the pictures. `co dji` asks DJI's API for both.

The issue we started from pointed at version 1.0 of that API. DJI's manual now files it under "Open Capabilities (No Longer Updated)". So we built on version 2.0, and its reference is unusually frank about its own traps.

The one that changed our design is in the list of flights. It needs the serial number of a dock or a drone. Leave it out, and DJI's reference says that the answer is an empty list with no error. An agent would write "no flights this week" in a report about a busy one.

`co dji flights` therefore asks for the project's devices first and puts all their numbers into the question:

```bash
co dji flights --project <project ID> --since 7d
```

Two more came from the same pages. The list stops at 100 flights, so the answer says when there are more. And a flight that somebody flew by hand answers a request for its photos with "not found". The command names both reasons, a wrong ID and a flight by hand.

DJI's API can also start a drone and steer it. We left that out. The pages we read do not say how to stop an aircraft safely, and a report does not need it.

Photos arrive whole or not at all. When the line breaks after the first of two, the same command fetches only the second.

`co dji` is experimental, and it is not a DJI product. If a report misses a flight, write to aaron@openonion.ai with the command and what it printed.
