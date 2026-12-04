# Auto was never an allowlist

An agent working without anyone watching needed `sort`. It did not run it. In the reported run it either asked — which in an unattended turn becomes a refusal — or told the user the command would be blocked, because the guide it reads about approvals described Auto as "a narrow allowlist". The text had been accurate once. By the time it was read, the policy underneath had moved to the opposite default and nobody had moved the words.

At `facaf8ce5e` Auto permits any shell command that no deny or ask rule names (`policy.py`, `ORDINARY_DEFAULT_REASON`). What is left is a short list of things held back: unknown tools, reads outside the workspace, and the handful of cases that touch something the workspace does not contain. A chat-channel turn is the exception that makes the old description sound plausible; there an ungranted command still asks. A headless turn reads the same paragraph and draws the wrong conclusion, then pays for it in round trips or in a user who is told no for no reason.

The refusal reminder had drifted the same way. When Auto refused a call, the model was handed a hint about a read-only list that no longer decides anything, so the explanation a user received did not match the rule that had actually stopped the call. Both texts now describe default allow and name what is held back, including where an ask becomes the right answer.

The part worth keeping is the test. `tests/unit/test_the_auto_guide_matches_the_policy.py` reads the guide's table and asks `policy.py` what it would decide for representative commands, so the prose and the classifier cannot drift apart again without a failing test. Text about a policy is the easiest thing in a repository to leave behind, because nothing crashes when it is wrong — the model simply behaves as if the old policy were still in force.

We did not run a live model under Auto to watch it take the new row at its word. The tests assert that the guide and the policy agree; whether a model then chooses differently is the behaviour the issue described and this change is guessing about, in the one direction that can only make it more willing to use tools that were always allowed.
