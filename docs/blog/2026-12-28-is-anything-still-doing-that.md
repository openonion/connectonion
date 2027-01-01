# Is anything still doing that?

"Is the old crawler still running?" is a short question. On a computer where agents set up their own work, the answer can be in launchd, in a crontab, in a Codex automation, or in the `schedule.yaml` of an agent you forgot about. If the answer is no, you have to look in all of them to know it.

`co schedule machine` looks in all of them:

```bash
co schedule machine --grep crawler
```

Every job comes with when it starts, whether it is running, waiting, failing or off, and the command that stops it. When nothing matches, it says how many jobs it looked at, and which places it did not look.

Three details took some care.

A name is not proof. People name their own jobs after the tools they use, so `co` claims only the exact names it gives to its own services. Everything else is listed as not managed by `co`.

Stopping has two halves on a Mac. `launchctl bootout` ends a job until the next login, and then it is back. The printed command disables it first. We ran that command, as printed, on a job made for the test.

Command lines hold secrets. A token passed as an argument would end up in the list, and the list ends up in chats. So only the script's path is printed. The search still reads the whole line.
