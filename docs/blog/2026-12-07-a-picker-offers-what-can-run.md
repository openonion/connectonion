---
description: The Models picker offered a Codex notebook 67 Google ids it could not save and left out the model level 4 was running. It now offers only what the runner can run, its own models first, and OpenOnion's funding line says what is left.
tags: [co rem, Models]
---

# A picker offers what can run

On 1.9.8a5, a notebook running on Codex opened Settings → Models and found 67 raw Google model ids in every picker. Text-to-speech and image models were among them. Saving any of them was refused, because Codex cannot run a Google model. Meanwhile `gpt-6.1-sol`, the model level 4 was actually using, was not in the list at all.

The picker had listed every model every reachable provider held. That answers "what exists", not "what can this notebook run". The Host now sends the sheet a list of choices made for the current runner:

- **Codex:** its own catalogue, as `codex debug models` lists it. When Codex cannot be asked, the notebook's default models stand in.
- **Claude Code:** the Claude models it accepts.
- **ConnectOnion:** our managed `co/` models first, then each reachable provider's text models. Speech, image, video and embedding models are left out.

Whatever a level already runs is always offered, so the picker never hides the current choice. A Codex notebook that wants a local model still has "Use Ollama for every level", which switches the runner as well.

The same sheet now shows whose money each provider spends. OpenOnion's line includes the balance. It had been blank because the balance was read from the process environment, which the Host often does not carry. It now reads the key from the selected env file, the same way `co status` does.
