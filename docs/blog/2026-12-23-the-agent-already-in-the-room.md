# The agent already in the room

A handoff is a conversation one person already had with their coding agent, packed so another person's agent can continue. On 22 December the report at the top of that pack still went through a model call. When ConnectOnion's managed models were down, `co handoff send` stopped there, even though the person was already sitting in Codex or Claude Code.

The first repair handed the report to a nested Codex or Claude Code on the same machine. That still started a second agent, and it still fell back to ConnectOnion's default model when neither CLI was installed. A send from inside Codex also had to leave the sandbox so that nested reader could connect. The agent that already held the session was waiting on a process it did not need.

Now the calling agent writes the report itself and passes `--report`. Inside Codex or Claude Code, `send` without that file stops and says so. From a plain terminal, `send` fills a short report from the conversation, with no model call. Packaging, the credential check, the preview, sealing and delivery stay in `co handoff`. The skill tells the agent to redact private sentences before the preview; masking of addresses and numbers still runs on this machine.

The unit tests draft and preview with `llm_do` patched to fail if it is called. A send with `--report` never starts a nested Codex. That is the path that has to work when the managed models are unreachable.
