# The model that answered and the bill nobody named

`co rem models` could tell you, before this, that Ollama answered on
`http://localhost:11434/v1` with ten models, that openai was not connected, and that a
provider-qualified model needs runner `coai`. Everything except the one question that decides a
switch: whose money does this model spend, and how much of it is left.

On the owner's Mac the answer is three different things on one screen. `ollama` runs on this Mac and
costs nothing — except `deepseek-v4.1-flash:cloud`, which is named like a local model and is not:
it runs on Ollama's service against an Ollama plan. `co` spends OpenOnion credits, and the balance
is readable — a number the row shows. `openai` bills the key in `OPENAI_API_KEY`, and OpenAI publishes
no remaining balance for a project key at all. The runner adds a fourth: Codex reports a used percentage
of its weekly window, read through `account/rateLimits/read` without starting a model turn.

Four different kinds of answer, and only two of them are numbers. So the row says what it is rather
than filling the gap: `this Mac`, `OpenOnion credits`, `your OpenAI key`, `your Codex plan · N%
used`. Where a balance genuinely cannot be read, `unknown` carries the reason — "a project key has
no balance endpoint; the provider bills the key and REM can only name it" — because a zero would be
worse than a sentence. A person who sees `$0.00` stops investigating; a person who sees why looks at
their provider's billing page.

Each level now says it too (`codex · gpt-6-luna at medium · your Codex plan`). That line is the one
thing a switch cannot tell you afterwards: after the model changes and the bill arrives, the reason
is gone.

The reading is deliberately outside the reader's page build. Starting Codex's app-server belongs to
a command a person ran, not to every snapshot the host renders, so `co rem models` reads it and the
host does not. Eleven tests hold the classification down, including the case that matters most for a
nightly job: `gpt-5` under runner `codex` is the plan, never `OPENAI_API_KEY`, because Codex runs on
its own catalogue even when the model's name looks like someone else's.
