# Cancelled did not mean cancelled

*2026-12-26*

Someone finds out at the gate that their flight is two hours late, with a pickup and a hotel already booked for the old time. `co flight` lets an agent notice first.

FlightAware answers with more than fifty fields for each flight, and one of them is called `cancelled`. We were ready to pass it on. Then we read its description: the flag says that FlightAware no longer tracks the flight. The airline may have cancelled it, and the description adds that this is not always the reason.

Other developers have met this. Their public notes show flights with `cancelled` set to true next to the text `result unknown`. An agent that trusts the flag could send its user home while the plane is boarding.

So `co flight` says `cancelled` only when the text says it too. Otherwise the answer is a state of its own:

```json
{"flight": "QF1", "state": "unknown", "provider_says": "result unknown"}
```

The same word covers a flight that should have left an hour ago without anyone reporting it, and a state in Chinese that we have no translation for. A note tells the agent that unknown does not mean on time.

`co flight watch` had a smaller trap. Expected times move by a few minutes all day, and nobody wants a message for each. It stays silent below ten minutes. In our trial the time moved six minutes and then six more. The command compares with the last time it reported, so the second move brought one message with twelve minutes in it.

`co flight` is experimental. If it tells you the wrong thing about a flight, write to aaron@openonion.ai with the number and the date.
