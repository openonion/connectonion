# co sandbox (Experimental)

Run a command inside a private CPU sandbox and bring the results back to your computer.
The CLI uses your selected OpenOnion identity. Run `co auth` first. Only oo-api
holds the Daytona organization key. Creation uses organization credits.

## Try a round trip

Writes show a local preview until you add `--yes`. Previews do not log in, read
the upload or contact oo-api. The preview includes the command text, so keep
secrets out of shell arguments. Use single quotes to keep your local shell
from expanding variables or redirecting files.

```sh
co sandbox list
co sandbox create --task-id demo
co sandbox create --task-id demo --yes --json
# Replace box-1 with the returned id.
co sandbox status box-1
printf 'hello\n' > sample.txt
co sandbox upload box-1 sample.txt input.txt --yes
co sandbox exec box-1 'tr a-z A-Z < input.txt > output.txt && cat output.txt' --timeout 30 --yes
co sandbox entries box-1 .
co sandbox download box-1 output.txt received.txt --yes
cat received.txt
co sandbox stop box-1 --yes
co sandbox delete box-1 --yes
```

Expect `HELLO` from the command and the downloaded file. Each run gets a fresh
shell in the same sandbox. The command timeout defaults to 30 seconds (1–120).
Use `entries ID [DIRECTORY]` to list one level. The default is the working
directory. Transfers allow up to 10 MiB. Upload can replace a remote file.
Download requires a new local file.

Outbound network access is blocked. Defaults allow three sandboxes per address,
including stopped ones. Idle sandboxes stop after 15 minutes. They are deleted
after 60 minutes stopped or four hours from creation, whichever comes first.
Save your files before stopping. This API cannot restart a stopped sandbox.

## Output and errors

Add `--json` to any subcommand. Success goes to stdout. A command that exits
nonzero still returns its output and exit code on stdout. The CLI propagates
codes 1–255 and maps other nonzero codes to 1. Service errors exit 1 and
write a JSON object with `error`, `status` and `next` to stderr in JSON mode.
Local failures have no HTTP status. CLI usage errors exit 2.

- For a missing or rejected login, run `co auth` with the same account selection.
- For HTTP 429, wait for the pending creation or delete an unused sandbox.
- For HTTP 503, ask the backend operator to check configuration. Signing in again cannot enable Daytona.
- After a timeout, check `co sandbox list` before repeating a write. The operation may have succeeded.

## Proxy contract

[oo-api #333](https://github.com/openonion/oo-api/pull/333) serves these routes under
`/api/v1/sandboxes`. The CLI uses `backend_url()` and the existing
`Authorization: Bearer <OpenOnion JWT>` login. For testing, select a trusted
oo-api origin with `CONNECTONION_BACKEND_URL` before signing in. Never point it
at a third party. The client sends your session there.

| Command | Method and relative path | Request | Success |
| --- | --- | --- | --- |
| create | POST collection | Optional JSON `task_id` (1–128 letters, digits, dots, underscores or hyphens) | 201 with `id`, `state`, `task_id` |
| list | GET collection | None | 200 array of those records |
| status | GET `/{id}` | None | 200 single record |
| exec | POST `/{id}/exec` | JSON `command` (1–65536 characters), optional `timeout` in seconds | 200 JSON `output`, `exit_code` |
| entries | GET `/{id}/entries?path=.` | Optional directory | 200 array of `name`, `is_dir`, `size` in bytes |
| upload | PUT `/{id}/files?path=…` | Binary body | 204 |
| download | GET `/{id}/files?path=…` | Required file path | 200 binary attachment |
| stop | POST `/{id}/stop` | None | 204 |
| delete | DELETE `/{id}` | None | 204 |

IDs contain 1–128 ASCII letters, digits, underscores or hyphens. Paths are URL-encoded
and accept 1–1024 characters without NUL. Omitted task IDs get a UUID.
State and task ID may be null. The backend returns errors in `detail` (a validation
list for 422). Expect 401 for authentication, 404 for missing or foreign resources,
413 for oversize files, 422 for validation, 429 for quota or contention, 502 for
upstream failures, 503 for disabled or unavailable service and 504 for timeouts.
