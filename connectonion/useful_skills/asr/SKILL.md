---
name: asr
description: Transcribe an existing audio file with a local model, Codex or ConnectOnion.
---

# ASR

Read `co asr --help` for the current options, processing destination and limits.
Use `co asr models` to list local names and installation state. Local providers
require the asr extra and explicitly installed weights (`co asr install NAME`).
`--provider local` selects Paraformer. Local recognition stays offline.
`--correct codex` sends transcript text to Codex. Only enable it on request,
keep raw_text and report any correction_error.
Both cloud providers upload audio; the default is Codex using the local file-backed
ChatGPT login. `co env set ASR_PROVIDER connectonion` selects ConnectOnion.
`--provider` overrides one call. There is no automatic fallback.

Use an existing user-selected audio file, inspect the actual result, and keep
the original. `--json` separates success (`ok`, `provider`, `text`) from failures.
Empty text can represent silence. Failures name a recovery command; don't
invent a transcript, silently choose another provider or claim memory ingestion.

Long recordings are split locally with FFmpeg; completed raw parts are saved
privately. Use `--resume` with the returned job ID and the same audio after an
interruption, retaining that job's provider/model/language. Do not restart all
parts or treat partial text as a complete meeting. No word timestamps. The
unofficial Codex endpoint can change; a login does not guarantee ASR entitlement.
See `co asr --help` before execution rather than guessing parameters.
