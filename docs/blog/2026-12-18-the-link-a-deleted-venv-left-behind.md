# The link a deleted venv left behind

An agent ran `co init --yes` from a throwaway virtualenv. That pointed the ConnectOnion skills under `~/.claude/skills` and `~/.codex/skills` at the venv's copy. Then the venv was deleted, and every one of those links pointed at nothing (#2390).

Hugo's first fix (#2475) was to stop the new install from taking the links at all while the old one still existed. That would have worked for this case, but it undid a rule we had chosen on Oct 28: the install you just set up is the one your coding agents should use. Most of the time that is exactly what you want, for example after an upgrade into a fresh environment.

So the takeover stays, and the real harm, a broken link, is what we repair. The quiet check that fills in missing skills used to skip any path that existed as a link, even one whose target was gone. Now it treats a broken link as missing and points it back at the install that is running.

The first version of this post said that check ran on every co command. It did not. It ran only when the command index in `CLAUDE.md` and `AGENTS.md` needed rewriting, which means only when the version changed. A throwaway venv on the same version as your real install is the common case, and there the links stayed broken until someone typed `co skills link`.

So the repair now has its own check, run at the start of every co command and at host startup. It writes nothing unless a bundled skill's link points at nothing. A skill you removed stays removed, a link to a live install of your own is left alone, and a working setup costs a few `lstat` calls. Delete the venv, run any co command, and the skills work again.

A user's own skill directory is still never touched, and a link to a live install is still left to `co skills link` to refresh.
