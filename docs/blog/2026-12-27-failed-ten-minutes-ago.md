# Failed, ten minutes ago

If you run an agent for other people, its Control Center has a line called Last error. It used to say this:

    failed · 10m ago

You knew something had broken. To find out what, you had to open the log and look for the right ten minutes.

The page was not hiding anything. The record of a failed turn held the word "failed" and the time it took, and nobody had written down the reason. It reached the log and was then dropped.

Now the record keeps one line of it, and the page shows it:

    failed · 10m ago · RuntimeError: provider is down

Only an admin sees that. An error message is written for whoever runs the machine, and it can name a file, an account or part of a key. The person whose turn failed still gets the same short answer as before, and when they fetch their own conversation the reason is left out.

A later turn that works clears it. If the machine is switched off in the middle of a turn, the page says "interrupted" without a reason, because nobody was there to write one down.
