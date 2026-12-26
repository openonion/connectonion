# co ai

AI coding agent that works in your project — in the terminal or via web chat.

## Quick Start

```bash
co ai
```

Opens a web chat at `chat.openonion.ai` connected to a coding agent running locally. The agent can read and edit your project files, run shell commands, manage tasks, and more.

## Three Modes

### Web Server Mode (default)

```bash
co ai
```

- Starts an agent server on `localhost:8000`
- Opens `chat.openonion.ai/{your-address}` in your browser
- You chat with the agent through the web UI
- Agent runs in your project directory
- Serves OIP 0.1 over the authenticated `/ws` connection
- Serves REM (your `~/.co/rem`) and answers the chat channels in
  `~/.co/host.yaml`'s `listen:`, through the same Host as `co host`
  ([what one host serves](../network/host.md#what-one-host-serves))

### Watch work in this session

The Agent can call `watch_task(task_id)` after `run_background()` and return to
the same conversation when that task finishes. It can also call
`watch_every(minutes=30, probe="gmail_search", query="...")` to check for new
matching mail. Registration records the current result as a baseline. Checks
with no new message IDs do not call the model. Use `list_watches()` and
`cancel_watch(watch_id)` to inspect or stop a watch. Watches expire within
seven days.

The session watch service runs in the `co ai` process and stores its state in
`~/.co/session-watches.sqlite3`. It requires a running process to check sources
or wake a session. Pending events and recurring schedules survive a restart;
if an old background process ended without a recorded exit status, its result
is reported as unknown. An unattended watch turn starts in Ask first mode.
The conversation shows a **Watch observation** separately from the Agent's
answer. During an active turn, the Agent checks for new observations at each
iteration boundary. A Full Access user turn defers watch data to a separate
Ask first turn.

On its first web-server start, `co ai` creates a private owner invite in
`~/.co/keys.env`. When you run `co ai` in your own terminal, it shows the
agent's address, how your own browser gets known, the invite code and the
link to open it in O Chat:

```text
  Your agent is starting
  Address  0x3d40…
  You      the browser that opens now is known as yours. For another one: co rem open --live --pair
  Invite   ABCDE-FGHJK-MNPQR   (give it only to people you let in)
  Open     https://chat.openonion.ai/0x3d40…
```

**The browser `co ai` opens is known as yours, with nothing to type.** Its link
carries a code that works once, within ten minutes. With `--no-launch` nothing
opens, so the `You` line shows that code: type it where O Chat asks for an invite
code. The invite lets a guest in. A guest can't approve what only you may:
[who may do what](../network/who-may-do-what.md#what-only-the-owner-may-approve).
The line is gone once a browser is known as yours.

A browser that came in with the invite before counts as a guest until `co ai`
opens it once. You can also name it by hand:

```bash
co trust list --global                    # your browser is under Contacts
co trust admin add <its address> --global
```

For another browser or phone of yours later, `co rem open --live --pair` shows
a link that does the same.

When the output is not a terminal (a deployed host, where it becomes the system
log), no code is ever printed; the line says `run co keys --reveal to see
it` instead:

```bash
co keys --reveal
```

Restarting `co ai` keeps the same invite, so clients already given the code are
not locked out. An explicit `CO_INVITE_CODE` in the current project or process
continues to take precedence.

For a clean test run, provide an invite that exists only for that Host process:

```bash
co ai --invite-code-file /path/to/private-invite
```

`--invite-code-file` is recommended for automation because the value does not
appear in shell history or the process argument list. The file should be
readable only by its owner. `--invite-code <code>` is also available for an
interactive local run. Both forms override `CO_INVITE_CODE` in memory without
changing `.env`, `~/.co/keys.env`, `host.yaml`, or the process environment.
They are web-server options only and cannot be combined with a one-shot prompt.
Successful onboarding still creates the normal durable contact; only the
temporary way into that Host disappears when `co ai` exits.

The published `@connectonion/react` package owns the browser OIP client, browser
identity, onboarding, reconnect, approvals, and session normalization. O Chat
pins one exact preview version. The Host advertises OIP 0.1 in `CONNECTED`; an
explicit unsupported descriptor fails clearly instead of selecting another
transport. Identity, recipient binding, replay protection, and trust policy
remain ConnectOnion Host responsibilities.

### One-Shot Mode

```bash
co ai "Create a calculator tool"
co ai "Fix the failing test in tests/unit/test_agent.py"
co ai "Refactor agent.py to use the new event system"
```

Runs the prompt, prints the result, and exits. No server started.

For scripts and other coding agents, request one stable JSON object:

```bash
co ai "Fix the failing tests" --json
# {"session_id":"...","result":"...","outcome":"natural","error":null}

co ai "Now update the docs" --resume <session-id> --json
```

Human-oriented progress moves to stderr in JSON mode, so stdout is safe to
parse. `outcome` is `natural`, `max_iterations`, or `error`. A naturally
completed run exits `0`; hitting the iteration cap preserves the result with
`outcome: "max_iterations"` and exits non-zero. Invalid sessions and execution
failures put a concise message in `error` and exit non-zero. Resume never silently starts a
new conversation when the requested session is missing or invalid. Resume must
run from the same project directory, and concurrent turns for one session fail
fast instead of overwriting each other.

JSON mode omits `run_background`, `task_output`, and `kill_task` because their
process handles only exist inside one CLI process and cannot be resumed safely.
Use foreground shell commands when the next subprocess must retain their result.
On Windows, snapshot files rely on the current user's profile-directory ACLs;
POSIX systems additionally enforce `0700` directories and `0600` files.

## Options

| Option | Short | Default | Description |
|--------|-------|---------|-------------|
| `--port` | `-p` | `8000` | Port for web server |
| `--model` | `-m` | `co/gemini-3.8-flash` | LLM model to use |
| `--max-iterations` | `-i` | `100` | Max tool iterations per turn |
| `--full-access` | | off | Skip routine tool approvals for a bounded user-driven turn budget |
| `--full-access-turns` | | `100` | User-driven turns before Full access expires to Auto; must be positive |
| `--eval` | | off | Debug a task with two extra model calls that score completion |
| `--json` | | off | Emit one JSON envelope to stdout in one-shot mode |
| `--resume` | | | With `--json`, continue a one-shot session by ID |
| `--invite-code` | | | Use an in-memory invite for this web-server run |
| `--invite-code-file` | | | Read this run's invite from a private file (recommended for automation) |

```bash
co ai --port 9000
co ai --model co/gemini-3.8-flash
co ai "Build an agent" --model co/gpt-5 --max-iterations 50
co ai --full-access "Fix the failing suite" --full-access-turns 20
co ai --eval "Check whether this agent really completed the task"
co ai --invite-code-file /path/to/private-invite
```

## Full access (`--full-access`)

Use `--full-access` for a trusted task that should run without routine tool-approval prompts.
It works in both one-shot and web-server modes:

```bash
# Run one user-driven turn with a bounded approval bypass
co ai --full-access "Implement issue #123" --full-access-turns 20

# Start web chat with Full access available under a 20-turn Host ceiling
co ai --full-access --full-access-turns 20
```

Slash skills are expanded before the first model call. Project skills can live
under either `.co/skills/` or `.claude/skills/`, so a project workflow can run
directly:

```bash
co ai --full-access "/deploy-oo-chat" --full-access-turns 10
```

The public mode is exactly `full-access`; its canonical `turns_left` budget
decrements only after completed user-driven turns. It does not synthesize a
follow-up prompt or continue the Agent on its own.

## Unattended one-shot permissions

One-shot commands launched by cron or CI have no approval dialog. Auto still
fails closed for unknown, destructive, credential, publication, deployment,
and external-effect calls, but it honors operator-authored `Bash(...)` command
permissions from the active `.co/host.yaml` for ordinary commands.

The shipped compatibility grant allows unattended `co status` and
`co browser ...` commands, including browser workflows that already ran under
1.6.x:

```bash
co ai -m co/gemini-3.8-flash "/linkedin-notifications ..." < /dev/null
```

The broad historical `Bash(co *)` entry does not silently authorize other
framework effects such as `co deploy`, `co publish`, or `co email send` in
headless Auto. Add a narrower project permission when an operator deliberately
wants a particular ordinary command. Use bounded `--full-access` only when the
whole unattended task is trusted to perform effects that still require a human
under Auto.

## Unattended one-shot permissions

One-shot commands launched by cron or CI have no approval dialog. Auto still
fails closed for unknown, destructive, credential, publication, deployment,
and external-effect calls, but it honors operator-authored `Bash(...)` command
permissions from the active `.co/host.yaml` for ordinary commands.

The shipped compatibility grant allows unattended `co status` and
`co browser ...` commands, including browser workflows that already ran under
1.6.x:

```bash
co ai -m co/gemini-3.8-flash "/linkedin-notifications ..." < /dev/null
```

The broad historical `Bash(co *)` entry does not silently authorize other
framework effects such as `co deploy`, `co publish`, or `co email send` in
headless Auto. Add a narrower project permission when an operator deliberately
wants a particular ordinary command. Use bounded `--full-access` only when the
whole unattended task is trusted to perform effects that still require a human
under Auto.

## What the Agent Can Do

The agent has a full suite of tools for coding tasks:

**File operations**
- Read, search (glob, grep), edit, and write files

**Shell**
- Run bash commands (with approval flow for destructive operations)

**Web**
- Search the web (`web_search`): Gemini's answer grounded in Google Search plus its sources, charged per query to your credits; free DuckDuckGo when credits run out. Your own `SERPER_API_KEY` / `BRAVE_API_KEY` is used first when set
- Read a page as Markdown (`web_fetch`), or ask a question about it; private and local addresses are refused
- Same tools from any shell: [`co search` / `co fetch`](search.md)

**Planning**
- Track complex work with a visible todo list; handle simple work directly

**Task management**
- Create and track todos, run background tasks, get task output

**Codex delegation**
- Hand a scoped coding task to the installed Codex CLI
- Open an empty native Codex thread and Work Room without inventing a task
- Continue the same Codex thread by passing back its `session_id`
- Stream Codex progress and approve concrete sensitive actions in the same UI

### Delegate to Codex

`co ai` can use Codex as a collaborator while keeping ownership of planning and
review. Ask it to delegate a bounded task, for example:

```text
Ask Codex to implement the parser in /path/to/repo, run the focused tests, then
review the diff yourself. Continue the same Codex session for any fixes.
```

The Codex CLI must be installed and authenticated. `co ai` passes an explicit
working directory and returns a structured result containing the resumable
session ID. Ask first (protocol ID `read-only`) starts Codex in its
read-only sandbox and asks the operator when it requests more permission.
A non-admin requester or no approval UI gets declined. Hosted Auto uses the
`workspace-write` sandbox with no approval prompts. Full access uses the
`danger-full-access` sandbox without routine prompts. The policy is reapplied
when a Codex session is resumed. A `blocked` result or declined actions must
be reported with the actions and reasons; it does not prove work completed.
Control-plane administrator authority remains separate from provider policy.

An explicit request such as “run Codex”, “open Codex”, or `/codex …` always
uses the native `codex()` adapter. Raw launches through `bash`, `shell`,
`run_background`, `codex exec`, or package-runner equivalents are rejected
before approval and before a process starts. Commands that only inspect or
mention the name, such as `which codex` or `rg codex docs/`, remain ordinary
shell commands.

When the request is only “open Codex”, the adapter starts a provider thread but
does not send `turn/start`, spend a model turn, or manufacture a greeting. O Chat
still receives the provider invocation and opens the same interactive Work Room.

**Claude Code delegation**
- Hand a scoped coding task to the installed Claude Code CLI
- Continue the same Claude Code session by passing back its `session_id`
- Watch Claude's inner tools start and finish as live O Chat cards
- Receive one stable JSON result for success, timeout, or provider errors

### Share a native Claude Code terminal

Run `co claude --cwd /path/to/project` to launch Claude's normal interactive
terminal with an OIP Work Room. The command prints a private Work Room URL and a
pairing code. Open the URL in O Chat, pass the invite gate, then enter that code
to watch the same Claude session. The browser can take control, send a direct
Claude Code message, and return control to the terminal.
`co claude --resume <session-id>` resumes an existing Claude session; `--model haiku` selects a
smaller model for a trial. `--no-share` starts the terminal without a Work Room.

The terminal process must remain running while the Work Room is available. You
can hand control to the browser before typing a terminal prompt. The first
browser message starts a new native Claude session; subsequent turns resume
its session ID. If Claude cannot start, O Chat keeps the draft and reports the
failed start instead of waiting for a confirmation timeout.
Only one side writes the Claude session at a time. Pairing claims the private
OIP session for that browser identity; later control and message commands are
signed. The station's scoped Hooks expose session identity and live activity,
while its transcript reader forwards visible conversation text. Hook tool input
is not stored in the OIP trace. A browser message resumes the native Claude
session directly, without wrapping it in another agent prompt.

Browser-initiated turns always run Claude in its manual permission mode,
whatever the Host mode or Work Room permission choice, so every action that
needs permission reaches the station's approval Hook. File edits inside the
selected workspace require a visible owner approval. Unknown actions, commands,
and paths outside that workspace are denied; Claude's built-in read-only
commands (such as `ls` or `git status`) never ask and still run. Browser turns
also do not load the repository's `.claude/` settings, `CLAUDE.md`, or MCP
servers. Native Claude's own terminal permission controls and project settings
still govern turns made in the terminal.

### Delegate to Claude Code

`co ai` can delegate an implementation or investigation while retaining
responsibility for the plan and review:

```text
Ask Claude Code to implement the parser in /path/to/repo and run the focused
tests. Review its diff, then continue the same session for any fixes.
```

The Claude Code CLI must be installed and authenticated. Discovery checks
`$CLAUDE_CODE_CMD`, then `PATH`, then the official installer location
`~/.local/bin/claude`; a missing-CLI result names the searched locations. `co ai` still makes
one ordinary `claude_code` tool call, but the web UI now shows inner activity
such as `Claude Code › Read`, `Claude Code › Edit`, and `Claude Code › Bash` as
it happens. The enclosing ConnectOnion agent keeps ownership of the final
answer and reviews Claude's result.

Ask first maps to Claude's manual permission mode; Auto and Full access map to
Claude Auto mode unless the Work Room picks a narrower Claude option such as
Accept edits. Bypass permissions needs the separately confirmed Full access
ceiling, and the selected mode is supplied again when a session resumes.
Separately, every delegated run loads only the user's own Claude settings plus
ConnectOnion's scoped Hooks (`--setting-sources user --strict-mcp-config`).
The project's `.claude/settings.json`, `.claude/settings.local.json`,
`CLAUDE.md`, and MCP servers are not loaded, so a cloned repository cannot add
Hooks or allow-list Bash to raise the mode's authority; admin-managed policy
still applies. (1.8.6 used `--safe-mode`, which also disables the Hooks the
connector now needs.) The directory
passed by the model must resolve inside the project root where `co ai` started.
Relevant project instructions are already carried by the parent prompt instead
of being reloaded as provider-side filesystem configuration.

Claude Code runs in headless `stream-json` mode. Its inner tool activity is
visible, but it still cannot display an unmatched Claude permission prompt in
the `co ai` UI: Ask first can run actions allowed by its bound provider mode,
while other protected actions fail closed. In Auto, Claude's own Auto-mode
reviewer decides which in-scope edits and shell commands run; anything it still
routes to a prompt fails closed. A denied action can be described in a successful provider
result, so always review the diff and test output rather than treating `status`
alone as proof of completion.

Because delegation starts a local coding subprocess with operator-bound
authority, hosted Claude Code remains operator-only. Shared contacts receive a
structured error and the local Claude CLI is not started.

Auto mode is narrower than `bypassPermissions`, but it is not universally
available. It requires an eligible account and model, an Anthropic API
connection (not Bedrock, Vertex, or Foundry), and any required organization
administrator setting. Ineligible Auto mode is returned as a provider error;
the integration does not fall back to a more permissive mode.

The real-binary smoke test is opt-in because it can use an authenticated model:

```bash
pytest -m real_api tests/e2e/real_api/test_real_claude_code.py
```

This is a fail-closed release check: absence of the optional Claude executable
is a skip, but an installed CLI with stale authentication or a provider error is
a failure. Both tests must pass before the result counts as live integration evidence.
The test respects an explicit `CLAUDE_CONFIG_DIR`; without one it selects the
native macOS Keychain login or the platform's isolated Claude credential directory,
without copying or printing credential contents.

When a hosted turn is interrupted, both built-in coding adapters cooperatively
stop their launch process group and discard late session state and UI events.
This bounds future provider work; filesystem or external effects completed
before the interrupt are not rolled back.

### Run a whole task on Antigravity

`--harness antigravity` hands a one-shot prompt or a `/skill` to Google's
Antigravity CLI (`agy`), on your own Antigravity plan. No ConnectOnion model
call is made.

```bash
curl -fsSL https://antigravity.google/cli/install.sh | bash
agy login                     # Google sign-in; agy login --no-browser prints a URL instead
co ai --harness antigravity -m gemini-4-hydrogen --effort high "/my-skill do the thing"
```

agy's model names carry an effort: `gemini-4-hydrogen-low`, `-medium`, `-high`
and `-xhigh` are one model at four efforts. `-m gemini-4-hydrogen-high` alone
works too; when `--effort` is also given, `--effort` wins.

The turn runs in the current directory with `agy --mode auto`, so it can run
shell commands without asking: nobody is there to answer in print mode.
`--permission-mode` takes the same words as for Claude Code: `plan` (agy's
`plan`, read and propose only), `acceptEdits` (agy's `accept-edits`, edits but
no commands) or `bypassPermissions` (agy's `auto`). `--timeout` ends the turn
and reports `timeout`, even when agy's own print timeout does not (agy gets 10
more seconds to answer before it is stopped); Ctrl+C or the Work Room's Stop
ends it too. `agy models` lists the model names;
`--resume <session_id>` continues the same conversation. Set `$AGY_CMD` to use
another `agy` binary.

`--effort low|medium|high|xhigh|max` is agy's own `--effort` for this turn;
which levels a model takes is the model's (most take low to high). Without it
agy uses the effort saved in its settings.

Each step shows while agy works. In the Work Room, and in a REM task handed to
Antigravity, every tool step agy takes (a command, a file change, a search)
appears as it starts and as it ends, as for Codex and Claude Code. agy reports
them in its `--output-format stream-json`, which ConnectOnion reads line by line
whenever someone is watching; the answer is the stream's closing `result`
line, the same object a plain `--output-format json` turn prints.

Antigravity is also a token provider, as Claude Code is: `model: antigravity`
in a Host's `host.yaml` answers every message through agy
([Host configuration](../network/host-config.md#model)), and
`co rem config set runner antigravity` runs REM on it ([REM](rem.md#choose-a-harness)).

**Skills**
- Load and run user-defined skills from `~/.claude/skills/`

## Project Context

When started, the agent automatically loads context from your project:

1. `.co/OO.md` — project-specific instructions (primary)
2. `CLAUDE.md` — Claude Code compatibility
3. `README.md` — project overview (truncated at 5000 chars)
4. Available skills from `~/.claude/skills/`
5. Git status — branch, uncommitted changes, recent commits
6. Working directory and current date

This means the agent understands your project without you having to explain it.

## Project Instructions

Create `.co/OO.md` in your project to give the agent persistent instructions:

```bash
mkdir -p .co
cat > .co/OO.md << 'EOF'
Always run tests before committing.
Use snake_case for function names.
The main entry point is src/main.py.
EOF
```

This is loaded every session, so the agent always follows your rules.

## Identity & Logs

`co ai` uses your global identity from `~/.co/`:

- Logs saved to `.co/logs/oo.log` and session records to `.co/evals/` of the
  project you run it in, the same place `Agent()` and `python agent.py` write
  (the newest 500 are retained); outside a project, or with
  `CONNECTONION_LOG` set, they go to `~/.co/logs/` and `~/.co/evals/`
- Resumable one-shot sessions saved privately under `~/.co/ai/sessions/`
- Same address across all `co ai` sessions

Startup checks whether another Host on this machine is serving that address.
If an older Host answers `/info` on its recorded local port with the same address,
startup exits with its PID, working folder, name and port. Stop it with the shown
`kill <pid>` command and start again. The probe uses a one-second timeout for each network
phase, not a one-second total deadline. Unverified `~/.co/served_by.json` records
are replaced, even if the PID is alive. If the same address was last served from
a different working folder, a short notice names the old and current folders
without blocking startup. Your identity key stays the same.

Task scoring is separate from session recording. It is off by default; pass
`--eval` when debugging to generate an expected outcome and score completion.

## Examples

```bash
# Start web chat
co ai

# Add a feature
co ai "Add rate limiting to the API endpoint in oo-api/routes/llm.py"

# Fix a bug
co ai "The test test_agent_loop is failing, investigate and fix it"

# Use a different model
co ai --model co/gemini-3.8-flash

# Run on a different port
co ai --port 9000
```

## Web Chat vs Terminal

| | Web Chat (`co ai`) | Terminal (`co ai "..."`) |
|--|-------------------|--------------------------|
| Interaction | Conversational, multi-turn | One-shot, exits after |
| Best for | Extended coding sessions | Quick tasks, scripting |
| Output | Web UI | Printed to stdout |
| Server | Runs on localhost | Not started |


Each turn includes an internal reminder of its current permission mode. Intent
cards use a neutral task label rather than promising an outcome. The
ConnectOnion agent-building workflow is loaded only for requests to build or
modify a ConnectOnion agent, not for general coding tasks.

A user Stop returns “Stopped by you after step 3 of 6.” when the tool batch
provides a total, or “Stopped by you after step 3.” when no total is known. The terminal `turn_result` has reason
`interrupted` and an `interruption` object: `stopped_by`, `stopped_at` (including
step and the recorded interrupted tool/model), `completed` (IDs and names of
successful tools), and `not_run` (IDs and names of requested calls that never
executed). Unrequested
future work is not invented. An interrupted tool can have partial side effects;
Stop does not claim rollback. Host replay retains the same structured data for
the frontend to render.
