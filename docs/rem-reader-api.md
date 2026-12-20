# REM Reader API v1

The Host serves owner data over the existing loopback HTTP and signed OIP transports. The OO relay forwards messages by session. It needs no REM endpoints, local files or browser cookies. A relay sees the forwarded JSON. A signature authenticates the command and does not encrypt its contents.

## Live action support

The owner-only todo view includes actions shared by signed OIP and loopback.
bot_files means REM_BOT_SAY understands files as well as text. compose, create,
finish, reopen and transcribe identify REM_WORK operations. These indicate
protocol support, never permission or provider health. An explicit empty list
disables all listed actions. A reader version alone is insufficient. Earlier
work-aware builds returned personal alongside cards but omitted actions.
Do not transmit a caption alone to a text-only Host.


## Owner deadline context

A To Do draft may include past_due, the earliest elapsed YYYY-MM-DD deadline
inside a structured owner slot, based on the notebook calendar. This field
is advisory. It never changes a revision or authorizes sending. A client
should hide it during body edits until refreshed.

## Connect

For a local owner session, use `GET /rem/api/v1/openapi.json` for the OpenAPI 3.1 contract and `GET /rem/api/v1/{resource}` for reads. The existing local Host and origin checks and HttpOnly co_rem cookie apply. Do not send a loopback cookie to a phone. Replies use no-store.

On a paired device use the OO relay at `wss://oo.openonion.ai/ws/input`, send the usual signed OIP CONNECT to your Host, and wait for CONNECTED. Send a signed WIKI_READ command. This example shows its logical payload before adding the recipient, fresh nonce, timestamp and signature.

```json
{"type":"WIKI_READ","request_id":"demo-1","op":"reader","version":1,"resource":"projects","params":{"limit":20,"offset":0}}
```

Match WIKI_RESULT by request_id. On success, result contains the same object as the HTTP response. On a reader error, ok is false with code and error. Authentication and owner checks run first. A session-sync connection cannot read REM. Omit op only for legacy HTML clients.

## Read

| Resource | Inputs and result |
| --- | --- |
| capabilities | API version, supported resources and read_only |
| today | today_queue, thread_counts, connection tasks and pending decisions. Use bucket mine and theirs for the two queues. Preserve closed, quiet and backlog distinctions. |
| bots | Bot metadata and active_bots |
| memory | Category counts over the generation, categories and reader totals |
| projects | Project metadata and inferred_projects. The client draws timeline, list and board. |
| records, people | Page metadata, paged. records accepts category including orgs, skills and sessions. |
| search | Required query, optional category. Case-insensitive substring over visible title and text. |
| page | Required record path from a list. Returns record, cited source_context, and tasks: the Tasks about that page as `{id, title, status, asking, reason}`, open or closed. |
| todo | What waits on the owner, read live (no generation): `cards`, each `{id, kind, title, question, options, reason, bot, task, revision, asked_at, message}`. `kind` is approval, decision or collaboration; an approval of a night draft adds `draft: {id, version, revision, to, cc, subject, body}`, the words that will go out. Their generation is a token of the answer, not a snapshot to pin. Nothing else is a To Do card: progress and handled threads are not. |
| history | What the owner answered, newest first, read live: `items`, each `{card, kind, title, answer, answered_by, device, answered_at, task, message}`. Optional before (an answered_at) and limit 1–200. |
| source | Required record and id. Only an excerpt cited on that page and retained in this generation is available. |
| graph, changes, agenda, settings | Graph, recent changes, calendar and tasks, or saved preferences. Local-only fields may be absent or null remotely. |
| shell, details | Existing reader's initial data and deferred metadata as JSON. Merge records by path and load full bodies with page. |

Listings accept limit 1–200 (default 50), offset, query and tag. Responses include items and total. Every data read returns as_of and generation. Send that opaque generation on follow-up reads to prevent mixing editions. On stale (409) reload the first screen. On preparing (503) back off and retry. Invalid input (400), missing content (404) and the OIP size limit (size) require a different request. A cold reader can serve capabilities before its generation exists.

