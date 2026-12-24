# The reply that sent an agent to someone who wasn't there

`co project update` lets an agent record progress on a project. The answer is JSON, and it ends with a list of what needs attention. Each item says what is wrong and what to do about it, because the reader is an agent and will do what the line says.

We had written the design first, with two updates of a made-up search project and the full reply to each. I used those replies as the first tests. The code had to print them word for word.

It did, and that was the problem. One line of the example read "To remind people/fern.md, ask the trust agent first." The trust agent is a later step in the same design. Today there is no command to ask it. A person would shrug at that line. An agent would go looking for the command, and then perhaps make one up.

So the line now names the project's owner, who exists. That is the only sentence of the examples I changed.

**The clock was the second trap.** Updates can arrive late, so the newest `at` wins. An agent eight hours east of UTC that writes its local time and adds a Z is ahead of everyone, and for eight hours nobody else can correct it. `update` now refuses a time that hasn't happened yet and prints the current one in UTC.

**The third was a tie.** A task keeps its history sorted by time, and inside one second by the text of the line. Two corrections in the same second would be ordered by the alphabet. A test sends "zebra" and then "ant", and expects the second one to win. The later change is now filed one second after.

I ran the storage and the rules against made-up notebooks: 109 tests, with both examples among them. I haven't run it on a real notebook, and an agent hasn't yet used it for a day of work. REM's screens don't show these projects yet either.

What I'd keep from this: when a tool's user is a program, read every sentence it prints as an instruction, and check that each one can be followed today.
