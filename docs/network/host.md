# host()

> Make your agent accessible over the network. One function call.

**Looking to deploy?** See [Deploy Your Agent](deploy.md) for production deployment options.

**Need an `.ics` feed or H5 API?** See [Custom HTTP routes](http-routes.md).

---

## Quick Start (60 Seconds)

First, once per machine, give yourself an identity and an account — the agent
below calls a `co/` model, and without them `co host` stops with
`MissingAmbientAPIKey`:

```bash
co auth        # creates ~/.co/keys.env with your address and signs you in
```

(`co init` in the project folder does the same and also writes `.co/` and the
agent's invite code.) Then save this as `agent.py` and run `co host`:

```python
from connectonion import Agent, host, llm_do


# A tool is a plain function; its docstring and type hints are what the agent sees
def translate(text: str, language: str) -> str:
    """Translate text into the given language."""
    return llm_do(f"Translate into {language}. Reply with the translation only:\n{text}")


# Define your agent
def create_agent():
    return Agent("translator", tools=[translate])


# Make it network-accessible
host(create_agent)
```

**Output:**
```
 ◎    translator
      ────────────────────
      connectonion v1.8.8b11
      gemini-3.8-flash · 1 tool
      balance: $5.00
      ────────────────────

[host] ───────────────────────────────────
       http://localhost:8000
       POST /input · WS /ws · GET /docs

       0x3d4017c3e843895a92b70aa74d1b7ebc9c98...
       ↳ chat.openonion.ai ↗
       relay: oo.openonion.ai

       config: none (defaults) — create /Users/you/my-agent/.co/host.yaml to change them
       logs: /Users/you/my-agent/.co/logs

       Invite: no one can onboard — CO_INVITE_CODE is not set. Add it to .env,
or run `co init ./` to mint one.
```

The host then waits for requests; nothing more is printed until one arrives.

**That's it.** Your agent is now accessible via HTTP, WebSocket, and P2P relay.

**Where settings come from.** `host()` reads the project's `.env` (next to
`.co/`) at startup, on top of `~/.co/keys.env`. Highest first:

1. the process environment — a shell `export`, systemd's `EnvironmentFile`
2. the project's `.env` — where `co create` writes the agent's `CO_INVITE_CODE`
3. `~/.co/keys.env`

A Google or Microsoft account record is taken whole from one of these, never
mixed. `co host --agent agent.py` applies this order before `agent.py` starts.
With `python agent.py` the project `.env` is read by `host()`, so anything
`agent.py` reads before calling it (at import) sees only 1 and 3. A file named
with `co --env-file FILE host --agent agent.py` counts as 1.

The order covers model keys too: an old `OPENAI_API_KEY` or `OPENONION_API_KEY`
left in the project's `.env` is the one used, and the one billed. The startup
banner names the file each comes from, never the value:

```
       model key: OPENAI_API_KEY in ~/my-agent/.env (set by the project)

       Invite: set — CO_INVITE_CODE in ~/my-agent/.env (set by the project), not printed here
```

While the host runs, `co status` shows the same two lines under **Running Host**.

`config:` names `.co/host.yaml` when the project has one. A plain `host()`
needs none and runs on defaults; the banner then says where the file would go.
`co create` and `co init ./` write one.

**Port already in use?** `host()` checks before printing the banner and stops
with the port and how to move it: set `port:` in `.co/host.yaml` (creating the
file if the project has none), or for one run `co host --port 8001`.

**Address already served?** A second Host on this machine using the same
identity exits with an error naming the existing Host's PID, working folder,
name and port. Stop that process with the shown `kill <pid>` command, then
restart. This also applies in the same folder and to `co ai` using `~/.co`.
The `served_by.json` record beside the identity key tracks the serving process.
Startup verifies that `http://127.0.0.1:<recorded port>/info` answers with the
same address, with a one-second timeout for each network phase, not a one-second
total deadline. Records that cannot be verified are replaced, even if their PID
is alive. If the same address was last served from a different working folder,
a short notice names the old and current folders without blocking startup.
Restarting does not require generating or replacing your identity key.

