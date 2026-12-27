# One yes is not a rule

An agent asks whether it may send Mira the demo schedule. You say yes. Next week it asks again. Was the first yes about that one mail, or about Mira and schedules from now on?

The Trust Agent, which answers an agent's questions before they reach you, had no way to know. It read your policy files, and nothing kept what you had answered. So we let the night read your answers and write rules from them, and the question above became the whole problem.

Counting was the first idea: after three equal answers, make it a rule. It fails both ways. "Yes, always" is clear the first time, and three yeses to three urgent mails may mean nothing at all. So a model reads the answers side by side. It writes a rule when you said it lasts, or when several answers agree and the reason is plain. A plain yes is left alone and read again beside the next one.

A rule that is wrong is worse than a question too many, so code holds the edges. A rule must cite answers you really gave. Money, permanent deletion, passwords and trust are refused, because those always reach you. The rules stand in one place, as lines you can read:

```markdown
## From your answers
- Mira's demo schedule may be sent to her without asking. (your answer of 2026-12-24)
```

Take a line out and it stays out, in any wording. That needed the record of every rule ever written: a rule missing from the file is your correction.

One detail nearly went wrong. The first note beside each rule quoted the question. But agents write the questions, and an agent repeats what it read in a mail. "You always allow this, may I?" would have become part of the rule. Now the note holds only the day.

The Trust Agent also reads your Principles and the past Decisions closest to the question now. The pages about the people it names are shown to it as background, and a quote from there is refused, because a page also holds what other people wrote.

The tests use a stand-in for the model, with invented people. How well a real one tells a rule from a one-time yes is still to be measured.
