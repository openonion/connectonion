# The bot and you

`co lark` works as your bot. It receives messages and answers them. A bot has no calendar worth reading, and nobody assigns it tasks.

`co lark work` is the other half. It acts as you:

```bash
co lark work calendar --from 2027-01-04 --to 2027-01-08
co lark work task-create "Send the contract" --due 2027-01-05
co lark work base "https://example.larksuite.com/base/TOKEN?table=TABLE_ID"
```

Lark's official `lark-cli` does the work and keeps the login. `co` adds a preview before anything changes, and picks the account.

Picking the account matters because `lark-cli` can hold several, some on Feishu and some on Lark, and it uses whichever is active. `co feishu work` will only use a Feishu one. If two fit and neither is active, it stops and lists them, since reading the wrong company's documents is worse than asking.

One more thing is ours. "Due 5 January" in Sydney, sent as local midnight, is still 4 January in UTC. Lark keeps only the date from what it receives and does not say in which zone, so `co` sends noon UTC, which is 5 January in both places.

This was checked with `lark-cli`'s dry run. Nobody was signed in, so no real calendar, task or document has been read or changed yet.
