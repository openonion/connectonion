# REM task records

Design: issue #3636, "定稿 · 1.9.8 数据结构". Tasks use Markdown by default. The SQLite preview makes the database authoritative for tasks (#3662).

A task is something that should get done: a reply owed, a question for the owner, work handed to a Bot. Until
1.9.8 a task was a line of text under a page's `## Open threads`, and its state lived elsewhere, keyed by that
line's exact words (`.state/threads.json`, `.state/approvals.json`, receipts under `.state/tasks/`). Rewording
the line lost the state. Each task has a stable ID across both storage formats.

## Default file store

`<notebook>/tasks/<id>.md`, beside the page folders. It is not a page: `co rem search` and the reader's
categories do not show it, the night does not investigate it, and no search indexes it.

## Try the SQLite Task preview

`notebook.db` may already be there: saved mail, people pages and project pages are stored in it since 1.9.9. Tasks
still move only when you run the command below, into the same file. The one exception is a notebook with no task files:
the first `co project update` starts its tasks in `notebook.db`, because there is nothing to move.

Start with a copy of your notebook. Preview the import, then move the
copy's existing Task records to `notebook.db`.

```bash
co rem --root /path/to/notebook-copy task migrate --sqlite --dry-run
co rem --root /path/to/notebook-copy task migrate --sqlite --write
co rem --root /path/to/notebook-copy task verify
```

If the copy still holds legacy Open threads, marks or receipts, run
`co rem --root /path/to/notebook-copy task migrate --write` to import them
into the active Task store. Once SQLite is active, Task producers such
as Gmail device discovery write there too. The original `tasks/*.md`
files remain as the pre-import snapshot. These commands cover Tasks.
Pages move on their own, one category at a time (people and projects so far). The policy store and
Today's existing inputs are outside the migration.

Keep the hidden `.tasks-sqlite` marker with the notebook when moving it.
If a transfer leaves out `notebook.db`, REM recognizes the marker or older
generated Task copies and stops before reading or importing stale history.
The message names three ways back, whichever apply:

- put the original `notebook.db` back
- copy the newest backup into place, with the exact command. REM remembers
  where `co rem task backup` last wrote one
- run `co rem task migrate --sqlite --write`, which rebuilds the database from
  the copies in `markdown/tasks/`, never from the older `tasks/` files

Prefer the first two: the database also holds saved mail and project updates, which have no copies.
A rebuild brings back the mail that was there before 1.9.9, from the old files.

Then run `co rem task verify` on the notebook. A folder containing only legacy
files cannot be distinguished from an unmigrated notebook.

Keep the hidden `.tasks-sqlite` marker with the notebook when moving it.
If a transfer leaves out `notebook.db`, REM recognizes the marker or older
generated Task copies and stops before reading or importing stale history.
Restore the original database or a checked snapshot as `notebook.db` and
run `co rem task verify` on the restored notebook. A folder containing
only legacy files cannot be distinguished from an unmigrated notebook.

### Read-only Markdown for people and agents

The SQLite preview reserves `markdown/tasks/<id>.md` inside the notebook
for generated copies. Keep unrelated files out of that directory. After a
task commits, REM renders its history and context from SQLite and replaces
its copy atomically. Use the same validated commands for updates even if
your agent reads the Markdown. Edits to these copies never flow back into
the notebook.

If a copy fails, the task is still saved. The next task write retries pending
copies. A blocked file does not prevent other copies from updating. To restore
deleted copies or populate an existing SQLite notebook, rerun the following
command on that same notebook after checking the output directory.

```bash
co rem --root /path/to/notebook-copy task migrate --sqlite --write
```

With SQLite already active, this rebuilds the copies without importing old
files. On incomplete publication the migration JSON includes
`markdown_pending` with the remaining count, or `null` if the count is
unavailable. Back up the database even when all copies are current.

### Read, update and back up

Read a Task with `co rem task get TASK_ID`. `co rem task schema` prints
the supported JSON input for `co rem task put < event.json`. A Task edit
updates the history, summary and change journal in one transaction.
Retrying an identical event keeps the original event. Task event input
changes the local record. Flow execution and delivery use separate entry points.

`co rem task backup /tmp/notebook-snapshot.db` takes a SQLite snapshot and
checks it: the file is intact, and replaying its change journal gives the same
tasks. If the tasks and the journal disagree, the snapshot is still saved, the
command says that it did not pass, and `--json` has `"checked": false` with the
`problem`. Keep the original notebook too, since both have the same problem.
Use `co rem task export /tmp/rem-tasks-export` to create a fresh Markdown
tree with `tasks/<id>.md`. To verify the backup, place a copy named
`notebook.db` in a separate notebook directory and run `co rem task verify`
against that directory. Keep the original copy when trying the preview.

