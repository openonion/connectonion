# CLI Browser

Drive one real browser from the shell — call browser functions directly, or hand a task to the AI agent.

## Quick Start (60 seconds)

```bash
co browser tab open mytab --who me --for "read HN"   # your tab: who you are, what for
co browser -t mytab go_to news.ycombinator.com       # opens a browser, navigates
co browser -t mytab get_current_url                  # → https://news.ycombinator.com/
co browser -t mytab take_screenshot /tmp/shot.png    # saves a PNG, prints the path
co browser tab close mytab                           # release your tab
co browser close                                     # done: close the whole browser
```

The browser stays open **between commands**. Each `co browser ...` call drives the *same* browser — your navigation, cookies, and logged-in session persist until you `close`.

**Every page command needs `-t <tab>`**, even when you work alone. A page command
without it (including a quoted task) stops with exit 2 and prints the command that
opens a tab. `tab open` needs `--who` and `--for`. Commands that act on the browser
as a whole need no tab: `status`, `tab open|ls|close`, `help`, `close`,
`open_browser`, `list_pages`, `cookies ... --all`, `import`, `history`, `config`.

## Choosing the browser engine

`co browser` opens the WTF Browser, OpenOnion's own Chromium. Sites see an
ordinary person's browser, which is what most automation is refused for. It is
paid from your ConnectOnion balance. When it cannot start, the same command
opens your installed Chrome, free, and says why.

```bash
co browser -t mytab go_to example.com                  # default: WTF Browser, or Chrome when it cannot start
co browser --engine system -t mytab go_to example.com  # your installed Chrome, always free
co browser --engine wtf -t mytab go_to example.com     # WTF Browser or an error, never Chrome
co browser config system                               # make free Chrome this machine's default
```

### What it costs

| when | price |
|---|---|
| until June 1, 2027 | **$0.005 per 15 minutes** (2 cents an hour) |
| from June 1, 2027 | $0.025 per 15 minutes (10 cents an hour) |

The browser is charged for as long as it is open, used or not, one 15-minute
interval ahead. `co browser close` stops the charge; the interval already paid
is not refunded. A browser left open for a whole day costs $0.48 at the launch
price. The first `co browser` command on a machine says the price before
anything is charged, and every command that opens the browser says which one it
opened.

Your account shows each interval as $0.025 and, until June 2027, $0.02 given
back beside it.

### Coming from an earlier version

- Sites you signed in to with `co browser` before are in the installed Chrome's
  profile. The WTF Browser has its own, so it starts signed out. Use
  `--engine system` to go on with the old one, or carry a site over. Close the
  WTF Browser first if it is open, because one browser runs at a time:

  ```bash
  co browser close
  co browser --engine system tab open old --who me --for "carry a login over"
  co browser -t old go_to https://example.com
  co browser -t old cookies save /tmp/example.json
  co browser close
  co browser tab open new --who me --for "carry a login over"
  co browser -t new go_to https://example.com
  co browser -t new cookies load /tmp/example.json
  rm /tmp/example.json                        # it holds a live login
  ```

- A default you set with `co browser config` stays, and `auto` saved by an
  earlier version still means free Chrome. `co browser config auto` moves to the
  new default.
- CI jobs (`CI` set) stay on installed Chrome unless they name an engine.
- `BrowserAutomation()` in your own code stays on installed Chrome. Pass
  `engine_mode="onion"` for the WTF Browser.

### Which build opens

Each new WTF session asks Onionwright for the newest compatible browser in the signed
release catalogue. Selection depends on the platform, CPU, driver and supported OS
version. An Apple Silicon release can arrive before an Intel or Windows release.
An open session keeps its browser until you close it. When everyone has finished
using the shared browser, run `co browser close` to end that session.

The CLI installs or upgrades Onionwright from PyPI when needed (minimum 0.0.20 on Windows, 0.0.19 on macOS and 0.0.18 on Linux).
To install the driver separately without starting a paid session, run
`co browser install-onion`. For Python code, install the `connectonion[wtf]` extra.

