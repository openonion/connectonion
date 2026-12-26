# The bump that came back to the desk

*2026-12-26*

You get up for coffee, and an agent stops at a question that nobody sees. If it knew that you had left, it could carry on with something else. If it knew that you were back, it could say in one line what got done.

The plan for `co desk` began with a small face detector on the webcam. Before writing that, we looked at what a computer already knows without a camera. It counts the seconds since the last key or mouse movement, and it knows whether the screen is locked. So the first version asks for those two and nothing else.

Leaving was easy. After five quiet minutes, or as soon as the screen is locked, you are away.

Being back looked easier still: the counter falls to zero, so somebody is there. We tried it on a virtual screen, with 15 seconds in place of the five minutes. The typing stopped, the "away" line came, and then we moved the mouse a single time, as when someone walks past and knocks the desk. The counter went to zero with nobody there.

An agent that then says what got done says it to an empty room, or to whoever knocked the desk. So `co desk watch` waits for input in two looks, five seconds apart. In the same trial the single movement changed nothing, and real typing was noticed after four seconds:

```json
{"event": "away", "time": "2026-12-26T07:33:47", "since": "2026-12-26T07:33:30", "locked": false}
{"event": "back", "time": "2026-12-26T07:34:12", "away_minutes": 0.7}
```

The counter has a limit that a camera would not have. Someone who reads a long page looks the same as an empty chair. The help says so, and says what the command keeps, which is nothing.

`co desk` is experimental. If it says that you left while you were there, write to aaron@openonion.ai with your system and the lines it printed.
