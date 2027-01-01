# The battery check that dropped the drone

*2026-12-26*

An agent that flies a drone is a good demonstration until the agent stops. A program can crash in the middle of a flight, and the drone is still in the air.

`co drone` flies a Crazyflie, a small indoor drone by Bitcraze. Bitcraze's firmware also builds as a program for a computer, with simulated motors and gravity, so we could end programs in mid-air without breaking a drone.

First we told it to take off, as the examples do, and killed our program. The drone kept hovering at 50 centimetres. Nobody was left to bring it down.

So `co drone` sends the whole plan, landing included, into the drone's memory before it takes off. We killed the program again. The drone flew forward, waited its four seconds and landed.

Then we wrote a second program that connects to a flying drone, asks whether it is flying, and disconnects. The answer was yes. Within half a second the drone was on the floor. Bitcraze's Python library sends "no thrust" when it closes a connection, and the drone obeys. `co drone status` now leaves that message out, and a test checks it.

The first flights also taught us to distrust ourselves. An early version printed "landed" for a drone that had never left the floor. The same message was the cause: an earlier command had said "no thrust" as it left, and that still outranked the plan. The command now clears that order first. It also looks at the height one second after the climb should be over, and says so when the drone did not climb.

```bash
co drone fly "up 50, forward 50, land" --yes
co drone land     # gently
co drone stop     # motors off, and it falls
```

A landing without a program is still not perfect. The propellers keep turning slowly on the floor until somebody runs `co drone land`.

`co drone` is experimental. If your drone does something else, write to aaron@openonion.ai with the plan you gave it.
