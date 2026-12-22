# Did anything run last night?

A workspace connection can fail before Codex gets its first task. Waiting for the next scheduled run wastes a slot. Repeating a command that already submitted work could be worse.

REM checks the whole startup record before trying once more. A tool call, a reply, progress in the notebook or a gap in the evidence stops the retry. The second attempt shares the first attempt’s lock and deadline.

In an isolated test, a simulated connection failure was followed by a real read-only Codex response. The process exited successfully. It had picked up no REM tasks. That is why the status card now says “Ended · task pickup unconfirmed” when it has no record of a request for work.