| mode | behavior |
|---|---|
| `auto` | The default, and what every command that names no engine sends. The WTF Browser, or system Chrome when it cannot start: no account, no balance, no build for this computer, no network. |
| `system` | System Chrome, without importing Onionwright, reading paid credentials, calling oo-api, or downloading an artifact. Cost: $0. |
| `wtf` | Require the compatible Onion artifact and enough balance. Any preflight failure is returned as a typed error; there is no silent system fallback. `onion`, the older spelling, is still accepted and means the same. |

A daemon is pinned to the engine it started with. When you select an engine
explicitly, later commands need no flag: they use the browser that is open.
Starting fresh uses your saved preference, or the default. Run `co browser
config` to check it.

Artifact checking and download do not charge. A paid session starts only after
the complete artifact is locally ready, then prepays one 15-minute
interval. Renewal occurs before the signed deadline. If renewal fails, that
exact Onion process stops at `paid_until`; it is never changed into system
Chrome mid-session.

The daemon is pinned to its chosen engine. Close it before changing modes:

```bash
co browser close
co browser --engine wtf tab open mytab --who me --for "check example.com"
co browser --engine wtf -t mytab go_to example.com
co browser --engine wtf -t mytab get_text
co browser --engine wtf close
co browser --engine system tab open mytab --who me --for "check example.com"
co browser --engine system -t mytab go_to example.com  # your installed Chrome, free
```

`co browser close` ends every session's tabs. When the paid browser is not
running — its session ended, or it could not start — a command that asks for
system Chrome switches the daemon over without closing anything:

```bash
co browser --engine system -t mytab go_to example.com
```

Other sessions keep their tabs and get them back on system Chrome with their
next command. While a paid browser is running, the pin still holds.

System Chrome and Onion Browser use separate persistent profiles. Cookies and
fingerprint state are not silently copied between them. `co browser status`
shows requested/resolved engine, typed reason, and exact artifact when paid;
local status also shows the Chromium user-data directory, profile folders on disk, and the browser PID when available.
To check the exact profile inside that directory (for example, `Default`), open
`chrome://version` in that browser and read **Profile Path**.

### Where WTF Browser runs on macOS

With Onionwright 0.0.19 or later, a normal production WTF launch checks the
signed catalogue for the newest compatible build. Finder and `co` use the same
`/Applications/WTF Browser.app`. When the installer lacks permission there,
it uses `~/Applications/WTF Browser.app`. Run `co browser status` to see the
actual path and version. By default, Finder and `co` share the WTF Browser
profile and its logins. To keep automation apart, name
a folder for it:

```bash
co browser --profile-dir ~/robot -t work go_to example.com
co browser --profile-dir ~/robot close
```

That starts a second browser beside the usual one, with its own logins and tabs.
Give `--profile-dir` on every command for it, `close` included: without it a
command reaches the usual browser. Each open WTF Browser is billed.

Close a running older app and retry the command to update it. The driver
verifies the replacement before launch and restores the previous app if the
final check fails. It keeps package downloads under `~/.onionwright/artifacts`
and moves verified redundant bundles to Trash with a `.backup` suffix. A newer
app, a different channel, a symlink or a foreign app is left alone. System
Chrome, custom driver homes and preview builds keep their own locations.

## Why Use This

Two ways to use a browser from the CLI, and you pick per command:

- **Direct function call** — `co browser -t mytab go_to x.com`. Deterministic and instant, with no LLM charge; browser runtime cost follows the selected engine. Great for scripting and exact steps you already know.
- **Natural language** — `co browser -t mytab "find the cheapest flight"`. The AI agent figures out the steps. Great when you don't want to spell them out.

Both drive the **same live browser**, so you can mix them: script the boring parts, let the agent handle the hard part.

```bash
co browser tab open mytab --who me --for "billing page"
co browser -t mytab go_to myapp.com/login
co browser -t mytab "log me in and open the billing page"   # agent takes over the same tab
co browser -t mytab take_screenshot /tmp/billing.png        # back to a direct call
```