The local session reads data.json. Remote reads only use the Host's remote-data.json and retain its redaction rules. Treat both as private owner data. Requests cannot select a more privileged projection. Edits made outside REM are detected on the scheduled reader tree check. A corrupt generation schedules a rebuild. Sending, approving, changing credentials and running Bots remain outside the reader API.

## Reply to an ordinary Bot decision

An owner may send a signed REM_TASK_ANSWER with a choice containing task,
revision and exactly one of option or reply. Use reply only for plain questions
advertising can_reply in the current task_choices list. Text is limited to
4096 UTF-8 bytes. A listed option must still match exactly. The Host derives
the destination from the current question and rejects a stale revision,
duplicate answer, tool request or mail draft. Refresh after a lost acknowledgement.
Never resend the text as a generic chat message.

## Approve a night draft

Approving is the owner's act, not a device's: any device he paired, Mac or phone, may send these two signed frames over the same owner session. A Bot or any other peer is not the owner and is refused with `Owner required`.

| Frame | Fields | Result |
| --- | --- | --- |
| REM_DRAFT_APPROVE | request_id, card, draft_id, version, revision, idempotency_key, device (optional label) | `{card, status, release_at, message}`: the reply is held for ten minutes with Undo, as on Today |
| REM_DRAFT_UNDO | request_id, card, idempotency_key, device | `{card, status: cancelled}`; the card is back on To Do |

The answer comes as `REM_DRAFT_RESULT` with `ok`, and `result` or `error`. Take card, draft_id, version and revision from a `todo` card. A changed draft answers `error: "stale"`: read todo again. A repeated idempotency_key returns the first result and sends nothing twice, so a client may retry a frame it is unsure of with the same key. Both are recorded on the card's Task and appear in history with the device label.

## Verification

Run from the ConnectOnion checkout with the dev dependencies installed.

```sh
python -m pytest -q tests/unit/test_rem_{reader_api,live_reader,remote_pages,oip,store_api_and_security,live_attachment_preview}.py
```

Cross-repository coverage lives in rem-apple/tests/test_reader_relay.py. It uses synthetic notebook data, ephemeral Ed25519 keys, an already registered in-memory Host socket and OO's actual input and announce handlers. It checks reply routing, replay rejection and remote redaction without contacting production.

### Apple first screen

The signed inbox resource returns at most 24 active Waiting on you rows, their record identities and display metadata, counts and language preferences. It carries no page body, graph, project index, source context, or HTML. Supply the last inbox generation as known to validate a protected disk cache. A matching generation returns unchanged without the rows. Other screens request their own generation-pinned projection on navigation. Owners on a stale generation must refresh.

During a rebuild, inbox and pinned follow-ups may use the most recent published generation for less than 15 minutes from publication. Authenticated loopback reads stay on the local generation. Remote reads use only the separate remote generation. Unpinned detail requests wait for the rebuild. A new publication invalidates prior pins. The directory is metadata only. Use lookup with query for up to three matching lines per record, queue for task context, bot_list and project_list for their respective indexes, brief for Today, questions for reviews, and page for an individual body. Remote sections above 64 KiB use a gzip+base64 data envelope. Inbox and conditional responses stay plain JSON.

### Bot attachment batches

The owner may include up to five nonempty files totaling at most 3,000,000
decoded bytes. Names must be unique after Unicode canonical normalization
and case-insensitive comparison. For example, a Mac may treat Report.txt
and report.txt as the same file. The Host rejects the entire invalid batch
before dispatch. It does not rename or omit a file.


### Inbox revalidation during a rebuild

