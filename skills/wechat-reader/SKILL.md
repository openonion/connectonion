---
name: wechat-reader
description: Read and search the owner's local WeChat for Mac history with co wechat. Use for “search my WeChat”, “read my recent chats” or “find a WeChat contact” on macOS only.
---

# Read WeChat on this Mac

Use only the owner's own data on their own Mac. Access to WeChat databases
is local only and read-only. `co wechat` never sends messages or uploads data.
Third-party access may conflict with WeChat's terms. Keep private messages,
handles and contact details out of public queries.

**Ask the user before key capture, decryption or anything that writes files**,
including installation, rule changes, local caches and exports. Explain what
will change and wait for approval.

If needed, install with `pip install connectonion`. Check `co wechat --help`,
then run `co wechat doctor` to check macOS, folder access and saved keys.

## Check access before listing chats

Bare `co wechat` lists numbered recent chats and may start setup on first
use. Ask first because setup can request folder access and trigger
`co wechat key capture`. Explain that capture quits and reopens WeChat,
launches a re-signed copy under Apple's debugger and saves database keys in
`~/.co/wechat/keys.json` (owner-only). Never display or share keys.

If the Codex sandbox blocks access, explain that the following rule allows
all `co wechat` subcommands. With approval, add only this rule to
`~/.codex/rules/default.rules`, then restart Codex.

```python
prefix_rule(pattern=["co", "wechat"], decision="allow")
```

## Read only what the user needs

- `co wechat read 1` shows recent messages oldest first. Numbers from the
  last list expire after 15 minutes. A name also works, as in `co wechat read "Mia"`.
- `co wechat search "invoice" --limit 20` finds matching messages newest first.
- `co wechat contacts --friends --search Mia` finds friends by name or remark.
- `co wechat tables` lists tables and database coverage. Report skipped
  databases. The Mac may have only part of the phone's history.
- For a requested table export, confirm the table and destination first.
  For example, `co wechat export --db contact.db --table contact --format json --out contacts.json`
  writes a local file. Omitting `--out` prints the table.
- Warn that `co wechat decrypt` writes unencrypted SQLite copies of the
  entire available history. Ordinary reads need no plaintext export.

[WeChat for Mac guide](https://docs.connectonion.com/zh/guides/claude-code-wechat)
