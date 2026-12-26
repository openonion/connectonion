# Unknown, and all good

*2026-12-26*

`co copy gmail` puts our Gmail tool into your project so that you can change it. Type `co copy gmial` and you get "Unknown: gmial", in red, with a tip to look at the list. A person sees the red and tries again.

A script does not see red. It sees the exit code, and that was 0, the same as for a copy that worked. So the setup script goes on, the build goes on, and the first complaint comes much later, from a Python file that imports a tool nobody copied. An agent is in the same position. It ran a command, the command said it was fine, and the text in between is easy to skim.

There was even a test for this. It ran the command with a name that does not exist and checked that the exit code was 0, with the comment "CLI doesn't fail, just prints error". Somebody had looked at the behaviour and written it down, and from then on it was correct.

Now an unknown name ends in exit code 1. If you asked for several things, the ones we know are still copied first, so one typo does not stop the rest.

A test records what a program does. Whether it should do that is a different question, and the test will never ask it for you.
