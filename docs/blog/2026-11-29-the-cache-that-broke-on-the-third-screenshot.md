# The cache that broke on the third screenshot

The report said the prompt cache dropped mid-session with `co/gemini-*` models, and the billing
showed it as a prefix rebuilt from scratch: `114186 new · 0 cached`. A cache miss is not an error;
it is a bill. So we reproduced it before touching anything, driving the real agent with a scripted
model and comparing every request with the one before it.

The plain tool loop was clean — thirteen requests, no break. Then we let the provider reuse one
tool-call id, which is legal and which real providers do, and made a bash result a screenshot path.
Three prefix breaks in thirteen requests. The plugin that turns an image result into a model
message was searching history for the tool message with that id **from the start**, so when the id
repeated it found an old message, rewrote that one to "Tool returned an image", and inserted the
image deep inside the conversation. Every request afterwards differed from the cached prefix near
its beginning. The same bug silently replaced an old bash output, which nobody would have noticed
until they read the wrong file.

The fix is the smallest one that removes the cause: match the newest tool message with that id, and
backfill a missing id with `call_<uuid>` in the one provider path that passed `None` through, as
the OpenAI-compatible path already did. The regression test runs a real agent with a reused id and
three screenshots over eight requests and asserts that each request extends the previous one
unchanged — the property the cache actually depends on, not the shape of any one message. It fails
on `main` and passes here.

The same branch carries the other half of the night's work: `co rem capture` now reads the
compaction hook's JSON on stdin, because Claude Code and Codex hand a hook its payload, not a
filename. Hooks call it on `PreCompact` and again on `SessionEnd`, and the existing cursor means
nothing is queued twice. Claude Code's compaction summary is kept and labelled `model-summary` — it
is the model's paraphrase, not the owner's words, and the notebook should not pretend otherwise.
Codex's summary is encrypted in the rollout, so there is nothing to capture there and the PR says
so rather than inventing a placeholder.

One thing deliberately left alone: a hosted session appends an auto-notice to the first message
once, which is a full rebuild by design. Fixing that would be a design change, and this change is
about making the cache honest, not about making it cheaper at any cost.
