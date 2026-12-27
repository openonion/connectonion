# REM Reader API v1

The Host serves owner data over the existing loopback HTTP and signed OIP transports. The OO relay forwards messages by session. It needs no REM endpoints, local files or browser cookies. A relay sees the forwarded JSON. A signature authenticates the command and does not encrypt its contents.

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

### Inbox revalidation during a rebuild

A recent authorized publication served during a rebuild or scheduled file check carries
`refresh_pending: true` on the inbox, including an `unchanged` reply. The
generation still identifies the data on screen. Keep that page and retry
the small inbox read with `known` in the foreground. An absent flag means
no pending replacement was signalled. Do not repeat a write. This hint
does not permit a cross-scope read or extend the 900-second fallback.

### Recover a lost owner task response

An owner task created with a valid 32-character lowercase hexadecimal request key
returns that same value as `request_key` in its work response and the personal
rows of the authenticated To Do view. Compare the original key, title and
assigned Bot before removing the local copy. Never match by title alone.
Older Hosts can omit this field. The key grants no permission to act.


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

### Concurrent installations

A CLI upgrade may prewarm a notebook while a separate Mac Host continues
to serve it. Each installation now scopes Reader manifests, generation
files, build coordination and failure state by the resolved notebook and
Python environment prefix. Older installations can keep using the original
cache during a rolling upgrade. Release and template checks still apply in
each environment. The stable file URL, Bot Host discovery and owner edit
signal remain shared per notebook. This does not duplicate the database or
change device trust. Each installation builds its own first snapshot.

## Reading a citation during a connection interruption

The live HTTP reader can ask its existing local Host for a retained excerpt with
`GET /rem/source?id=…`. It reuses a successful answer in the current reader.
Temporary failures back off while the card is open. Closing the panel or selecting
a different source cancels the outstanding read. A denied read does not trigger a
retry. A missing copy remains unavailable for that opening. Reopening can pick up
a newly retained original.

The file reader and Apple private URL scheme rely on the excerpts supplied in
the payload. This change adds no paired-device permissions or new endpoints.

### Owner To Do offers (#3636)
Owner To Do cards project single-select choices from the current ask and the exact prepared draft. Each group has id, prompt, mode, min, max and options with id, label, action. Older clients retain literal Bot replies. Runtime approval requests stay in the original session. A task mark closes the task without approving or delivering anything.

The revise_mail work operation checks the original card, Bot instance, draft and decision revisions. The client sends answers as zero-based indices and selected_ids for structured fields. Repeating the same set returns the delivery receipt. Ambiguous delivery stays pending. This requests drafting only. Sending mail requires the separate owner approval path. Legacy history is never rewritten to refresh choices.

### Returning a revised reply

The owner Host binds a revision attempt to the current task, draft content and Bot instance. Acknowledgement means accepted for drafting only. An active attempt blocks approval of that version for up to five minutes. A late result cannot replace an intervening edit. Only body text may change. Preserve the owner-selected envelope and require a new explicit approval matching the returned revision. The current card exposes running_revision, failed_revision or revised_by with the opaque attempt ID when applicable. Never infer authorship from changed text alone.

An owner may resume a failed option-only revision on a different client. Return revision_answers as option indices only for the same card, Bot binding, decision plan and draft revision. Never include a voice transcript in the recovery marker or substitute an incomplete set of answers for a request containing a voice note.

A tracked revision acknowledges with tracking=true. Authenticated owners may read mail_status with the exact draft revision and attempt through REM_WORK or /rem/bots. A matching running attempt returns running. Otherwise return refresh for an authoritative card read. This call returns no content and never starts a Bot or forces a snapshot rebuild.

While a matching live Bot revision runs, mail_status may include progress with phase and elapsed_seconds only. Never return a turn ID, approval data, inputs or provider output. Check the notebook, session and attempt before attributing progress. Do not infer completion or issue a second write from a phase.

