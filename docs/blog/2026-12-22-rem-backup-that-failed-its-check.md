# A backup that says it failed the check

The command said "Wrote a checked SQLite snapshot". We had just changed a task's title behind REM's back, so the tasks and the record of how they got that way no longer matched. `co rem task verify` caught it. `co rem task backup`, run on the same notebook, didn't.

Both commands did a check. Backup asked SQLite whether the file was intact, and it was. Verify also replays every recorded change and compares the result with the tasks. Our docs used "checked" for both.

The first fix we drafted refused to write the backup when that comparison failed. It's tidy, and it's wrong at the worst moment. When something is off with the only copy of your task history, you want another copy before you do anything else.

So backup now does the full comparison on the copy it made, and keeps the copy either way. If the comparison fails, it says so, and `--json` carries `"checked": false` with the reason. A file that SQLite itself calls damaged is still refused, as before.

One thing it can't do is tell you which side is right. The backup has the same disagreement as the original, so keep both.
