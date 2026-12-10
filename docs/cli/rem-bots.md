# REM Bots and role packs

A Bot is one of the owner's role instances: a long-lived session on one of his devices, with a card in the
notebook at `bots/<slug>.md` (#3636). The card has a YAML header that code reads and a body the Bot reads before
every task.

```markdown
---
role: correspondence
pack: 1
status: active          # active | paused | retired
icon: mail
skills: [rem-reply-draft, rem-correspondent]
automations:
- {name: Draft replies to what waits on you, when: Each night, 'on': false}
# once bound to a session (#3600): device, model, id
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

The Bots place follows Orca's Bots list (stablyai/orca, used as a reference for the structure only):

- one row a Bot: its picture, its name, where its work stands, and the time;
- a Bot's page is its Home: Needs you, In progress, Planned and Done, drawn from tasks handed to it; then its
  automations; then its card.

Imported Codex and Claude Code sessions are memory material and live in Memory, under Agent sessions. Devices and
agents are machinery and live in Settings.

## Not yet

- Choosing which packs to create from the owner's work. That is the planner in #3601; v1 creates the five defaults.
- Binding a Bot to a device session and handing it tasks. That is #3600 and #3636.
