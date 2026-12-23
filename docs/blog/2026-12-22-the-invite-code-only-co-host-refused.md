# The invite code only `co host` refused

You write an invite code into your project's `.env`, start the agent and send the code to a friend. They type it in. "Invalid invite code."

You check. The code is right. The startup line even says an invite is set. If you start the same agent with `python agent.py`, the same code works.

The rule was already written down: a shell export wins, then the project's `.env`, then the global `~/.co/keys.env`. And each piece followed it. The `co` command read the global file at startup, as it should. Then `co host` turned itself into `agent.py`, handing over its environment. The new process looked at those values, had no way to tell they came from a file, and took them for shell exports. A shell export wins. So the global code beat the project's, and nobody's code was wrong.

Every test we had ran in one process, where the order was right. The new ones start the second process, because that is where the bug lived.

Now `co host` passes along a note that says which values it read from which file. It holds names and paths, never the values.

Fixing the order has a cost we didn't want to hide. Model keys follow the same rule. If an old key is still sitting in a project's `.env`, it is now the one used, and the one billed. So the Host says where its settings came from when it starts:

`model key: OPENAI_API_KEY in ~/shop/.env (set by the project)`

It says the same for the invite code. And since nobody scrolls back to a startup banner two days later, `co status` asks the running Host and shows both lines again.
