# REM Bots and role packs

A Bot is one of the owner's role instances: a long-lived session on one of his devices, with a card in the
notebook at `bots/<slug>.md` (#3636). The card has a YAML header that code reads and a body the Bot receives on its first turn and after card edits.

```markdown
---
role: correspondence
pack: 1
status: active          # active | paused | retired
harness: codex          # codex | claude-code | antigravity
icon: mail
skills: [rem-reply-draft, rem-correspondent]
automations:
- {name: Draft replies to what waits on you, when: Each night, 'on': false}
provider: ""            # native account default
model: ""               # runtime default
---
# 往来管家 · Executive Assistant

Works from the thread in its own language: ...

## What it does
## First useful result
## Notes
The owner's corrections and standing rules for this Bot.
```

## Role packs

Seven packs ship inside the package (`connectonion/rem/bot_packs/`), each versioned (#3601):

| Role key | Name | Default |
|---|---|---|
| `context_manager` | 工作总管 · Chief of Staff | yes |
| `correspondence` | 往来管家 · Executive Assistant | yes |
| `research` | 深度研究员 · Research Fellow | yes |
| `product` | 产品大师 · Product Lead | yes |
| `code` | 代码高手 · The Maintainer | yes |
| `marketing` | 营销策划 · Marketing Strategist | no |
| `creator_ops` | 自媒体主编 · Managing Editor | no |

## Who creates them

- The owner never has to create a Bot (owner, 2026-12-01). On the first night a notebook has no Bot, the night run
  creates the five defaults, once. `.state/bots.json` records that it did, so a Bot the owner deleted stays
  deleted.
- `co rem bots provision` creates the defaults that are missing, and `--role KEY` adds an optional pack.
- The reader's Bots place, while empty, offers **Create the default Bots**, which does the same.
- A card that exists is never rewritten: a rename, a note or a retirement stays the owner's.
- A pack's automations are written turned off. Creating a Bot grants nothing, sends nothing and starts no work.

## In the reader

Open **Bots** to see the Chief of Staff and each specialist. Search filters Bot names and visible previews. A pending question takes priority over the last message. **Needs you** marks an unanswered question and **Running** marks a turn in progress.

On desktop, the list and chat sit side by side. On mobile, tap a Bot to enter its conversation. Select its name for notes and open Tasks, or the gear to change the runtime, provider or model. The next turn reads the saved card.

For Codex, enter a provider name from the Host’s Codex configuration. For Claude Code, use `anthropic`, `bedrock`, `vertex` or `foundry`. Antigravity signs in with one Google account (`agy login`), so leave its provider empty; its model is a name from `agy models`. An empty provider or model uses the runtime’s default. Credentials stay with the Host.

A task handed to an Antigravity Bot runs as `co ai --harness antigravity` does, with REM's effort for the stage, and its steps show live on the task like Codex's and Claude Code's. **Continue in terminal** opens `agy --conversation <id>`.

The live reader opens each Bot’s conversation inside REM. Unsent text stays in memory for each Bot when you switch conversations. Reloading closes these drafts. The Host stores sent messages and traces in its normal session storage.

**Hand to** on a to-do sends the Task to that session. A busy runtime that declines input leaves the delivery queued for the Host’s minute tick. When the Bot asks for a decision, reply in chat or answer in To-do. Both update the Task history. To-do delivers the answer as a message to the asking session.
