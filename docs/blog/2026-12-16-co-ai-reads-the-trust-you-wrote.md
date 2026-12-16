# co ai reads the trust you wrote

CLAUDE.md says trust is set in `.co/host.yaml` and nowhere else. A review of the code on 30 November found two places where that sentence was not true (#3564).

The first was `co ai`. It handed `trust="careful"` to `host()`, and a value passed in code outranks the file. So a project that wrote `trust: strict` and then ran `co ai` got careful, quietly. Nothing on screen said the file had been overruled. With an invite code it was the same: the code was carried by a TrustAgent built at careful, whatever the file said.

The second was the host itself. Hand it a custom Agent as `trust`, as its own docstring invited, and it built `TrustAgent("careful")` in its place. The operator's checks never ran, and the host never said so.

Both are the same mistake: a default standing in for an answer someone already gave. Now `co ai` passes no level at all, so `host()` reads the file and supplies careful only when the file is silent; an invite code gets a TrustAgent at the file's level. And `host()` accepts a level, a policy, or a TrustAgent. Anything else stops the start with a sentence that says so, instead of becoming careful.