## How It Works

The first `co browser` command starts a small background **daemon** that owns one browser. Every later command connects to it over a local socket and drives that same browser. The daemon lives exactly as long as the browser:

```
co browser tab open t … ──► starts daemon ──► opens browser ─┐
co browser -t t go_to x.com ───────────────► same browser    │  state persists
co browser -t t click "Login" ─────────────► same browser    │
co browser close         ──► browser closes ──► daemon exits ─┘
```

You never manage the daemon directly — the **first command starts it**, and `close` (or closing the window) stops it. There is no separate "start" step.

### How a command is dispatched

The first word is compared against the browser's function names:

| You type | What happens |
|----------|--------------|
| `co browser -t mytab go_to x.com` | `go_to` **is** a function → runs it directly |
| `co browser -t mytab "..."` | Hands one quoted task to the AI agent |
| `co browser -t mytab frobnicate` | matches nothing → `unknown command: frobnicate` (exit 1) |
| `co browser go_to x.com` | no `-t` → stops with exit 2 and prints the command that opens a tab |

> Quote natural-language instructions: `co browser -t mytab "click the blue button"`. A bare word that happens to be a function name (like `click`) is treated as a direct call, not language.

## Discovering Functions

The CLI describes itself — run `help` to list every callable function with its arguments and a one-line summary (no browser is launched):

```bash
co browser help
```

```
Functions:
  go_to(url) — Navigate to a URL.
  take_screenshot(path=None, full_page=False) — Take a screenshot of the current page...
  click(description) — Click on an element using natural language description.
  get_links_from_page(domain_filter='') — Extract all unique links from the current page...
  ...
```

This is the fastest way — for a person or an AI agent — to find the exact function name and arguments before calling it.

## Common Functions

Any function listed by `co browser help` is callable. The ones you'll reach for most:

```bash
co browser tab open mytab --who me --for "<task>"   # once per task
co browser -t mytab go_to <url>                     # navigate (waits up to 30 s)
co browser -t mytab go_to <url> --timeout 120       # a big page gets longer
co browser -t mytab get_current_url                 # print the current URL
co browser -t mytab get_text                        # print visible page text
co browser -t mytab take_screenshot /tmp/shot.png [--full-page]
co browser -t mytab click "<description or selector>"
co browser -t mytab type_text_by_selector <css> "<text>"
co browser -t mytab fill_text_by_selector <css> --stdin < secret.txt  # replace controlled input; secret stays out of argv
co browser -t mytab get_focused_element             # bounded JSON; password values are redacted
co browser -t mytab keyboard_press Meta+a           # refused unless focus is editable
co browser -t mytab get_links_from_page             # one link per line
co browser -t mytab scroll                          # scroll the main content
co browser tab close mytab                          # release your tab
co browser close                                    # close browser, stop daemon
```

Arguments are plain strings; flags like `--full-page` and `--index=2` map to the function's parameters, and `--index 2` or `--full-page true` mean the same as the `=` forms. For `fill_text_by_selector`, `type_text_by_selector`, and `keyboard_type`, a final `--stdin` reads the text from redirected standard input so passwords and one-run codes do not appear in process arguments. `co browser status` and `co browser tab ls` show these commands without the text, and `keyboard_type` does not repeat what it typed into a password field. Prefer `fill_text_by_selector` when replacing a controlled framework input; use `type_text_by_selector` to append at a selector.

