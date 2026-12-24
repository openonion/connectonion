# co trust

Manage who can call one agent. With no flags, commands use the project's `.co`
(found from the current directory, including project subdirectories).
`co trust` alone lists that agent's trust lists.

Every subcommand accepts the same target options after its name:

| Option | Target |
| --- | --- |
| `--co-dir <directory>` | The directory containing the Host's trust lists; use the exact directory printed by the Host |
| `--global`, `-g` | Your global identity: `~/.co`, used by `co ai` and `co handoff` |

`--global` is shorthand for `--co-dir ~/.co`. If `AGENT_CONFIG_PATH` selects
another global identity directory, `--global` follows it. Choose one target
option; combining `--global` with `--co-dir` is a usage error. Relative paths
and `~` are supported. Quote paths containing spaces.

## Commands

Replace `<address>` with the full `0x` address shown by `list`.

| Command | Effect | Example targeting the global identity |
| --- | --- | --- |
| `list` | Show admins, whitelist, handoffs, contacts and blocked addresses | `co trust list --global` |
| `level <address>` | Show current trust and file paths | `co trust level <address> --global` |
| `ask "<question>"` | Test what the Trust Agent answers: yes, no or ask. Changes nothing | `co trust ask "May I send Mira the demo schedule?" --global` |
| `add <address>` | Add a contact | `co trust add <address> --global` |
| `add <address> -w` | Add to the whitelist | `co trust add <address> -w --global` |
| `remove <address>` | Remove contact and whitelist membership | `co trust remove <address> --global` |
| `block <address>` | Deny access, with optional `--reason` | `co trust block <address> --reason spam --global` |
| `unblock <address>` | Remove the block; other memberships and Host policy decide access | `co trust unblock <address> --global` |
| `admin add <address>` | Grant admin access | `co trust admin add <address> --global` |
| `admin remove <address>` | Remove an added admin (the identity's own address remains admin) | `co trust admin remove <address> --global` |

For a Host with its own identity directory, use that same target throughout:

```sh
co trust list --co-dir /srv/agent/.co
co trust block <address> --co-dir /srv/agent/.co
co trust level <address> --co-dir /srv/agent/.co
co trust unblock <address> --co-dir /srv/agent/.co
```

The next-action tips from `level` retain your selected directory. `remove`
leaves blocks and admins unchanged. Removing a contact or whitelist entry does
not deny strangers under an open policy; use `block` to deny access.
A removed or blocked requester who is connected is cut off within about a
second, or on their next message if that comes first: the Host closes their
session and asks running work to stop cooperatively. For a requester who has
disconnected, the Host re-checks trust before every tool or model step of their
turn and stops it there. A step already
running finishes first. Every edit (`add`, `remove`, `block`, `unblock`,
`admin add/remove`) prints `Updated: <file>` for each list it wrote, and
`level` prints the files it read.

## Test a decision: `co trust ask`

On a Host, an agent's `ask_user` goes to the Trust Agent first, and to you only
when your rules don't settle it ([design](https://github.com/openonion/connectonion/issues/4163)).
`co trust ask` gives the same verdict for a question you type. It asks no person
and does nothing.

```console
$ co trust ask "May I send Mira the demo schedule?" --global
yes  people/mira-osei.policy.md: "demo schedule: flows by itself, the owner chose that"

$ co trust ask "May I tell Mira Osei her grades?" --global
no  the owner said never to people/mira-osei: grades

$ co trust ask "May I renew the domain for $18?" --global
ask  always the owner's to answer: it is about money
```

| Option | Effect |
| --- | --- |
| `--option <answer>` | An answer to choose from; repeat it for each. Default: Yes and No |
| `--who <address>` | Judge it as a request from this address instead of from your own agent |
| `--json` | Print `says`, `outcome`, `answer`, `basis` and `by` |

The exit code is 0 for yes or a chosen option, 1 for no and 3 for ask.

How it judges, in this order:

1. **Fast rules, by code.** A blocked address or a stranger gets no. Money,
   permanent deletion, passwords and changes of trust always go to you. A
   "never" line about the person the question names is a no. A request from
   another admin is a yes. Your own agent never gets that yes, although its
   address counts as an admin.
2. **What you decided, by a model.** It reads your own trust policy (a file
   named by `trust:`), `policy.md` in the REM notebook and the policy files of
   the people and places the question names. Then your Principles, and the past
   Decisions closest to the question. It must quote the rule it goes by, and the
   quote is checked against those. The pages of whoever the question names are
   shown as background: other people's words may stand there, so a quote from
   them is never a rule. The model is `trust_model:` in
   [host.yaml](../network/host-config.md#trust-agent), else `model:`.
3. **You.** Also when nothing you decided bears on it, no model is set, or the
   model fails or takes longer than 60 seconds.

What you answer yourself is not lost: at night REM reads your answers and writes
the lasting ones as rules into `policy.md`
([how](../rem-policy.md#what-your-answers-teach-it)).
