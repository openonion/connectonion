# Let the rest of the notebook run

The first retry after an upgrade got through the archive problem we had fixed
the night before. It finished the saved round. Then the next round stopped
before it had offered a single new task.

The progress log had one line that kept coming back. WeChat onboarding took
almost ten minutes on each retry. Once it had happened five times, the runner
held the whole notebook for six hours. Running the same scan the next morning
returned 1,672 candidates in about four seconds. We could see where the night
spent its time. We still could not explain the difference between those two
runs.

The deadline already told us which step was open. We considered giving
onboarding more time, but the other sources would still wait for it. Instead,
the recovery step records that onboarding was deferred and resumes from the
completed upkeep steps. The next round tries WeChat again. The interrupted
round can still read mail and work on pages, and its report says which work
waited.

The check that matters puts a timed-out onboarding step in a saved round and
asks the runner for its next task. It must offer useful work without waiting
six hours. A second check verifies that a scheduler turn which serves no task
because of a hold says it was held. The operating system's exit code only
tells us that the process exited. We need the receipt to tell us what happened
to the work.
