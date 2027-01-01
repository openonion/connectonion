# Exit 1 is not a reason

You open your notebook in the morning and it says the night failed 23 times. The reason given is "exit 1". There is a path to a log, and the log has already been cleaned up.

That was `co rem status` for one of us. Codex had said why it stopped, in the last line of a file nobody kept.

REM now reads that last line when the turn ends and keeps one word for it: usage limit, signed out, or lost connection. The morning page says which one it was and what helps. If you are signed out, it tells you to run `codex login`. Before, it said nothing was needed from you.

The message itself isn't kept. An error can carry a web address or an account detail, and a receipt lives much longer than a log.

The matching has a trap. Codex writes "stream disconnected before completion" when the network drops. It writes the same words when the model's answer was cut short by a content filter. Checking your router won't help with the second one, so REM doesn't call it a network problem.

When REM doesn't recognise the message, it still says "exit 1". We took the wording from the current Codex program and tested with made-up failures, so a real night may well bring a sentence we haven't seen.
