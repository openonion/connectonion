# The question that had already been answered

We answered a question in a test notebook, marked the task done and saved a backup. Then we simulated a partial transfer by moving just the database out of the folder. When we opened the task again, REM wanted the answer a second time.

The old Markdown file still contained the question. It had been kept through the move to SQLite so that there would be a copy of the original. Without the database, REM treated that copy as current. Following its suggestion to migrate again brought the stale task back for good.

So the folder now remembers that its tasks moved, in a small hidden file called `.tasks-sqlite`. If the database is gone, REM stops before it reads anything old.

Stopping was the easy part. The first version said "restore the original or a checked backup" and left it there. If you have no backup, that is a locked door. But the notebook does have something better than the old files: the read-only copies REM writes after every change. Those already had the answer in them.

The message now gives every way back that applies: put the original in place, copy the newest backup with the exact command, or rebuild from the copies. We lost the database again and rebuilt it that way. The task came back done, with all six of its changes.

There is a limit. A folder with only the original Markdown files looks exactly like a notebook that never moved, and REM will read it as one. When you move a notebook, take the hidden files too.
