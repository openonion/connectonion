# Which model runs which level

The owner asked a question the reader could not answer: which model runs level 1, which runs an
investigation, and what would it take to move all of it to a local model for a day. The answer
existed. It was spread across `config.yaml`, `.state/config-explicit.json` and
`.state/routing.json`, written by three different code paths, and readable only by opening the
files.

The first attempt was to add a second, friendlier description of what exists. That is the version
that goes stale: one night the routing file gains a stage override, the friendly copy does not, and
the page starts lying about the machine it is describing. So the section reads `GET /rem/models`,
which is the same JSON `co rem models --json` prints, and the page has no opinion of its own about
what a provider can run. A save goes through `set_config(check=True)`, the single gate the CLI
already uses, so the UI cannot accept a model its runner would refuse at three in the morning.

The switch is the part that frightened us. Changing the runner from Codex to ConnectOnion is not a
setting with a default; it moves every level to a different catalogue, clears stage overrides, and
touches three files. If it goes wrong, the notebook is not broken — it is slow, in a way that is
hard to notice and hard to attribute.

So the host snapshots those three files before writing, and undo restores the bytes rather than
re-deriving a mapping it believes to be equivalent. On a copy of the real 1.4 GB notebook, pressing
*Use Ollama for every level* and then Undo left `diff -u` empty and `cmp` identical, with
`routing.json` back to absent. The owner's own `~/.co/rem` was never opened for writing.

683 unit tests passed. Three browser tests failed on this branch and on the branch beneath it, which
is the honest way to report them: they were already failing before this section existed.

What the exercise teaches is that a control panel is only as trustworthy as its undo. A picker that
shows the truth but cannot put it back is a demo; a picker that can put it back byte for byte is a
setting.

It ships in preview 1.9.8a5, as its own section after Appearance in Settings.