[SQLite Task migration design](https://github.com/openonion/connectonion/issues/3662)

## The file

```markdown
---
id: t-01JF8Z3K6W4Q9V2M7N5B1C0XYZ
title: Reply to the hiring panel about Thursday
status: open
about: [people/example.md]
source: [mail:example-id, line:people/example.md#3f2a9c1d0b7e]
bot: bots/correspondence
draft: d-42
---

## Context

### c1 · 2026-12-07T10:21:00Z · for=bots/correspondence · by=0xabc
- page=people/example.md rev=3f2a9c1d0b7e sections="Facts, Where it stands"
- source=mail:example-id quote="paragraphs 2-4"
- note="Reply in Chinese, formally"
- withheld=orgs/example.md why="sensitive for this Bot"
- rule="devices/mac policy: correspondence may read personal"

## History

- 2026-12-07T10:20:00Z · night · create · title="Reply to the hiring panel about Thursday" about=people/example.md source=mail:example-id
- 2026-12-07T10:21:00Z · owner · hand · bot=bots/correspondence c=c1
- 2026-12-07T10:30:00Z · bots/correspondence · ask · q=q1 from=0xabc/s-91 text="Which slot?" options="[\"Tue\", \"Thu 3 pm\"]"
- 2026-12-07T10:42:00Z · owner · answer · q=q1
- 2026-12-07T10:50:00Z · bots/correspondence · done · draft=d-42
```

### History is the truth

Every line is `- <at> · <who> · <verb> · key=value …`. `at` is UTC ISO time. A value with no space, quote or
`·` is written bare; any other value is a JSON string. A key may repeat (`about=a.md about=b.md`).

| Verb | Keys | Effect on the summary |
|---|---|---|
| `create` | `title`, `about`*, `source`*, and what `change` takes | sets title, about and source |
| `hand` | `bot`, `c`, `receipt`, `result` | sets bot |
| `ask` | `q`, `from`, `text`, `options` | a question for the owner |
| `answer` | `q` | that question is answered |
| `context` | `c` | records that block `c` was added |
| `done` | `draft`, `via` | status done; `draft` sets draft |
| `ignore` | | status ignored |
| `reopen` | | status open |
| `change` | `status` (`idea` or `doing`), `title`, `project`, `owner`, `due`, `blocked`, `about`*, `source`* | the newest value wins, an empty one clears it, and about and source grow |

`change` comes from [`co project update`](cli/project.md), which also puts these keys on `done`, `ignore` and `reopen`.
An `idea` is not agreed yet and `doing` is being worked on: both can still have a question for the owner. A task that is
over is no longer blocked. The summary has `project`, `owner`, `due` and `blocked` only when they are set.

### A question is stored once

Every question waiting for the owner lives in a task, as its `ask` line and nowhere else. `q` is `q1`, `q2`, …
within the task, so the question's full id is `t-…#q2`. `from` is where the answer goes back to: the asking
session's address, `flow:<id>` for a policy's "ask me first", `review:<id>` for the night's question. `options`
is a JSON list. The session that asked keeps no copy, only a message citing `t-…#q2`. What the task is waiting on
(`asking`) is the latest question with no later `answer`; it is computed when the file is read and never written
into the frontmatter.

### The summary

The frontmatter is a summary rewritten from the history after every change. Never edit it by hand: the next
write replaces it. A file whose frontmatter disagrees with its history is read by its history.

### Context blocks are immutable

`### c<n> · <at> · for=… · by=…` opens a block; its lines are `- key=value …`. A block records what was given to a
Bot for this task, by reference: a page and the sha256 of its text (first 12 hex digits), a source and the part
quoted, the owner's own words, and what was withheld and why. The text itself is expanded when it is delivered,
into the session on that device, and is never copied into the notebook. A block is never changed: a correction is
a new block, and a `context` history line says when it was added.

### Merging two copies

Two devices may each change the same task. The merge is the union of their history lines and of their context
blocks, sorted by time; duplicates (the same line) collapse. Two different blocks with the same name keep the
earlier one's name; the later one takes the next free number, and its `context` line is renamed with it. Then the
summary is rewritten. There is no conflict to resolve.

### Display state

The reader shows one of: `waiting on you` (an open question), `with a Bot` (handed, not done), `to do`,
`idea`, `doing`, `done`, `ignored`. It is computed from the summary, never stored.

## Migrating existing state

```
co rem task migrate            # what would be created and updated; writes nothing
co rem task migrate --write    # write tasks/
```

| From | Becomes |
|---|---|
| each line under `## Open threads` on every page | a task, `source: line:<page>#<sha256 of the line>[:12]` |
| `.state/threads.json` marks | `done` / `ignore` lines; a put-off mark leaves the task open |
| `.state/approvals.json` | a `hand` line for dispatched work, a `done` line (`via=reply`) for a sent reply |
| `.state/tasks/do-*/receipt.json` | a `hand` line with `bot`, `receipt` and `result` |
| `.state/reviews.json` questions | a task with an `ask` line, `from=review:<id>` |
| unanswered "ask me first" flows in `.state/flows.jsonl` | an `ask` line, `from=flow:<id>`, in the approval's tasks or a task of its own |

Link reviews stay a maintenance queue. Pages are not edited: their Open threads sections stay as they are until a
later step generates them from the tasks. Running the migration again creates nothing twice: a task is found by its
`source` key and a history line already present is not added again.

To undo it, delete `<notebook>/tasks/`. Nothing else was written.


### Local Today questions

A Task question marked `from=local:today` appears in the owner's Today reader
when it is open and has choices. The live reader records the chosen option
against the exact version displayed. It closes the Task after its last
question. Local answers are kept in Task history. The reader leaves questions
addressed to a native session or Bot on their existing paths.

## Decisions in the live reader

The delivery receipt identifies a handoff by `decision_task`. A queued receipt can lack that field while maintenance owns the notebook. The Host binds the Task before submitting the first turn. A handed receipt means the session accepted the prompt. The Task stays open until the owner completes the work.

Bot session reads include the pending cards for that session. The reader submits a Task id and the revision of the exact question when answering from chat. An explicit answer uses the same durable queue as To-do. Other text is ordinary conversation. Runtime prompts still need their own approval controls. Done, Ignore and Undo on a linked thread also write the corresponding Task event.

An email question can use `task_records.ask(root, task_id, "bots/correspondence", "Send this reply?", from_="bot-correspondence", draft_id=draft_id)`. The history carries the draft id and source version. The owner reads the current envelope from the local reader. Sending completes that question after delivery, provided it is still the active question for that Task.

Bot settings are accessible from the gear in chat and from Settings → Bots. Only the local execution Host is selectable. A discovered machine with no execution binding stays disabled.

### Initial personal task delivery (#3924)

For a new personal task assigned to a Bot, the creating Host stores a local
delivery receipt before committing the task. Its ID is the task ID. Delivery
requires the matching committed creation event and the original Bot. A peer
that only imported the Task has no right to start another turn.

A task can be saved while delivery is queued. The existing Host retry clock
can submit a queued task after checking ownership. An explicit rejection leaves
it queued. Once the Host crosses the call boundary, an interrupted or ambiguous
attempt remains uncertain and must never be automatically replayed. Acceptance
is recorded before projecting the hand event. If maintenance prevents that
event, the next tick repairs the projection without contacting the Bot again.
Acceptance does not mean the Bot finished. Legacy tasks without a receipt must
not start running after upgrade.

The response retains sent for older clients and adds delivery for delegated
tasks. queued is eligible for retry on the originating Host, uncertain requires
reconciliation and accepted indicates a received turn. Completing a queued task
cancels its delegation even if the task later reopens. Recheck the signed
requester's current admin grant, the original Host and the Bot instance at
retry. A new Bot with the same name cannot inherit a queued command.

### Switching a Bot's conversation engine

The same owner-controlled Bot file holds one REM session across engine changes.
A profile edit can select Codex or Antigravity for subsequent turns. It does not
launch a model or send a message. The next turn uses the destination's own
local authentication, the Bot instructions and memory, and at most 32 prior
owner/assistant messages within 24,000 characters. A switch never copies a
provider thread, login, trace, attachment bytes or tool call to the other engine.
Existing model settings belong to their engine. Switching back restores them.
Active Bot turns and restricted Claude Hosts reject engine changes even if the owner opened settings before the turn started.

The optional choice `id` and the delivered conversation message's `reply_to`
both use the original task and question. The event projection retains a
committed answer until its matching session message is available. Equal
answers to different questions stay separate.

A session-backed ordinary choice can advertise can_reply. An owner may
submit reply and optional files in place of option. Validate revision,
owner and question before staging files. Only the delivery receipt needs
the file references. The history shows the reply and filenames. Reject
mixed fields, old revisions, permissions, mail and non-session targets.

### A policy decision made after migration

A migrated policy ask points to the original flow. On read, REM checks for a single subsequent allow or deny
receipt for that exact request. Both outcomes settle the question. Only a standalone task created solely for
that question reads as done. Other work keeps its status and the latest remaining question comes back into
view. An incomplete, missing or conflicting record leaves the question open.

This is a local reading of the ledger. It never grants permission, contacts a Bot, changes the task history
or writes an answer. A copy without the corresponding ledger cannot infer a decision from another device.
