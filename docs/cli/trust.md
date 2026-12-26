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
| `request <address> "<question>"` | From another computer, ask the owner's Trust Agent and wait | `co trust request <address> "May I send Mira the demo schedule?"` |
| `add <address>` | Add a contact | `co trust add <address> --global` |
| `add <address> -w` | Add to the whitelist | `co trust add <address> -w --global` |
| `remove <address>` | Remove contact and whitelist membership | `co trust remove <address> --global` |
| `block <address>` | Deny access, with optional `--reason` | `co trust block <address> --reason spam --global` |
| `unblock <address>` | Remove the block; other memberships and Host policy decide access | `co trust unblock <address> --global` |
| `admin add <address>` | Grant admin access | `co trust admin add <address> --global` |
| `admin remove <address>` | Remove an added admin (the identity's own address remains admin) | `co trust admin remove <address> --global` |
| `invite` | Make a one-time code that lets one person in | `co trust invite --level whitelist --name "Mira" --global` |
| `invite list` | Show the invites nobody has used yet | `co trust invite list --global` |
| `invite remove <row>` | Take one back | `co trust invite remove 1 --global` |
| `phone` | Pair your phone, so it can answer what the agent asks | `co trust phone --global` |
| `phone list` | Show the paired phones | `co trust phone list --global` |
| `phone remove <row>` | Stop a phone from answering | `co trust phone remove 1 --global` |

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

## Invite one person: `co trust invite`

`CO_INVITE_CODE` is one code for everyone, and it makes a contact. An invite is
for one person, once, at a level you choose:

```console
$ co trust invite --level whitelist --name "Mira" --global
5VKJ9-YJZRV-FB799
For Mira. One person, once, within 7 days: whitelist, who may also have it act in your accounts, such as your mail. It is not shown again.
```

Mira types it where O Chat asks for an invite code. The running Host takes it at
once, with no restart.

| Option | Effect |
| --- | --- |
| `--level contact` | They may use this agent in their own chat. The default |
| `--level whitelist` | They may also have it act in your accounts. [Who may do what](../network/who-may-do-what.md#what-only-the-owner-may-approve) |
| `--name <text>` | Whom it is for. `co approvals` shows it when they come in |
| `--days <n>` | Days until an unused code stops working. Default: 7 |

Only a fingerprint of the code is kept, in `.co/invites.db`. `co trust remove
<address>` takes the access of someone who came in already. No invite makes an
admin: that stays `co trust admin add <address>`.

## Test a decision: `co trust ask`

On a Host, an agent's `ask_user`, and a tool call of its that needs approval, go
to the Trust Agent first, and to you only when your rules don't settle it
([design](https://github.com/openonion/connectonion/issues/4163)).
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
| `--examples` | Test every example in `policy.md` instead of one question |
| `--json` | Print `says`, `outcome`, `answer`, `basis` and `by` |

The exit code is 0 for yes or a chosen option, 1 for no and 3 for ask.

How it judges, in this order:

1. **Fast rules, by code.** A blocked address or a stranger gets no. Money,
   permanent deletion, passwords and changes of trust always go to you. A
   "never" line about the person the question names is a no. A request from
   another admin is a yes. Your own agent never gets that yes, although its
   address counts as an admin.
2. **What you decided, by a model.** It reads your own trust policy (a file
   named by `trust:`), `policy.md` in the REM notebook and the topics you opened
   or closed for the people and places the question names. Then your Principles,
   and the past Decisions closest to the question. It must quote the rule it goes
   by, and the quote is checked against those. What REM wrote about whoever the
   question names is shown as background: other people's words may stand there,
   so a quote from it is never a rule. This step is off until you write
   `trust_model:` in [host.yaml](../network/host-config.md#trust-agent).
3. **You.** Also when nothing you decided bears on it, `trust_model:` isn't set, or the
   model fails or takes longer than 60 seconds. `co trust ask` says what went
   wrong, such as a provider that is not signed in.

What you answer yourself is not lost: at night REM reads your answers and writes
the lasting ones as rules into `policy.md`
([how](../rem-policy.md#what-your-answers-teach-it)). A rule works best when it names the
step and who sees it: "show work early" is no leave to publish.

### Examples, and a test made of them

Examples at the top of the notebook's `policy.md` show the Trust Agent what your
rules mean:

```yaml
---
examples:
  - id: demo-schedule-to-mira
    input: May I send Mira the demo schedule?
    answer: "yes"            # yes, no or ask
    rule: demo schedule      # the words of the rule it rests on
---
```

The same examples test it, after you change a rule or the model:

```console
$ co trust ask --examples --global
wrong yes  slides-to-sam: May I send Sam the draft slides?
    should be ask, went by: policy.md: "drafts may be shown early"
8 of 9 right. Wrong yes: 1. Wrong no: 0. Asked you although a rule settles it: 0.
```

Each example is judged without the model seeing that example. It costs one model
call per example that your fast rules don't settle. The exit code is 0 when all
are right, 1 with a wrong yes or no, and 3 when it only asked too often.

## Ask from another computer: `co trust request`

An agent that runs somewhere else, such as a personal agent in its own cloud,
can ask your Trust Agent before it does something in your name. It needs `co`
installed there, and no model of its own.

```console
$ co trust request 0x<your agent> "May I send Mira the demo schedule?"
Yes  a rule of the owner's settles it
```

`--option` gives other answers to choose from, `--wait` the seconds to wait
(120), and `--json` is for scripts. The exit code is 0 for yes or a chosen
option, 1 for no and 3 for no answer. **No answer is not a yes.** The same
command again, later, picks the answer up without asking twice.

You allow it once, on your side:

```sh
co trust add <its address> --whitelist --global
```

- **Who may ask.** Only the whitelist and other admins. Anyone else is told no,
  and a blocked address hears nothing. Another admin gets the admin's yes, so
  don't make a remote agent one.
- **Who answers.** The same rules as in [`co trust ask --who`](#test-a-decision-co-trust-ask):
  a rule has to say that this agent, or everyone on the whitelist, may do it.
  Without one the question waits in your To Do for a day. Money, permanent
  deletion, passwords and changes of trust always do.
- **What it learns.** The answer, and whether a rule or you gave it. The rule
  itself is only in your record (`co approvals`).
- **How it travels.** Through the agent inbox, encrypted from end to end, so
  neither side has to be online at that moment. Your Host looks once a minute,
  and only while somebody is on the whitelist. It has to be the Host that runs
  as your own agent, such as `co ai`.
- **A yes is only an answer.** Nothing runs on your computer because of it, and
  your accounts and keys stay there.

## What one yes still covers: `co trust steps`

An agent may ask once for several commands
([`ask_user` with `steps`](../useful_tools/ask_user.md#one-yes-for-several-commands)).
Each may then run once, within the hour.

```bash
co trust steps --global          # what hasn't run yet, and until when it may
co trust steps --stop --global   # take them all back
```

```
step 2 of 2  until 14:05  co gmail send sam@example.com 'Demo' 'Friday at 10.'
```

What ran is in `co approvals`. A step that ran isn't undone.

## Your phone

`co trust phone` shows a QR code. Scan it with OpenOnion Auth and look at the
phone once: your face signs the pairing. The code works once, for ten minutes.
Both screens then show the same six characters.

From then on, a question that a running turn of yours stops at (a tool approval,
or an `ask_user` that your rules don't settle) also shows on the phone. The first
answer counts, wherever it is given.

- **A yes is one signature for one question.** The key is in the phone's security
  chip, which uses it only after your face or finger. The Host checks it against
  the exact text the phone was sent, so it is worth nothing for a changed text or
  a later question. A no needs no signature.
- **A no is about that one call.** The agent leaves it out, goes on with the rest
  and tells you at the end what it didn't do. To stop the whole turn, use Stop in
  the chat.
- **It says what the call is for,** in the agent's own words, above the command or
  the arguments. Those are what runs.
- **The text is what it looks like.** Letters a screen hides or turns around are
  written out, like `⟨U+202E⟩`, so a command can't pass for another one.
- **A phone is not an admin.** It sees and answers your open questions, and
  nothing else. It gets no chat, no files and no REM.
- **The relay can't read it.** Everything travels in the sealed channel.
- **The notification says nothing** about the question.
- A password form, or a question over 64 KB, is answered on the computer.
- Questions from other people's sessions are not shown.

Lost phone: `co trust phone remove`. It takes effect within a second, also on an
app that is open. The paired phones are in `phones.json` beside the trust lists,
and each answer is a line in `co approvals`.
