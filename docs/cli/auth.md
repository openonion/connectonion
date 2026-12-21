# ConnectOnion Auth (co auth)

One-time setup for managed models — no provider keys needed.

## Quick Start

```bash
# Authenticate with OpenOnion (required first)
co auth

# Optional: Connect Gmail, Drive, Calendar and YouTube
co auth google
```

What `co auth` does:
- Authenticates your agent and saves a secure token
- Signs in as your global identity (`~/.co/keys/`) and saves the token to
  `~/.co/keys.env` as `OPENONION_API_KEY`, with `IS_EMAIL_ACTIVE=true`
- Writes one file only. A project `.env` is never touched unless you select it
  with `--env-file` before the command (see [For one project](#for-one-project))

`co auth login` is the same as bare `co auth`.

Check or undo it without signing in:

```bash
co auth status    # identity, token present or missing, Google/Microsoft/Feishu/Lark connections
co auth logout    # asks, then removes OPENONION_API_KEY; the keypair stays
```

- `co auth status` only reads. It never creates a keypair, never writes
  `keys.env` and makes no network call. On a fresh machine it says
  "Not signed in" and names `co auth login`. Balance and deployments need a
  signed request, so they stay with `co status`.
- `co auth logout` never deletes `~/.co/keys/`: the keypair *is* the account,
  so the next `co auth login` returns you to the same address and balance.
- Any other word (`co auth foo`) exits 2 and lists the valid ones. It used to
  fall through to sign-in.

What `co auth google` does:
- Starts with every optional permission unchecked. Move with the arrow keys, toggle with Space and continue with Enter. An empty selection exits without connecting.
- Requests email and basic profile for identification when you connect.
- Opens browser for OAuth authorization
- Saves credentials locally, in `~/.co/keys.env` (or the file `--env-file` selects)
- Requires explicit `--scopes` in scripts, for example `co auth google --scopes gmail.readonly,calendar.readonly`.
- A successful connection replaces the Google grant in the selected environment. Choose every permission you want to keep. Cancelling preserves the existing connection.
- See [Google Integration](../integrations/google.md) for details

## Use Managed Models (co/ prefix)

```python
from connectonion import llm_do

response = llm_do("Hello", model="co/gpt-5")
```

Works across providers:
- Paid, once the account has credits: `co/gpt-5`, `co/o4-mini`, `co/claude-sonnet-4`
- `co/gemini-3.8-flash` (default), `co/llama` (free), `co/gemma` (free), `co/gemini-3.7-flash` (rollback), `co/gemini-3.6-flash`, `co/gemini-3.5-flash`, `co/gemini-2.5-pro`, `co/gemini-2.5-flash`

## Troubleshooting

- Missing token? Run `co auth` again
- Network issue? Try again or check your connection
- Global vs project: `co auth` always uses `~/.co` unless you pass `--env-file`
  before the command. Changing directory does not change the account.

## For one project

To keep a project's credentials in its own `.env`, select that file before the
command, and select it again for every command that should use it:

```bash
co --env-file ./.env auth google
co --env-file ./.env gmail inbox
```

The selected file replaces `~/.co/keys.env` for that command rather than adding
to it. If the `.env` sits next to a `.co/` that holds a keypair (from
`co init ./`), that keypair signs in; otherwise the global identity does. See
[Environment selection](environment.md).
