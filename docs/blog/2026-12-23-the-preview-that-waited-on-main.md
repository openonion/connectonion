# The preview that waited on main

On 20 December, 1.9.9a5 went to PyPI. Testers who pinned that preview kept installing the smoke-test fixes from the day before. Main kept moving. By the 23rd it held experimental connectors, Search Console from the terminal, browser tab names, REM notebook pages in SQLite, and a handoff send that no longer asked a managed model to write the report.

The last of those landed in [#4117](https://github.com/openonion/connectonion/pull/4117). Two days earlier a real handoff between two test people had already stopped on the report step when ConnectOnion's default model was down. The repair then handed the report to a nested Codex or Claude Code. That still started a second agent. The person was already sitting in one.

Now the calling agent writes the report and passes `--report`. Packaging, the credential check, the preview, sealing and delivery stay in `co handoff`. A pin of 1.9.9a5 never sees that path. Cutting 1.9.9a6 is how the work on main becomes something a tester can install.

The notes list the rest: `co gsc`, `co gmail send --at`, `--since` listing the whole window, and the REM and browser fixes merged since a5. Stable stays 1.9.8. This preview is for people who pin it on purpose.
