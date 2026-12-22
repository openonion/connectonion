# The question I had already answered

I answered a question in a test notebook, marked the task done and saved a backup. Then I simulated a partial transfer by moving just the database out of the folder. When I opened the task again, REM wanted my answer a second time.

The old Markdown file still contained the question. We had kept it intact during migration so the owner would have a copy of the original. Without the database, REM treated that copy as current. Following the suggestion to migrate again successfully imported one stale task.

Deleting those files would take away a useful recovery aid. Instead, the proposed change gives the folder a way to remember that its tasks moved to SQLite. A small hidden file called `.tasks-sqlite` survives even when the owner removes the generated reading copies. Older notebooks can also be recognized by generated task files under `markdown/tasks`.

We repeated the transfer with each clue missing in turn. Both times REM stopped before importing or showing the old question. Restoring the checked database brought back the completed task and all four changes. No second answer was needed.

There is a limit. A folder with only the original Markdown files looks exactly like a notebook that never migrated. When moving a notebook, keep the hidden files and a checked database backup.
