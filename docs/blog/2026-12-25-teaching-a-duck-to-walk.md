# Half a second, then face down

*2026-12-25*

The first gait took a minute to write: swing one leg, then the other. The robot, a small 3D-printed duck in the MuJoCo
simulator, fell on its face after half a second.

An agent could always have done this by writing a Python script against MuJoCo. We wanted to know what it would be like
with a handful of small commands instead: `co mujoco load`, `run`, `frames`, `reset`. The question was where the simulation
lives between two commands. `co browser` keeps a browser open in the background, and we nearly did the same here.

But a browser has to stay open, and a simulation doesn't. It is a list of numbers. So it became a file. To try a second
idea from the same moment, the agent copies the file. Two agents can't push the same robot by accident. When it is done
there is nothing to stop.

The other choice was what the agent gets back. A video is no use to something that reads. `frames` puts eight moments on
one sheet, each with its time and how far the robot leans, and `run` says in one line when the lean passed 60 degrees.
That was enough to see that the duck went over forwards, before its second step.

Knowing why it falls is not the same as making it walk. The numbers we picked by hand all ended
in a fall after about two seconds. What worked
was a search: thousands of short runs, keeping the ones that stayed up. The result waddles. It also kept going for a
minute and 8.2 metres, which we had not asked of it, since the search only ever looked at 20 seconds.

All of this is simulation on a flat floor. Nobody has put this gait on a real duck.
