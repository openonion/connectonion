# What `co init` writes before you ask

A skill is a page of instructions an agent follows before it touches a machine. The `install-connectonion` skill told the agent that a global `co init` "initializes global credentials only", and that `--yes` was the switch for unattended setup. Both sentences are wrong in a way that costs someone their privacy.

Global init never prompts, so `--yes` changes nothing there. And unless `--no-rem` is passed, it runs `init_global_rem`: it grants access to local Codex and Claude Code sessions and to connected mailboxes, installs a background scheduler through launchd or systemd, and builds the REM notebook with model calls on the first run. An agent told it was setting up credentials would read the user's coding sessions and mail, leave a job behind that survives the conversation, and spend managed credits on the first build — believing, because the skill said so, that none of this had scope.

The skill now says what runs, in the order a reader meets it, and names the two flags that make it narrower: `--no-rem` and `--no-host`. It also tells the agent to ask before a global init, which is the part no skill can do on the user's behalf. The control centre page that describes the same setup was corrected alongside it.

Text like this rots in one direction. A skill is written against the code of the day, the code grows a step, and the skill keeps promising the old, smaller shape of it. So the change carries a test: `tests/unit/test_the_install_skill_matches_global_init.py` reads the global-init path and asserts the skill's claims against it. If init grows another write the skill does not mention, the test fails rather than an agent discovering it on someone's machine.

Not verified: a real run on a machine with all three coding agents installed and a live mailbox. The set of files written is read from `main.py`, not observed, and the one thing I would check first on such a machine is whether `--no-host` alone leaves anything running.
