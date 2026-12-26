# The action type that searches and writes

`co zapier` lets an agent use an app that `co` has no command for. It finds an action in one of the apps Zapier connects, shows its inputs and runs it through Zapier's own CLI.

Our experimental connectors share one rule: reading happens at once, and anything that changes something prints a preview until you add `--yes`. Usually we know which is which, because we wrote each command. Here Zapier has thousands of actions, and we have written none of them.

Zapier gives every action a type. `read` and `write` are clear. `search_or_write` is the awkward one. It starts as a search, and if nothing matches, it creates the record. An agent looking up a customer could add one.

So the list we keep is the short one. `read`, `read_bulk` and `search` run at once. Every other type waits for `--yes`, including types Zapier has not invented yet.

The preview leaves the decision to the agent. It carries Zapier's description of the action, the account and the exact inputs, and the agent decides whether to go on or ask its user. A command that stopped to ask a person every time would be useless to an agent working through a list.

A timeout was the other problem. If a message was sent but the answer never came back, a second try sends it twice. Zapier accepts a key with each run and, for 72 hours, answers a repeated key with the first run. The first plan was to print the key after a timeout. But an agent's own shell often gives up before Zapier does, and then nothing gets printed at all. Now the key comes first, before the call.

`co zapier` is experimental. If an action behaves differently from its preview, send the command and what it printed to aaron@openonion.ai, or open an issue.
