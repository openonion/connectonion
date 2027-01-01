# The chair with a floating back

An agent can write a script that builds a chair in Blender. What it cannot do is look at the chair. It runs the script, Blender prints a few lines, and the agent reports that the chair is there.

`co blender` gives it the missing half. `inspect` says what is in a file, `run` changes the file with a script, and `render` makes a picture that the agent can look at.

Our first test was a small room with a table. We wrote a script that adds a red chair, ran it, and got a tidy answer: six objects added, no errors. Then we rendered the room. The back of the chair was hanging in the air, a hand's width above the seat.

The numbers had said so all along. `inspect` gives the box each object fills, and the seat ended at 0.475 while the back began at 0.55. Nobody reads a list of boxes that way. One look at the picture was enough, and the fix was two numbers in the script.

The second surprise came from a file we built to misbehave. A `.blend` file can carry scripts, and people download these files from strangers. Blender has a switch that keeps the scripts from running, and we had it on. We gave our file a script, a driver expression that calls the system, and a third thing: a File Output node, which tells Blender to write extra pictures while it renders.

The script and the expression did nothing. The node wrote its picture into a folder of its own choosing. It is not a script, so the switch does not cover it, and it would have replaced whatever had that name. `co blender render` now turns those nodes off before it renders. The file itself is left alone.

The script you pass to `run` is different. It is yours, it can do anything Python can do on your computer, and the help page says that.

`co blender` is experimental. If a file of yours comes out differently from what you see in Blender, write to aaron@openonion.ai with the command and what it printed.
