---
name: rem-abstract
description: Lift the notebook one layer — settled questions out of what happened, and recurring reasons out of settled questions. Reads pages, never sources, so it loads no source Skill.
---

# Abstract the layer above

Your input is **pages the notebook already holds**, never raw messages. If you
find yourself wanting the original mail or session, stop: that material belongs
to `rem-investigate`.

Three lifts, and they run in order: decisions, knowledge, principles. `principles` cannot be written until
`decisions` exist.

## Lift one: decisions, out of what happened

A page in `decisions/` records **one question that got settled** — not one pull
request, not one thread, not one meeting.

The test for whether something is a decision at all:

> **Was an alternative rejected?**

"Fixed a typo" has no rejected alternative and is not a decision. "Used a
launchd interval tick rather than a calendar trigger" has one, and a reason.
Expect to discard most of what you read.

**An approval alone is not a decision** ("OK", "好", "go ahead"): it is
`not-a-decision`. It is one only when it changes a standing default: from now on
this kind of thing needs no asking, or a way of working becomes the rule. The
default it replaced is the rejected alternative; the page must still say why.

Both must be on the pages you were given. A person's `## History` line is a
dated log entry; its packet item carries `page_context`, the rest of that
person's page, where the replaced option and the reason usually sit. Read it
before giving a History line `not-a-decision`. **If the page would have to say that
the alternative or the reason is unknown or inferred, the verdict is
`not-a-decision`**: do not write the page. Review refuses one that says so.

Every offered captured line starts with a short ID in brackets, such as
`[d0123456789ab]`. Account for each line: either quote it in a decision page,
or give its verdict in your final message. One verdict per line, on its own line:

```text
VERDICT d0123456789ab not-a-decision
VERDICT dabcdef012345 merged decisions/storage.md
```

`not-a-decision` means no alternative was rejected, or the pages do not say
which alternative or why. `merged` means this line
belongs to the same settled question as another line; name the decision page
you wrote or updated this round. That page must pass review. These verdicts
finish the line without another attempt. A missing verdict leaves it for retry.
Use only IDs supplied in this packet; keep the IDs out of the notebook pages.
Also put the verdict lines in `report.md` at the path named by the task.
Repeat the verdict lines in your final message; a link to the report alone is not a verdict.

Copy the owner’s verbatim words into the body, immediately followed by its `[n]`.
Keep the quote and its citation on the same line, before `## Sources`.
Copy the quote exactly as captured in the supplied `## Decisions` or
`## Key decisions`, a person's `## History`, where choices made by mail and
chat land (most History lines are `not-a-decision`), or a `## Stated rules`
line; preserve its original
source ID when renumbering citations.
Under `## Sources`, define each `[n]` with its original source ID, and end every
line with the page you read it on; a line without it is unfinished:
`- [n] <source ID> — originating page: <path>`. That section holds source definitions; the
owner’s quoted choice belongs beside the decision in the body.

The entry key is the question, so **several artifacts collapse into one page**,
and a later reversal **edits that page** rather than opening a second:

```markdown
# Where the notebook is stored: Markdown or SQLite

Markdown. Chosen 2026-09-02 for portability; the user corrected the reason to
inspectability on 2026-09-07 and kept the choice:
“Use Markdown so I can inspect the pages.” [1] SQLite was discussed and not
adopted. Revisit only if plain-text search stops holding up.

## Why
Pages have to be readable and fixable without the tool that wrote them. SQLite
would have made search cheaper and every other kind of inspection harder.

## What it cost
Search is linear. At 143 pages that is not yet a problem.

## Sources
- [1] codex:s1:347 — owner, 2026-09-07; originating page: `sessions/storage.md`, `## Decisions`.
```

Four parts (the lead, then `## Why`, `## What it cost` and `## Sources`), and
the second one is load-bearing: **`## Why` is the raw
material of the next lift.** Record the question, the alternatives, why the
others lost, and whether it was ever reversed.

## Lift two: principles, out of decisions

