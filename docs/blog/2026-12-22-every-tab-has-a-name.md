# Every tab has a name now, the main one too

Issue #2297 started with two coding agents on one `co browser`. Neither had told the browser who it was, so both ran bare commands, and both landed in the same shared "main" tab. The guard that keeps agents out of each other's tabs could not help. It told agents apart by name, and these two had none.

We had a way to name yourself: `co browser tab open NAME --who you --for "what"`. It was optional, and the main tab skipped it. So the agents most likely to collide, the ones that never thought about other agents, were the ones the guard could not see. The `--who` name also only went on the board. The guard looked at a different setting, `CO_WHO`, so an agent that followed the advice still got no protection.

Now every page command names its tab, the main one included. A command without `-t` stops and prints the command that opens a tab. `tab open` needs `--who` and `--for`, and `--who` is what the guard checks. If another agent holds that tab name, you are refused, and the message gives you a tab name of your own to open instead.

Each `co browser` call is its own process, and most callers don't set `CO_WHO`. So after `tab open`, the tab name is what identifies you: a command with `-t work` acts for whoever opened `work`. If you do set `CO_WHO` and it names someone else, you are refused. That means an agent that types another agent's tab name on purpose can still drive it. The guard is there to stop accidents between cooperating agents, and nobody types another agent's tab name by accident.

We also stopped guessing identities. A Claude Code session used to be named from its job folder, which only some environments set. Now nobody gets a name they didn't give.

The cost is one extra command before the first page command, for scripts and for people typing by hand. A co client too old to send a tab name is told to upgrade.
