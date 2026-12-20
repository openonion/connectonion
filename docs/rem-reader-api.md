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
| todo | What waits on the owner, read live (no generation): `cards`, each `{id, kind, title, overview_title, question, options, reason, bot, task, revision, asked_at, message}`. `kind` is approval, decision or collaboration; an approval of a night draft adds `draft: {id, version, revision, to, cc, subject, body}`, the words that will go out. Their generation is a token of the answer, not a snapshot to pin. Nothing else is a To Do card: progress and handled threads are not. |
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

During a rebuild, inbox and pinned follow-ups may use the published remote generation for up to 15 minutes from publication. Local data is never substituted. A new publication invalidates prior pins. The directory is metadata only. Use lookup with query for up to three matching lines per record, queue for task context, bot_list and project_list for their respective indexes, brief for Today, questions for reviews, and page for an individual body. Remote sections above 64 KiB use a gzip+base64 data envelope. Inbox and conditional responses stay plain JSON.

### Task titles

Use the short `overview_title` in To Do and fall back to the task title.
Keep subject, body, reason and options inside the detail. Local browser
draft labels use the same mail revision as the native owner view. A private
draft uses a generic label. Opening a covered draft keeps the original text
hidden until the owner changes the privacy setting. Bot chat still presents
its inline choices directly.

For correspondence in To Do, render one 18px subject with ellipsis at phone
and desktop widths. Keep the contact link on the avatar, preserve attention
and action controls, and show the full subject after opening the item.

### Live browser Memory

Opening Memory in the local reader loads directory metadata once. Select a page
to read its body and citations. Search asks for matching excerpts. Follow-up
reads carry the directory generation. If the publication changes, renew the
directory before displaying the new page. An API outage does not authorize a
full snapshot fallback. Offline exports keep their embedded detail payload.

### Initial live projection

The local browser starts with the information needed to render To Do. Preserve
records referenced by grouped queue keys, draft citations and Bot previews.
Keep directory labels available without inlining unrelated notebook text.
The complete offline export and the signed API have separate projections.

Authenticated HTTP responses can reuse content-addressed styles and scripts
under /rem/ui/. Assets are derived only from the installed package. Never
cache the HTML document, owner JSON, or a response built from notebook input.
If the saved document is from a different template, serve its self-contained
version intact until the Host publishes a matching build.

### Live browser startup

The loopback Host publishes the packaged live HTML and its private
`GET /rem/start.json` projection together in the live generation. They share
the existing owner cookie, origin checks and no-store policy. The browser
loads JSON and the graph library concurrently, then starts the common
Reader with the decoded object. It offers a visible retry after a failed
read or a 12-second stall. A slow request can still finish. This endpoint
is browser-local and does not change the signed OIP resources.

The HTML contains no notebook JSON for the packaged live template. The
explicit offline export remains self-contained. The startup object still
includes grouped queue membership, citation context and drafts.
For startup measurements count both responses plus any uncached UI assets.

Large owner projections with a To Do queue retain the active threads, Bot
profiles and draft identifiers in the overview. The browser requests
`GET /rem/continuation.json?generation=…&draft=0` on expansion. The index
refers to that exact publication, with the ID and version checked before
mounting an editor. A failed read offers retry. HTTP 409 offers a refresh
that preserves the reader position. Opening a different panel that requires
the remaining projection omits the draft argument. Integer entries in its
records and queue refer to the original zero-based overview arrays. Memory
continues to use its own API. The continuation shares the owner checks and
no-store policy. Neither the static bundle nor shared snapshots use this
endpoint. This split reduces initial transfer, without imposing a fixed
maximum on the number of active threads or their size.
