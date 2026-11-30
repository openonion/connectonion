# Nobody reads the notebook: context flows as briefings, graded by cost

Status: direction accepted (owner, 2026-11-30). The mechanics are DD-082 (proposed); the work is tracked in
#3542. Not implemented.

DD-082 says what the approval system will do. This record says **why the design has this shape**, including
the five drafts that were wrong and what the owner said about each. A later reader who wants to change the
shape should know which alternatives were already tried and what they cost.

## The owner's words

> REM 的 people 要跟 ConnectOnion 的 agent 系统进行合并……每个 contact，也就是每个 people，必须有它自己的
> 上下文流动的模型、信息传输的模型或者权限配置。这个权限配置要有 fast rules，也有一个根据 prompt 确定的
> 流动的 rule。

And, over the same day, on the drafts that followed:

> 你用了 Context over control 原则了吗？你说的都不够好
>
> 信息流向人，流向设备都不一样吧？……流向 agent 也不一样，一个设备有多个 agent
>
> 这是多对多关系的
>
> 权限表或者流动记录不应该是晚上 rem ai 维护吗
>
> 设备有的是 ssh 连接的，又不是 agent 连接的

## The decision

REM should dare to pass context on for the owner: the right slice to the right person, agent or machine,
before being asked. Afterwards the owner sees who knows what. He is asked beforehand only in a few cases.

1. **Briefings, not access.** Nobody reads the notebook. Each counterpart receives a finite slice built for
   them, so there is nothing to over-read.
2. **Grade by the cost of being wrong, not by who it is.** Recoverable: do it. Not recoverable but cheap: do
   it and report. Not recoverable and expensive: ask first.
3. **The record comes before the rules.** What actually flowed is the source of truth; what is open to
   someone is learned from what the owner himself did.
4. **The night maintains it.** Policies, edges and "what they know" are written by the nightly tidy into
   local files the owner can open: one `<category>/<slug>.policy.md` beside each page, which the reader
   shows as a Policy section on that page. It is a file of its own so the night can rewrite the page
   without touching the owner's `never` lines. (Earlier drafts called it the flow file, `.flow.md`; the
   owner's word, and the one `co trust` already uses, is policy.)
5. **Only red lines are deterministic.** Everything else is judged by an agent that has the context.
6. **The audience is a set.** A flow reaches everyone who can see that context.
7. **The interface is a sentence.** There is no settings page.
8. **Three primitives:** nodes (person, organisation, agent, device), edges between them, and one flow record.

## How we got here: five drafts that were wrong

### 1. A permission table

The first draft took the trust policy format literally and gave every person one: fast rules as a
ceiling, a prompt rule that could only narrow, deny first, "ask" as the default, an approval card for every
widening, and a signed handshake before an identity received anything.

It was coherent and it was the wrong system. Every one of those choices puts control before context, and
this product's stated principle is the reverse (DD-076; DD-078: trust starts from cost). A system built that
way asks constantly, so the owner either stops reading the questions or stops using it. The owner's reply
was one line: had the principle been applied at all.

What changed: the question for each flow became *what does it cost if this is wrong, and can it be put
right*, and the deterministic part shrank to the red lines. The policy stopped being a table of what a
counterpart may access and became a recipe for what to tell them.

### 2. Classifying by who receives it

The second draft still sorted flows by the kind of counterpart. The owner pointed out that a flow to a
person, to a device and to an agent are different things, and that one device runs several agents.

What changed: four kinds of flow, sorted by what happens to the information, not by who gets it.

| Flow | To | Can it be taken back? |
|---|---|---|
| tell | a person or organisation | no |
| hand to an agent | an agent's context: it can act on it and repeat it | no |
| store | a device | yes, if the machine is only the owner's |
| process | a service | partly |

A device is a boundary for storage, not for access: data on a machine is not thereby available to every
agent on it.

### 3. A tree

The data model had each agent owned by one person and each device under one agent. Relations here are
many-to-many: a team's agent acts for several people, an agent runs on several machines, a mailbox or a
group stands for several people, a person belongs to several organisations.

What changed: nodes are flat and edges are stored separately, each one revocable on its own. With
many-to-many edges the audience of a flow is a set, and one rule covers every case: **a flow reaches
everyone who can see that context**; any one of their red lines applies, and what is open is what is open
to all of them. "An agent's context must not exceed its least-trusted listener" is a special case of it.
An agent that serves several people in isolated sessions is briefed per caller and needs no intersection;
one that several people manage, or that sits in a group, is briefed for all of them.

### 4. Derive, do not store

Measured on the owner's notebook: 1,359 people and 74 organisations against 11 lines in the trust contact
list. From that the third draft concluded that a file per counterpart could not be maintained and that a
policy should be computed at the moment of each flow. That conclusion was filed as #3544.

The premise was that a person maintains the files. The night already rewrites the pages of whoever had
activity that day; it can write that counterpart's policy in the same pass. Written is better than
derived for three reasons: a decision reads a file instead of calling a model; the owner can open the file
and sees each night's change; and only the people touched that day are updated.

