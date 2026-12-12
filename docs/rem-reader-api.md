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
| page | Required record path from a list. Returns record and cited source_context. |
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
