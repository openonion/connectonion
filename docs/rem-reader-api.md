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

## Verification

Run from the ConnectOnion checkout with the dev dependencies installed.

```sh
python -m pytest -q tests/unit/test_rem_{reader_api,live_reader,remote_pages,oip,store_api_and_security,live_attachment_preview}.py
```

Cross-repository coverage lives in rem-apple/tests/test_reader_relay.py. It uses synthetic notebook data, ephemeral Ed25519 keys, an already registered in-memory Host socket and OO's actual input and announce handlers. It checks reply routing, replay rejection and remote redaction without contacting production.

### Apple first screen

The signed inbox resource returns at most 24 active Waiting on you rows, their record identities and display metadata, counts and language preferences. It carries no page body, graph, project index, source context, or HTML. Supply the last inbox generation as known to validate a protected disk cache. A matching generation returns unchanged without the rows. Other screens request their own generation-pinned projection on navigation. Owners on a stale generation must refresh.

During a rebuild, inbox and pinned follow-ups may use the published remote generation for up to 15 minutes from publication. Local data is never substituted. A new publication invalidates prior pins. The directory is metadata only. Use lookup with query for up to three matching lines per record, queue for task context, bot_list and project_list for their respective indexes, brief for Today, questions for reviews, and page for an individual body. Remote sections above 64 KiB use a gzip+base64 data envelope. Inbox and conditional responses stay plain JSON.
