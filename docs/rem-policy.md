# Policy files: who each counterpart is, and what may flow to them

Status: implemented behind `co rem policy` and the night's `policy` stage (#3542). Design:
[DD-082](design-decisions/082-a-flow-is-approved-not-a-permission.md) (mechanics) and
DD-083 (design decision 083, in the repository under `docs/design-decisions/`) (why).

Nobody reads the notebook. Each counterpart is given what was chosen for them, and every time something
goes out, one row says what, to whom, who decided and why. Three things hold that:

| Thing | Where | Who writes it |
| --- | --- | --- |
| A **policy file** per counterpart | `<category>/<name>.policy.md`, beside the page | the night and the owner, each their own fields |
| The **flow record** | `.state/flows.jsonl`, append-only | code, one row per flow and per owner decision |
| The **index** | `.state/subjects.json`, compiled | code only, after every write, and before `co rem policy show` when a file changed by hand |

A counterpart ("node") is a person, an organisation, an agent, a device or a service:
`people/…`, `orgs/…`, `agents/…`, `devices/…`, `services/…`.

## Review a discovered device

Why a device becomes mine, and how an invite is checked: [DD-086](design-decisions/086-device-trust-starts-from-itself.md).

Run `co rem map devices --dry-run` to see which device pages and policies would be written,
then run `co rem map devices` to write them. The map stage of `co rem init` does the same
discovery. For example, a literal `Host mbp16` in `~/.ssh/config` or a named
`parrot.local` entry in `~/.ssh/known_hosts` can each add a row in **Devices**. Open the row
in the live reader and go to **Policy** to review the device. Choose **Mine** or **Someone else's**
there if you know whose machine it is. Use the topic controls in that same section to review what
may flow. Personal context asks first by default. Marking a device as **Mine** allows personal
context to stay on it by default. The private page and its sibling
`devices/<name>.policy.md` are linked by the same name (#3506, #3542).

Discovery reads literal Host names and ordinary named known-hosts entries. Static, unconditional
`Include` files must stay inside `~/.ssh` and use regular files without links. Hashed names,
patterns, certificate authority records, and revoked key records do not provide device evidence.
REM records names, ports, and source labels. It makes no network requests, runs no SSH directives,
and records no SSH keys, usernames, or authentication settings.

Matching requires a literal endpoint with the same port. Settings such as `Match` and proxies can
leave an alias unresolved. A registered literal IP can match a direct endpoint. A legacy registered
alias can point elsewhere, so it stays separate until there is a pinned match. If an alias is
retargeted, the new endpoint gets a separate unclaimed device. Existing policies and statuses,
including lost and revoked, stay as the owner left them.

## A complete policy file

`people/mira-osei.policy.md` (invented data):

```markdown
---
kind: person
identities:
  - {id: "mail:mira@example.com", type: email, verified: dkim}
  - {id: "whatsapp:+61400000000", type: whatsapp, verified: none, seen: "whatsapp:fixture:4"}
trust: {level: contact, set_by: owner, since: "2026-11-18T09:12:00Z"}
flow:
  never: [grades]
  open:
    - {topic: demo schedule, tags: [schedule], level: personal, evidence: f-20261118-3, at: "2026-11-19T02:10:00Z"}
  ask:
    - {topic: the Harbour contract, tags: [contract], by: orgs/harbour-university, set_by: rem, seen: "gmail:fixture:7"}
  suggest:
    - {topic: course announcements, tags: [announcement], why: Posted to the whole course., at: "2026-11-30T02:10:00Z"}
  autonomy: draft
edges:
  - {rel: member_of, to: orgs/harbour-university, verified: none, seen: "gmail:fixture:2"}
---
Mira Osei is a student in the owner's capstone course since March 2026. She already has the
demo schedule and the marking rubric. The owner asked that her grades are discussed with her only.
```

It has the same two parts as `network/trust/policies/careful.md`: fields code reads, and a body an agent
reads when it judges one message.

| Field | Meaning |
| --- | --- |
| `identities` | Addresses seen for this node. Only a `verified` one (`signed`, `dkim`, `owner`) proves a caller is this node; `none` grants nothing. |
| `trust.level` | `blocked`, `stranger`, `contact`, `whitelisted`, `admin`. In a notebook `admin` counts as `whitelisted`; an agent's admins stay in its own `admins.txt`. |
| `flow.never` | The owner's own words for what is not mentioned to this node. Matched by code, as words: a term matches a fact by tag or by a word in its title. |
| `flow.open` | Topics that flow by themselves. Each cites a row of the flow record that the owner decided. |
| `flow.ask` | Topics that ask first, and `by`: whose call it is (`me`, or a node). |
| `flow.suggest` | Topics REM thinks could flow by themselves. No flow reads them; they wait for the owner's choice. |
| `edges` | Relations to other nodes: `manages`, `acts_for`, `talks_to`, `runs_on`, `belongs_to`, `can_log_in`, `member_of`, `is`, `uses`. `me` is the owner. |
| body | The relationship, what they already know, what the owner corrected. |

A project has a policy file too, but it is a subject and not a counterpart. Its `flow.open` lists who may read the
project (`topic: people/mira-osei`), written by [`co project share`](cli/project.md#let-someone-read-a-project). An entry
counts only when its `evidence` is the last decision about sharing that project with that reader.

The notebook's own `policy.md` (at its root) holds the owner's global red lines under `never:`. They ask
first, for everyone. Its body holds rules for any question, which the Trust Agent reads
([`co trust ask`](cli/trust.md#test-a-decision-co-trust-ask)).

## Who may write which field

| Field | The owner | The night | Code |
| --- | --- | --- | --- |
| `flow.never`, a global red line | `co rem policy set NODE TOPIC --mode never` | never | keeps a line that left the file until the owner lifts it |
| `trust.level` above `contact`, `blocked` | `co rem policy set NODE --level LEVEL` | never | counts an unbacked level above `contact` as `contact` |
| `flow.open` | `co rem policy set NODE TOPIC --mode auto` | `co rem policy write NODE --open TOPIC --evidence ID`, citing the owner's row | ignores an entry whose evidence is not a flow to this node that the owner decided |
| `flow.ask` | `co rem policy set NODE TOPIC --mode ask [--by NODE]` | `co rem policy write NODE --ask TOPIC` (it only narrows) | leaves a topic the owner already chose as it is |
| `flow.suggest` | cleared by his choice | `co rem policy write NODE --open TOPIC` without `--evidence` | no flow reads it |
| body, unverified `identities` and `edges` | may edit | `co rem policy write` | records what the night adds as `verified: none` |
| a `verified` mark | `owner` | never | `signed`, `dkim` |
| `policy.md`, under `## From your answers` | may edit or remove any line | adds rules drawn from his answers | keeps a removed rule out; refuses one about money, permanent deletion, passwords or trust |
| the rest of `policy.md` | the owner, or his agent for him | never | |

The file is plain text and can be edited by hand, but it is not trusted for the three things that widen
what a counterpart gets. `compile` applies the table above and lists what it refused under **Problems**,
so a wrong file narrows what flows and says so, and never widens it.

## The flow record

`.state/flows.jsonl`, one JSON object a line, never rewritten:

| Field | Value |
| --- | --- |
| `id` | `f-<UTC date>-<n>`: what an `open` entry cites |
| `at` | ISO time, UTC |
| `flow` | `tell`, `hand`, `store`, `process`, `share` (someone may read a project); or a decision about a policy: `never`, `unnever`, `trust`, `open`, `answer`; `rule` is one the night learned |
| `what` | `[{title, page?, tags?, level?, about?}]` |
| `to`, `reached` | the nodes asked for, and everyone who can see it once it is there |
| `via` | the channel or tool it leaves by |
| `class`, `outcome` | see the next table; `allow`, `ask` or `deny` |
| `decided_by`, `rule` | `rule` (code), `agent` (the judge) or `owner`; and the line or fact that settled it |
| `approver` | on an `ask`: who answers it, `me` or a node |
| `source` | `system` (asked before it left) or `observed` (found afterwards in what a send path kept) |

The same flow asked twice is two rows.

## How a flow is classed

Code computes the class from facts; a model is asked only inside `low`, is shown only what this side wrote
down, and any failure of it is `ask`.

| Class | When | Outcome |
| --- | --- | --- |
| `denied` | the audience includes a blocked node, or a `never` line of anyone in it matches | deny |
| `high` | the topic is ask-first for someone in the audience; the fact is about a third party; a global red line matches; credentials, authority or money; a `sensitive` fact; someone in the audience is unknown, reached over an unverified relation, or a foreign or public agent; a personal fact nobody opened | ask |
| `recoverable` | everything stays on the owner's own machines and services, at a level they may hold | allow |
| `low` | public facts, or personal facts every audience node has an `open` entry for | the judge; ask if it cannot say |

The audience is a set. A person or an organisation is themselves; an agent is the people it acts for and
everyone who manages it; a device is whoever it belongs to and whoever can log in. One `never` line among
them denies.

An `ask` is an item, not a dialog: it waits in the owner's approve list (or for the node named as
`approver`), nothing is sent until it is answered, and after 24 hours it is a deny.
`co rem policy show --pending` lists what waits.

## Pushing to a person: one approval, then a ceiling

Decided 2026-12-07 ([DD-085](design-decisions/085-a-push-approval-is-a-ceiling.md), #3663). Not yet
enforced by the flow stage.

- Each night proposes at most 3 new people, nearest first, as one Task each. No more than 3 are ever
  unanswered at once.
- The owner's answer (推送 · 改一下 · 不推送) sets a **ceiling** for that recipient: the channel (`via`,
  default the agent inbox) and the highest level (`work` or `personal`). `sensitive` never flows
  automatically.
- Under the ceiling nothing asks. New topics, pages and paragraphs flow that night.
- These ask again, in that person's Task:
  - a channel change;
  - a higher level;
  - a change of role or shared project.
- Tightening is immediate.
- Each item is sent once, decided by a sha256 ledger of what was sent.

## The night

After the night has rewritten the pages of whoever had activity that day, its `policy` stage runs
(`connectonion/rem/policy_stage.py`, prompt `useful_skills/rem-policy/SKILL.md`):

1. A person, organisation, agent or device page waits when its text changed since its policy was last
   written. The first time, every page as it stands is the baseline, so only people the owner already sent
   something get a policy before they are next touched. Private pages never wait.
2. For each waiting counterpart the model reads the page, what already stands, and the rows the owner
   decided for them, and returns JSON: a body, identities and relations it saw, topics to open (citing an
   owner row), topics to suggest, topics that are someone's call.
3. Code writes. It cannot reach a `never` line, a level or a topic the owner chose; evidence that is not
   the owner's row opens nothing and the topic is kept as a suggestion.
4. Code compiles, and writes the night's report to `.state/policy-changes.json`: per counterpart, what
   now **flows by itself**, what **waits for you**, and what **waits for someone else**, plus what was
   refused and the compile's problems.

`limits.policies_per_round` (default 24) bounds a round; a turn takes 8 counterparts on the level-2 model.

## A rule in words, before you are asked

A reply REM may send by itself can stop at one thing only: nobody opened its topic for that person. Then the
[Trust Agent](cli/trust.md#test-a-decision-co-trust-ask) reads the whole reply before you do. If a rule in
`policy.md`, a principle or an earlier decision of yours covers it, it goes out through the usual ten-minute hold
with Undo, and its row in the record says `agent` and names the rule. If one says no, the reply is yours to send,
with that rule on its card. Otherwise it is your question, as before.

These are always yours: a topic marked ask-first or never, a red line, a sensitive fact, someone else's matter, a
recipient nobody knows, a reply with a file, and anything about money, permanent deletion, passwords or trust.
With no `trust_model:` in the `host.yaml` beside the notebook, nothing changes.

## What your answers teach it

An agent's `ask_user` goes to the Trust Agent first, and to the owner when no rule settles it. It reads these
rules only when `host.yaml` has [`trust_model:`](network/host-config.md#trust-agent). The agent's
record (`co approvals`) keeps what he answered. When there is a new answer, the night's `answers` stage
(`connectonion/rem/answers.py`, prompt `useful_skills/rem-answers/SKILL.md`) reads his latest 60 in one
level-2 turn:

1. The model proposes rules. An answer that says it lasts ("yes, always") is enough for one; otherwise several
   distinct answers to the same question with the same choices have to agree. A plain yes by itself applies once.
   The judge checks the question and choices again before using a generated rule. Older records without a
   choice fingerprint apply only to the original Yes/No options. A new answer to that question suspends an
   earlier rule until the evidence supports it again. The policy file stays intact.
2. Code checks each rule: it cites answers he really gave, stands nowhere yet, and is not about money, permanent
   deletion, passwords or trust.
3. Code adds it to `policy.md`:

   ```markdown
   ## From your answers
   - Mira's demo schedule may be sent to her without asking. (your answer of 2026-12-24)
   ```

It counts from then on. **Policies changed** in the reader shows new rules for a day, and
`co rem policy flows` lists each as a `rule` row. To undo one, remove its line or tell your agent to: a rule
that was taken out is not learned again from the same answers. The questions were written by agents, so their
words never become part of a rule.

The stage reads the record beside the notebook: `~/.co/approvals.jsonl` for `co ai`.

## Commands

See `co rem policy --help`. In short:

```bash
co rem policy                                   # every node: level, open, ask, suggested, never; problems
co rem policy show people/mira-osei             # one node as code reads it, and who a flow to it reaches
co rem policy show people/mira-osei --flows --owner   # rows the owner decided: the evidence an open topic cites
co rem policy show --pending                    # asks waiting, with approver and expiry

# the owner's own choice
co rem policy set people/mira-osei "project finances" --tag finance --mode auto
co rem policy set people/mira-osei "the Harbour contract" --tag contract --mode ask --by orgs/harbour-university
co rem policy set people/mira-osei grades --mode never
co rem policy set people/mira-osei --level contact

# what an agent may put down
co rem policy write people/mira-osei --body-file /tmp/mira.md --identity mail:mira@example.com --seen gmail:1
co rem policy write people/mira-osei --open "demo schedule" --tag schedule --evidence f-20261118-3
co rem policy write people/mira-osei --ask "her visa" --tag visa
```


### Checking the SQLite migration inputs

Run `co rem --root /path/to/notebook-copy policy migrate --dry-run` on a copy.
It checks that the policy file bytes and ordered flow rows survive an in-memory
SQLite export and reimport. Counts identify which open rules cite an exact
owner choice and which point to observed history or unbound evidence. It also
counts never terms carried only in the current compiled index, which a migration
must preserve or resolve before rebuilding the index. The command changes no
live decisions.

### Background expiry

The Host checks pending questions against their 24-hour deadline even when
Today is closed. This check reads policy questions and approval status without
loading Today or prepared drafts. An expired unanswered question still records
a denial and cancels its visible card. It never sends the held reply.