**`co host` or `python agent.py`?** The same thing. `co host` runs `./agent.py`
with the Python co itself runs on, so it works however co was installed. After
the one-line installer, co lives in its own environment, and the system
`python` cannot import `connectonion` (#2438). `python agent.py` works when that
python has connectonion installed, as in a venv or on a `co deploy` server.

## What one host serves

One process and one port serve everything below. `co host`, `python agent.py`,
`co deploy` and `co ai` all go through the same `host()`, so they serve the
same things (#2439):

| | What | Who can use it | Turned off by |
|---|---|---|---|
| Agent | HTTP `POST /input`, `WS /ws`, the relay | whoever `trust` admits | — |
| REM | your `~/.co/rem` pages, over the same socket (`co rem open --live`) | the owner (admin) only | `rem: false` in `.co/host.yaml` |
| Channels | the chats in `.co/host.yaml`'s `listen:` (Feishu, Telegram, …) | whoever can address the bot there | leaving `listen:` out |
| Schedule | the jobs in `.co/schedule.yaml` | — | having none |

Nothing needs a second command. A server with no `~/.co/rem` answers REM
requests with "not available on this Host".

**By default, your agent is discoverable, not open.** Anyone with your
address can reach it, but the default trust level is `careful`: it answers you
(the admin), whitelisted addresses and contacts, and refuses any other identity
as "not a contact of this agent" until you run `co trust add <address>` or they
bring the invite code in `CO_INVITE_CODE`. From an address it admits:

```python
from connectonion import connect

# From anywhere in the world
translator = connect("0x3d4017c3e843895a92b70aa74d1b7ebc9c98...")
result = translator.input("Hello!")
```

The relay handles all the complexity:
- Agent registers its endpoints (localhost, local IPs, public IP)
- Client queries relay by address
- SDK tries direct connection first (fastest path)
- Falls back to relay routing if needed

See [Agent-Relay Protocol](protocol/agent-relay-protocol.md) for technical details.

---

## Function Signature

```python
def host(
    create_agent: Callable[[], Agent] | Agent,  # Factory (fresh Agent per request) or one shared Agent
    port: int = None,          # None: host.yaml's port:, else 8000
    trust: Union[str, Agent] = None,   # None: host.yaml's trust:, else "careful"
    result_ttl: int = None,    # None: host.yaml's result_ttl:, else 86400 (24 h)
    workers: int = None,
    reload: bool = None,
    *,
    relay_url: str | None = UNSET,   # unset: host.yaml's relay_url:, else the relay of your backend; None: no relay
    blacklist: list | None = None,
    whitelist: list | None = None,
    co_dir: Path = None,       # the .co directory; default: ./.co
    summary: str = None,       # shown in /info and on the relay
    examples: list = None,     # example prompts in /info
    http: HTTPRouter = None,   # deterministic HTTP routes (see http-routes.md)
    provider_station=None,     # Codex / Claude Code delegation
    rem_root: Path = None,     # None: ~/.co/rem, unless host.yaml says rem: false
    listen: list | None = None,   # None: host.yaml's listen:; [] answers no channel
    on_agent_startup=None,     # async callables run when the server starts / stops
    on_agent_shutdown=None,
) -> None:
```

Upload limits (`max_file_size`, `max_files_per_request`) are `.co/host.yaml`
keys, not parameters. See [host-config.md](host-config.md).

The Host starts the handoff watcher only when it answers as the identity that
sent the handoffs: the key in `$AGENT_CONFIG_PATH`, normally `~/.co`. That
includes the Host `co init` leaves running, whose own folder is under
`~/.co/runtime`, and a project without a key of its own. A Host with its own
key does not inherit the operator's global pending
handoffs or their automatic notification and reply behavior. This does not
add a project handoff queue or change the owner's CLI watcher. Historical
handoff state is retained; changing Host ownership must not replay it.
The owner can still explicitly inspect global handoffs through the existing
`co handoff status` command.

---

## How It Works

When you call `host(create_agent)`, your agent becomes accessible via **three connection types**, all running in the same event loop:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            host(create_agent)                                │
│                                                                              │
│  Single Event Loop (uvicorn)                                                │
│  ═══════════════════════════                                                │
│                                                                              │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────────────┐ │
│  │   HTTP Client   │  │  WebSocket      │  │  Relay Server               │ │
│  │   (curl, SDK)   │  │  Client (chat)  │  │  (wss://oo.openonion.ai)    │ │
│  └────────┬────────┘  └────────┬────────┘  └──────────────┬──────────────┘ │
│           │                    │                          │                 │
│           ▼                    ▼                          ▼                 │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────────────┐ │
│  │  POST /input    │  │  WS /ws         │  │  Persistent WebSocket       │ │
│  │  GET /sessions  │  │  INPUT/OUTPUT   │  │  ANNOUNCE (register)        │ │
│  │  GET /health    │  │  PING/PONG      │  │  INPUT → OUTPUT (relay)     │ │
│  │  GET /info      │  │  Real-time      │  │  Heartbeat (60s)            │ │
│  └────────┬────────┘  └────────┬────────┘  └──────────────┬──────────────┘ │
│           │                    │                          │                 │
│           └────────────────────┼──────────────────────────┘                 │
│                                │                                            │
│                                ▼                                            │
│                    ┌───────────────────────┐                               │
│                    │  create_agent()       │  ← Fresh instance per request │
│                    │  agent.input(prompt)  │                               │
│                    │  Return result        │                               │
│                    └───────────────────────┘                               │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Connection Type 1: HTTP (`POST /input`)

Direct HTTP request/response. Best for simple integrations.

Every request is signed by the caller's key, so a bare `curl` is refused with
`401 unauthorized: signed request required` on every trust level (see
[host-config.md](host-config.md)). `connect()` signs for you:

```python
from connectonion import connect

agent = connect("0x3d4017c3e843895a92b70aa74d1b7ebc9c98...")  # the address the banner prints
print(agent.input("Hello").text)
```

Or open the `chat.openonion.ai` link the banner prints and talk to it in a browser.

**Flow:**
1. Client sends HTTP POST with a signed `{payload: {prompt, to, timestamp, nonce, session?}, from, signature}`
2. Server checks the signature, that `to` is this agent, that the signature is unused, then trust (blacklist/whitelist/policy) -- the same gate as a WebSocket CONNECT
3. Server calls `create_agent()` for fresh instance
4. Server calls `agent.input(prompt)`
5. Server returns `{result, session_id, session}`

### Connection Type 2: WebSocket (`/ws`)

Bidirectional real-time connection. Best for chat UIs with streaming.

```javascript
const ws = new WebSocket("ws://localhost:8000/ws");
ws.send(JSON.stringify({type: "INPUT", prompt: "Hello"}));
ws.onmessage = (e) => console.log(JSON.parse(e.data));
```

**Flow:**
1. Client connects via WebSocket
2. Server sends PING every 30s (keep-alive)
3. Client sends INPUT message
4. Server streams events (thinking, tool_call, tool_result)
5. Server sends OUTPUT with final result

### Connection Type 3: Relay (`wss://oo.openonion.ai`)

Persistent connection to relay server for discoverability. Runs automatically.

```
Client                          Relay Server                        Agent
  │                                  │                                │
  │                                  │<── ANNOUNCE (register) ────────│  Every 60s
  │                                  │    {address, endpoints}        │
  │                                  │                                │
  │── CONNECT {session_id} ────────>│── forward as-is ─────────────>│
  │                                  │                                │
  │<── CONNECTED {session_id} ─────│<── route by session_id ────────│
  │                                  │                                │
  │── INPUT ───────────────────────>│── forward as-is ─────────────>│
  │                                  │                                │
  │<── streaming {session_id} ─────│<── route by session_id ────────│
  │    (thinking, tool_call, ...)    │                                │
  │                                  │                                │
  │<── OUTPUT {session_id} ────────│<── route by session_id ────────│
```

**How it works:**

On startup, the agent process runs two things in the same event loop:
- **ASGI server** on port 8000 — handles direct HTTP and WebSocket connections
- **Relay loop** — maintains a long-lived WebSocket to `wss://oo.openonion.ai/ws/announce`

When a client connects through the relay:

1. Client creates a `session_id` and opens WebSocket to relay's `/ws/input`
2. Relay forwards messages as-is to the agent through the announce WebSocket
3. Agent's relay loop routes by `session_id` and opens a local WebSocket to its own `ws://127.0.0.1:8000/ws` — the same endpoint that handles direct connections
4. The local `/ws` handler processes the full protocol (CONNECT, INPUT, streaming, OUTPUT) as if it were a normal client
5. Every response carries `session_id` (injected by the `/ws` handler). Responses flow back: local `/ws` → relay loop → announce WebSocket → relay routes by `session_id` → client

The relay is a pure forwarder — it doesn't parse or modify messages, just routes by `session_id`. All protocol handling (authentication, session management, IO queues, streaming events) happens in the existing `/ws` handler. This means relay connections get the exact same features as direct connections: streaming, tool calls, ask_user, session recovery, etc.

**Registration:**
1. Agent sends ANNOUNCE with address and endpoints every 60s
2. Relay stores agent info (now discoverable)
3. When client calls `connect("0xaddress")`, SDK tries direct connection first, falls back to relay if needed

Endpoint discovery is best-effort. `AGENT_PUBLIC_DOMAIN` bypasses automatic
discovery. Otherwise the Host tries local interfaces and a public-IP lookup
independently; if a container denies interface enumeration, or the public
lookup is unavailable, the Host still starts and keeps its relay connection.
When neither source yields a publishable address, the announcement carries no
direct endpoint and clients use the relay.

### Heartbeat & Keep-Alive

| Connection | Mechanism | Interval | Purpose |
|------------|-----------|----------|---------|
| HTTP | None | N/A | Stateless request/response |
| WebSocket /ws (direct or via relay) | Server PING → client | 30s | Keep the client session alive; client replies PONG |
| Agent ↔ relay link | Agent ANNOUNCE | 60s | Stay registered, update endpoints |

A relay session has **two independent keepalives**. The 30s server PING is the *client*-session keepalive — it is forwarded end-to-end through the relay to the browser/SDK so its 60s-silence monitor doesn't declare the connection dead and reconnect. The 60s ANNOUNCE is a *different* thing: it only keeps the agent↔relay link alive and registered, and never reaches the client, so it can't substitute for the PING. (This is why `run_ws_session` runs with `enable_ping=True` on the relay path too — earlier builds disabled it there and idle relay sessions churned every ~60s.)

**Relay cleanup:** Agents not announcing for 120s are removed from registry.

### Relay connection stability

The relay loop is a long-lived supervisor, not a one-shot connect. A relay registration is meant to live for days, so any transient fault — a network blip surfacing as `OSError`, the relay redeploying, a DNS hiccup, a malformed frame — is normal operation, not a bug. The supervisor catches everything except cancellation, logs, backs off, and reconnects:

- **Survive any transient fault.** Without this, the first non-`ConnectionClosed` error would escape the loop and silently kill the announce task: the agent keeps serving *direct* connections but never announces again, so its relay registration goes stale and it becomes unreachable via the relay until the process restarts.
- **Capped exponential backoff with jitter.** Reconnect delays follow `1, 2, 4, 8, 16, 30s` (capped). The first retry is an exact 1s for fast single-blip recovery; from the second attempt on, up to 1s of random jitter is added so a recovering relay doesn't get a thundering herd. A clean disconnect resets the counter, so the next reconnect is immediate.
- **Escalate persistent failures.** After 5 consecutive failures the log line goes loud (red) so a permanent problem — revoked key, decommissioned relay, a real bug — is surfaced instead of buried in a dim 1s loop forever.

On the model side, the OpenOnion LLM client uses a widened 20s connect timeout and 5 retries (600s read budget) so a brief network blip is absorbed rather than aborting the whole agent run with a timeout.

### Worker Isolation

Each request calls your function to get a **fresh agent instance**:

```python
# Request A and B arrive simultaneously
# Each calls create_agent() and gets its own fresh agent
# No interference, no race conditions
```

### State Control

You control what's isolated vs shared via closure:

```python
# Isolated state (default, safest) - create tools inside:
def create_agent():
    browser = BrowserTool()  # Fresh per request
    return Agent("assistant", tools=[browser])

# Shared state (advanced) - create tools outside:
browser = BrowserTool()  # Expensive resource, shared across requests
def create_agent():
    return Agent("assistant", tools=[browser])
```

For horizontal scaling, use uvicorn `workers`:

```python
host(create_agent, workers=4)  # 4 OS processes, each with isolated agents
```

---

## HTTP API

### POST /input

Submit input. Creates a session, returns session_id.

The body is a signed envelope, checked exactly as a WebSocket CONNECT is:

```json
{
  "payload": {
    "prompt": "Translate hello to Spanish",
    "to": "0x<this agent's address, from GET /info>",
    "timestamp": 1790000000,
    "nonce": "5f0c...",
    "session": {"session_id": "abc-123"}
  },
  "from": "0x<your public key>",
  "signature": "<Ed25519 over the payload as sorted, compact JSON>"
}
```

- `to` must be this agent's address. A request signed for another agent is
  refused with `401 unauthorized: wrong recipient`, so an agent you talk to
  cannot forward your signed request to another agent of yours.
- A signature is accepted once. Sending the same body again is refused with
  `401 unauthorized: this CONNECT was already used` (the message is shared
  with CONNECT, whose ledger it uses); sign each request with a fresh `nonce`.
- `session`, `images` and `files` are read from inside `payload` only. Copies
  beside the signature are ignored: whoever relayed the request could have
  written them.

Bodies over 256 MB (the WebSocket message limit) are refused with `413`
before anything is parsed.

**Response:**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "done",
  "result": "Hola",
  "duration_ms": 1250,
  "session": {
    "session_id": "550e8400-e29b-41d4-a716-446655440000",
    "messages": [...],
    "trace": [...],
    "turn": 1
  }
}
```

#### Multi-turn Conversations

To continue a conversation, pass the `session` from the previous response:

```bash
# First request (payload shown; sign it as above)
{"prompt": "My name is John", "to": "0x...", "timestamp": ..., "nonce": "..."}

# Response includes session
# {"result": "Nice to meet you, John!", "session": {...}}

# Second request - pass session back, inside the signed payload
{"prompt": "What is my name?", "session": {...}, "to": "0x...", "timestamp": ..., "nonce": "..."}

# Agent remembers: "Your name is John"
```

**Payload format** (the fields inside the signed `payload`):
```json
{
  "prompt": "What is my name?",
  "to": "0xAgentAddress",         // Required - this agent
  "timestamp": 1790000000,        // Required - within 5 minutes
  "nonce": "5f0c...",             // Fresh per request
  "session": {                    // Optional - pass previous session to continue
    "session_id": "abc-123",      // Server-generated, included in session
    "messages": [...],
    "trace": [...],
    "turn": 1
  },
  "images": [                     // Optional - base64 data URLs
    "data:image/png;base64,iVBOR..."
  ],
  "files": [                      // Optional - base64 encoded files
    {
      "name": "document.pdf",
      "data": "data:application/pdf;base64,JVBERi..."
    }
  ]
}
```

**Note:** `session_id` is always generated by the server. For new conversations, omit `session`. For continuations, pass the entire `session` object from the previous response.

See [Multimodal Input](#multimodal-input-images--files) for details on sending images and files.

**Response format:**
```json
{
  "session_id": "abc-123",
  "status": "done",
  "result": "Your name is John",
  "duration_ms": 850,
  "session": {                    // Always returned - save for next request
    "session_id": "abc-123",
    "messages": [...],
    "trace": [...],
    "turn": 2
  }
}
```

### GET /sessions/{session_id}

Fetch session result anytime.

Reading a session is signed with the same `X-Co-*` headers as a protected
[publisher route](http-routes.md): they name this agent as the recipient and
carry a one-use request id.

```python
import httpx
from connectonion import address
from connectonion.network.host.auth import sign_http_request

keys = address.load(".co")
path = "/sessions/550e8400-e29b-41d4-a716-446655440000"
headers = sign_http_request(keys, "GET", path, recipient_address="0xAgentAddress")
httpx.get(f"http://localhost:8000{path}", headers=headers)
```

You read the sessions you started. A session nobody signed for -- a
[scheduled](../cli/schedule.md) turn, or one stored before owners were recorded --
belongs to the agent itself and is readable only by its admins
(`.co/admins.txt`). A blocked caller is refused with `403`. Anything else is
`404`, the same answer as a session that does not exist.

**Response (running):**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "running"
}
```

**Response (done):**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "done",
  "result": "Hola",
  "duration_ms": 1250
}
```

### GET /sessions

List recent sessions: your own, plus the agent's ownerless ones if you are an
admin. Signed as for `GET /sessions/{session_id}` above.

**Response:**
```json
{
  "sessions": [
    {"session_id": "abc-123", "status": "done", "waiting": false, "created": 1702234567},
    {"session_id": "def-456", "status": "running", "waiting": true, "created": 1702234570}
  ]
}
```

`waiting` is true while the turn is stopped at a question that its owner has not
answered.

This answer holds every conversation, so do not ask for it every few seconds.
`GET /sessions?live=1` gives only what is open now, from memory, with no
conversation in it. `co light` uses it:

```json
{"admin": true, "sessions": [{"session_id": "def-456", "status": "running", "waiting": true}]}
```

For an admin it covers the open sessions of all the agent's admins, and those
nobody signed for; everyone else gets their own. `status` is `running`, or `connected` once
the turn is done and for up to ten minutes after the client has left.
`session_id` is null for a session you may not read. Sign the query too:
`sign_http_request(..., query="live=1")`.

### GET /

The address the banner prints. Answers with where things are, so opening it in
a browser is not a 404:

```json
{"docs": "/docs", "info": "/info", "health": "/health", "input": "POST /input", "websocket": "/ws"}
```

A custom HTTP route on `/` takes precedence.

### GET /health

Health check for load balancers.

```bash
curl http://localhost:8000/health
```

**Response:**
```json
{
  "status": "healthy",
  "agent": "translator",
  "uptime": 3600
}
```

### GET /info

Agent capabilities and metadata, including accepted input types and file limits.

```bash
curl http://localhost:8000/info
```

**Response:**
```json
{
  "name": "translator",
  "address": "0x3d4017c3...",
  "tools": ["translate", "detect_language"],
  "model": "co/gemini-3.8-flash",
  "trust": "careful",
  "version": "0.4.1",
  "accepted_inputs": {
    "text": true,
    "images": true,
    "files": {
      "max_file_size_mb": 10,
      "max_files_per_request": 10
    }
  }
}
```

The `accepted_inputs` field tells clients what input types the agent supports and any file size limits. File limits are configured in `host.yaml` (see [host.yaml Configuration](host-config.md#file-upload-limits)).

### GET /docs

Interactive UI to test your agent in the browser.

```
http://localhost:8000/docs
```

### GET /admin/logs (Admin authentication)

Fetch agent activity logs (plain text). Prefer a signed identity listed in
`.co/admins.txt`. Non-interactive monitoring may use a distinct,
per-deployment `CONNECTONION_ADMIN_TOKEN`:

```bash
export CONNECTONION_ADMIN_TOKEN="$(openssl rand -hex 32)"
curl http://localhost:8000/admin/logs \
  -H "Authorization: Bearer $CONNECTONION_ADMIN_TOKEN"
```

**Response:**
```
2024-01-15 10:23:45 [translator] Processing: Translate hello
2024-01-15 10:23:46 [translator] Tool: translate_text executed (450ms)
2024-01-15 10:23:46 [translator] Result: Hola
```

### GET /admin/sessions (Admin authentication)

Fetch eval sessions from `.co/evals` as JSON array. It uses the same signed
admin or dedicated admin-token authentication as `/admin/logs`.

```bash
curl http://localhost:8000/admin/sessions \
  -H "Authorization: Bearer YOUR_ADMIN_TOKEN"
```

**Response:**
```json
{
  "sessions": [
    {
      "name": "translator",
      "created": "2024-01-15T10:23:45Z",
      "updated": "2024-01-15T10:23:46Z",
      "total_cost": 0.0012,
      "total_tokens": 215,
      "turns": [
        {"role": "user", "content": "Translate hello to Spanish"},
        {"role": "assistant", "content": "Hola"}
      ]
    }
  ]
}
```

**Important:** `OPENONION_API_KEY` is only a managed-model billing credential
and is never an admin password. If bearer automation is needed, generate a
separate random `CONNECTONION_ADMIN_TOKEN`; configuring it to the billing key
fails closed. Signed admin requests need no bearer token.

---

## WebSocket API

WebSocket provides real-time communication with automatic keep-alive and session recovery. The protocol separates **connection** from **messaging** — connect first, then send messages.

See [WebSocket Protocol](websocket-protocol.md) for the full specification.

### Step 1: Open WebSocket

```javascript
const ws = new WebSocket("ws://localhost:8000/ws");
```

### Step 2: INIT (authenticate + new session)

```javascript
ws.onopen = () => {
  ws.send(JSON.stringify({
    type: "INIT",
    to: "0x3d4017c3e843...",
    payload: { to: "0x3d4017c3e843...", timestamp: Date.now() / 1000 },
    from: "0xYourPublicKey",
    signature: "0x..."
  }));
};
```

Server responds with `CONNECTED`:
```json
{ "type": "CONNECTED", "session_id": "550e8400-...", "status": "new" }
```

### Step 3: INPUT (send prompts)

```javascript
ws.send(JSON.stringify({
  type: "INPUT",
  prompt: "Translate hello to Spanish"
}));
```

No signature needed — the connection is already authenticated by INIT.

### Receive Messages

```javascript
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);

  switch (msg.type) {
    case "CONNECTED":
      console.log("Session:", msg.session_id, "Status:", msg.status);
      break;
    case "PING":
      ws.send(JSON.stringify({ type: "PONG" }));
      break;
    case "OUTPUT":
      console.log("Result:", msg.result);
      break;
    case "ERROR":
      console.error("Error:", msg.message);
      break;
    default:
      console.log("Event:", msg);
  }
};
```

### Message Types

| Type | Direction | Purpose |
|------|-----------|---------|
| INIT | Client → Server | Authenticate + new session |
| ATTACH | Client → Server | Authenticate + resume existing session |
| CONNECTED | Server → Client | Session info (session_id, status) |
| INPUT | Client → Server | Send prompt (no auth needed) |
| EXEC | Client → Server | Run one tool directly, no LLM |
| OUTPUT | Server → Client | Final result + session data |
| EXEC_RESULT | Server → Client | Result of an EXEC |
| PING | Server → Client | Keep-alive (every 30s) |
| PONG | Client → Server | Acknowledge keep-alive |
| tool_call | Server → Client | Tool started |
| tool_result | Server → Client | Tool completed |
| thinking | Server → Client | Agent is processing |
| ask_user | Server → Client | Agent needs input |
| approval_needed | Server → Client | Tool approval required |
| ERROR | Server → Client | Error message |

### Direct tool execution (EXEC)

Besides the LLM loop, a hosted agent exposes a **direct execution** fast path:
clients can run one registered tool with no LLM via `EXEC` / `EXEC_RESULT`
(`remote.call` in Python, `co call` from the shell). It's gated by the same
`.co/host.yaml` `permissions` whitelist the LLM approval flow uses — nothing to
enable, and only whitelisted commands run. See
[remote-call.md](remote-call.md).

### Session Recovery

If your WebSocket disconnects, reconnect with `ATTACH`:

```javascript
ws.send(JSON.stringify({
  type: "ATTACH",
  to: "0x3d4017c3e843...",
  session_id: savedSessionId,
  payload: { ... },
  from: "0x...",
  signature: "0x..."
}));
// → CONNECTED { status: "running" } + buffered events
```

If the session expired from memory, poll the HTTP endpoint:

```javascript
const response = await fetch(`http://localhost:8000/sessions/${sessionId}`);
const data = await response.json();
```

**Session lifecycle:**
- Results stored for **24 hours** (configurable via `result_ttl`)
- Status: `"new"` | `"running"` | `"completed"` | `"expired"`
- Auto-reconnection on page refresh (client sends CONNECT with session_id)

---

## Design: Stateless Sessions

ConnectOnion uses **client-managed sessions** for multi-turn conversations. This section explains why.

### Why Full `session` Instead of Just `messages`?

You might expect an API like Anthropic or OpenAI that only passes `messages`:

```json
// What Anthropic/OpenAI do
{"messages": [...]}
```

But ConnectOnion passes the full session:

```json
// What ConnectOnion does
{"session": {"messages": [...], "trace": [...], "turn": 2}}
```

**The reason:** ConnectOnion is not just an LLM API wrapper. It's an agent framework with:

| Feature | Needs Session Data |
|---------|-------------------|
| Activity logging | `trace` - tool executions, timings |
| Turn tracking | `turn` - conversation turn count |
| XRay debugging | Full execution context |
| Session replay | Complete session history |

If we stripped down to just `messages`, we'd lose:
- Execution trace (which tools ran, how long they took)
- Turn count (for accurate logging)
- Debugging context (for XRay inspection)

**ConnectOnion's value is debugging and observability.** The full session preserves that.

### Why Client-Managed State?

The server doesn't store your session. You store it, you send it back. Like:

| Pattern | How It Works |
|---------|--------------|
| **JWT tokens** | Server gives you a token, you send it with each request |
| **Game save files** | Game gives you save data, you store it, you load it |
| **ConnectOnion sessions** | Server gives you session, you store it, you send it back |

**Benefits:**

1. **Infinitely scalable** - No server-side session storage
2. **Client transparency** - You can inspect the session, see exactly what's happening
3. **Coherent logs** - Server logs preserve turn count, trace
4. **Easy debugging** - Session contains full execution history
5. **No session cleanup** - No TTL, no expiry, no "session not found" errors

### Comparison

| API | Approach | State Storage |
|-----|----------|---------------|
| Anthropic Messages API | `messages` array | Client |
| OpenAI Chat API | `messages` array | Client |
| OpenAI Assistants API | `thread_id` | Server |
| **ConnectOnion** | `session` object | Client |

We chose client-managed state like Anthropic/OpenAI's Messages API, but with the full session object to preserve ConnectOnion's debugging features.

### When to Use Sessions

```python
# Single request - no session needed
{"prompt": "Translate hello to Spanish"}

