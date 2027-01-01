# Finding your other machines by email

Each computer that runs ConnectOnion has its own agent address. When those
computers can read the same mailbox, `co node` uses that mailbox as a shared
list: one machine sends a signed report, the others read it.

The report never includes the private key, the recovery phrase, or API
tokens. `project_dir` is the project folder's name, not a full home path. A
relay URL in `host.yaml` is reported only as `configured` or `off`.

## Announce this machine

```sh
co node report
co node announce --dry-run
co node announce
co node announce --to you@example.com --mailbox gmail
```

`co node report` prints the report. `co node announce` emails it to your own
address. `--dry-run` prints it and sends nothing. `--mailbox` is `auto`
(OpenOnion mail when this account is signed in, otherwise Gmail, otherwise
Outlook), `openonion`, `gmail`, or `outlook`.

The subject is `[CO-NODE] <hostname> (<short address>)`. The body is a short
summary plus a JSON block. The Ed25519 signature covers that block and is
made with this machine's agent key.

To send the same report at the end of `co init` or `co setup`, set
`CO_NODE_ANNOUNCE=1`. Nothing is sent unless that is set and
`AGENT_EMAIL` plus `OPENONION_API_KEY` are already configured.

## Discover the others

```sh
co node discover
co node discover --mailbox gmail
co node discover --accept-opt-in 0x3f5a...c9e1
```

Discovery reads `[CO-NODE]` messages, checks the signature against the
address inside the report, and writes what verified:

| Result | What happened |
|---|---|
| (not listed) | the message is not a `[CO-NODE]` report |
| rejected | it claims to be one, and the block or the signature is wrong |
| contact | the signature verifies. The address is added to `contacts.txt` and `.co/nodes.json` |
| whitelist | the signature verifies and a second proof below also holds |

A rejected report is not added to either list. A blocked address stays
blocked. This machine's own address is recorded and not added to the lists.

### Whitelist needs a second proof

The `From:` header is never that proof. Someone else can set it to your
address. Whitelist happens only when the signature is valid and one of
these is also true:

- The same signed report is in Sent Items of the mailbox you read. That is
  this account's own copy, not a claim in the message body.
- The report's `owner_proof` is the SHA-256 of the shared secret. Put the
  same phrase in `.co/node_secret` on each machine, or in `CO_NODE_SECRET`.
  It must be at least 8 characters. `co node announce --prove` sends the
  hash. The phrase is not in the email. Anyone who can read the mail can
  guess a weak phrase, so use a long one.
- You name the address yourself: `--accept-opt-in`, repeated for each
  address, or one address per line in `.co/node_opt_in.txt`.

`opt_in: true` inside the email only means that node is asking. It does not
whitelist them. A later report can refresh hostname and tools in
`nodes.json`. It does not remove an address from `whitelist.txt`.
