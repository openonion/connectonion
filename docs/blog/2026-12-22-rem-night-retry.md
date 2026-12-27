# Did anything run last night?

Seventeen scheduled turns in a row had ended with the same line: workspace routing discovery failed. Codex couldn't find its way to the workspace, so it exited before it was given anything to do. The status said "exit 1".

Trying again looked obvious. A fresh connection often works. But a turn that failed late looks almost the same from outside: exit 1, an error on the last line. Run that one again and the same page could be written twice, on your quota.

So the retry has to prove a negative. REM reads the whole startup record, not just its last line. A tool call, a reply, a line it doesn't recognise, or a record that is too long all mean no retry. It also checks its own side: whether the turn asked for a task, whether the round moved, whether a last message was written. It waits five seconds, checks all of that again, and tries once. Both attempts share one lock and one three-hour limit, so nothing else can start in between.

If the second attempt fails the same way, `co rem status` says that Codex could not find a route to the workspace, and that REM already retried.

What we haven't seen is the retry rescuing a real night. The tests use invented startup records. If Codex changes how it writes them, REM will go back to not retrying, which is the side we want to be wrong on.
