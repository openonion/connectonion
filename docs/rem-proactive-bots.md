# Proactive Bots and the To Do contract (Decision 006)

Source: [Decision 006 · Bots act first. To Do is where you approve](https://github.com/openonion/design/blob/feat/bot-handoff-message/decisions/006-proactive-bots.md), accepted 16 December 2026. Tracking: #3763 (backend work #3764, #3765, #3766, #3767). Client: openonion/rem-apple#10, #11, #12.

Bots in REM start work when something happens: an email arrives, the nightly round finds a reply waiting on the owner, a deadline gets close. Nobody assigns the work first. The owner approves, decides or works through something together with a Bot. Everything else stays in the Bot's conversation.

## Objects

| Object | Stored in | Role here |
|---|---|---|
| Bot | `bots/<slug>.json`, one `session` | Its single conversation is the record of what it noticed, did and reported |
| Task | `tasks/t-*.md` or `notebook.db` | Goal, `about` pages, current Bot, history lines (`hand`, `ask`, `answer`, `done`) |
| Card | projection of a Task's open `ask` | What To Do shows. One card answers one question |
| Draft | `.state/drafts/<id>.json` | The email the card approves, with `version` (thread's latest message) and `revision` (content) |
| Approval | `.state/approvals.json` | The outbox: hold, send, receipt. Idempotent per draft version |

## Card kinds

- `approval`: the Bot did the work and needs a yes before anything leaves. Carries `draft {id, version, revision}`.
- `decision`: a choice or a missing fact only the owner has. Carries `options`.
- `collaboration`: work that needs both, such as editing a draft together.

Every card has `title`, `reason` (one line under the title, e.g. 往来管家昨晚起草好了，约 30 秒可发出), `bot`, `task`, `revision`, `asked_at` and `message` (the Bot message that raised it). Nothing else is a card: no progress, no "handed to a Bot", no `already_handled`, no `could_not_prepare`. Those stay in the Bot conversation and the night report.

## Bot messages

```json
{"id": "m-…", "at": "2026-12-17T07:02:11+11:00", "author": "owner|bot|rem", "kind": "task|draft_ready|confirm|result|chat",
 "text": "…", "links": {"task": "t-…", "card": "q-…", "draft_id": "…", "version": "…"}}
```

Older messages without `id` load with `author` derived from `role` and no links. A card links to its message and the message links back.

## The night reply flow

1. The night selects threads whose newest message is not the owner's (`drafts.candidates`).
2. The correspondence Bot (往来管家) drafts each one under its nightly automation. The draft records `bot`, `person` and `task`.
3. REM creates or updates the Task (`about: [person]`, `hand bot=bots/correspondence`) and raises an `approval` ask with its reason; the Bot posts a `draft_ready` message.
4. The owner confirms with `revisions`. REM appends the owner's `confirm` message 我已确认，可以发送了。, records the answer once and hands the draft to the outbox.
5. The outbox holds, sends and posts the Bot's `result` messages (held, sent, failed, cancelled). The card leaves To Do for History.
6. The person page lists the Task under 相关任务 through `about`.

A new message in the thread changes `version` and supersedes the card. A redraft changes `revision`; an approval with an older revision is refused. The same version is sent at most once, whichever device approves.

Approval is the owner's action, not a device's. The owner can approve on any device they use, Mac or phone. The Host checks that a signed command comes from the owner and from a person's tap. A Bot, an automation or an automatic retry never counts as an approval. A read-only pairing still blocks settings, administration and Bot runs, but not approvals.

## Reads and writes

| Surface | Read | Write |
|---|---|---|
| Local reader | `todo`, `history`, `bot_session`, `page.tasks` | `/rem/approve`, `/rem/task-answer` |
| Paired device | the same, owner-only, generation-pinned | `REM_TASK_ANSWER` (#3762), `REM_DRAFT_APPROVE`, `REM_DRAFT_UNDO`, from any device the owner paired |

## Review

Look at every card in To Do. Does it need the owner's approval, decision or collaboration right now? If the Bot could finish it alone, it belongs in the Bot's conversation.

### Signed conversation reads

An owner may pass message_cursor on WIKI_READ bot_session. Start with an
empty string. Only when the supplied cursor identifies an exact prefix of
the current visible messages for this Bot does the response include after
and just the suffix. Otherwise replace the full transcript. Events, status
and other metadata are always current. Omit the field for legacy full reads.

A paged owner read sets message_page to true. The initial response or a
replacement includes message_start, the absolute index of the first visible
message returned, and message_count. Pages contain up to 40 messages and
target 64 KiB of UTF-8 JSON, allowing one larger message intact. When asking
for older messages, include before equal to the current start. With a valid
cursor, prepend earlier to the local window and append messages in the same
operation. An invalidated cursor replaces the window without joining rows.

After a long disconnect, if new messages exceed a page, send a replacement
recent window. Earlier messages remain available by paging backwards.

## Distinct reply titles in the live task overview

Retain the short revision-bound action when available. When multiple
non-private replies have identical labels, distinguish them with the
original message date in Host local time. Include the incoming mail label and time for same-day replies. Use a short sequence for missing
or equal dates. Keep the same order and task identifiers. Never copy a
subject, body, address or token to disambiguate a row. Private envelopes
keep their generic label, even when repeated. Do not edit draft storage.

A running background Bot may include `progress` in the owner's bot_session response.
Its `phase` is one of connecting, reconnecting, working, tool, stopping or approval.
The first read after registration shows connecting while the Host prepares
the engine. Only an explicit provider connection failure may classify a failed
turn as disconnected. Codex reports working when it starts the turn. Engines
without phase notifications report working when the Host enters agent input. `elapsed_seconds`
is measured from the Host's monotonic clock for this turn. The value is volatile,
separate from message cursors, and absent for finished sessions. A consumer must
not infer delivery from progress or replay a write. Raw provider events, tool
arguments and approval details never belong in progress.

Before an ephemeral Codex Bot starts a thread, a workspace routing discovery
failure can be retried once on the same process, then once on a fresh process
with the same two-probe limit and remaining deadline. Every probe uses the
managed account refresh. Stop on cancellation, authentication refusal, or
insufficient time. Never retry a prompt or a thread operation.

## Stop a running Bot
Only a signed owner can send REM_BOT_STOP with the Bot path and the opaque
turn_id from live progress. Match the active IO instance, session and REM
root. An outdated stop must never affect a new turn. The acknowledgement
only confirms the interrupt request. Wait for live history to confirm the
turn ended. Do not erase history, replay input or reverse external effects.

If an ephemeral Bot fails during connection, expose only connection_failed=true on the failed conversation and revision_connection_failed=true on the matching failed draft. Do not carry it into a later turn, label an interruption as a connection error, or disclose the underlying error. Retries remain explicit.

## Background connection for owner Bots

The two-probe rule above remains per process. A live owner Bot may continue discovery on fresh processes with capped backoff before thread/start, as long as the owner, Bot, turn and any associated draft remain current. A cancellation, authorization refusal or changed revision stops recovery. Never replay a thread or model input. A draft choice enters the Bot's durable visible conversation at claim time, without the model instruction or original mail body.

## Task dictation

Only explicit task creation uses `purpose=task` on the transcription request.
The Host asks ephemeral Codex for a short title and verbatim point boundaries.
If formatting fails or changes words, the Host splits the transcript locally.
Plain chat and review recordings retain their existing transcription response.
The client submits a regular compose command with the recording UUID, recipient,
schedule and references. The formatter has no authority to choose a Bot or send
a message. Numbered notes retain their line breaks through storage and retries.
