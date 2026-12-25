# One constant, and the examples around it

*2026-12-25*

`Agent("helper")` now runs on `co/gemini-3.6-flash`. So do `llm_do`,
`transcribe`, `co ai` and a project made with `co create`. Gemini 4 Hydrogen
held that place since November 13, and it is still there under its own name.

Changing the default took one line in `core/usage.py`. The examples took
almost forty files. Hydrogen was named in the guides, in the comments of a
fresh project, in two built-in subagents and in the notes `co ai` reads about
itself. A search and replace would have broken some of them, because
`gemini-4-hydrogen-medium` is also what Google's agy calls one of its own
models, and those names have nothing to do with our default.

One line had been wrong for longer. The transcription notes inside `co ai`
still said the default was 3.8 Flash, two defaults ago. The guard test looks
for an old name assigned in the source, or called the default in `docs/`, and
this was a table row inside the package. The line is fixed now, and the test
also looks for Hydrogen.

If you pinned a model, nothing changes for you. A project made earlier may
name Hydrogen in its `agent.py` or `.env`, and that name still wins. To move
it, write `co/gemini-3.6-flash` there.