`keyboard_type` and `type_text_by_selector` paste the text as one event, so a 1,400-character post goes in at once instead of taking about 0.1 s a character (#2901). Add `--human` to type it key by key with human timing instead, for fields where the cadence matters, such as a login form. When the paste does not land, as in headless Chrome on Windows over SSH, the whole text is inserted through CDP `Input.insertText`, which needs no OS clipboard. The result says which happened: `Entered by paste.`, `Entered by CDP insertText…` or `Entered key by key.` A field that takes neither is typed key by key: Latin per key, and Chinese, Japanese, and Korean runs pasted, falling back to IME composition only when the field's text did not change at all. An empty rich-text editor (Feishu, Lark, Slate) replaces a zero-width placeholder on the first paste, so "grew by the full length" is the wrong test; since 1.8.9b19 the text is typed once, not twice (#1877). A paste that lands partly is not retyped, so still screenshot before pressing Enter.

Before replacing focused text with a keyboard shortcut, inspect the target:

```bash
co browser -t mytab get_focused_element
co browser -t mytab keyboard_press Meta+a       # macOS
co browser -t mytab keyboard_press Control+a    # Windows/Linux
co browser -t mytab keyboard_press Backspace
```

`get_focused_element` follows focus into open shadow roots and reports whether
the target is editable. Its value preview is bounded, and password values are
always redacted. `keyboard_press` refuses select-all, Backspace, and Delete when
focus is outside an editable input, textarea, or contenteditable element. For a
deliberate page-level shortcut, acknowledge the risk explicitly with
`--allow-non-editable`.

Focus inspection is scoped to the top-level document and open shadow roots. If
focus is inside an iframe, the result describes the iframe itself and treats it
as non-editable; closed shadow roots cannot be inspected. These cases fail safe:
target the field by selector, or use the explicit override only after verifying
the frame and intended page-level action.

When a description such as "the password field" is looked up, the model gets a
list of the page's elements. A filled password field is listed as `(filled)`,
never with what is typed in it, also after "show password" was pressed. The
debug copy in `~/.co/debug/elements.json` holds the same list.

Commands that wait on the page have their own time limits, in seconds, which
`--timeout` changes: `go_to` waits 30 seconds for the page to load,
`run_page_script` 60 seconds for the script to answer, and `set_viewport` 30
seconds. A page whose main thread is busy (a 20 MB document still laying
itself out) makes the last two time out with a message that says so, well
before the daemon's own 120-second limit. A `--timeout` longer than that limit
raises it to match, plus 15 seconds, so `go_to <url> --timeout 300` really
gets 300 seconds.

> **Use absolute paths for files the browser reads.** `upload_file_by_selector` and `run_page_script` resolve a relative path against the *daemon's* working directory (where it was first started), not the directory you run each command from. Screenshots are the exception: the image is streamed back and saved by your own command, so its path is relative to where you ran it.

## Screenshots

`take_screenshot` writes a PNG and prints **where it saved** — not the image data:

```bash
$ co browser -t mytab take_screenshot /tmp/shot.png
Screenshot saved to: /tmp/shot.png
```

A relative path is resolved against the directory you ran the command in. Omit the path and it is named for you under `.tmp/screenshots/` in that directory:

```bash
$ co browser -t mytab take_screenshot
Screenshot saved to: /Users/you/project/.tmp/screenshots/screenshot-3f9a1c2b7d4e.png
```

Add `--full-page` to capture the entire scrollable height instead of just the viewport.

A page that never finishes loading is captured as it stands after 10 seconds, so text in a web font that has not arrived yet may be missing or in another font.

> **Why a path, not the image?** The underlying `take_screenshot()` function returns a base64 data URL — that's what the AI agent "sees" during a quoted task. A direct CLI call deliberately prints the **file path** instead, so `co browser -t mytab take_screenshot` never floods your terminal with a screenful of base64. Open or pipe the saved file when you want the actual image.

## Scripting

Output is clean stdout, errors go to stderr, and the exit code is `0` on success / `1` when the action failed (a selector that matched nothing, a missing script, a page index that does not exist, or a command that ran out of its 120-second deadline) / `2` for a usage error (wrong arguments for a function, a page command without `-t`, or a `go_to` address that is not a web URL) / `3` when there is nothing to act on (no browser open yet, or an unknown `-t` tab) / `4` when another agent holds the tab / `5` when a quoted task has no account or credentials to run its model (`co auth`) / `6` when the running daemon is pinned to a different engine — so commands compose like any Unix tool:

```bash
# Capture a value
co browser tab open deploy --who ci --for "check the deploy"

# Capture a value
url=$(co browser -t deploy get_current_url)

# Pipe list output (one item per line)
co browser -t deploy get_links_from_page | grep github | wc -l

# Fail-fast in a script
co browser -t deploy go_to "$DEPLOY_URL" && co browser -t deploy take_screenshot /tmp/deployed.png
```

## Sharing the Browser With Other Agents

One machine, one browser, often several agents. They stay out of each other's
way through named tabs — one per task, even for an agent working alone — and by
saying how long they expect to need one.

```bash
co browser tab open scrape --who alice --for "scrape pricing" --needs 10m
co browser -t scrape go_to example.com/pricing    # -t on EVERY command
co browser -t scrape get_text
co browser tab close scrape                        # release when done
```

`--needs` takes `30s`, `10m`, or `2h`. It is not a lock — it is the estimate
other agents read before touching your tab:

```bash
co browser tab ls
```

```
Tabs (2):
   [scrape] https://example.com/pricing  who=alice  purpose='scrape pricing'  open 3m
      last: get_text · 12s ago
      owner expects to finish by 14:20 (7m left) — leave it alone until then
   [stale] https://...  who=bob  purpose='check stock'  open 2h
      owner expected to finish by 12:30 (1h ago) — free for another agent to close
```

**Inside the window, leave it alone** — open your own tab instead. **Once it has
passed, the tab is free**, and closing it is a courtesy: an estimate that ran out
with the tab still open means that agent crashed, not that it is still working.

A tab opened without `--needs` frees up after ~2 minutes of silence, which is
wrong whenever you are waiting on a slow page or a human. Say the number.

### One tab group per task

In the browser window, a task is a tab group. Tabs opened by the same agent
(`--who`) for the same purpose (`--for`) sit in one group, named by the purpose.
Each agent has its own colour. A page that a site opens from one of those tabs
joins the group too.

```bash
co browser tab open pricing-1 --who alice --for "compare prices"
co browser tab open pricing-2 --who alice --for "compare prices"   # same group
co browser tab close --for "compare prices" --who alice             # closes the group
```

Closing a tab also closes the pages that sites opened from it, unless another
session is driving one of them. When the last tab of a task closes, its group is
gone.

Tab groups are only reachable from a browser extension, so co ships a very small
one and loads it into co's own profile, never into your everyday Chrome. It runs
nothing in web pages and asks for no site access. Without a window (`--headless`)
there are no groups, and if a browser does not take the extension, everything else
works as before. That is the case on macOS when co joins a WTF Browser you already
had open.

Named tabs are also the concurrency boundary. The daemon owns one asyncio browser
runtime: two operations aimed at `scrape` queue behind each other, while `scrape`
and `inbox` may run at the same time. A registry lock decides claim races before
either operation touches a page, so concurrency never means two agents silently
sharing one tab.

One tab never makes another wait. A tab whose page has to come back (see
below) reopens it under its own lock, so commands on other tabs carry on
meanwhile.

**When a tab's page comes back.** A tab left unused for an hour (or the least
recently used one, when more than ten are open) has its page closed to save
memory, and the browser itself can die (several big pages at once can be too
much for it). Either way the tab keeps its place on the board, and its next
command reopens the page at the address it had. (A tab that was on WTF Browser,
which bills per session, waits for a `go_to` to start the browser again; other
commands say it is not open. A tab that was on system Chrome comes back on
Chrome, for free.) Only the address comes back: whatever was typed into forms, the scroll
position and the page's script state are gone. That command's reply says so,
once, with the address:

