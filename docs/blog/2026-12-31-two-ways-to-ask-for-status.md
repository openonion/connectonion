# Two ways to ask for status

The overnight maintenance guide told a script to run `co rem status --json`.
The command exited with code 2. Moving the flag before `status` worked,
but a script author had to know which level of the command owned the flag.

There was a second place to check. If the old and new notebook folders
both exist, the command stops before it can report status. A script still
needs to read that error. The status command now reads its own flag before
checking the folders. We ran both spellings against two temporary folders.
Both returned the same JSON error and left the notebooks alone.