Letting the night write it needs one guard. The night reads what other people wrote, so every learned
"open" entry must cite a flow-record row that is the **owner's own action** (he sent it, or he approved
it), and code checks the citation. What a counterpart wrote is context, never grounds for widening.

Only one part cannot be left to the night: what the system itself sent is written by code at that moment.
The largest part of the record is the opposite case, and only the night can supply it: what the owner told
people himself, in his own mail and chats.

### 5. Devices under agents

To avoid one more category the fourth draft folded devices into agents: a device as the place an agent
runs. Many devices have no agent at all: a server reached by SSH (`co server` registers a name and an SSH
target), a paired phone, a NAS. Data reaches them by `co deploy --to` or `rsync`, with no agent involved.
And a machine the owner can log in to is not always his.

What changed: agents and devices are separate categories joined by an optional *runs on* edge, and a device
has its own *belongs to* edge. Storing data on a machine is telling everyone who can log in to it, so
deploying to a client's server is a *tell* judged by that client's policy, not a *store*.

## Alternatives considered

| Direction | Strength | Why it is not the base |
|---|---|---|
| A. A permission table per counterpart, checked before every flow | familiar, deterministic | control first; it asks constantly; hand-kept audience lists were little used in the social products that offered them |
| B. Labels that propagate with the data, checked on a lattice | the strongest answer to prompt injection | labels spread: one sensitive read marks the whole context and the agent can send nothing; it cannot express what suits a relationship |
| C. Briefings plus a flow record | context first; the least new structure; the interface is "what do they know" | judgement errs, so it needs a deterministic backstop |

Chosen: **C as the body, B only at the red lines, A only as a generated index** so the Host's admission
check stays a file lookup.

## Precedents consulted

- **Contextual integrity** (Nissenbaum): a flow is appropriate or not by sender, recipient, **subject**,
  information type and transmission condition. We had left out the subject; a third party's private matter
  is a red line whoever the recipient is.
- **Lattice models** (Bell-LaPadula, Biba): no flow from high to low; untrusted input must not drive a
  privileged action. Kept at the red lines only.
- **Decentralised information flow control** (Myers and Liskov): only the owner of a label declassifies.
  Here: only the owner writes a red line or lifts one.
- **Flow control for model agents**: [FIDES](https://arxiv.org/pdf/2505.23643) checks labels
  deterministically before each tool call and keeps the model out of the decision; CaMeL quarantines the
  model that reads untrusted text; the
  ["lethal trifecta"](https://simonwillison.net/2025/jun/16/the-lethal-trifecta/) (private data, untrusted
  content, an outward channel) is cut by removing a leg, not by a better prompt. This is why the class of a
  flow is computed by code and a model judges only inside the low-cost class (DD-082).
- **Permission engines**: an explicit deny wins and a boundary caps what any grant can add. Kept as "a
  `never` line beats an `open` entry, with no reconciliation".
- **Identity binding**: a master key signs each device (Matrix cross-signing). Here an address counts as
  someone's for a high-cost flow only when verified; unverified, it is a stranger, not a blocked caller.
- **Interfaces**: per-post audience selection at the moment of sharing; "allow once / always" answers that
  teach the system; "view as" another person; a per-application record of what was accessed. We found
  commentary, not measurement, on why hand-kept audience lists failed, so that point is a shared opinion
  in the industry and not a result.

Not taken: full label propagation (direction B), attenuating tokens for agent-to-agent hand-on (a possible
later step), and operating-system isolation between the owner's own agents (required only for an agent
that belongs to someone else).

## The prices we accept

| Choice | Price |
|---|---|
| Low-cost flows happen first and are reported after | some will be wrong, and what was said cannot be unsaid; a correction only changes the future |
| A model judges inside the low-cost class | injected text can still steer a low-cost flow |
| The night writes the policies | a wrong inference stands until the owner notices it |
| Ordinary relations stay derived from page text | derived edges sometimes connect the wrong things; a high-cost flow relies only on verified ones |
| The owner's own private agents receive everything | the private agent has the largest exposure once it reads untrusted content |
| Widening follows the owner's behaviour without a card, except into the high-cost class | this narrows the 2026-11-29 rule in #3275 ("AI proposes, the owner approves"); the owner agreed on 2026-11-30 |

## Still open

- Whether the Host isolates sessions, memory and logs between callers today. "A briefing per caller"
  depends on it and it has not been checked.
- Whether the night's processing sends sensitive pages to a cloud model today, and what the default
  should be.
- Whether a *service* is a node of its own.
- Whether what one person told the owner's agent may appear in another's briefing (DD-082 proposes no).
- How the per-identity grants of #2407 (what a caller may *do*) share the node file with what they may
  *receive*.

## Related

DD-076 (context over control in investigation), DD-078 (trust starts from cost), DD-080 (a contact fact is
the person's own or unknown), DD-081 (a source is a command), DD-082 (a flow is approved, not a
permission). Issues: #3542 (the design), #2838 #2839 #2840 (privacy by cost, subjects, view as), #3273
(fleet), #2407 #2401 (grants).
