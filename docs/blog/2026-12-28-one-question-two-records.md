# The question I had already answered

A permission question can appear in two places. The policy ledger records
who may receive the agenda. A task carries the question into the notebook.
Answer in the policy tool and the task could still ask again tomorrow.

We tried both answers in a temporary notebook. Both left the same question
on screen. Moving the tasks from Markdown to SQLite preserved the problem.

The task reader now checks the original question ID against the ledger.
One matching decision settles that question. If two receipts disagree,
the question stays visible. An older question about the meeting date can
surface again, and a newer question still takes priority.

Reading the task leaves both records alone. It never sends the agenda.
