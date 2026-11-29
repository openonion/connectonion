# tool_approval

Ask the user before a tool call that can change something, and remember the
answer for as long as the answer should last.

## Modes

The plugin is the same in every mode; what moves is the gate.

| mode | behaviour |
|---|---|
| `read-only` | every effectful unpermitted live-IO call asks an authenticated user |
| `auto` | deterministic Auto allows by default and names what it holds back: workspace reads and edits, focused verification and ordinary shell commands run; reads outside the workspace, code it cannot read, network, sending, deleting, credentials and writes outside the workspace ask or deny |
| `full-access` | explicit, bounded Host approval bypass — see `useful_plugins/full_access` |

Mode changes arrive over the WebSocket, so a client can move between them
mid-session without restarting the agent. Every authenticated participant uses
the same selected mode; admin control-plane authority is separate.

## Scope of an approval

An approval can be granted **once** or **for the session**. Session-scoped
approvals are held in the session's permission state, which is why a skill's
temporary grants are snapshotted and restored around the skill rather than
merged into it — a permission the user gave for one turn must not survive
into the next.

## Classification boundary

The Auto policy allows by default and names what it holds back: workspace
reads and edits, focused test/lint/build commands, and ordinary shell commands
proceed. Unknown tools ask; so do reads outside the workspace (or of a path
built from `$VAR`/`$(...)`), commands that run a program the policy cannot read
(`bash`, `python`, `awk`, `sed`, SQL clients, `make`/`npm`/`cargo` outside a
verification run), installing a package, external network, sending and
deleting. Credential access (including key material such as `.ssh/`,
`.co/keys/`, `*.pem`, even inside the workspace), control-file writes, and
writes outside the workspace are denied. In a chat-channel turn an unnamed
command asks rather than running by default. An Auto `ask` cannot be
overridden by a broad template, config, or skill rule; only a prior human
session grant can reuse it.

The co ai `codex` and `claude_code` wrappers receive explicit grants only inside
the outer LLM-loop session because their inner runtimes own action approval.
That scope applies to CLI and hosted co-ai sessions, but the grants never enter
the shared remote-EXEC whitelist. Provider-private values are translated only
at the Codex or Claude Code adapter boundary.
