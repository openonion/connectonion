# The robot that always said OK

*2026-12-26*

Reachy Mini is a desk robot with a camera, a speaker and two antennas. Its maker publishes the service that drives it, and the same service can drive a simulated robot. That makes it a good body to give an agent, because an agent can practise without buying one.

`co reachy` looked like a short job: turn `--left 20 --up 10` into one request. We started the simulator and sent some.

We asked the head to look 60 degrees down. The answer was 200, OK. The head stopped at 38. We sent a second move while the first was running. Again 200, with an id for the new move. The robot had dropped it, and the only trace was a warning in the service's own log.

An agent that trusts those answers would tell you the robot had looked at your cup. So `look` now waits, reads the head's position, and prints both numbers:

```json
{"arrived": false, "asked": {"left": 170.0, "up": 0.0}, "now": {"left": 163, "up": -4}}
```

Our first version read the position half a second after the move and reported 28 degrees for a turn of 35. A moment later the head stood at 34. It trails its target, so the command now reads until two readings agree.

The camera had its own surprise. The first picture was torn, with a level horizon while the head was tilted. The simulator sends itself uncompressed video over the network, 2.7 megabytes a frame, and Linux gives a receiver 212 kilobytes of room. About 86 percent of the packets were gone. One system setting fixed it, and the next picture showed a duck, a croissant and an apple on a table.

`co reachy` is experimental. If your robot does something else, write to aaron@openonion.ai with the command and what it printed.