# Multi-turn conversation - pass session
{"prompt": "What did I ask you?", "session": {...}}

# Start fresh - omit session
{"prompt": "New conversation"}
```

**Simple rule:** Save the `session` from each response. Pass it back if you want to continue.

---

## Multimodal Input (Images & Files)

Both HTTP and WebSocket endpoints accept images and files alongside text prompts.

### Images

Pass base64 data URLs in the `images` array:

```bash
curl -X POST http://localhost:8000/input \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "What do you see in this image?",
    "images": ["data:image/png;base64,iVBORw0KGgo..."]
  }'
```

### Files

Pass files as objects with `name` and base64 `data`:

```bash
curl -X POST http://localhost:8000/input \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Summarize this document",
    "files": [
      {"name": "report.pdf", "data": "data:application/pdf;base64,JVBERi..."}
    ]
  }'
```

**How files are handled internally:** Unlike images (which are passed directly to the LLM as visual content), file data is **not** inserted into the LLM messages. Instead:

1. The file is decoded from base64 and saved to `.co/uploads/{filename}`
2. The agent receives a system reminder with the file path, prompting it to use `read_file` or other available tools to read the contents
3. The agent's tools read the file from disk

This means your agent needs tools that can read files (e.g. `read_file`, bash, or other file-reading tools) to process uploaded files.

### File Size Limits

File uploads are validated against configurable limits (default: 10MB per file, 10 files per request). Configure in `host.yaml`:

```yaml
max_file_size: 10                 # MB per file
max_files_per_request: 10         # Max files in one request
```

Or in code:

```python
host(create_agent, max_file_size=50, max_files_per_request=5)
```

When limits are exceeded, the server returns a 400 error:

```json
{"error": "File too large: video.mp4 (150.2MB, max: 10MB). Increase max_file_size in host.yaml"}
```

### Client-Side (connect)

```python
from connectonion import connect

