# co sandbox (Experimental)

Run a command inside a private CPU sandbox and bring the results back to your computer.
The CLI uses your selected OpenOnion identity. Run `co auth` first. Only oo-api
holds the Daytona organization key. Creation uses organization credits and requires T1 or higher.

## Try a round trip

Writes show a local preview until you add `--yes`. Previews do not log in, read
the upload or contact oo-api. Previews omit command text, scripts and variable values. Your shell may still record arguments. Never put credentials in them. Use single quotes to keep your local shell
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
shell in the same sandbox. The command timeout defaults to 30 seconds. See the tier limits below.
Use `entries ID [DIRECTORY]` to list one level. The default is the working
directory. A single request allows up to 10 MiB. Use `--chunked` for larger files. Upload can replace a remote file.
Download requires a new local file.

## Sandbox tiers

Completed Stripe top-ups totaling $100 automatically qualify the address for T1.
An administrator can grant T1, T2 or T3 directly, including for an unpaid pilot.
Other addresses have T0 and can only list, inspect, stop or delete their own sandboxes.
The cap counts stopped boxes until deletion.

| Tier | Boxes | vCPU per box | RAM per box | Command | Video command |
|---|---:|---:|---:|---:|---:|
| T1 | 2 | 4 | 8 GiB | 120 s | 600 s |
| T2 | 4 | 8 | 16 GiB | 300 s | 600 s |
| T3 | 8 | 16 | 32 GiB | 600 s | 600 s |

For video jobs choose `--template video-render` and pass `--timeout 600` to exec.
Outbound network access is blocked by default. Idle sandboxes stop after 15 minutes. They are deleted
after 60 minutes stopped or four hours from creation, whichever comes first.
Save your files before stopping. This API cannot restart a stopped sandbox.

## Start with a template

```sh
co sandbox create --template python --env MODE=demo --init-script 'cmd:mkdir -p work' --yes
co sandbox create --template node --init-script file:setup.sh --yes
co sandbox create --template video-render --yes
```

`default` uses the default snapshot. `python` checks Python 3. `node` checks
Node and npm. The operator can assign separate snapshots. `video-render`
requires an approved CPU snapshot with FFmpeg, ffprobe, Python 3, Node,
Chromium at `PUPPETEER_EXECUTABLE_PATH` and a loadable `puppeteer-core`.
Operators must rebuild and approve older images before the new creation probe runs.
A missing video snapshot gives 503. Try this small offline test once enabled.

```sh
co sandbox exec box-1 'ffmpeg -v error -f lavfi -i color=blue:size=160x120:rate=12 -t 1 -c:v libx264 test.mp4' --yes
co sandbox download box-1 test.mp4 received.mp4 --yes
ffprobe -v error -show_entries stream=codec_name,nb_frames received.mp4
```

For a custom template, save this JSON as `render.json`. Only these fields
are allowed. The base must be a built-in name. Treat a template as executable code.

```json
{"base":"video-render","env":{"MODE":"draft"},"init":"mkdir -p work"}
```

The template cannot request local credentials, change the network policy or
choose an arbitrary image. After checking the runtime, the backend injects
the environment, runs the template's inline init and then your optional
`--init-script`. An existing path selects a file. Use `file:` for an explicit
path and `cmd:` for an inline command, especially if it begins with a slash.
Each script runs once per creation in its own POSIX shell with `-e`, a 120s
timeout and no captured output. Use idempotent scripts. File changes persist
within the sandbox. Exports in one script do not carry over to the next.
The backend attempts deletion on setup failure. Check the list before retrying.

## Render HTML and canvas offline

Use a fresh local directory and a new `video-render` sandbox. The sample snapshot
includes Chromium, Noto CJK, Liberation and DejaVu fonts, and `puppeteer-core`.
Use a CommonJS script (`.cjs`) so Node finds the installed package via
`NODE_PATH`. Pass the browser path explicitly. No runtime install or network
permission is needed.

Save this as `index.html`, or use your own self-contained page. Implement
`window.renderFrame(seconds)` to draw a complete frame at a given time.
For asynchronous assets, return a promise that resolves when drawing finishes.

```html
<!doctype html>
<meta charset="utf-8">
<style>body { margin: 0 }</style>
<canvas width="640" height="360"></canvas>
<script>
const ctx = document.querySelector('canvas').getContext('2d')
window.renderFrame = seconds => {
  ctx.fillStyle = '#14213d'
  ctx.fillRect(0, 0, 640, 360)
  ctx.fillStyle = '#fca311'
  ctx.font = '40px "Noto Sans CJK SC", sans-serif'
  ctx.fillText('Hello 你好', 20 + 150 * seconds, 190)
}
</script>
```

Save this as `capture.cjs`. It captures two seconds at 30 fps.

```js
const puppeteer = require('puppeteer-core')
const { pathToFileURL } = require('node:url')

async function capture() {
  const browser = await puppeteer.launch({
    executablePath: process.env.PUPPETEER_EXECUTABLE_PATH,
    headless: true
  })
  try {
    const page = await browser.newPage()
    await page.setViewport({ width: 640, height: 360 })
    await page.goto(pathToFileURL('index.html').href)
    await page.evaluate(async () => { await document.fonts.ready })
    for (let i = 0; i < 60; i++) {
      await page.evaluate(t => window.renderFrame(t), i / 30)
      await page.screenshot({ path: `frames/${String(i).padStart(5, '0')}.png` })
    }
  } finally {
    await browser.close()
  }
}
capture().catch(error => { console.error(error); process.exitCode = 1 })
```

