# The flag goes last

`co rem --json status` printed JSON. `co rem status --json` printed a usage error, exit code 2, and nothing an agent could read.

Both spellings look right. We picked the first because the flag belongs to REM as a whole, and we wrote it in the help. Agents typed the second anyway, because most tools they know put the flag last. Someone reported it for `status`, the command an agent runs first.

There was already a fix open for that one command, and it is a good one. We tried the same idea for all of them. Before a line is read, REM looks for `--json` after the command and moves it to the front. That happens in one place, so a command we add next month gets it for free.

Moving a word around in somebody's command line deserves some care. A `--json` that is the value of another option stays where it is, and so does everything after `--`. The few commands that had a `--json` of their own keep it.

It also helps on a bad day. If REM has to move an old notebook first and can't, the error now comes back as JSON too, because by then it already knows how you want to be answered.
