# A pass from an earlier day

*2026-12-26*

`co eval` runs your agent on a question and asks a model whether the answer is good. The verdict goes into the eval's own file, so the next run can compare. That file is also where the results table comes from.

Before a release we ran every command in a bad situation on purpose. For this one we made an eval, gave it a saved pass, and pointed it at an agent file that did not exist. It printed "Agent file not found for greet: gone.py". Then it drew the table, with a green tick beside greet, said "1 passed", and exited 0.

Both halves were working. The runner saw the missing file, said so and moved on, so that one broken eval would not take the others down. The table read the file and found a pass. Nobody had told it that the pass was old. In a build job, where only the exit code counts, deleting or renaming the agent would have kept the light green.

Now the runner hands over the names of the evals it could not run. They show as "not run", and the command exits 1. The same goes for an eval with no agent or no turns, also when the others pass.

We had fixed a relative of this before: a run where nothing was checked used to count as success. We asked then whether anything had passed. The better question is when.
