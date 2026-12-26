# A flow is approved, not a permission

Status: proposed (2026-11-30), from #3542 and its design comment. Not implemented.

## The problem

The approval system answers one question: **may this caller in?** `TrustAgent.should_allow()` reads four
lists and a policy, and `_llm_decide` is shown the address and its level — never the request text, on
purpose. That is the whole of it, and it is careful.

It cannot answer the other two:

- **What does this caller get?** A person admitted as `contact` receives whatever the session happens to
  assemble. There is no per-counterpart briefing, and the reader's privacy curtain is all-or-nothing.
- **May this go out?** Nothing decides outbound direction at all. A mail, a handoff, a file on a device
  and a prompt to a model provider each leave by their own path with no common gate and no record.

One more consequence of the same gap: the model-side judge has nothing in front of it, because nothing is
written down about a counterpart beyond a level. "There is nothing in front of it" is the honest
description of `_llm_decide` today, and the fix is data, not a bigger prompt.

## Decision: three questions, one reader

The approval system becomes one reader with three named methods, each reading a named part of the same
files. Fast rules decide everything deterministic; the model sees only what this side established.

| Question | Method | Fast part (no model) | Model part |
|---|---|---|---|
| May this caller in? | `should_allow(id, request)` | the compiled index → `trust.level`, `blocked`; policy `allow/deny/onboard` | the node card: `kind`, verified `acts_for`, the body. Still never the request text |
| What does this caller get? | `briefing_for(id)` | index → node → `flow.open`, `flow.never`, privacy level, then the existing redaction | none |
| May this go out? | `should_flow(what, to, via)` | audience from `edges`; every audience node's `flow.never`; global red lines; labels on `what`; `verified`; `store_level` / `process_level` → a class | only for a `low` class: the audience's `open`, "what they know", the night's summary of `what` |

Nobody reads the notebook. Each counterpart receives a **briefing**: a finite slice built for them. The
record of what actually flowed is the source of truth; what is "open" to someone is learned from the
owner's own actions.

## The class boundary is deterministic

A model that decides which flows are low-cost can decide its own scope. So the class is computed by
code from facts, never chosen by the model:

| Class | When | Who decides |
|---|---|---|
| `recoverable` | the recipient already has the same facts with equal-or-higher sensitivity; a device that `belongs_to` the owner | code: allow, record |
| `low` | the facts are `public` or `personal`, every audience node has an `open` entry covering them, no `never` and no global red line matches | the model, reading the audience's `open` and the night's summary |
| `high` | any `never` line or global red line matches; credentials, authority, money; a `sensitive` fact; an unverified edge; a device that belongs to a client; a `foreign` agent | code: ask the owner |
| `denied` | a `never` line matches and the owner has not said otherwise for this exact topic | code: deny, record |

A red line is not a prompt. The owner's own words in `flow.never` and in the global `policy.md` are
matched by code against the fact's labels before any model is called, and no body, no claim and no
"but they said it was fine" changes that.

## The model's input, and what happens when it fails

The model part exists only for `low`. Its input is a bounded artifact, not the notebook:

- the audience nodes' `open` entries and `never` lines, as text;
- "what they know from me" for each audience node (the night's summary);
- the labels, tags and one-sentence summary of `what`;
- the last five related records from the flow record.

It never receives the counterpart's message, and what a counterpart wrote is never evidence for widening.
Timeouts, provider errors and unparseable answers all resolve to **`ask`**, not `allow`; an unavailable
judge is not an approving judge. The decision is appended to the record with `decided_by: agent`, and a
model failure is appended as `decided_by: rule, rule: judge-unavailable`.

## Who answers an `ask`

An `ask` is not a dialog in a session. It goes to the owner's Inbox as one card, with the `what`, the
audience, the class and the line that stopped it, and it expires:

- answered: the decision is recorded with `decided_by: owner` and the card is withdrawn;
- **24 hours unanswered: `deny`**, recorded as `decided_by: rule, rule: ask-expired`. A held flow that
  the owner answers two days later is a new flow with the same inputs.

Nothing about being "connected" changes who may answer. That is the same rule #2506 settled for
special-class tool calls: the requester's level decides, not whether a socket is open.

## What makes a topic `open`

An `open` entry is a learned permission, and it is only as good as its evidence:

- it must cite a **flow record row with `decided_by: owner`** (a choice the owner made, a send he wrote
  himself, an explicit line in a sentence). An entry without that citation is refused at write time;
- the night may add one only with that citation, and may not widen one;
- `open` never overrides a `never` line: the two are checked in that order, and `never` wins with no
  reconciliation;
- an `open` entry states the topic and a level, never "everything". A topic match is by the fact's tags
  and the entry's topic, both listed in the record so the match can be re-read.

## Data: one file per node, one record, one index

- **`<kind>/<slug>.policy.md`** beside the page: `identities[]` with `verified`, `trust.level` + `set_by`,
  `flow.never[]` (owner only), `flow.open[]` (evidence required), `flow.autonomy`, `edges[]`, plus
  kind-specific fields (agent `audience` / `acts_for` / `uses`, device `reach` / `store_level`, service
  `purpose` / `retention`, org `domains`).
- **`.state/flows.jsonl`**, append-only: `{id, at, flow, what[], to[], via, class, decided_by, rule,
  evidence[], source, undo}`. It replaces `direct_send.jsonl`, `approvals.json`, `consent.json` and
  `owner-actions.jsonl` as the one place that says who knows what.
- **`.state/subjects.json`**, compiled by code, never edited: identities → node, kind, level, verified,
  audience, acts_for. The four trust lists are generated from it, so a deployment without a notebook
  behaves exactly as it does today; a `blocked` entry in either place wins.

One record per flow, but one action may carry several flows (mailing a partner through a mail provider is
`tell` + `process`), and each one is recorded and checked on its own.

## Tests to write first

1. A `never` line denies whatever the body says.
2. An `open` entry whose evidence is not an owner action is refused at write time.
3. An unverified `acts_for` edge resolves to the stranger briefing.
4. A co-managed agent's audience is every manager; one manager's `never` blocks.
5. Storing on a device that `belongs_to` a client is classed as `tell`.
6. With no notebook present, `should_allow` behaves exactly as today (lists and `channel_level`).
7. `blocked` in the project list wins over `whitelisted` in the index, and the reverse.
8. A `low` flow whose judge times out is `ask`, not `allow`.
9. An `ask` unanswered for 24 hours records `deny` with `rule: ask-expired`.
10. `should_flow` called with the same `what` and audience twice appends two rows and does not dedupe.

## Open questions for the owner

- **Transitive briefing.** A tells my agent; my agent tells C. The record names A and C, but nothing says
  whether what A said may appear in C's briefing. Proposal: it may not, unless A's own `open` covers it —
  otherwise an agent becomes a laundering path for a third party's facts.
- **The night's access to `sensitive` material.** Proposal: keep today's behaviour, show it in Today as
  "what the night sent to a model", and let the owner switch the night to a local model.
- **The `service` kind.** A node with a purpose and a retention term but no reader category.

## Steps (each a PR: doc → red tests → code)

1. This design doc.
2. `should_flow` with the deterministic classes, the record and the four tests that need no model.
3. `briefing_for`, and the person page's "what they know from me".
4. The `ask` card, its expiry and its record rows.
5. Agent and device nodes, the stored edges, the compiled index and the generated lists.
6. The night maintains `open`, the policies, and backfills what the owner sent himself.

Refs #3542 #2839 #3275 #3505 #3273 #2407 #2506 · DD-078 · DD-080