```
$ co browser -t scrape get_current_url
Note: the browser restarted since this tab's last command. Its page was reopened at https://example.com/pricing, by address only: ...
https://example.com/pricing
```

The note goes to stderr, so stdout stays the command's result (`run_page_script`
JSON still parses). Inside a quoted task the agent reads it after the result.
When the browser died, the daemon stops with it and the next command starts a
new one; the board is handed over in a file next to the socket
(`browser.sock.tabs.json`, readable only by you), taken back by the new daemon
and deleted. A board more than 10 minutes old is not taken back. `co browser
close` ends every tab and keeps no board.

`--who` on `tab open` is your identity, and it is required; nothing (Claude Code
sessions included) is identified automatically. Later `co browser -t scrape ...`
commands act for whoever opened `scrape`, so they need no environment variable.
Opening a name that another agent's `--who` holds fails with exit 4 and prints a
ready command that opens a tab of your own. `CO_WHO` still works as a name if you
set it, but a `-t` command whose `CO_WHO` differs from the tab's opener is refused.

## Headless vs GUI

By default the browser is **visible** (a real Chrome window you can watch). Add `--headless` for scripts/CI:

```bash
co browser --headless -t mytab go_to example.com    # no window
co browser -t mytab go_to example.com               # visible window (default)
```

