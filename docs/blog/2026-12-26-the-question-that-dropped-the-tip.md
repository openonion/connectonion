# The question that dropped the tip

*2026-12-26*

Opentrons makes robots that move small amounts of liquid between trays. They run Python programs, so an agent can write one. Opentrons also publishes the software that runs inside the robot, and it can pretend to have an arm. `co opentrons` was built against that.

One program put drops of coloured water into eight wells with a pause after each. We started it, paused it, asked for the status, and let it go on. It failed: "Cannot perform PREPARE_ASPIRATE without a tip attached." The robot had picked up a tip a few seconds before.

Pausing was the suspect. Without the status in between, the same program went on after the pause as it should. Then we left out the pause and only asked which tools were attached. It failed again.

That question was part of `co opentrons status`. It makes the robot scan its tools anew, and the simulated robot then forgets that one of them holds a tip. A command that only reads had ended the program.

Now `status` looks for a running program first. While there is one, it lists the tools that program loaded and leaves the scan alone. A test keeps it that way.

The simulator had a surprise too. Our first program was for the OT-2, the older robot. The newest `opentrons` package refuses those and points to a desktop app. Version 9.0 still runs them, so `co opentrons simulate` gives the command that installs it.

```bash
co opentrons simulate rainbow.py
```

`co opentrons` is experimental. If it reads your robot wrongly, write to aaron@openonion.ai with the command and what the robot did.
