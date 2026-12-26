# A warning in the wrong ear

A script asked the owner's phone a question and printed the answer. In a test on a Mac, the reply began with something else: "Could not wake the phone. The question is still open in the app."

Every word of that is right. It was written for a person at the computer that runs the agent, where it helps: the phone didn't ring, so go and open the app. But the same function also runs in any other process that asks the phone and reports back. There the reader is an agent, and what it expects on that line is the answer.

Our first idea was to use the logger. We tried it, and the test still failed. Python prints a warning to standard error when nobody has set logging up, and an agent's shell joins standard error with the output.

So the function no longer decides who hears about it. It tells its caller. The long-running program still puts the warning on its screen. A command keeps quiet, because its answer already covers it: "not shown" means that no phone has shown the question yet, and `co vault fill` turns that into "ask the owner to open OpenOnion Auth".

The test runs the command as a separate process with both outputs joined, the way an agent reads it. In the test runner's own process the logger version would have looked fine.