The mode is fixed when the daemon starts (the first command that needs one — a read such as `get_current_url` with nothing running answers exit 3 without starting it). A `--headless` that reaches a daemon already showing a window prints a note on stderr instead of being ignored. To switch modes, `co browser close` first, then start again with the mode you want.

## Natural Language Agent

A quoted task runs the full AI browser agent on the live browser and prints its final answer:

```bash
co browser -t mytab "search for wireless headphones and list the top 3 prices"
```

This path uses managed keys — run `co auth` once if you see an authentication message.

## Installation

**None needed (1.2.1+).** The Patchright library ships with connectonion, and the first
page-driving command auto-installs a browser when none exists — a one-time download,
announced in your terminal, into your per-user directory (no admin rights). If a desktop
Google Chrome is installed at the standard location, it is detected and used instead,
with zero downloads.

Manual fallback (older versions, airgapped machines, or a failed auto-install):

```bash
python -m patchright install chromium   # per-user, never needs admin
python -m patchright install chrome     # branded Chrome: best stealth, system installer
```

## Sessions & Profile

- One async browser runtime per machine, backed by a persistent profile at `~/.co/browser_profile/` — so logins survive restarts.
- The daemon endpoint: a Unix socket at `/tmp/co-<user>/browser.sock` on Linux and `<per-user temp dir>/co-<user>/browser.sock` on macOS — the same however you logged in, since no session variable moves it — and a per-user named pipe on Windows (native, 1.2.1+ — no WSL). Override with `$CO_BROWSER_SOCK`. A daemon an older version started at `$XDG_RUNTIME_DIR/co/`, `/run/user/<uid>/co/` or `$TMPDIR/co-<user>/` is still found until it is closed.
- Client work is bounded: 1 MiB request cap, 120-second read/reply deadlines,
  a 120-second deadline on the command itself (cancelled past it, which frees
  its tab), 32 admitted connections (a command beyond them is told the daemon is
  busy at connection capacity — except `status`, `close`, `tab ls` and
  `tab close`, which have eight connections of their own), and eight blocking
  transport workers on Windows. A client that disconnects takes its command
  with it. The after-reply liveness check runs once the connection is closed
  and gives Chrome 3 seconds; no answer is never read as a dead browser.
- The client waits 30 seconds for `status`/`tab ls`, and for other commands
  the daemon's deadline (120 seconds or a longer `--timeout` plus 15,
  with up to 15 extra minutes for WTF preparation on a launch)
  and 10 seconds more for the answer to arrive. A read (`get_current_url`,
  `list_pages`, `cookies`, `save_state`, ...) asks `status` every 10 seconds
  while it waits, so against a frozen daemon it gives up as soon as `status`
  would, while one queued behind a slow command on a live daemon keeps
  waiting. A daemon that says nothing (stopped, wedged) is reported as not
  answering, and `co browser close` stops it by force and removes the
  socket, `.pid` and `.lock` it left.
- With no daemon running, reads (`get_current_url`, `list_pages`, `cookies`,
  `save_state`, `tab ls`, `tab close`, `status`) answer that no browser is open
  and start nothing, so a later `--headless` command still decides the window
  mode.