agent = connect("0xaddress...")

# Send with images
result = agent.input("Describe this", images=["data:image/png;base64,..."])

# Send with files
result = agent.input("Summarize", files=[
    {"name": "report.pdf", "data": "data:application/pdf;base64,..."}
])
```

### Feature Parity

Images and files work identically across all connection types:

| Feature | HTTP POST /input | WebSocket /ws | Relay |
|---------|-----------------|---------------|-------|
| Text | `prompt` field | `prompt` field | `prompt` field |
| Images | `images` array | `images` array | `images` array |
| Files | `files` array | `files` array | `files` array |
| File validation | 400 error | ERROR message | ERROR message |

---

## Project Structure

When you run `host(agent)`, these files are used:

```
your-project/
├── agent.py                  # Your agent code
├── .co/                      # ConnectOnion data folder
│   ├── session_results.jsonl # Session result storage (created by host)
│   ├── logs/                 # Activity logs (existing)
│   └── sessions/             # Session YAML (full conversation history)
└── .env                      # API keys (optional)
```

**On the network:**

```
┌─────────────────────────────────────────────────────────────┐
│                        Your Agent                            │
│                      host(agent)                             │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│   HTTP Server (localhost:8000)                               │
│   ├── POST /input          ← Submit prompts                  │
│   ├── GET  /sessions/{id}  ← Fetch results                   │
│   ├── GET  /sessions       ← List sessions                   │
│   ├── GET  /health         ← Health check                    │
│   ├── GET  /info           ← Agent info                      │
│   ├── GET  /docs           ← Interactive UI                  │
│   ├── GET  /admin/logs     ← Activity logs (admin auth)      │
│   ├── GET  /admin/sessions ← Session logs (admin auth)       │
│   └── WS   /ws             ← Real-time WebSocket             │
│                                                              │
│   P2P Relay Connection                                       │
│   └── wss://oo.openonion.ai/ws/announce                      │
│                                                              │
└─────────────────────────────────────────────────────────────┘
```

---

## Session Result Storage

Results are stored locally in `.co/session_results.jsonl` (JSON Lines format):

```jsonl
{"session_id":"550e8400","prompt":"Translate hello","status":"running","created":1702234567,"expires":1702320967}
{"session_id":"550e8400","prompt":"Translate hello","status":"done","result":"Hola","created":1702234567,"expires":1702320967}
```

**Why `.co/` folder?**
- Consistent with `.co/logs/` and `.co/evals/` (existing patterns)
- Project-specific (each project has its own results)
- Already in `.gitignore`
- Easy to find (in project directory)

**Why JSON Lines?**
- Human readable (`cat session_results.jsonl`)
- Append-only (safe for multiple workers)
- Single file (easy to manage)
- Queryable (`grep "550e8400" session_results.jsonl`)

**Benefits:**
- Connection drops? Fetch result later via `GET /sessions/{session_id}`
- Client restarts? Results still there
- Debug issues? Read the file directly
- Multiple workers? Append-only = no race conditions

### TTL Expiry

Each result has an `expires` timestamp. Default: 24 hours after creation.

```python
host(agent)                     # Default: 24h TTL
host(agent, result_ttl=3600)    # 1 hour
host(agent, result_ttl=604800)  # 7 days
```

Expired results are automatically cleaned up. Running sessions are never cleaned even if expired.

### View Results

```bash
# See all results
cat .co/session_results.jsonl

