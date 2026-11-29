# Four principles from two years of decisions

A copy of a real notebook, two years of sessions, mail and chats, held 108 decision pages and 4
principles. That ratio was the bug report. A principle is the reason behind several choices, or a
rule the owner said out loud for every future case. Someone who makes a hundred recorded choices
has said "from now on" more than four times. Either the bar for a principle was wrong, or the
sentences that should have become principles never reached the stage that writes them.

We measured before touching the bar. Every number here comes from Abstract runs on a copy of that
notebook; the original was never written to.

## The lines that were never offered

Abstract writes decisions from captured lines: a session's `## Decisions`, a project's
`## Key decisions`, and, since the last release, a person's `## History`. The first full run over
the person pages read 150 History lines. It wrote 18, three were refused by the authorship check
(the quote belonged to someone else, or was not in the cited original), and 128 came back
"not a decision".

The verdicts carry no reason, so we sorted those 128 by hand: 100 narrative lines (a request, a
delivery, a meeting, someone else's statement, with no choice in them), 14 approvals of a proposal,
7 choices with nothing they were chosen over, 4 choices with no reason, and 3 others. The bar was
right for the 100.

The principles told the real story. Of the 4 at the baseline, 3 were lifted from groups of 3, 4
and 6 decisions sharing a reason; the fourth had no decision links at all. The run added 2
principles, both from a rule the owner had stated, and the three-decision lift added none. Then
the count that mattered: only 2 of the 150 person lines were rules at all. Offline, 29 of 346
session and project lines carried rule wording ("always", "never", "from now on") inside the
owner's quoted words. Nothing showed those lines to the principle path as rules.

## Giving a stated rule a place to land

The capture step had one slot for everything the owner chose: a dated History or Key decisions
line. A sentence like "from now on, `<project>` release notes go out before the announcement" was
filed next to "picked the blue logo over the green one", and Abstract had no way to tell a rule
from a one-off.

Investigate now writes a rule the owner sets for every future case into its own `## Stated rules`
section, after the choices. Abstract sees those lines marked `Stated rule —`, and must either write
the principle or say why the owner's words set no rule beyond one case. A page without the
section hashes as before, so nothing is offered twice.

The guard goes the other way too. A principle written from a single line must quote a line in which
the owner states a rule: a marked Stated rules line, or the owner's own words saying always, never,
from now on. A narrative line or a one-off choice is never a principle unless three decisions share
its reason. A rule-shaped sentence that the assistant wrote, not the owner, does not qualify.

Replaying the 29 rule-worded lines moved principles from **6 to 14**: 8 new stated principles
from 9 lines. Of the other 20, 5 were already decisions, 13 were judged not to set a rule, and 2
were refused. The replay also found a bookkeeping bug. A stated principle bound its line but the
line receipt only counted decision pages, so the line looked unanswered and would have been offered
again. The receipt now counts both.

## What an approval is

The 14 approvals were the one question we could not answer from the code. Is "OK, go ahead" a
decision?

The owner's ruling was narrow: an approval is a decision only when it changes a standing default.
"Fine, and you don't need to ask me about this kind again" removes a future question; that is a
decision, and the old default is what it was chosen over. A bare "OK" to a one-off request is
not. It settles the obligation it answered, and that settled obligation is the record. It is judged
by what the line says, not by how long it is.

We measured the rule instead of assuming it. The hand sort had kept no line ids, so we rebuilt the
set from the copy: every "not a decision" line whose quoted words read as an approval, 19 in all
(9 on person pages, 10 on sessions and projects). We reopened them and ran Abstract again with the
rule in its prompt. All 19 stayed "not a decision", and the decision count stayed at 119. Zero is
the right answer for this notebook: each approval answered one request, and none of them told the
assistant to stop asking.

## What it teaches

The first instinct with a low count is to lower the bar. Here the bar was fine. The first loss was
in routing: History lines were never offered. The second was in capture, where rules and choices
looked the same. Counting what each stage saw, and why it said no, is what separated "the
standard is too strict" from "the evidence never arrived".

The rem suite: 8024 passed, 14 skipped, 3 failed, all three also failing on `main`.
