---
description: A question in Today remains the same Task when the reader is reloaded or the notebook moves into SQLite.
tags: [REM, Design, Tasks]
---

# When Today asks a question

The night can leave a decision for the morning. The problem starts when the
question on the screen and the question in the notebook can change independently.
One tab can show an offer while another has already answered it. Saving by
Task title would make the old tab look like it still had a vote.

Today reads the question from Task history. The button carries the version of
that question. The Host checks the version and the offered choices under the
notebook's write lock. Answer and completion can then be written together.
A second tab must read the latest question before trying again.

We tried the same sequence on the Markdown store and on SQLite. In both, a
bogus choice and an old version left the question open. The first answer
closed it and a second answer left the history as it was. The shared reader
carried none of the question text. This gives the night a small, local way to
ask for a decision before any later work acts on it.