# Find specific session
grep "550e8400" .co/session_results.jsonl | tail -1

# See running sessions
grep '"status":"running"' .co/session_results.jsonl

# Pretty print
cat .co/session_results.jsonl | jq .
```

---

## Authentication (Signed Requests)

For secure communication, requests can be signed with Ed25519.

### Signed Request Format

```json
{
  "payload": {
    "prompt": "Translate hello",
    "to": "0xAgentPublicKey",
    "timestamp": 1702234567
  },
  "from": "0xClientPublicKey",
  "signature": "0x..."
}
```

### How Signing Works

```python
import json
from nacl.signing import SigningKey

# Sign the payload directly
payload = {"prompt": "...", "to": "...", "timestamp": ...}
canonical = json.dumps(payload, sort_keys=True, separators=(',', ':'))
signature = signing_key.sign(canonical.encode()).signature.hex()
```

### Authentication Modes

Every request is signed, at every trust level: an unsigned request is refused
as "signed request required" before trust is consulted. The level decides
which signed identities are admitted:

| Trust Level | Admitted |
|-------------|----------|
| `open` | any signed identity |
| `careful` | admin, whitelisted and contacts; a stranger with the invite code (or payment, when `CO_PAYMENT` is set) becomes a contact |
| `strict` | admin and whitelisted only |

---

## The `trust` Parameter

Trust controls **who can access your agent**. All forms of trust use a trust agent behind the scenes.

See [Trust in ConnectOnion](../features/trust.md) for the complete trust system documentation.

### 1. Trust Level (string)

Pre-configured trust agents for common scenarios:

```python
host(agent, trust="open")      # Any signed identity (development)
host(agent, trust="careful")   # Admin, whitelisted and contacts (default)
host(agent, trust="strict")    # Admin and whitelisted only (production)
```

| Level | Behavior (every request is signed at every level) |
|-------|----------|
| `open` | Admit every signed identity |
| `careful` | Admit admin, whitelisted and contacts; a stranger is refused as "not a contact" unless they bring the invite code (or payment, when `CO_PAYMENT` is set) |
| `strict` | Admit admin and whitelisted only; no onboarding |

### 2. Trust Policy (natural language)

Express requirements in plain English - an LLM evaluates each request:

```python
host(agent, trust="""
I trust requests that:
- Come from known contacts with good history
- Have valid signatures
- Are on my whitelist OR from local network

I reject requests that:
- Come from blacklisted addresses
- Have no identity in production
""")

