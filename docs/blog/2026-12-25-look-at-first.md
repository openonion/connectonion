# Look at first

`co rem status` was written to answer "is it working?". It says when the schedule runs next, what last night did, how much of each stage waits, which mailbox was read when. A person skims it and sees that all is well.

An agent reads every line and doesn't know what to do. A task that had failed could sit in that output as one count among many, and the last line would still say "Next: co rem logs".

Now it starts with a short list. What stops REM from running comes first. Then tasks that failed for good. Then what is late, the oldest first. There are never more than five, and each one says what to do about it and gives the command to begin with. The last line of the output is the first item's command, so an agent that only follows "Next" does the most useful thing.

We left two things out on purpose. A task the night is going to try again by itself isn't listed, because nobody has to do anything yet. And questions that wait for you are only a number. If an agent could read them here, it would ask you again.

The rules are plain code, with no model involved. That makes the list a little dumb and entirely predictable. An overdue item about a birthday card ranks above one that is a day late and matters more. We'd rather start there than have the first screen change its mind from run to run.