- On Windows, `co browser close` returns only after the serving daemon exits, so
  an immediate next command can safely start a fresh daemon.
- For an isolated automation run, set `$CO_BROWSER_PROFILE_DIR` to a dedicated absolute directory and `$CO_BROWSER_SOCK` to a dedicated socket. Keep the real `$HOME`; replacing it can break OS-backed browser behavior and credentials. The paid Onion engine honours it too: its profile goes in `$CO_BROWSER_PROFILE_DIR/onion` instead of the app's own profile, `~/Library/Application Support/WTF Browser/profile` on macOS (a separate folder because it is a different Chromium build from the system Chrome the free engine opens in the directory itself).
- A supervisor can set `$CO_BROWSER_DAEMON_PID` to the positive PID of its
  already running local daemon. Commands then fail if that recorded owner is
  missing, replaced or unavailable; they never start a daemon or install a
  browser. Engine probes, reconnects and read keepalives retain the same pin.
  A close never follows a replacement owner for force cleanup. Keep this
  environment local to the supervised job and use a private endpoint/profile;
  the PID is a lifecycle constraint, not authentication or a paid-session ID.
  Explicit Host private targets ignore this local pin. Without it, ordinary
  first-command startup works as before. Pinned ordinary commands also skip
  automatic paid-client installation; an explicit `install-onion` command
  remains an installation request.

## Importing logins from Chrome

A new browser profile starts signed out of everything, and signing in again
from a new browser is exactly what some sites flag as unusual. `co browser
import` carries the session you already have in Google Chrome into the co
browser profile instead:

```bash
co browser import --profile "Profile 1" --domain linkedin.com --dry-run   # sites and counts, nothing written
co browser import --profile "Profile 1" --domain linkedin.com             # asks once, then imports
co browser --engine wtf tab open li --who me --for "check the LinkedIn login"
co browser --engine wtf -t li go_to https://www.linkedin.com/feed/        # check it landed signed in
```

- `--profile` takes Chrome's folder name (`Default`, `Profile 1`) or the name
  Chrome shows for the profile (`openonion`). Default: `Default`.
- `--domain` keeps one site and its subdomains; repeat it for more. Without it
  every site in the profile is imported.
- `--engine` picks the target. Without it the import goes to the engine
  `co browser config` names, else to the paid WTF Browser, since that is the
  profile that starts empty. A real import starts a browser session, and a WTF
  Browser session is billed.
- `--dry-run` lists sites and cookie counts only: no Keychain, no browser.
- `--yes` skips the one confirmation; without a terminal it is required.
- A site the target browser is already signed in to is left alone and
  reported as "already signed in in the target", naming the login cookie it
  found, so an import never switches an account the target is using. Signed
  in means a login cookie, not any cookie: `user_session` on github.com,
  `li_at` on linkedin.com, `SID`/`__Secure-1PSID` on google.com, `auth_token`
  on x.com, `c_user` on facebook.com, `_aat` on airbnb.com; on other sites a
  Secure, HttpOnly cookie named like a session (session/auth/token/sid) that
  Chrome's profile also has. Anonymous cookies from an earlier visit do not
  count: the import goes ahead and reports how many it replaced. `--replace`
  imports over a real login; cookies with the same name, domain and path are
  overwritten and the others stay.

How it works: the command reads a private copy of Chrome's cookie database
(Chrome locks the file while it runs, and the source profile is never
modified), decrypts it with the "Chrome Safe Storage" key from the macOS
Keychain the way Chrome does, and writes each site through the target
browser's own cookie API (Playwright `add_cookies`) — so the target encrypts
them however it stores cookies, including a mock keychain. Cookie values are
never printed. The report names every cookie that was skipped and why:
expired, partitioned (it belongs to one embedding site), undecryptable, or
rejected by the target browser.

Limits of this first version:

- **macOS and Google Chrome only.** Other browsers and platforms are not read yet.
- **Cookies only.** Local storage, saved passwords, history and extensions are
  not imported; saved passwords are never read.