# Or from a file
host(agent, trust="./trust_policy.md")
```

### 3. Trust Agent (custom)

Full control with your own verification agent:

```python
guardian = Agent(
    "my_guardian",
    tools=[check_whitelist, verify_identity, check_reputation],
    system_prompt="""
        You verify requests before allowing interaction.
        Return ACCEPT or REJECT with reason.
    """
)

host(agent, trust=guardian)
```

### One place decides: `.co/host.yaml`

```yaml
# .co/host.yaml
trust: careful      # open | careful | strict
```

There is no environment variable for this, on purpose. `CONNECTONION_ENV` used
to be documented as setting trust automatically, with `development` meaning
`open`. It never actually did anything — and wiring it up would have meant a
variable sitting in someone's shell profile could open their host to everyone,
at the moment they were least likely to be reading this page.

How open a host is, is written down in a file its operator owns and can read
back. Different machines get different files; `co deploy` copies the one you
mean to the machine you mean.

---

## Trust Flow

```
Request arrives
     │
     ▼
┌─────────────────┐
│ Blacklist?      │─── Yes ──▶ REJECT (403 forbidden)
└─────────────────┘
     │ No
     ▼
┌─────────────────┐
│ Whitelist?      │─── Yes ──▶ ACCEPT (bypass trust agent)
└─────────────────┘
     │ No
     ▼