An owner email draft has type email and action reply, with provider, thread, in_reply_to, from, to, cc, bcc, subject, body, attachments and revision. In_reply_to identifies a provider message, not an address. The server owns reply threading, identity, and attachment bytes. Files remains a legacy metadata projection. Completion and dismissal are actions in the current choice group, never provider instructions.

### Current mail options

Use the existing choices array. A group with active=false retains context for editing previous answers or viewing the original draft. Only active groups are current questions. Treat a missing active flag on older hosts as true unless a revision is running. Running revisions expose no active action. A failed revision with a complete validated selection exposes one active recovery group with retry_revision, complete and ignore. Retry means a deliberate revise_mail request with the same card, draft revision, Bot binding, decision revision and original answers. It never means approve. Recheck the current attempt before offering recovery. A failed voice-only or stale request has no reusable answers. The legacy options array is never an authorization source.

### Paired device names

After authentication, signature and owner checks, OIP reader v1 `settings` adds
`devices` with a `primary` display name and an `others` array of names backed
by verified owner edges. Names are labels, never stable identities or evidence
of reachability. SSH discovery does not establish ownership. An absent field
(older Host) or null (metadata unavailable) should preserve cached pairing.
The field is omitted from the general reader and shared snapshots.


On the first non-shared inbox read (no known generation), the optional
`initial_agenda` contains the complete `calendar` and `todos` fields from
the same local or remote publication when their compact UTF-8 JSON fits in
12 KiB. If absent, request `agenda` using the returned generation. Subsequent
conditional reads retain their existing response shape.

### Direct Bot questions

A direct question from the owner to one specialist through the manager
stores an assistant reply with a consultation receipt. Only `answered` means
an answer arrived. A `busy` or `unavailable` refusal happens before launch.
The owner can ask later or select another available Bot. After `accepted`,
`unknown` or `failed`, check the specialist chat first. The manager does
not automatically send the question a second time or promise a later reply.
Use the receipt status for UI behavior. The localized text is for display.

For a direct resend, use the busy consultation ID as the new client message
ID. In a single owned Bot session, an identical accepted turn or retained
message acknowledges that ID without starting another turn. Different text
under the same ID is refused. New questions still use independent IDs.
This check depends on the active Host or retained session history. There is
no guarantee across separate Hosts or a crash before history is written.

### Bot attachment batches

The owner may include up to five nonempty files totaling at most 3,000,000
decoded bytes. Names must be unique after Unicode canonical normalization
and case-insensitive comparison. For example, a Mac may treat Report.txt
and report.txt as the same file. The Host rejects the entire invalid batch
before dispatch. It does not rename or omit a file.

### Mail preview cost

A live To Do read uses the same saved draft for its revision and original preview.
Keep the sender, source, version and privacy checks. Only the editor needs sample
replies and the original message's attachment inventory. Opening the list must
not look up either. Draft attachment names and sizes remain available for review.
### Session mentions during publication

A mention only counts in the owner's typed section. Prepare the folded text
and any dotted or dotless I fallback once per session, independently of the
number of people and aliases. Confirm matches with the original name pattern
and return each session once per person in the existing newest-first order.
### Relationship candidates

When publishing a memory graph, consider only names that can start at a legal
word boundary in the visible prose. Keep the full name expression as the
authority. Preserve explicit links, longest-name priority, evidence lines,
citations and privacy labels. Never use hidden local records to build remote links.
### Building a reader generation

The reader merges topic aliases from the entire notebook before collecting
evidence for filed topics. Unfiled proposals still participate in alias
merges. Discovery outside the reader continues to evaluate all candidates.
One investigation status pass shares a single owner lookup and run history
across all its pages. Each render still applies its own privacy rules.
The private Settings sheet uses a single labeled Connections row linking
to the connections view. Its translated title belongs to the same label
column as Interface language and Theme. The source action is separate.

### Owner attachment transfer

