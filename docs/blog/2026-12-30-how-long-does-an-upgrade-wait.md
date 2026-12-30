# A twelve-hour wait that lasted thirteen hours

I stopped a simulated upgrade while REM was busy. Eleven hours later I started the scheduled command again, with two hours of work still ahead of it. It installed when the work ended, thirteen hours after the first check.

The wait in [#4793](https://github.com/openonion/connectonion/pull/4793) knew when it started only while its process was alive. A second invocation got twelve fresh hours. Sleep could have the same effect on a machine whose monotonic clock pauses during suspend.

The waiting record now includes the notebook and a wall-clock deadline. Restarting the scheduled command inside the window leaves only the remaining time. The running process also keeps its monotonic limit. If another turn takes the lock during the final check, the upgrade defers until the next daily run.

The restart in the test is explicit. The calendar job still runs once a day. Nothing here starts an installer at login.