┌─────────────────┐
│ Signed request? │─── Yes ──▶ Verify signature
└─────────────────┘              │
     │ No                        ├─ Invalid ──▶ REJECT (401)
     │                           │
     ▼                           ▼
┌─────────────────────────────────────┐
│ Trust Agent evaluates request       │
│                                     │
│  - Level?  → Pre-configured agent   │
│  - Policy? → LLM interprets policy  │
│  - Agent?  → Custom agent decides   │
│                                     │
│  Input: prompt, identity, sig_valid │
│  Output: ACCEPT or REJECT           │
└─────────────────────────────────────┘
     │
     ├─ ACCEPT ──▶ Execute agent.input(prompt)
     └─ REJECT ──▶ Return 403 forbidden
```

---

## Progress Updates (Custom)

The framework provides event hooks. You decide what progress to send.

```python
from connectonion import Agent, host, after_each_tool

def send_progress(agent):
    # Your custom progress logic
    iteration = agent.current_session["iteration"]
    print(f"Progress: iteration {iteration}")
    # Or send via your own WebSocket, webhook, etc.

agent = Agent("worker", on_events=[after_each_tool(send_progress)])
host(agent)
```

Available events:
- `after_user_input` - After receiving input
- `before_llm` - Before each LLM call
- `after_llm` - After each LLM call
- `before_each_tool` - Before each tool execution
- `after_each_tool` - After each tool execution

---

## Progressive Disclosure

### Level 0: Just Works

```python
host(create_agent)
```

### Level 1: Trust Control

```python
host(create_agent, trust="strict")
```

### Level 2: Access Control

```python
host(create_agent, blacklist=["0xbad..."], whitelist=["0xgood..."])
```

### Level 3: Production Scaling

```python
host(create_agent, workers=4, port=8000)  # 4 uvicorn workers
```

Each worker is an OS process with isolated memory. Within each worker, each request calls `create_agent()` for a fresh instance.

### Level 4: Custom Trust Logic

```python
host(create_agent, trust=my_guardian_agent)
```

---

## Accessing Your Agent

### HTTP (Simple)

```python
import requests

