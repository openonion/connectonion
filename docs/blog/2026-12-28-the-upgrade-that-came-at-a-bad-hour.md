# The upgrade that always came at a bad hour

The nightly upgrade log had two lines, one per night:

```
Outcome: deferred_busy   Target: 1.9.9a10
Outcome: deferred_busy   Target: 1.9.9a12
```

The upgrade starts at 01:00 and will not touch the installation while REM is working. REM works through the night, so 01:00 is always a busy hour. The upgrade waited 15 minutes, gave up, and came back a day later at the same hour. Two releases went past and the machine stayed where it was.

It now waits for the work to end, for up to 12 hours. `co rem upgrade status` says that it is waiting and why.

A long wait brings its own trouble. Someone can install a newer release by hand, or pin the current one, while the job sleeps. Acting on what it knew at 01:00 would undo that. So when the wait ends, it reads the installed version, the settings and the newest release again before it installs anything.