Run these commands in order, stopping on any error. Replace `box-1` with the
returned ID. Include any local assets explicitly in the archive. Keep account
files and secrets out of it.

```sh
tar -czf project.tar.gz index.html capture.cjs
co sandbox create --template video-render --task-id demo-render --yes --json
co sandbox upload box-1 project.tar.gz project.tar.gz --yes
co sandbox exec box-1 --timeout 600 --yes \
  'tar -xzf project.tar.gz && mkdir frames && node capture.cjs'
co sandbox exec box-1 --timeout 600 --yes \
  'ffmpeg -v error -nostdin -framerate 30 -i frames/%05d.png \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart movie.mp4'
co sandbox entries box-1
co sandbox download box-1 movie.mp4 movie.mp4 --yes
ffprobe -v error -show_entries stream=codec_name,nb_frames movie.mp4
```

Expect H.264 and 60 frames. Long commands are synchronous. If a proxy closes
the connection sooner, inspect files before retrying. For longer projects,
capture smaller frame ranges in separate calls using consecutive filenames.

### Transfer more than 10 MiB

Use the same sandbox ID for the input and output.

```sh
co sandbox upload box-1 project.tar.gz project.tar.gz --chunked --yes
co sandbox download box-1 movie.mp4 movie.mp4 --chunked --yes
```

The CLI uses 8 MiB parts and verifies SHA-256 before completing the transfer.
The sandbox needs GNU coreutils and free disk for the parts and assembled file.
Temporary parts are removed after transfer. If a connection is lost, check the
sandbox before retrying. Download everything you need before stopping the job.

## Credentials and network

```sh
co sandbox create --template render.json --env MODE=final --init-script file:prepare.sh \
  --secret-file GOOGLE_APPLICATION_CREDENTIALS=./job-credentials.json --allow-network --yes
```

Only use a trusted HTTPS backend. This example uploads a local UTF-8 credential
file and sets the variable to its private remote path. It does not authorize
Google by itself. The operator must enable the specific API and token hosts.
`--allow-network` requests the operator's domain list, never unrestricted
internet. No template enables it implicitly. Install dependencies in the
snapshot to avoid granting a running job access to package registries.

- Repeat `--env NAME=value` for ordinary settings only. Values override
  `--env-file PATH`, which overrides template defaults. Duplicate entries in
  one source and conflicts with explicit secrets are errors.
- `co sandbox create --env-file PATH` imports all assignments from a dedicated
  dotenv file without shell expansion. Imported values are private. Never use
  an entire account file here. `co --env-file PATH sandbox create` instead
  selects the local CLI account.
- `--secret NAME` prompts without echo after confirmation. `--copy-env NAME`
  reads just one named setting from the process, selected ConnectOnion
  environment or encrypted store. Repeat to select more. Use `--secret-file
  NAME=PATH` for file contents. Never copy the OpenOnion or Daytona login.
- Private inputs suppress **all** exec output for that sandbox. Use the exit
  code and explicitly download safe results. Even trusted services on the
  network list can receive data. Scripts and commands can read credentials,
  write artifacts and choose filenames. Use short-lived, least-privilege
  credentials with reviewed code only. Keep secrets out of task labels,
  scripts, filenames and outputs. Delete the sandbox after use.

## Output and errors

Add `--json` to any subcommand. Success goes to stdout. A command that exits
nonzero still returns its output and exit code on stdout. The CLI propagates
codes 1–255 and maps other nonzero codes to 1. Service errors exit 1 and
write a JSON object with `error`, `status` and `next` to stderr in JSON mode.
Local failures have no HTTP status. CLI usage errors exit 2.

- For a missing or rejected login, run `co auth` with the same account selection.
- A tier 403 shows the current tier and how to upgrade. Listing sandboxes does not establish creation access. For a
  network denial, omit `--allow-network` or ask about approved domains.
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
| create | POST collection | Optional setup fields below plus `task_id` (1–128 letters, digits, dots, underscores or hyphens) | 201 with `id`, `state`, `task_id` |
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
State and task ID may be null. The backend returns errors in `detail`. Expect 401 for authentication, 403 for denied access, 404 for missing or foreign resources,
413 for oversize files, 422 for validation, 429 for quota or contention, 502 for
upstream failures, 503 for disabled or unavailable service and 504 for timeouts.


Creation also accepts `template`, `allow_network`, `env`, `secrets`,
`secret_files` and `init_scripts` in one HTTPS POST. Setup is limited to
512 KiB of JSON, 64 total variable names and 64 KiB per value or script.
Local setup files are limited to 64 KiB each. Variable names follow POSIX
shell identifier syntax with a 128-character limit. Public task IDs use
ASCII letters, digits, dots, underscores or hyphens. There is no automatic
retry or deduplication by task ID.
