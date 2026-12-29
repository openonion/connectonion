# Stopped, but still typing

*2026-12-28*

You hand a task to Claude from REM. Halfway through, the worker that runs it is
killed outright: the machine ran out of memory, or someone used `kill -9`. The
task shows `failed`. In the background, Claude may still be editing files.

A normal Stop was never the problem. The worker catches it and ends Claude
first. `SIGKILL` gives the worker no chance to do anything, and Claude runs in
a session of its own, so nothing tells it that nobody is listening. It finds
out when it next writes a line to a pipe that is gone. During a long command,
that can be many minutes later.

Codex does not have this problem. Its app-server exits when its input closes.

REM used to have code for this. It looked for a process number in the task's
record, but the worker had stopped writing that number in November, so the code
never found anything to stop.

Now REM looks for the process itself. Each task has its own folder, and Claude
is started with permission to work in it. When a worker is found dead, REM ends
the Claude that was given that folder, along with any command it had running.
A Claude you started yourself, or one on another task, has a different folder
and is left alone.

This happens the next time anything asks about the task: opening the page,
`co rem task status`, or `co rem task stop`.
