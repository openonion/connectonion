# The directory glob refused to look at

An agent asked for the Python files in `build/` and got:

```
No files found matching '*.py'
```

There were two Python files in `build/`. The tool did not fail, did not warn; it answered with confidence about a directory it had never listed.

The ignore list was the reason. `glob()` skips `node_modules`, `.venv`, `build`, `dist` and friends, because walking those during a broad search is how a file listing turns into a 26-minute scan. The check ran over every part of the matched path — including the parts above the search root. Point the tool at `build/` and `build` is one of those parts, so every file below it was discarded as noise. The caller had named the directory. The tool treated the name as a reason to skip it.

The fix compares only the part of the path below the root. The root is taken as given; ignoring starts underneath it. `grep()` already worked this way — its walk prunes ignored directories it meets, never the one it was handed — so the two file tools now agree on what "search here" means. Nested `node_modules` is still skipped, and a directory whose own name matches a pattern like `*.egg-info` is still searched when asked for by name.

The lesson is about where a rule applies. An ignore list answers "what should a broad search skip", and a broad search has a root that the caller chose. Applying the rule to the root turns a scoping decision into a silent refusal, and a silent refusal is the hardest kind of tool result to notice: there is no error to read, only an empty answer that looks like the truth.
