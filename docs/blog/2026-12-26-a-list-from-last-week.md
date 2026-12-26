# A list from last week

*2026-12-26*

`co skills discover` walks through the places where agents keep their skills and writes down what it finds. `co skills copy --all` works from that list. In between, you may have deleted a skill.

The copy then went to the address on the list, found nothing there, and crashed. It stopped at that point, so the skills after it on the list were not copied either, although they were all fine. Which ones you got depended on where the deleted one happened to stand.

We made two skills in a temporary folder, listed them, deleted one and copied. Catching the crash and printing a message would have been enough for that. But look at what the list also did with a skill that exists in two places. It asked you to say which one you meant, even when one of the two was gone.

So the copy now checks the list before it uses it. What is no longer there is not a choice, not a crash and not a question. If you ask for a deleted skill by name, it says it was not found, copies the others you named, and exits 1.

One more thing turned up beside it: `co skills manifest --stdout` wrote a warning in front of its JSON, so `jq` refused it. The warning goes to stderr now.

A saved list is about the moment it was saved. Read it as a guess about today.