A principle is **a reason that keeps coming back**; never extract one from a
single source. The one exception is a rule the owner stated for every future
case ("from now on…", "always", "never", "以后都…"): when an offered captured
line holds it, write that principle from the line alone. A line beginning
`Stated rule —` comes from a page's `## Stated rules` and is one: write it, or
give it `not-a-decision` if the words set no rule beyond one case. Review
refuses a principle from one line unless that line is a stated rule or the
owner's quoted words say always, never, from now on or the like. Put the owner's
quote with its `[n]` in the body, define the original source under
`## Sources` exactly as for a decision, and say its scope. Review checks it as
a decision: the exact captured words, bound to their source, by the owner. A
preference for one case is not a stated rule. Otherwise this lift finds the
principles never said:

Read the `## Why` of every decision page and group them by the reason, not by
the topic (three decisions that each measured behaviour instead of trusting an
API's self-report become "Do not trust an API's report of itself; measure the
behaviour").

**Three decisions minimum**; never write a principle from one or two. Name the
decisions that produced it:

```markdown
# Do not trust an API's report of itself; measure the behaviour

Three times the documented or self-reported answer disagreed with what the
system did, and each time the measurement was right.

Drawn from:
- [Scheduling rides a tick, not a calendar](./scheduling-tick-vs-calendar.md)
- [Codex login is read from the credential](./codex-login-from-credential.md)
- [Codex isolation uses an empty CODEX_HOME](./codex-isolation-empty-home.md)

Reach for it when a check would otherwise be "the API says it is fine".
```

When a fourth decision joins, add it to that list — do not open a second page.

## What this stage must not do

- **Do not invent an abstraction to fill a category.** An empty `principles/`
  is the correct state until three decisions agree.
- **Do not restate a decision as a principle.** If the page reads like the
  decision with the specifics removed, it is a summary, not a lift.
- **Do not write `agenda/` or `opportunities/`.** Both are views computed from
  the Open threads and state already on people, organisation and project pages.

## Knowledge lift: after decisions, before principles

A page in `knowledge/` records **something learned that holds beyond one
decision**: how something works, what went wrong and why, or a method that
worked. Draw it from **at least two notebook pages** in `decisions/`,
`sessions/` or `projects/`, and name those pages under `## Drawn from`.
Read their settled experience, then write knowledge before lifting recurring
reasons into principles. Principles still need three decisions minimum.

This is not an Investigate topic page describing a subject from raw sources.
Create a new knowledge page, or add a clearly headed section to an existing
one. Never rewrite, replace or delete existing knowledge text, including a page
written by Investigate. Keep that page's title, sections and source definitions
exactly.

Use the same quote and citation rule as decisions: copy the owner's verbatim
words into the body, immediately followed by `[n]`, and define the original
source ID under `## Sources`, keeping the originating page path as context.
Do not turn a paraphrase into a quote or reopen raw sources.

**A knowledge page ends with one `## Sources`**; nothing follows it. To add to a
page that already ends so, put your `## <heading>` section, with its own
`### Drawn from`, above `## Sources`, and add your definitions at the end of
that one list, continuing its numbers:

```markdown
…existing text, [1] and [2] cited…

## Reading the receipt before retrying
“Read the receipt before a retry.” [3]

### Drawn from
- [Retry choice](../decisions/retry-choice.md)
- [Scheduler trial](../projects/scheduler-trial.md)

## Sources
- [1] codex:schedule:12 — originating page: `decisions/scheduling-trigger.md`.
- [2] codex:trial:31 — originating page: `projects/scheduler-trial.md`.
- [3] codex:retry:4 — originating page: `decisions/retry-choice.md`.
```

Only when the page has text after its `## Sources` (an Investigate topic page
with its `Investigation:` line, or an older page) append the section after
everything, with its own `### Sources` and citation numbers the page has not used.

For example, after reading a scheduling decision and a project trial:

```markdown
# Checking whether a scheduled job actually ran

A saved schedule does not show whether the job ran. Check a run receipt after
the due time; in the trial a tick worked after calendar triggers failed.
“The calendar trigger never fired; the interval tick did.” [1]
“Check the run receipt after the due time.” [2]

## Drawn from
- [Scheduling trigger choice](../decisions/scheduling-trigger.md)
- [Scheduler trial](../projects/scheduler-trial.md)

## Sources
- [1] codex:schedule:12 — originating page: `decisions/scheduling-trigger.md`.
- [2] codex:trial:31 — originating page: `projects/scheduler-trial.md`.
```
