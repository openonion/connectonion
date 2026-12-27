# Two Tuesdays in one conversation

A Bot asks when to review a document and when to ship a release. I choose Tuesday for both. In our test the Bot received two messages, each containing just “Tue”. Reversing the order of the replies made it impossible to tell which task to continue.

We already had the missing information. REM saves the answer with a task number, the question within that task and a delivery receipt. The Host now checks those three records against the original Bot session before handing over the answer. If the Bot was busy, the same check runs when the queued answer gets its turn.

We stopped the test halfway through delivery. The conversation contained one Tuesday from the session and one from the pending task history. After the second message arrived we still counted two Tuesdays. Each belonged to a different question.

The same rule applies when you dictate a different day and attach a file. If another device answered first, the old reply cannot move to the next question. The Host rejects it so the app can keep your draft for review.
