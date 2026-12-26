# Eleven commands nobody could run

The source of `co ai` held a tidy folder of slash commands: `/help`, `/cost`, `/compact`, `/undo`, `/resume` and six more. Each had its own file and its own notes. They had tests, and the tests passed.

Nothing imported them. Type `/help` in `co ai` and it was looked up as a skill name, and there is no such skill.

The passing tests made it worse. They called the functions directly, which no user could do. In August we even fixed a crash in `/cost`, a command that had no door.

We could have wired them in. Most of the jobs are already done elsewhere, though: long conversations compact themselves, the cost is printed when a run ends, and sessions are kept by the host. A second way to do each one would need its own upkeep.

So the folder is deleted, along with the small SQLite store that only `/sessions`, `/new` and `/resume` used. Slash commands in `co ai` are skills, as they always were in practice. If `/help` turns out to be missed, it can come back as something you can actually run.

An old `~/.co-ai/sessions.db` on your computer is left where it is. Nothing reads it.
