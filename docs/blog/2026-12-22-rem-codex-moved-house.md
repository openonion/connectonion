# The Bot that stopped answering after a good upgrade

The Host was running. `co host --status` said so. But every message to the Bot came back with the same thing: no such file.

Nothing in ConnectOnion had changed. Codex had been upgraded. Its official installer keeps each release in a folder of its own and points `~/.local/bin/codex` at the newest one. When we set up the background Host we followed that pointer to the end and wrote down the release folder. The upgrade removed the folder.

The first fix was three lines: write down the launcher and leave the pointer alone. That works for a Host set up tomorrow. Then we recreated the settings an older Host would have saved and ran `co host --background` over them. It read the dead path back and kept it. The people who had the bug would still have had it.

So a saved path inside a release folder is now looked up again when the Host is set up, and a running agent whose release has gone looks for Codex before it gives up. Homebrew uses release folders too, and gets the same treatment. If you pointed `CODEX_CMD` somewhere else on purpose, that choice stays.

The tests build two fake releases, remove the first and start the Host again. They don't run a real Codex upgrade on a Mac.