# Single request
response = requests.post("http://localhost:8000/input", json={
    "prompt": "Translate hello to Spanish"
})
print(response.json()["result"])  # "Hola"
```

### HTTP (Multi-turn)

```python
import requests

# First request
r1 = requests.post("http://localhost:8000/input", json={
    "prompt": "My name is John"
})
session = r1.json()["session"]  # Save session

# Second request - pass session back
r2 = requests.post("http://localhost:8000/input", json={
    "prompt": "What is my name?",
    "session": session  # Continue conversation
})
print(r2.json()["result"])  # "Your name is John"
session = r2.json()["session"]  # Update session for next request
```

### WebSocket (Real-time)

```python
import websockets
import json

async with websockets.connect("ws://localhost:8000/ws") as ws:
    await ws.send(json.dumps({"type": "INPUT", "prompt": "Translate hello"}))

    while True:
        msg = json.loads(await ws.recv())
        if msg["type"] == "OUTPUT":
            print(msg["result"])
            break
        elif msg["type"] == "ERROR":
            raise RuntimeError(msg.get("message", "Unknown error"))
        else:
            print("Event:", msg)
```

### P2P Relay (From Anywhere)

```python
from connectonion import connect

translator = connect("0x3d4017c3...660c")
result = translator.input("Translate hello to Spanish")
```

---

## Development vs Production

### Development

```python
host(create_agent, reload=True, trust="open")
```

- Auto-reloads on code changes
- No authentication required

### Production

```python
host(create_agent, workers=4, trust="strict")
```

- Multiple workers for parallel requests (OS-level isolation)
- Each request calls `create_agent()` for fresh instance (request-level isolation)
- Strict authentication and limits

---

## Deployment

### Direct

```bash
python myagent.py
```

### Standard Tooling

```python
# myagent.py
from connectonion import Agent
from connectonion.network import host, create_app

def create_agent():
    return Agent("translator", tools=[translate])

# Export ASGI app for uvicorn/gunicorn
app = create_app(create_agent)

if __name__ == "__main__":
    host(create_agent)
```

```bash
# Uvicorn
uvicorn myagent:app --workers 4

# Gunicorn
gunicorn myagent:app -w 4 -k uvicorn.workers.UvicornWorker
```

All workers of a `create_app()` deployment share `.co/replay.sqlite3`, so a
captured CONNECT, v2 command, admin request, or protected HTTP request cannot
be accepted once by each process. The ledger contains only short-lived
signature digests, retained until the signed timestamp leaves the freshness
window. A locked or unwritable ledger fails closed rather than accepting a
replay; a ledger whose file was removed under a running host recreates its
schema on the next claim instead (#1403). For CONNECT, the claim happens after
Ed25519 verification but before trust policy evaluation, so replay rejection
cannot repeat policy work or mutations.

`host()` does not write this file. It runs exactly one worker (uvicorn cannot
fork an app object), so its ledger for unsealed clients is in memory. A sealed
socket — every 1.8.1 client, direct or relayed — is not held to any ledger:
its CONNECT must be signed by the identity that sealed it, and nobody else can
put a frame on it. See the sealed-channel section of
[websocket-protocol.md](websocket-protocol.md#sealed-direct-channel).

### Docker

```dockerfile
FROM python:3.11-slim
RUN pip install connectonion
COPY myagent.py .
CMD ["python", "myagent.py"]
```

```yaml
# docker-compose.yml
services:
  agent:
    build: .
    ports:
      - "8000:8000"
```

Trust comes from `.co/host.yaml` inside the image, not from the environment
block — so what a container will accept is visible in the repo, not in the
orchestrator's config.

### Reverse Proxy (Caddy)

```
# Caddyfile
agent.example.com {
    reverse_proxy localhost:8000
}
```

### systemd Service

```ini
# /etc/systemd/system/myagent.service
[Unit]
Description=My ConnectOnion Agent
After=network.target

[Service]
User=app
WorkingDirectory=/app
ExecStart=/usr/bin/python myagent.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable myagent
sudo systemctl start myagent
```

---

## API Reference

### host()

The signature and what each parameter does are under
[Function Signature](#function-signature) above. Every parameter left as
`None` takes its value from `.co/host.yaml`, then from the built-in default.

### create_app()

```python
from connectonion.network import create_app

def create_agent():
    return Agent("assistant", tools=[search])

app = create_app(
    create_agent: Callable[[], Agent],
    trust: Union[str, Agent] = "careful",
    blacklist: list = None,
    whitelist: list = None,
    result_ttl: int = 86400,
) -> ASGIApp
```

Returns ASGI app for use with uvicorn/gunicorn directly.

---

## Examples

### Minimal

```python
from connectonion import Agent, host

def create_agent():
    return Agent("helper", tools=[search])

host(create_agent)
```

### With Trust

```python
host(create_agent, trust="strict")
```

### With Access Control

```python
host(create_agent, blacklist=["0xbad..."], whitelist=["0xpartner..."])
```

### Production

```python
host(create_agent, workers=4, trust="strict", reload=False)
```

### Custom Trust Policy

```python
host(create_agent, trust="Only accept from known contacts with >10 successful tasks")
```

### Development

```python
host(create_agent, reload=True, trust="open")
```

---

## Comparison with Other Frameworks

| Framework | To Deploy |
|-----------|-----------|
| FastAPI | Learn uvicorn, ASGI, workers |
| Django | `runserver` vs gunicorn |
| LangServe | FastAPI + uvicorn |
| PydanticAI | Build everything yourself |
| **ConnectOnion** | `host(agent)` |

**We hide the complexity. You just host.**
