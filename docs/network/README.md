# Multi-Agent Networking

Connect and collaborate between agents with automatic reliability and recovery.

## Core Concepts

- [host.md](host.md) - Make agents network-accessible with `host()`
- [http-routes.md](http-routes.md) - Publish public, contacts, and admin HTTP resources
- [connect.md](connect.md) - Connect to remote agents with `connect()`
- [remote-call.md](remote-call.md) - Run a remote agent's tools directly with `remote.call()`, gated by the host.yaml whitelist
- [io.md](io.md) - Stream events and communicate with clients
- [session-reconnect.md](session-reconnect.md) - WebSocket reconnection and session recovery
- [control-center.md](control-center.md) - Build the full Web Control Center and wire its buttons to Chat
- [control-center-page.md](control-center-page.md) - The Control Center page: `.co/control_center.html` and the starter

## Key Features

### 🔄 Automatic Connection Recovery
- WebSocket failures automatically fall back to HTTP polling
- Page refresh doesn't lose your work
- Results recoverable for 24 hours

### 💓 Built-in Keep-Alive
- Server sends PING every 30 seconds
- Client automatically responds with PONG
- Dead connections detected within 60 seconds

### ⏱️ Extended Timeout
- Default 10-minute timeout for long-running tasks
- Configurable per request
- Works even if agent takes hours (via polling)

### 📦 Session Persistence
- Results stored server-side for 24 hours
- Session ID automatically managed
- localStorage (browser) survives page refreshes

## Access

- [who-may-do-what.md](who-may-do-what.md) - One access policy for web callers and WhatsApp senders
- [co-node.md](co-node.md) - Find your other machines by a signed `[CO-NODE]` email

## Protocol Specifications

- [protocol/agent-relay-protocol.md](protocol/agent-relay-protocol.md) - Agent relay protocol spec
- [protocol/announce-message.md](protocol/announce-message.md) - Service announcement protocol