A recent authorized publication served while its version is behind carries
`refresh_pending: true` on the inbox, including an `unchanged` reply. The
generation still identifies the data on screen. Keep that page and retry
the small inbox read with `known` in the foreground. An absent flag means
no pending replacement was signalled. Do not repeat a write. This hint
does not permit a cross-scope read or extend the 900-second fallback.

An API read schedules only the selected data projection. Local reads need
the full publication and signed OIP reads need the remote publication.
Polling is not an owner edit. The legacy HTML dependency graph is separate.
An inbox awaiting a scheduled tree check also signals pending until the check confirms the generation or publishes an external edit.

During a rebuild, inbox and pinned follow-ups may use the published remote generation for up to 15 minutes from publication. Local data is never substituted. A new publication invalidates prior pins. The directory is metadata only. Use lookup with query for up to three matching lines per record, queue for task context, bot_list and project_list for their respective indexes, brief for Today, questions for reviews, and page for an individual body. Remote sections above 64 KiB use a gzip+base64 data envelope. Inbox and conditional responses stay plain JSON.

### Building a reader generation

The reader merges topic aliases from the entire notebook before collecting
evidence for filed topics. Unfiled proposals still participate in alias
merges. Discovery outside the reader continues to evaluate all candidates.
One investigation status pass shares a single owner lookup and run history
across all its pages. Each render still applies its own privacy rules.


For an authorized live To Do read, use the same owner_language and
your_languages as the complete Reader, including when no cards exist.
The generation includes both fields. Language detection details stay local.

### Compact To Do previews

At phone widths, place the completion target, avatar, sender and actions above
the two-line summary. Keep the completion target at least 44 px wide and tall.
At 390 px the summary gets at least 280 px without reserving hover space.

### Private Settings
The private Settings sheet uses a single labeled Connections row linking
to the connections view. Its translated title belongs to the same label
column as Interface language and Theme. The source action is separate.

### Reconcile pending personal tasks

Owner work responses and personal rows in live To Do include `request_key`
when the source is a valid personal create key. This random client request
identifier is for correlation only. It grants no rights. Match it with the
original title and target within the same Host and device scope. Never infer
identity from title alone. Older Hosts may omit it.

### Review delegated personal work (#3894)

Use the owner-only work command with action `review` and `task` to read
the response bound to that handoff. The Host returns a reason when busy,
unresolved or unverified. An eligible response has a revision and one action
(`finish` or `reopen`). Send that action with the exact task and revision.
The Host rechecks eligibility under the notebook lock. This transition
only appends owner task history. It never answers a question, approves
external work or submits a Bot turn. Plain chat text cannot finish a task.

Only the original prompt, matching structured answers and explicit follow-up
turns are included. The owner say transport carries a task reply as
`REM followup <task> · <bot>` followed by a newline and `Reply: <text>`.
This is a display association only. It cannot authorize any task transition.
Unrelated conversation is excluded even if two tasks share an assignee.

Clients send task changes as an owner-only work command with action
`followup`, task, revision and text. The Host constructs the display marker
after verifying the owner review, and rechecks at receiver admission before
calling the existing Bot session. An unresolved send blocks reuse of the
same review revision. Never retry a follow-up automatically.

### Delegated Bot decisions (#3925)

Only a verified delegated turn may return a structured ordinary decision.
The Host generates the turn marker and binds it to the original task, Bot
instance, and history. The provider can supply only a question and a small
list of choices. The existing owner choice endpoint persists the reply and
resumes that task. This protocol never requests tool permission, triggers
an approval or sends mail. Ordinary prose and other sessions remain chat.

A turn can bind during dispatch, but only accepted handoffs can commit
questions. Check the original Bot instance again before accepting and
delivering a reply. Retry explicit refusal only. After an ambiguous
submission block completion and automatic redelivery pending reconciliation.

An early decision waits for the same dispatch attempt to be accepted.
A lost reply acknowledgement can be reconciled at review against one exact
owner reply and its completed Bot response in the assigned session. Missing
or conflicting evidence keeps review blocked without replay.