Only signed bot_session requests with a string message_cursor and message_page=true
receive attachment_upload=1. Legacy views keep their original shape. Use REM_WORK
bot_upload on one authenticated socket. Each request carries a new request ID,
bot, byte offset, total UTF-8 length and a base64 part of the files JSON.
At most 262144 bytes per part, 4020000 bytes total. Each ack returns received.
No files are created during transfer. Closing the socket abandons its data.
Only bot_commit with the same bot and a nonempty text submits the full batch.
Recheck owner access on every operation and the Bot binding before dispatch.
Do not retry a commit. Older clients can still use REM_BOT_SAY.

### Dictated tasks before delivery

Only transcription with purpose=task requests an outline. Regular dictation
returns the original ASR result. For long recordings the Host can retain a
short display proposal in a bounded process cache until the matching title
and numbered input return. On a cache miss it can format locally. No model
runs under the notebook write lock. The creation event retains the original
title and notes. The manager sees the summary first and receives the source
separately for checking constraints. The formatter cannot select a recipient,
attach another page or authorize an action. References remain explicit.

### Specialist receipts on personal handoffs (#4160)

A verified consultation adds consultation_id, consulted_bot and consultation_status to the personal row. The assigned manager stays responsible. No external actions or change of ownership are authorized. A refused consultation returns blocked=interrupted, can_reply=true, response and revision. Only followup accepts that revision. An accepted or uncertain dispatch stays busy without redelivery. A matching late specialist answer returns consultation_status=late and specialist_reply in review. The projection stores receipt metadata only. Historical receipt events survive later ordinary follow-ups. A lost or permanently missing reply still needs investigation.

### Stable receipt after a voice edit (#4173)
For an outlined task, title remains the submitted title used for matching the local pending command. Render display_title and the numbered notes when outlined is true. The compose receipt includes the post-handoff edit revision when projection succeeds. Only owner review of a matched consultation can include specialist_reply (up to 4000 characters). Never copy the specialist's answer into list metadata or treat it as consent.

### Task voice checkpoints (#4171)

On the owner-only REM_WORK or loopback route, transcribe with purpose=task and split="1" returns text and an outlineTicket. Persist text before using outline_task with that ticket and text. Send no audio in this step. The ticket binds the owner, notebook and exact trimmed transcript. A second call shares the result during the ten-minute cache window (up to 32 entries). Missing or expired context only does local formatting without invoking a provider. Neither command creates or dispatches a task. Only compose with the recording's original key does that. Legacy transcribe responses can still include the full outline.

## Busy task clarifications

For a clarification sent through `REM_TASK_ANSWER` or `/rem/task-choice`, match the original task, revision and client_message_id before reading the receipt. A successful transport can carry an unsent result with `sent: false` and `blocked: "busy"`. This means the Host rejected this clarification before Bot admission while the same owner's Bot was running. It does not identify what the Bot is working on.

Only that explicit refusal permits automatic retry with the exact original packet, including attachments and message ID, against the same Host. Retain the packet locally before sending. A timeout, malformed result, owner change or failed verification gives no such permission. Decisions and approvals never use this retry rule. The Host checks the current question and session at admission and keeps the original attachment paths across attempts. A previously uncertain attempt cannot become safe to replay just because another turn is now running.

### Search history

The first query adds one browser history entry. Refining the query updates that entry. Back, Clear and Escape in the populated field return to the original page. Clearing a bookmarked search opens Memory. See the [phone and desktop captures](acceptance/rem-search-return-4190/README.md).

### Editing personal reminders (#4703)

Rows with `editable_details: true` accept optional `planned` (local YYYY-MM-DDTHH:MM), `notes` and `refs` (JSON list of memory paths) alongside `title`, `task` and `revision` in `edit_task`. Omit a field to keep it, send an empty string or empty list to clear. The Host validates the whole change under the existing maintenance lock. It appends one owner event without rewriting the creation request or sending a message. Reopen the current task on a revision conflict. Existing title-only clients remain supported. Assignment and completion are separate actions.
