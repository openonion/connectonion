# Nine free models, and one that the server lets through

*2026-12-25*

A free account that asked for `co/gemini-3.8-flash` was refused, which is
right: since December 21 the server lets a free account call one model,
`co/gemini-3.6-flash`. The trouble was the next screen. The error listed the
models that "work now", and it named nine. Eight of them the server refuses
the same account, and one of them, Gemini 4 Hydrogen, it refuses everyone.

The list had not changed. The server had. After the free-credit farming in
early December, oo-api narrowed free access to a single model and retired
Gemini 4 for all accounts. The client kept its own copy of what is free, in
`FREE_MANAGED_MODELS`, and that copy is what `co auth` prints and what the
refusal offers. So the advice a new user got was a list of more refusals.

Now the free list is `co/gemini-3.6-flash` alone, the same model the server
names in its own `free_model` field. The other Gemini models, llama and gemma
moved to the paid list, so a paying account still sees them, and the rollback
to 3.8 Flash is still one name away. Gemini 4 is on neither list.

A retired model had no message of its own. The server answers 410
`model_retired`, and that reached the user as raw JSON. It is now
`ModelRetiredError`, which names the model and says to use the default. A
project whose `agent.py` or `.env` still names Hydrogen will see that line
instead of a stack of braces.

What this does not do: no live call was made against the server. The test
pins the client lists to the server rule as it stands in oo-api today, so the
next time one side moves, the other has to move in the same change.
