# Our own key, in our own record

*2026-12-27*

An old issue asked us to teach our secret scanners the prefix of our own keys, `oo_live_`. We went looking for where the backend creates one. It never has. The prefix was only ever an example in our documentation. The key we really issue is a JWT, three long pieces joined by dots, starting with `eyJ`.

So we asked the better question: do our own tools hide a JWT?

`co approvals` keeps a record of every tool call an agent made. The record is append-only, and the agent cannot edit it, so secrets are cut before they are written. It cut `sk-` keys, GitHub tokens, anything after `Bearer`, and anything assigned to a name like `API_KEY`. A JWT sitting in a command by itself went in whole:

```text
before  mytool --with eyJhbGciOi... --json
after   mytool --with *** --json
```

Google keys (`AIza`) and fine-grained GitHub tokens (`github_pat_`) had the same gap, and are cut now too. `co granola`, which withholds a meeting title that looks like it holds a key, also learned the JWT shape.

Lines already in a record stay as they are. If you have passed your key to a command as a bare argument, search `.co/approvals.jsonl` for `eyJ`.
