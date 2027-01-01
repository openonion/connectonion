# The match nobody typed in

*2026-12-26*

You are cooking, your team scores, and the lamp in the kitchen turns red. `co scores watch` follows a match and runs a command of yours for each goal.

Live football data usually costs money. [OpenLigaDB](https://www.openligadb.de) is free, needs no key, and is typed in by volunteers. We read its answers for real matches first, and one list stopped us. Somebody had filled in a second copy of this season's Champions League in August. FC Bayern against Arsenal, 8 September: not finished, no goals. Its last change was twelve days before kick-off.

A program that counts goals reads that as 0:0, still playing. It would say nothing all evening, and you would think it was a dull match.

The answer does hold a clue, the time of the last change. When nobody has touched a match since kick-off, `co scores` now reports no score at all:

```json
{"event": "in_doubt", "note": "Nobody has typed anything in since kick-off, so the score is unknown. This is not 0:0."}
```

The same clue shows how late a list usually is. Arsenal's match on 20 December was last touched a day after it was played. For Leverkusen the day before, it was two hours after kick-off, when the match had just ended. `co scores next` prints that number for your team, before you set up the lamp.

Then we replayed Leverkusen's 4:1 from a small server with a fast clock. We deleted the first goal for four minutes, sent errors for ten and an HTML page for two. The first version turned the lamp red twice for the same goal. Now it remembers score and minute: four goals, four times red.

`co scores` is experimental. If the lamp stays dark after a goal, write to aaron@openonion.ai with the lines it printed.
