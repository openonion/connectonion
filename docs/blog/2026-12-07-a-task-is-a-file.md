---
description: REM's to-dos were lines of text whose state lived in three other files, keyed by the line's exact words. Each now has a file of its own, its history is the truth, and a question waiting for the owner is stored once.
tags: [REM, Design]
---

# A task is a file

A REM to-do used to be a line under a page's `## Open threads`. Whether it was done lived in `threads.json`, keyed
by the line's exact words. Whether it had been approved lived in `approvals.json`, and whether Codex had worked on it
lived in a receipt. The night rewords pages ("open as of 9 Nov" becomes "open as of 17 Nov"), so a mark kept losing
its line. That is how #3098's carrying code came to exist. A question for the owner could exist in three places:
the review queue, the policy's flow record, and the session that asked it.

The 1.9.8 design (#3636) starts here: a task has an id and one file, `tasks/<id>.md`. Its `## History` is a list of
lines like `- 2026-12-07T10:21:00Z · owner · hand · bot=bots/correspondence c=c1`, and that list is the truth.
The frontmatter at the top is only a summary rewritten from it. A question is an `ask` line with an id of its own
(`t-…#q2`) and the address its answer goes back to. Nothing else keeps a copy, not even the session that asked.

Making history the only truth also settles sync. When two devices change the same task, the merge takes the union
of their lines in time order, so there is no conflict to resolve.

Measured on a copy of a real notebook: 343 Open threads lines, 35 marks, 14 receipts and 5 open questions became
375 tasks and 433 history lines in under a second. Running it again added nothing. That second run first added two
lines: an approved reply had no time of its own, so it took "now", and the next run's "now" was a different line.
A record with no time now takes its file's time instead.

Preview 1.9.8a2 ships the format and `co rem task migrate`, which only shows its counts unless it is given
`--write`. Nothing reads the task files yet; the next step moves Today and the policy onto them.
