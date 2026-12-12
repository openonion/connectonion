# REM Bots and role packs

A Bot is one of the owner's role instances: a long-lived session on one of his devices, with a card in the
notebook at `bots/<slug>.md` (#3636). The card has a YAML header that code reads and a body the Bot reads before
every task.

```markdown
---
role: correspondence
pack: 1
status: active          # active | paused | retired
harness: codex          # codex | claude, defaults to codex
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

Open **Bots** to see the latest message and time in each conversation. A dot beside a name means a Task has a question for you. Open the name in the conversation header for the role, notes, automations and runtime.

An empty conversation opens with “What should I do today?” Up to three suggestions below the composer come from open to-dos recommended for that Bot. Select one to hand it over and follow the work in the chat. The **+** button lets you choose another open to-do. To give the Bot a new instruction, type it and press Enter. Shift+Enter adds a line.

On an unfinished item, **Hand to 往来管家** sends the work to that Bot. **Other Bots** lists the other active cards. The Host reads the chosen card’s `harness` and records the Bot and runtime on the execution receipt. Existing cards without a harness use `codex`.

Each hand-off appears as your message. Its **To-do** chip opens the linked Task. The chat shows the Bot’s progress, result and questions in time order. When a run finishes, expand its step count to inspect the progress lines, or select **See result** to open the report. Choose an answer beneath a question and it appears as your next message. You can also answer in To-do. Both views read the answer from the Task history. The reader posts the answer to `/rem/task-answer`. The Host waits for the asking run to finish, then resumes its session in the same runtime and working directory. If delivery fails, **Retry** on the Task or in the conversation uses the saved answer.

Sending a message in the live reader starts a free-text task and then records the message in `.state/bots/<slug>/messages.jsonl`. Owner snapshots carry the conversation and its results. Sending requires the live reader.