- **The Keychain dialog.** macOS may ask whether `security` may read
  "Chrome Safe Storage". That is the key Chrome encrypts its cookies with;
  choose Allow. Deny, and nothing is imported.
- **Device-bound sessions.** A site that ties its session to the device
  (Google, some banks) may still ask you to sign in. Verify with
  `co browser --engine wtf -t <tab> go_to https://<site>` (after `tab open`).
- Playwright cannot create host-only cookies, so a cookie Chrome held for one
  exact host is set as a domain cookie for that host; a `__Host-` cookie may be
  rejected for the same reason and is reported as such.

## Error Messages

`go_to` returns exit code `1` with `BrowserNavigationError` when the proxy
rejects authentication or Chromium returns a network error instead of the
destination document. The code is `NAVIGATION_PROXY_AUTH_FAILED` for an observed
407 or explicit authentication error, and `NAVIGATION_NETWORK_ERROR` for other
Chromium network failures (including rejected challenges surfaced that way by
the driver). These messages omit URLs and driver logs that may hold credentials.
An ordinary empty page or HTTP 404 document remains readable and is not treated
as a transport failure.

An address that cannot load at all is refused before anything starts, with
exit code `2`: a scheme other than `http`, `https`, `file`, `data`, `about` or
`chrome`, or text that is not a host name.

```bash
$ co browser -t mytab go_to htp://example.com
go_to 'htp://example.com': htp: is not a web address this browser opens
Next: co browser -t mytab go_to https://example.com   (http, https, file, data, about and chrome addresses)
```

Errors print to **stderr** and exit non-zero (`1` for a failed action; see Scripting for the others). Each one tells you the next step — handy when an AI agent is driving the CLI and needs to self-correct.

**Unknown function**
```bash
$ co browser -t mytab frobnicate
unknown command: frobnicate
Run 'co browser help' to list functions, or 'co browser -t <tab> "<instruction>"' for natural language.
```
The first word didn't match any browser function. List them with `co browser help`, or quote a complete task: `co browser -t mytab "<instruction>"`.

**Wrong arguments**
```bash
$ co browser -t mytab go_to
go_to: missing a required argument: 'url'
usage: co browser go_to(url, purpose='', who='', hours=0.0)
```
The function exists but the arguments don't fit, so it exits `2` (usage) without running. The `usage:` line shows the exact signature — pass the missing argument: `co browser -t mytab go_to example.com`. A value of the wrong type (`wait abc`) is the same kind of error.

**Ran out of time**
```bash
$ co browser cookies --all
cookies did not finish within 120s — it was waiting on Chrome's cookie store — on macOS it waits on a Keychain prompt until someone answers it (look behind other windows).
It was cancelled; tab 'main' is free again.
Next: retry once that answers, or start over (logins are kept): co browser close
```
Commands normally have 120 seconds, or their own longer `--timeout` plus 15 seconds.
A WTF launch gets up to 15 additional minutes for preparation, including downloading the
browser. The page keeps its own timeout. The client allows 10 more seconds for the reply.
A driver timeout reads the same way — `go_to timed out: Timeout 30000ms exceeded.` — with a next step, not an exception name and a call log.

**Authentication required** (only for a quoted browser task)
```bash
$ co browser -t mytab "find the price"
Browser agent requires authentication. Run: co auth
```
The natural-language agent uses managed keys. Run `co auth` once. Direct function calls don't need this.

**Patchright not installed**
```bash
Browser tools not installed. Run: pip install patchright && patchright install chrome
```

## Troubleshooting

```bash
# Nothing happens / stuck browser → close and start fresh
co browser close

# See what the agent/daemon is doing
cat ~/.co/browser.log

# Authentication needed (only for a quoted browser task)
co auth
```

## See Also

- [`co auth`](auth.md) — managed keys for the browser task agent
- [Browser tools library](../useful_tools/browser_tools.md) — `BrowserAutomation` used in your own agents
- [Templates](../templates/README.md) — scaffold a project whose agent drives this CLI
