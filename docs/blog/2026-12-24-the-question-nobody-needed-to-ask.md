# The question nobody needed to ask

An agent stops and asks: may I send Mira the demo schedule? The owner said yes to that weeks ago, and the yes sits in a policy file on the same computer. Nothing read it. `ask_user` sent every question straight to whoever was connected, and when nobody was, the agent gave up.

So on a Host the question now goes to the Trust Agent first. It has one job, and it is a small one: read the owner's rules and say yes, no or "ask the owner". It does none of the work itself.

The first design was much larger. It counted how often the owner had given the same answer, kept those counts in a database, and ran a little protocol of steps. It was thrown away for something you can test from a terminal:

```console
$ co trust ask "May I send Mira the demo schedule?"
yes  people/mira-osei.policy.md: "demo schedule: flows by itself, the owner chose that"
```

Code goes first. A question about money, permanent deletion, passwords or trust always reaches the owner, and a "never" line is a no before any model runs. Then a model reads the policies that bear on the question. It has to quote the rule it goes by, and code looks for that quote in the files. If the quote isn't there, the owner is asked. The same happens when no provider is set, or the provider fails or is slow.

One mistake was close. The Host's own address counts as an admin on the trust lists, and one of the fast rules says that a request from an admin is a yes. Read together, the owner's own agent could have approved everything it asked for. What saved it was that `ask_user` never says who is asking, which is luck and not a rule. Now the Host's own address is treated as the agent it is, its questions go on to the policies, and a test holds that in place.

The tests use a stand-in for the model. Whether a real one judges well is still open, and the plan is to let the policies carry examples that double as the test set. This step covers `ask_user` in the owner's own session. Approvals for single commands still ask in their old way.
